"""
main.py - Starts the NetPulse server.

Run it from the project folder with:
    python -m server.main
"""

import threading
import time

from server.network_sim import NetworkSimulator
from server.stats import Stats
from server.tcp_channel import run_tcp_server
from server.udp_monitor import run_udp_server

UDP_PORT = 9999
TCP_PORT = 9998


def main():
    stats = Stats()
    sim = NetworkSimulator()

    # The UDP server runs in a background thread so the main thread is free.
    # daemon=True means the thread stops automatically when we press Ctrl+C.
    threading.Thread(target=run_udp_server, args=(stats, sim, "0.0.0.0", UDP_PORT),
                     daemon=True).start()
    threading.Thread(target=run_tcp_server, args=(stats, sim, "0.0.0.0", TCP_PORT),
                     daemon=True).start()

    # Temporary: print stats every 2 seconds (the dashboard replaces this).
    try:
        while True:
            time.sleep(2)
            for c in stats.snapshot()["clients"]:
                for proto in ("udp", "tcp"):
                    s = c[proto]
                    print(f"[STATS] {c['name']:<8} {proto.upper()} latency={s['latency_ms']} ms "
                          f"jitter={s['jitter_ms']} ms loss={s['loss_percent']}% "
                          f"received={s['received']} out_of_order={s['out_of_order']}")
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
