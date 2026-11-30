# NetPulse

**A real-time network monitoring dashboard that compares TCP and UDP side by side.**

Clients send heartbeats over **both** UDP and TCP every second. The server measures
latency, jitter and packet loss for each protocol and shows them live in a web
dashboard. A **"simulate bad network"** switch makes the difference between the two
protocols visible: UDP starts *losing* packets, while TCP loses nothing but gets *slower*.

TCP also carries a small **chat** and **file transfer** feature to show that its delivery
is guaranteed and ordered.

![Dashboard overview](docs/screenshots/dashboard.png)
<!-- TODO: add screenshot of the dashboard with 2+ clients connected -->

---

## What it does

- **UDP heartbeat monitor**: every client sends a ping packet each second. The server
  calculates **latency** (round-trip time), **jitter** (how much latency jumps around)
  and **packet loss** (from missing sequence numbers).
- **TCP reliable channel**: the same heartbeat over TCP, plus **chat messages** and
  **file transfers** (checked with a SHA-256 checksum).
- **Live dashboard** (FastAPI + WebSocket + Chart.js):
  - UDP vs TCP latency graph and packet-loss graph (last 60 seconds)
  - Connected clients with per-protocol latency, jitter, loss and out-of-order counts
  - Total chat messages, files, and bytes sent/received per protocol
  - Chat log and file-transfer log
- **Simulate bad network**: randomly drop and delay packets, with sliders for the
  drop rate and the delay.
- Works with several clients in different terminals, or on **two laptops on the same Wi-Fi**.

---

## How TCP and UDP work in this app

| | UDP (port 9999) | TCP (port 9998) |
|---|---|---|
| Connection | None: just send a packet to an address | 3-way handshake first (`connect` / `accept`) |
| Python socket | `SOCK_DGRAM`, `sendto` / `recvfrom` | `SOCK_STREAM`, `sendall` / read from a stream |
| Delivery | Not guaranteed: lost packets are gone | Guaranteed: lost packets are resent |
| Order | Packets may arrive out of order | Always in the order they were sent |
| Message boundaries | Each packet is one message | A stream of bytes: **we** mark message ends with `\n` |
| Used here for | Heartbeats (fast, small, losing one is OK) | Heartbeats, chat, files (must arrive complete) |

### Measuring latency: round-trip time

Each ping contains the client's clock time `t`. The server echoes `t` straight back in a
"pong". The client then calculates `now - t`, which is the **round-trip time (RTT)**. Only
the client's own clock is used, so it doesn't matter that two laptops' clocks are never
perfectly in sync. The client reports its RTT to the server in its next ping.

### Measuring packet loss: sequence numbers

Each ping carries a sequence number: 1, 2, 3 … If the server receives 5 and then 8, it
knows 6 and 7 were lost. Loss is calculated over the **last 30 heartbeats** so the graph
reacts quickly. If a packet with a *lower* number arrives after a higher one, it is
counted as **out of order**.

Every TCP message (ping, chat or file) also has a sequence number. On TCP the server
never sees a gap and never sees one out of order. That is the proof that TCP delivery is
guaranteed and ordered.

### Jitter

Jitter is the average change in latency from one ping to the next. Steady
20 → 20 → 20 ms means jitter 0. Jumpy 10 → 50 → 10 ms means jitter 40 ms. High jitter is
what makes video calls stutter.

### TCP framing (chat and files)

TCP is a *stream*, not separate packets, so the app marks where each message ends. Each
message is one line of JSON:

```
{"type": "chat", "seq": 7, "text": "hello"}\n
```

A file is a JSON header line followed by exactly `size` raw bytes:

```
{"type": "file", "seq": 8, "name": "notes.txt", "size": 1234, "sha256": "…"}\n
<1234 bytes>
```

The server reads exactly `size` bytes, recomputes the SHA-256 checksum and replies
`checksum OK`. That proves every byte arrived unchanged.

### The "simulate bad network" switch

We can't break the real Wi-Fi on purpose, so the server simulates it when a packet arrives:

- **UDP**: with probability *drop rate* the packet is thrown away, and nothing ever
  resends it. Otherwise it is delayed by a random 0 to *max delay* ms.
  → **Loss goes up.**
- **TCP**: real TCP never gives up on data. A "dropped" packet is resent after a
  retransmission timeout (≈250 ms here), so it arrives **late** instead. Because TCP must
  keep order, every message behind it waits too (**head-of-line blocking**).
  → **Loss stays at 0%, latency goes up.**

**Takeaway:** UDP is fast but unreliable, so it suits live data where an old packet is
useless (games, video calls). TCP is reliable but you pay in delay, so it suits data that
must arrive complete (chat, files, web pages).

![Bad network on](docs/screenshots/bad-network.png)
<!-- TODO: add screenshot with "Simulate bad network" turned on -->

---

## Project structure

```
netpulse/
├── server/
│   ├── main.py          # starts everything: UDP + TCP threads and the web server
│   ├── udp_monitor.py   # UDP heartbeat server
│   ├── tcp_channel.py   # TCP server: heartbeats, chat, file transfer
│   ├── stats.py         # shared statistics: latency, jitter, loss math
│   └── network_sim.py   # "simulate bad network" logic
├── client/
│   └── client.py        # the client you run in each terminal/laptop
├── dashboard/
│   ├── index.html       # dashboard page
│   ├── app.js           # WebSocket + Chart.js graphs
│   └── style.css
├── docs/screenshots/    # screenshots for this README
└── requirements.txt
```

**How the parts connect:** the UDP server and the TCP server each run in their own
thread and write into one shared `Stats` object (protected by a lock). Once a second
the FastAPI server takes a snapshot of it and pushes it to the browser over a WebSocket.
The browser redraws the graphs.

---

## Setup

Requires **Python 3.9+**. The dashboard loads Chart.js from a CDN, so the computer
running the browser needs internet access.

```bash
git clone https://github.com/WonderBoy919/Project-for-Computer-Network.git
cd Project-for-Computer-Network
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Run on one computer

Terminal 1: start the server.

```bash
python -m server.main
```

Open **http://localhost:8000** in your browser.

Terminal 2 and 3: start two clients.

```bash
python -m client.client --name alice
```

```bash
python -m client.client --name bob
```

### Run on two laptops (same Wi-Fi)

1. Start the server on laptop A. It prints its Wi-Fi IP address, for example
   `--server 192.168.1.20` (also shown at the top of the dashboard).
2. On laptop B, copy the project, install the requirements and run:
   ```bash
   python -m client.client --name bob --server 192.168.1.20
   ```
3. If laptop B can't connect, allow Python through laptop A's firewall
   (macOS: *System Settings → Network → Firewall*; Windows: allow the prompt
   for "private networks"). Some school/public Wi-Fi networks block devices from
   talking to each other; a phone hotspot works as a fallback.

### Client commands

| Type | What happens |
|---|---|
| `hello everyone` | sends a chat message over TCP (you get `✓ delivered`) |
| `/send notes.txt` | sends a file over TCP (saved in the server's `received_files/` folder) |
| `/stats` | shows your own latest UDP and TCP round-trip times |
| `/quit` | exit |

### Demo script (about 2 minutes)

1. Start the server, open the dashboard, start 2 clients. Both latency lines are low and flat, and loss is 0%.
2. Send a chat message and a file from one client. They show up in the dashboard and
   in the other client, and the file shows `checksum OK`.
3. Turn on **Simulate bad network** (20% drop, 200 ms delay) and wait about 30 seconds:
   - Packet loss: **UDP climbs to about 20%, TCP stays at 0%.**
   - Latency: **TCP rises higher than UDP**, because of resends and head-of-line blocking.
4. Send another chat message: it still arrives, just later.
5. Turn the switch off and watch both protocols recover.

![Chat and file transfer](docs/screenshots/chat-files.png)
<!-- TODO: add screenshot of client terminals with chat + file transfer -->

---

## How I used Agentic AI

I built this project together with **Claude Code**, an agentic AI coding assistant that
can read and write files, run commands and test its own work in my terminal.

**How the collaboration worked:**

1. **Planning first.** I gave the agent my professor's requirements and my own
   requirements list, and asked it to propose a plan and folder structure *before*
   writing any code. I reviewed and approved the plan.
2. **Step-by-step building.** The agent built the project in 7 small steps
   (skeleton → UDP → TCP → simulator → backend → dashboard → testing/README). After each
   step it **ran the code and tested it** (several clients, a 2 MB file transfer with a
   checksum check, the bad-network simulation), then committed it to git. Each commit
   in the history is one working step.
3. **Explanations.** After every step the agent explained what the code does in simple
   terms, so I could understand it and present it myself.
4. **Thinking about edge cases.** Problems the agent spotted and handled while building:
   - If a client is restarted with the same name, its sequence numbers start again at 1,
     which would look like "out of order" packets. Fix: each client run sends a random
     `session` id, and the server resets that client's stats when the id changes.
   - Two client threads write to the same TCP socket (heartbeats and chat/files), so a
     heartbeat could land in the middle of a file. Fix: a lock so a file header and its
     bytes always go out together.
   - Chat text is shown with `textContent`, not `innerHTML`, so a message like
     `<script>` can't run code in the dashboard.
   - In one test, no clients showed up because the client started before the server was
     ready. The agent noticed, re-ran the test with a "wait until the server answers" check,
     and it passed.

**Design decisions I made with the agent's help:**
- Latency is measured as **round-trip time**, because two laptops' clocks are not in sync.
- Simulated TCP "drops" become **delays**, not losses, because that is what real TCP
  does (retransmission). This makes the demo honest.

**What I learned / my own reflection:**
<!-- TODO: write this yourself, e.g. what surprised you about TCP vs UDP,
     what you changed or questioned in the AI's suggestions, what you would do next. -->
