"""
network_sim.py - The "simulate bad network" switch.

We can't make your real Wi-Fi worse on purpose, so the server pretends:
when a packet arrives, it rolls a dice and may DROP it or DELAY it.

The important part is that the same bad network affects the two
protocols differently - just like in real life:

  UDP  - A dropped packet is simply gone. Nobody resends it.
         -> packet loss goes UP, latency stays fairly low.
         Random delays also mean packets can arrive OUT OF ORDER.

  TCP  - TCP never gives up on data. When a packet is lost, the sender
         notices the missing acknowledgement and resends it after a
         "retransmission timeout". So a drop turns into an extra DELAY.
         And because TCP must keep order, every message behind the lost
         one has to wait too ("head-of-line blocking").
         -> packet loss stays at 0%, latency goes UP.
"""

import random
import threading

# Real TCP waits at least ~200 ms before resending a lost packet.
RETRANSMIT_DELAY_MS = 250


class NetworkSimulator:
    def __init__(self):
        self.lock = threading.Lock()
        self.enabled = False
        self.drop_rate = 0.2         # 0.2 = 20% of packets are "lost"
        self.max_delay_ms = 200      # extra random delay of 0..200 ms
        self.udp_dropped = 0         # counters shown on the dashboard
        self.tcp_retransmits = 0

    def configure(self, enabled=None, drop_rate=None, max_delay_ms=None):
        """Change the settings (called from the dashboard)."""
        with self.lock:
            if enabled is not None:
                self.enabled = bool(enabled)
            if drop_rate is not None:
                self.drop_rate = min(max(float(drop_rate), 0.0), 0.9)
            if max_delay_ms is not None:
                self.max_delay_ms = min(max(int(max_delay_ms), 0), 2000)

    def udp_packet(self):
        """
        Decide what happens to one UDP packet.
        Returns (dropped, delay_in_seconds).
        """
        with self.lock:
            if not self.enabled:
                return False, 0.0
            if random.random() < self.drop_rate:
                self.udp_dropped += 1
                return True, 0.0
            return False, random.uniform(0, self.max_delay_ms) / 1000

    def tcp_packet(self):
        """
        Decide the delay for one TCP message (TCP never drops: it resends).
        Returns delay_in_seconds.
        """
        with self.lock:
            if not self.enabled:
                return 0.0
            delay_ms = random.uniform(0, self.max_delay_ms)
            if random.random() < self.drop_rate:
                # "Lost" -> TCP resends it -> it arrives late instead.
                self.tcp_retransmits += 1
                delay_ms += RETRANSMIT_DELAY_MS
            return delay_ms / 1000

    def to_dict(self):
        with self.lock:
            return {
                "enabled": self.enabled,
                "drop_rate": self.drop_rate,
                "max_delay_ms": self.max_delay_ms,
                "udp_dropped": self.udp_dropped,
                "tcp_retransmits": self.tcp_retransmits,
            }
