"""
udp_monitor.py - The UDP heartbeat server.

UDP in one sentence: you send a single packet ("datagram") and hope it
arrives. There is no connection, no delivery guarantee and no ordering.
That makes UDP fast and lightweight, which is why it is used for things like
games, video calls and DNS.

How the heartbeat works:
  1. Every second each client sends a small JSON packet:
         {"type": "ping", "client": "alice", "seq": 42, "t": 1712.53, "last_rtt": 3.1}
     - seq      = sequence number, +1 for every packet (used to detect loss)
     - t        = the client's clock when it sent the packet
     - last_rtt = round-trip time the client measured for its previous ping
  2. The server answers right away with a "pong" that contains the same `t`.
  3. When the pong comes back, the client does  now - t  = round-trip time.
     The client uses only ITS OWN clock, so it does not matter that two
     laptops' clocks are not perfectly in sync.
  4. The client puts that RTT into its next ping, so the server learns it.
"""

import json
import socket
import threading


def run_udp_server(stats, sim, host="0.0.0.0", port=9999):
    """Receive heartbeats forever. Runs in its own thread."""
    # SOCK_DGRAM = datagram socket = UDP.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    print(f"[UDP] Listening for heartbeats on port {port}")

    while True:
        # recvfrom() waits for ONE datagram and tells us who sent it.
        # Note there is no accept() and no connection - any client can
        # just send packets to this port.
        data, address = sock.recvfrom(2048)

        # "Simulate bad network": maybe throw the packet away, maybe delay it.
        dropped, delay = sim.udp_packet()
        if dropped:
            continue   # lost forever - UDP has no way to get it back
        if delay > 0:
            # Handle it later in a timer thread. Packets are delayed by
            # different amounts, so they can now arrive OUT OF ORDER.
            threading.Timer(delay, handle_packet,
                            args=(sock, stats, data, address)).start()
        else:
            handle_packet(sock, stats, data, address)


def handle_packet(sock, stats, data, address):
    """Process one heartbeat packet and send back a pong."""
    try:
        packet = json.loads(data.decode("utf-8"))
        name = str(packet["client"])
        seq = int(packet["seq"])
    except (ValueError, KeyError, UnicodeDecodeError):
        return  # not a NetPulse packet: ignore it

    if packet.get("type") != "ping":
        return

    with stats.lock:
        client = stats.get_client(name, address[0], packet.get("session"))
        client.udp.bytes_received += len(data)
        client.udp.record_heartbeat(seq)
        if packet.get("last_rtt") is not None:
            client.udp.record_rtt(float(packet["last_rtt"]))

    # Echo the client's timestamp back so it can measure the round trip.
    reply = json.dumps({"type": "pong", "seq": seq, "t": packet.get("t")}).encode("utf-8")
    sock.sendto(reply, address)

    with stats.lock:
        client.udp.bytes_sent += len(reply)
