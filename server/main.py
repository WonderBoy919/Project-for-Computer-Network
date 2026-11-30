"""
main.py - Starts the NetPulse server.

Run it from the project folder with:
    python -m server.main
"""

import threading
import time

from server.stats import Stats
from server.udp_monitor import run_udp_server

UDP_PORT = 9999


def main():
    stats = Stats()

    # The UDP server runs in a background thread so the main thread is free.
    # daemon=True means the thread stops automatically when we press Ctrl+C.
    threading.Thread(target=run_udp_server, args=(stats, "0.0.0.0", UDP_PORT),
                     daemon=True).start()

    # Temporary: print stats every 2 seconds (the dashboard replaces this).
    try:
        while True:
            time.sleep(2)
            for c in stats.snapshot()["clients"]:
                u = c["udp"]
                print(f"[STATS] {c['name']:<8} UDP latency={u['latency_ms']} ms "
                      f"jitter={u['jitter_ms']} ms loss={u['loss_percent']}% "
                      f"received={u['received']}")
    except KeyboardInterrupt:
        print("\nServer stopped.")


if __name__ == "__main__":
    main()
