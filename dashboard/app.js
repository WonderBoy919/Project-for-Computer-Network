// app.js - NetPulse dashboard logic.
//
// 1. Opens a WebSocket to the server (/ws).
// 2. Every second the server pushes a JSON snapshot of all stats.
// 3. We redraw the graphs, tiles, clients table and logs from it.
// 4. The "bad network" controls send a POST request to /api/simulator.

// ---------- Colors come from the CSS variables in style.css ----------
const css = getComputedStyle(document.documentElement);
const color = (name) => css.getPropertyValue(name).trim();
const UDP_COLOR = color("--udp");
const TCP_COLOR = color("--tcp");

Chart.defaults.color = color("--text-2");
Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;

// ---------- Graphs (Chart.js) ----------
function makeLineChart(canvasId, unit, suggestedMax) {
  return new Chart(document.getElementById(canvasId), {
    type: "line",
    data: {
      labels: [],
      datasets: [
        { label: "UDP", data: [], borderColor: UDP_COLOR, backgroundColor: UDP_COLOR },
        { label: "TCP", data: [], borderColor: TCP_COLOR, backgroundColor: TCP_COLOR },
      ],
    },
    options: {
      animation: false,                // redraw instantly every second
      maintainAspectRatio: false,
      spanGaps: true,                  // skip seconds with no data
      interaction: { mode: "index", intersect: false },  // hover anywhere = both values
      elements: {
        line: { borderWidth: 2, tension: 0.25 },
        point: { radius: 0, hoverRadius: 5 },
      },
      scales: {
        x: { grid: { display: false }, ticks: { maxTicksLimit: 6 } },
        y: {
          beginAtZero: true,
          suggestedMax: suggestedMax,
          grid: { color: color("--grid") },
          ticks: { callback: (v) => v + " " + unit },
        },
      },
      plugins: {
        legend: { position: "top", align: "end", labels: { boxWidth: 12, boxHeight: 2 } },
        tooltip: {
          callbacks: {
            label: (ctx) => ` ${ctx.dataset.label}: ${ctx.parsed.y == null ? "–" : ctx.parsed.y.toFixed(1) + " " + unit}`,
          },
        },
      },
    },
  });
}

const latencyChart = makeLineChart("latency-chart", "ms", 5);
const lossChart = makeLineChart("loss-chart", "%", 10);

function updateCharts(history) {
  const labels = history.map((p) => p.time);
  latencyChart.data.labels = labels;
  latencyChart.data.datasets[0].data = history.map((p) => p.udp_latency);
  latencyChart.data.datasets[1].data = history.map((p) => p.tcp_latency);
  latencyChart.update();

  lossChart.data.labels = labels;
  lossChart.data.datasets[0].data = history.map((p) => p.udp_loss);
  lossChart.data.datasets[1].data = history.map((p) => p.tcp_loss);
  lossChart.update();
}

// ---------- Helpers ----------
const $ = (id) => document.getElementById(id);

function formatBytes(n) {
  if (n < 1024) return n + " B";
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + " KB";
  return (n / 1024 / 1024).toFixed(2) + " MB";
}

function ms(v) {
  return v == null ? "–" : v.toFixed(1) + " ms";
}

// Build an element with text. Using textContent (never innerHTML) for
// data from clients means a chat message like "<script>" is shown as
// plain text and can't run code in the dashboard.
function el(tag, text, className) {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text;
  if (className) e.className = className;
  return e;
}

// ---------- Tiles, table, logs ----------
function updateTiles(t) {
  $("t-online").textContent = t.online_clients;
  $("t-udp-bytes").textContent = `${formatBytes(t.udp_bytes_received)} / ${formatBytes(t.udp_bytes_sent)}`;
  $("t-tcp-bytes").textContent = `${formatBytes(t.tcp_bytes_received)} / ${formatBytes(t.tcp_bytes_sent)}`;
  $("t-chat").textContent = t.chat_messages;
  $("t-files").textContent = t.files;
}

function updateClients(clients) {
  const body = $("clients-body");
  if (clients.length === 0) return;   // keep the "no clients yet" hint
  body.replaceChildren();
  for (const c of clients) {
    const row = document.createElement("tr");
    const name = el("td");
    name.append(el("strong", c.name), el("div", c.address, "offline"));
    row.append(name);
    row.append(c.online ? el("td", "● Online", "online") : el("td", "○ Offline", "offline"));
    for (const p of [c.udp, c.tcp]) {
      row.append(el("td", ms(p.latency_ms)), el("td", ms(p.jitter_ms)),
                 el("td", p.loss_percent.toFixed(1) + " %"), el("td", p.out_of_order));
    }
    row.append(el("td", c.chat_messages), el("td", c.files_received));
    body.append(row);
  }
}

function updateLogs(chat, files) {
  if (chat.length) {
    const list = $("chat-log");
    list.replaceChildren(...chat.slice().reverse().map((m) => {
      const li = el("li");
      li.append(el("span", m.time, "time"), el("span", m.from + ":", "who"), el("span", m.text));
      return li;
    }));
  }
  if (files.length) {
    const list = $("file-log");
    list.replaceChildren(...files.slice().reverse().map((f) => {
      const li = el("li");
      const check = f.checksum_ok ? "✓ checksum OK" : "✗ checksum mismatch";
      li.append(el("span", f.time, "time"), el("span", f.from, "who"),
                el("span", `${f.name} (${formatBytes(f.size)}) ${check}`));
      return li;
    }));
  }
}

// ---------- Bad network simulator controls ----------
let simInitialized = false;

function showSim(sim) {
  // Only copy the server's settings into the sliders once, so we don't
  // fight with the user while they are dragging a slider.
  if (!simInitialized) {
    $("sim-enabled").checked = sim.enabled;
    $("drop-rate").value = Math.round(sim.drop_rate * 100);
    $("max-delay").value = sim.max_delay_ms;
    simInitialized = true;
  }
  $("drop-value").textContent = $("drop-rate").value + "%";
  $("delay-value").textContent = $("max-delay").value + " ms";
  $("sim-enabled").nextElementSibling.textContent = $("sim-enabled").checked ? "On" : "Off";
  $("sim-card").classList.toggle("active", $("sim-enabled").checked);
  $("udp-dropped").textContent = sim.udp_dropped;
  $("tcp-retransmits").textContent = sim.tcp_retransmits;
}

async function sendSimSettings() {
  const settings = {
    enabled: $("sim-enabled").checked,
    drop_rate: Number($("drop-rate").value) / 100,
    max_delay_ms: Number($("max-delay").value),
  };
  const response = await fetch("/api/simulator", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(settings),
  });
  showSim(await response.json());
}

$("sim-enabled").addEventListener("change", sendSimSettings);
$("drop-rate").addEventListener("change", sendSimSettings);
$("max-delay").addEventListener("change", sendSimSettings);
// Update the number next to a slider while dragging.
$("drop-rate").addEventListener("input", () => ($("drop-value").textContent = $("drop-rate").value + "%"));
$("max-delay").addEventListener("input", () => ($("delay-value").textContent = $("max-delay").value + " ms"));

// ---------- WebSocket: live data from the server ----------
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws`);

  ws.onopen = () => {
    $("ws-status").textContent = "● Live";
    $("ws-status").className = "badge badge-on";
  };

  ws.onmessage = (event) => {
    const data = JSON.parse(event.data);
    updateCharts(data.history);
    updateTiles(data.totals);
    updateClients(data.clients);
    updateLogs(data.chat_log, data.file_log);
    showSim(data.simulator);
    $("connect-hint").textContent = `python -m client.client --name bob --server ${data.server_ip}`;
  };

  ws.onclose = () => {
    // Server stopped or restarted: show it, and try again in 2 seconds.
    $("ws-status").textContent = "● Disconnected (retrying)";
    $("ws-status").className = "badge badge-off";
    setTimeout(connect, 2000);
  };
}

connect();
