"""
stats.py - Shared statistics for NetPulse.

The UDP thread, the TCP threads and the web dashboard all read and write the
same numbers, so everything lives in one Stats object protected by a lock.
(A lock makes sure two threads never change the data at the same moment.)
"""

import threading
import time
from collections import deque

# How many recent heartbeats we use to calculate loss and jitter.
# A window keeps the graphs responsive: old packets stop counting.
WINDOW = 30

# A client is shown as "offline" if we hear nothing from it for this long.
OFFLINE_AFTER_SECONDS = 5

# How many points the dashboard graphs keep (1 point per second).
HISTORY_LENGTH = 60


class ProtocolStats:
    """Heartbeat statistics for ONE client on ONE protocol (UDP or TCP)."""

    def __init__(self):
        self.first_seq = None          # first sequence number we ever saw
        self.max_seq = 0               # highest sequence number seen so far
        self.received = 0              # total heartbeats received
        self.out_of_order = 0          # arrived after a higher seq number
        self.recent_seqs = deque(maxlen=WINDOW * 2)  # seq numbers seen recently
        self.rtts = deque(maxlen=WINDOW)              # recent round-trip times (ms)
        self.bytes_received = 0
        self.bytes_sent = 0

    def record_heartbeat(self, seq):
        """Remember that heartbeat number `seq` arrived."""
        if self.first_seq is None:
            self.first_seq = seq
        if seq < self.max_seq:
            # A later packet already arrived before this one -> reordering.
            self.out_of_order += 1
        self.max_seq = max(self.max_seq, seq)
        self.received += 1
        self.recent_seqs.append(seq)

    def record_rtt(self, rtt_ms):
        self.rtts.append(rtt_ms)

    def loss_percent(self):
        """
        Packet loss over the last WINDOW heartbeats, using sequence numbers.

        Example: the last 30 heartbeats should be seq 71..100.
        If only 27 of those numbers arrived, 3 were lost -> 10% loss.
        """
        if self.first_seq is None:
            return 0.0
        lowest_expected = max(self.first_seq, self.max_seq - WINDOW + 1)
        expected = self.max_seq - lowest_expected + 1
        got = len({s for s in self.recent_seqs if s >= lowest_expected})
        return 100.0 * (expected - got) / expected

    def latency_ms(self):
        """Average round-trip time over the recent window."""
        if not self.rtts:
            return None
        return sum(self.rtts) / len(self.rtts)

    def jitter_ms(self):
        """
        Jitter = how much the latency jumps around.
        We take the average difference between one RTT and the next.
        Steady 20, 20, 20 ms -> jitter 0.  Jumpy 10, 50, 10 ms -> jitter 40.
        """
        values = list(self.rtts)
        if len(values) < 2:
            return None
        diffs = [abs(values[i] - values[i - 1]) for i in range(1, len(values))]
        return sum(diffs) / len(diffs)

    def to_dict(self):
        return {
            "latency_ms": _round(self.latency_ms()),
            "jitter_ms": _round(self.jitter_ms()),
            "loss_percent": round(self.loss_percent(), 1),
            "received": self.received,
            "out_of_order": self.out_of_order,
            "bytes_received": self.bytes_received,
            "bytes_sent": self.bytes_sent,
        }


class ClientInfo:
    """Everything we know about one connected client."""

    def __init__(self, name, address):
        self.name = name
        self.address = address         # IP address of the client
        self.session = None            # random id of the current client run
        self.last_seen = time.time()
        self.udp = ProtocolStats()
        self.tcp = ProtocolStats()
        self.tcp_connected = False
        self.chat_messages = 0
        self.files_received = 0

    def is_online(self):
        return time.time() - self.last_seen < OFFLINE_AFTER_SECONDS


class Stats:
    """The one shared object that holds all statistics."""

    def __init__(self):
        self.lock = threading.Lock()
        self.clients = {}              # client name -> ClientInfo
        self.chat_log = deque(maxlen=50)
        self.file_log = deque(maxlen=20)
        self.history = deque(maxlen=HISTORY_LENGTH)  # graph points
        self.started = time.time()

    def get_client(self, name, address, session=None):
        """Find a client by name, or create it the first time we see it.
        Call this only while holding self.lock.

        `session` is a random number the client picks when it starts.
        If a client is restarted with the same name, its sequence numbers
        start again at 1, so we throw away the old stats and start fresh."""
        client = self.clients.get(name)
        if client is not None and session is not None and client.session is not None \
                and client.session != session:
            client = None   # same name, new run of the client: reset
        if client is None:
            client = ClientInfo(name, address)
            self.clients[name] = client
        if session is not None:
            client.session = session
        client.address = address
        client.last_seen = time.time()
        return client

    def take_sample(self):
        """
        Called once per second: average the numbers of all online clients
        and add one point to the graph history.
        """
        with self.lock:
            online = [c for c in self.clients.values() if c.is_online()]
            point = {
                "time": time.strftime("%H:%M:%S"),
                "udp_latency": _avg([c.udp.latency_ms() for c in online]),
                "tcp_latency": _avg([c.tcp.latency_ms() for c in online]),
                "udp_loss": _avg([c.udp.loss_percent() for c in online if c.udp.received]),
                "tcp_loss": _avg([c.tcp.loss_percent() for c in online if c.tcp.received]),
            }
            self.history.append(point)

    def snapshot(self):
        """Return all stats as a plain dict (ready to be sent as JSON)."""
        with self.lock:
            clients = []
            for c in self.clients.values():
                clients.append({
                    "name": c.name,
                    "address": c.address,
                    "online": c.is_online(),
                    "tcp_connected": c.tcp_connected,
                    "chat_messages": c.chat_messages,
                    "files_received": c.files_received,
                    "udp": c.udp.to_dict(),
                    "tcp": c.tcp.to_dict(),
                })
            totals = {
                "udp_bytes_received": sum(c.udp.bytes_received for c in self.clients.values()),
                "udp_bytes_sent": sum(c.udp.bytes_sent for c in self.clients.values()),
                "tcp_bytes_received": sum(c.tcp.bytes_received for c in self.clients.values()),
                "tcp_bytes_sent": sum(c.tcp.bytes_sent for c in self.clients.values()),
                "chat_messages": sum(c.chat_messages for c in self.clients.values()),
                "files": sum(c.files_received for c in self.clients.values()),
                "online_clients": sum(1 for c in self.clients.values() if c.is_online()),
            }
            return {
                "clients": clients,
                "totals": totals,
                "history": list(self.history),
                "chat_log": list(self.chat_log),
                "file_log": list(self.file_log),
                "uptime_seconds": int(time.time() - self.started),
            }


def _avg(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def _round(value):
    return None if value is None else round(value, 2)
