"""
main.py - Starts the whole NetPulse server.

Run it from the project folder with:
    python -m server.main

It starts three things:
    UDP heartbeat server   port 9999   (thread)
    TCP channel server     port 9998   (thread)
    Web dashboard          port 8000   (FastAPI + WebSocket)
"""

import asyncio
import os
import socket
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from server.network_sim import NetworkSimulator
from server.stats import Stats
from server.tcp_channel import run_tcp_server
from server.udp_monitor import run_udp_server

UDP_PORT = 9999
TCP_PORT = 9998
WEB_PORT = 8000
DASHBOARD_DIR = os.path.join(os.path.dirname(__file__), "..", "dashboard")

# One shared stats object and one simulator for the whole server.
stats = Stats()
sim = NetworkSimulator()


def get_lan_ip():
    """
    Find this computer's IP address on the Wi-Fi, so other laptops know
    where to connect. "Connecting" a UDP socket sends no packet at all;
    it just makes the OS pick the network interface it would use.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def sampler_loop():
    """Once a second, add one point to the graph history."""
    while True:
        time.sleep(1)
        stats.take_sample()


@asynccontextmanager
async def lifespan(app):
    """Runs once when the web server starts: launch the socket servers."""
    # daemon=True means these threads stop automatically on Ctrl+C.
    threading.Thread(target=run_udp_server, args=(stats, sim, "0.0.0.0", UDP_PORT),
                     daemon=True).start()
    threading.Thread(target=run_tcp_server, args=(stats, sim, "0.0.0.0", TCP_PORT),
                     daemon=True).start()
    threading.Thread(target=sampler_loop, daemon=True).start()
    ip = get_lan_ip()
    print(f"\n  Dashboard:   http://localhost:{WEB_PORT}")
    print(f"  Clients on this computer:   python -m client.client --name alice")
    print(f"  Clients on another laptop:  python -m client.client --name bob --server {ip}\n")
    yield


app = FastAPI(title="NetPulse", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=DASHBOARD_DIR), name="static")


@app.get("/")
def dashboard():
    """Serve the dashboard web page."""
    return FileResponse(os.path.join(DASHBOARD_DIR, "index.html"))


def full_snapshot():
    data = stats.snapshot()
    data["simulator"] = sim.to_dict()
    data["server_ip"] = get_lan_ip()
    return data


@app.get("/api/stats")
def get_stats():
    """The same data the WebSocket sends, handy for testing."""
    return full_snapshot()


class SimulatorSettings(BaseModel):
    enabled: Optional[bool] = None
    drop_rate: Optional[float] = None       # 0.0 - 0.9
    max_delay_ms: Optional[int] = None      # 0 - 2000


@app.post("/api/simulator")
def set_simulator(settings: SimulatorSettings):
    """Called when you flip the "bad network" switch on the dashboard."""
    sim.configure(settings.enabled, settings.drop_rate, settings.max_delay_ms)
    return sim.to_dict()


@app.websocket("/ws")
async def websocket_feed(ws: WebSocket):
    """
    A WebSocket is a connection that stays open (it runs over TCP too!).
    Instead of the browser asking "any news?" again and again, the server
    simply pushes fresh stats to the page once every second.
    """
    await ws.accept()
    try:
        while True:
            await ws.send_json(full_snapshot())
            await asyncio.sleep(1)
    except (WebSocketDisconnect, RuntimeError):
        pass   # the browser tab was closed


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=WEB_PORT, log_level="warning")
