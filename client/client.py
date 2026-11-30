"""
client.py - A NetPulse client.

Run one copy per terminal (or per laptop):
    python -m client.client --name alice
    python -m client.client --name bob --server 192.168.1.20
"""

import argparse
import json
import socket
import threading
import time


class NetPulseClient:
    def __init__(self, name, server_ip, udp_port, interval):
        self.name = name
        self.server_ip = server_ip
        self.udp_port = udp_port
        self.interval = interval       # seconds between heartbeats
        self.running = True

        # UDP socket: no connect step, we just send datagrams to the server.
        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.settimeout(1.0)
        self.udp_seq = 0
        self.last_udp_rtt = None       # ms, measured from the last pong

    # ---------------- UDP heartbeats ----------------

    def udp_send_loop(self):
        """Send one heartbeat ping every `interval` seconds."""
        while self.running:
            self.udp_seq += 1
            packet = {
                "type": "ping",
                "client": self.name,
                "seq": self.udp_seq,
                "t": time.time(),             # our clock at send time
                "last_rtt": self.last_udp_rtt,
            }
            self.udp_sock.sendto(json.dumps(packet).encode("utf-8"),
                                 (self.server_ip, self.udp_port))
            time.sleep(self.interval)

    def udp_receive_loop(self):
        """Wait for pongs and calculate the round-trip time."""
        while self.running:
            try:
                data, _ = self.udp_sock.recvfrom(2048)
            except socket.timeout:
                continue   # no pong this second: that ping may have been lost
            except OSError:
                break      # socket closed
            pong = json.loads(data.decode("utf-8"))
            if pong.get("type") == "pong" and pong.get("t") is not None:
                self.last_udp_rtt = round((time.time() - pong["t"]) * 1000, 2)

    # ---------------- start / stop ----------------

    def start(self):
        threading.Thread(target=self.udp_send_loop, daemon=True).start()
        threading.Thread(target=self.udp_receive_loop, daemon=True).start()
        print(f"[{self.name}] Sending UDP heartbeats to {self.server_ip}:{self.udp_port}")

    def stop(self):
        self.running = False
        self.udp_sock.close()


def main():
    parser = argparse.ArgumentParser(description="NetPulse client")
    parser.add_argument("--name", required=True, help="your client name, e.g. alice")
    parser.add_argument("--server", default="127.0.0.1", help="server IP address")
    parser.add_argument("--udp-port", type=int, default=9999)
    parser.add_argument("--interval", type=float, default=1.0,
                        help="seconds between heartbeats (default 1)")
    args = parser.parse_args()

    client = NetPulseClient(args.name, args.server, args.udp_port, args.interval)
    client.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        client.stop()
        print("\nBye!")


if __name__ == "__main__":
    main()
