"""
client.py - A NetPulse client.

Run one copy per terminal (or per laptop):
    python -m client.client --name alice
    python -m client.client --name bob --server 192.168.1.20

While it runs it sends a UDP heartbeat AND a TCP heartbeat every second,
so the dashboard can compare the two protocols side by side.

Commands you can type:
    hello everyone        send a chat message (over TCP)
    /send path/to/file    send a small file (over TCP)
    /stats                show your own latest round-trip times
    /quit                 exit
"""

import argparse
import hashlib
import json
import os
import random
import socket
import threading
import time


class NetPulseClient:
    def __init__(self, name, server_ip, udp_port, tcp_port, interval):
        self.name = name
        self.server_ip = server_ip
        self.udp_port = udp_port
        self.tcp_port = tcp_port
        self.interval = interval       # seconds between heartbeats
        self.running = True
        # Random id for this run, so the server can tell a restarted client apart.
        self.session = random.randint(1, 10**9)

        # UDP socket: no connect step, we just send datagrams to the server.
        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.settimeout(1.0)
        self.udp_seq = 0
        self.last_udp_rtt = None       # ms, measured from the last pong

        # TCP socket: created in start() because it must connect first.
        self.tcp_sock = None
        self.tcp_seq = 0
        self.tcp_lock = threading.Lock()   # only one thread may write at a time
        self.last_tcp_rtt = None

    # ---------------- UDP heartbeats ----------------

    def udp_send_loop(self):
        """Send one UDP heartbeat ping every `interval` seconds."""
        while self.running:
            self.udp_seq += 1
            packet = {
                "type": "ping",
                "client": self.name,
                "session": self.session,
                "seq": self.udp_seq,
                "t": time.time(),             # our clock at send time
                "last_rtt": self.last_udp_rtt,
            }
            try:
                self.udp_sock.sendto(json.dumps(packet).encode("utf-8"),
                                     (self.server_ip, self.udp_port))
            except OSError:
                pass   # e.g. Wi-Fi briefly down: UDP just doesn't care
            time.sleep(self.interval)

    def udp_receive_loop(self):
        """Wait for UDP pongs and calculate the round-trip time."""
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

    # ---------------- TCP ----------------

    def tcp_send(self, message, extra_bytes=b""):
        """
        Send one JSON line over TCP (plus raw bytes for a file).
        The lock makes the header + file data go out as one block, so a
        heartbeat from the other thread can never land in the middle of a file.
        """
        with self.tcp_lock:
            self.tcp_seq += 1
            message["seq"] = self.tcp_seq
            data = (json.dumps(message) + "\n").encode("utf-8") + extra_bytes
            self.tcp_sock.sendall(data)
            return self.tcp_seq

    def tcp_ping_loop(self):
        """Send one TCP heartbeat every `interval` seconds."""
        while self.running:
            try:
                self.tcp_send({"type": "ping", "t": time.time(),
                               "last_rtt": self.last_tcp_rtt})
            except OSError:
                break
            time.sleep(self.interval)

    def tcp_receive_loop(self):
        """Read messages from the server: pongs, chat, delivery receipts."""
        reader = self.tcp_sock.makefile("rb")
        while self.running:
            try:
                line = reader.readline()
            except OSError:
                break
            if not line:
                if self.running:
                    print("\n[!] Server closed the TCP connection.")
                break
            msg = json.loads(line.decode("utf-8"))
            kind = msg.get("type")
            if kind == "pong":
                self.last_tcp_rtt = round((time.time() - msg["t"]) * 1000, 2)
            elif kind == "chat":
                print(f"\n[{msg['time']}] {msg['from']}: {msg['text']}")
            elif kind == "ack":
                print(f"  ✓ message #{msg['seq']} delivered")
            elif kind == "file_ack":
                status = "checksum OK" if msg["checksum_ok"] else "CHECKSUM MISMATCH"
                print(f"  ✓ file {msg['name']} ({msg['size']} bytes) delivered, {status}")
        self.running = False

    def send_chat(self, text):
        self.tcp_send({"type": "chat", "text": text})

    def send_file(self, path):
        if not os.path.isfile(path):
            print(f"  File not found: {path}")
            return
        with open(path, "rb") as f:
            data = f.read()
        header = {
            "type": "file",
            "name": os.path.basename(path),
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),  # fingerprint to verify
        }
        self.tcp_send(header, extra_bytes=data)
        print(f"  Sending {header['name']} ({len(data)} bytes)...")

    # ---------------- start / stop ----------------

    def start(self):
        # TCP needs a connection first (the 3-way handshake happens here).
        self.tcp_sock = socket.create_connection((self.server_ip, self.tcp_port), timeout=5)
        self.tcp_sock.settimeout(None)
        self.tcp_send({"type": "hello", "client": self.name, "session": self.session})

        for loop in (self.udp_send_loop, self.udp_receive_loop,
                     self.tcp_ping_loop, self.tcp_receive_loop):
            threading.Thread(target=loop, daemon=True).start()
        print(f"[{self.name}] Connected to {self.server_ip} "
              f"(UDP {self.udp_port}, TCP {self.tcp_port})")
        print("Type a message and press Enter to chat. Commands: /send <file>, /stats, /quit")

    def stop(self):
        self.running = False
        for sock in (self.udp_sock, self.tcp_sock):
            try:
                sock.close()
            except (OSError, AttributeError):
                pass


def main():
    parser = argparse.ArgumentParser(description="NetPulse client")
    parser.add_argument("--name", required=True, help="your client name, e.g. alice")
    parser.add_argument("--server", default="127.0.0.1", help="server IP address")
    parser.add_argument("--udp-port", type=int, default=9999)
    parser.add_argument("--tcp-port", type=int, default=9998)
    parser.add_argument("--interval", type=float, default=1.0,
                        help="seconds between heartbeats (default 1)")
    args = parser.parse_args()

    client = NetPulseClient(args.name, args.server, args.udp_port,
                            args.tcp_port, args.interval)
    try:
        client.start()
    except OSError as e:
        print(f"Could not connect to the server at {args.server}:{args.tcp_port} ({e}).")
        print("Is the server running? Is the IP address correct?")
        return

    try:
        while client.running:
            line = input().strip()
            if not line:
                continue
            if line == "/quit":
                break
            elif line == "/stats":
                print(f"  UDP RTT: {client.last_udp_rtt} ms   TCP RTT: {client.last_tcp_rtt} ms")
            elif line.startswith("/send "):
                client.send_file(line[len("/send "):].strip())
            else:
                client.send_chat(line)
    except (KeyboardInterrupt, EOFError):
        pass
    except OSError:
        print("Connection lost.")
    client.stop()
    print("Bye!")


if __name__ == "__main__":
    main()
