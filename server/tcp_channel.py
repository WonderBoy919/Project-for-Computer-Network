"""
tcp_channel.py - The TCP server: heartbeats, chat and small file transfers.

TCP in one sentence: a reliable, ordered stream of bytes between two programs.
Before any data flows, the client and server do a "handshake" (connect /
accept). After that, TCP guarantees that every byte arrives, exactly once,
in the order it was sent. If a packet is lost on the network, TCP resends
it automatically - the cost is extra delay, not missing data.

Message format ("framing"):
  TCP is a stream, not separate packets, so we must mark where one message
  ends. We send one JSON object per line (ending with "\\n"):
      {"type": "chat", "seq": 7, "text": "hello"}\\n
  A file is sent as one JSON header line, followed by exactly `size` raw bytes:
      {"type": "file", "seq": 8, "name": "notes.txt", "size": 1234, "sha256": "..."}\\n
      <1234 bytes of file data>

Every message the client sends has a sequence number (1, 2, 3 ...).
The server checks them: with TCP there are never gaps and never
out-of-order numbers - that is our proof that delivery is guaranteed
and ordered.
"""

import hashlib
import json
import os
import socket
import threading
import time

MAX_FILE_SIZE = 10 * 1024 * 1024     # 10 MB is plenty for a demo
RECEIVED_DIR = "received_files"

# All open TCP connections: client name -> Connection.
# Used to forward chat messages to everyone.
connections = {}
connections_lock = threading.Lock()


class Connection:
    """One client's TCP socket plus a lock so only one thread writes at a time."""

    def __init__(self, sock):
        self.sock = sock
        self.write_lock = threading.Lock()


def run_tcp_server(stats, sim, host="0.0.0.0", port=9998):
    """Accept TCP clients forever. Runs in its own thread."""
    # SOCK_STREAM = stream socket = TCP.
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen()
    print(f"[TCP] Listening for connections on port {port}")

    while True:
        # accept() waits until a client connects (finishes the TCP handshake)
        # and gives us a NEW socket just for talking to that client.
        sock, address = server.accept()
        # One thread per client, so a slow client never blocks the others.
        threading.Thread(target=handle_client, args=(stats, sim, sock, address),
                         daemon=True).start()


def send_json(stats, name, conn, message):
    """Send one JSON line to a client and count the bytes."""
    data = (json.dumps(message) + "\n").encode("utf-8")
    with conn.write_lock:
        conn.sock.sendall(data)   # sendall keeps sending until every byte is out
    with stats.lock:
        if name in stats.clients:
            stats.clients[name].tcp.bytes_sent += len(data)


def handle_client(stats, sim, sock, address):
    """Talk to one TCP client until it disconnects."""
    # makefile() wraps the socket so we can read it line by line,
    # and also read an exact number of bytes for files.
    reader = sock.makefile("rb")
    conn = Connection(sock)
    name = None

    try:
        # The first message must be a hello that tells us who this is.
        line = reader.readline()
        hello = json.loads(line.decode("utf-8"))
        if hello.get("type") != "hello":
            return
        name = str(hello["client"])
        with stats.lock:
            client = stats.get_client(name, address[0], hello.get("session"))
            client.tcp_connected = True
            client.tcp.bytes_received += len(line)
        with connections_lock:
            connections[name] = conn
        print(f"[TCP] {name} connected from {address[0]}")

        while True:
            line = reader.readline()
            if not line:
                break   # empty read = the client closed the connection
            message = json.loads(line.decode("utf-8"))

            # "Simulate bad network": TCP never loses data, it resends it,
            # so a "drop" just means this message arrives late. We wait
            # right here, so every later message from this client waits
            # too - that is TCP's head-of-line blocking (order is kept).
            delay = sim.tcp_packet()
            if delay > 0:
                time.sleep(delay)

            handle_message(stats, name, conn, reader, message, len(line))

    except (ConnectionError, ValueError, KeyError, OSError):
        pass   # broken connection or bad data: just drop this client
    finally:
        if name:
            with connections_lock:
                if connections.get(name) is conn:
                    del connections[name]
            with stats.lock:
                if name in stats.clients:
                    stats.clients[name].tcp_connected = False
            print(f"[TCP] {name} disconnected")
        sock.close()


def handle_message(stats, name, conn, reader, message, size):
    """Handle one message from a client."""
    kind = message.get("type")
    seq = int(message["seq"])

    with stats.lock:
        client = stats.get_client(name, stats.clients[name].address)
        client.tcp.bytes_received += size
        # Record the sequence number - this is how we prove TCP never
        # loses or reorders anything (loss stays 0%, out_of_order stays 0).
        client.tcp.record_heartbeat(seq)

    if kind == "ping":
        with stats.lock:
            if message.get("last_rtt") is not None:
                client.tcp.record_rtt(float(message["last_rtt"]))
        send_json(stats, name, conn, {"type": "pong", "seq": seq, "t": message.get("t")})

    elif kind == "chat":
        text = str(message.get("text", ""))[:500]
        entry = {"time": time.strftime("%H:%M:%S"), "from": name, "text": text, "seq": seq}
        with stats.lock:
            client.chat_messages += 1
            stats.chat_log.append(entry)
        print(f"[CHAT] {name}: {text}")
        # Tell the sender it was delivered, then forward to everyone else.
        send_json(stats, name, conn, {"type": "ack", "seq": seq})
        broadcast_chat(stats, name, entry)

    elif kind == "file":
        receive_file(stats, name, conn, reader, message, seq)


def broadcast_chat(stats, sender, entry):
    """Forward a chat message to every other connected client."""
    with connections_lock:
        targets = [(n, c) for n, c in connections.items() if n != sender]
    for target_name, target_conn in targets:
        try:
            send_json(stats, target_name, target_conn, {"type": "chat", **entry})
        except OSError:
            pass   # that client is gone; its own thread will clean up


def receive_file(stats, name, conn, reader, header, seq):
    """Read exactly `size` bytes after the header and save them to disk."""
    size = int(header["size"])
    if size < 0 or size > MAX_FILE_SIZE:
        raise ValueError("file too large")

    # read(size) keeps reading until it has exactly `size` bytes.
    # TCP may deliver them in many small pieces; that is fine - the
    # stream keeps them in order and nothing is missing.
    data = reader.read(size)
    if len(data) != size:
        raise ConnectionError("connection closed during file transfer")

    # A SHA-256 checksum is a fingerprint of the file. If even one byte
    # had changed, the fingerprint would be completely different.
    checksum = hashlib.sha256(data).hexdigest()
    ok = checksum == header.get("sha256")

    # basename() removes any folder part, so a client cannot write
    # outside the received_files folder (e.g. "../../secret").
    safe_name = os.path.basename(str(header.get("name", "file"))) or "file"
    os.makedirs(RECEIVED_DIR, exist_ok=True)
    path = os.path.join(RECEIVED_DIR, f"{name}_{safe_name}")
    with open(path, "wb") as f:
        f.write(data)

    entry = {"time": time.strftime("%H:%M:%S"), "from": name, "name": safe_name,
             "size": size, "checksum_ok": ok}
    with stats.lock:
        client = stats.clients[name]
        client.tcp.bytes_received += size
        client.files_received += 1
        stats.file_log.append(entry)
    print(f"[FILE] {name} sent {safe_name} ({size} bytes) checksum {'OK' if ok else 'MISMATCH'}")
    send_json(stats, name, conn, {"type": "file_ack", "seq": seq, "name": safe_name,
                                  "size": size, "checksum_ok": ok})
