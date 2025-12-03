# app.py – 100% WORKING + ZERO ERRORS + CLEAN CONSOLE

import matplotlib
matplotlib.use('Agg')                  # ← MUST BE FIRST!
import matplotlib.pyplot as plt

from flask import Flask, render_template, jsonify, send_file, Response
from prometheus_flask_exporter import PrometheusMetrics
from prometheus_client import Gauge, generate_latest, CONTENT_TYPE_LATEST
from threading import Thread, Lock
import subprocess
import platform
import io
import numpy as np
from scipy.interpolate import make_interp_spline
from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas
import time
import re
from concurrent.futures import ThreadPoolExecutor
from dotenv import load_dotenv
import os
app = Flask(__name__)
metrics = PrometheusMetrics(app, path=None)   # disable default /metrics
# load .enc file
load_dotenv()

def load_hosts_from_env():
    hosts_raw = os.getenv("HOSTS", "")
    if not hosts_raw:
        print("ERROR: HOSTS not found in .env file!")
        return {}
    
    hosts = {}
    for pair in hosts_raw.split(","):
        if ":" not in pair:
            continue
        name, ip = pair.strip().split(":", 1)
        hosts[name.strip()] = ip.strip()
    
    print(f"Loaded {len(hosts)} hosts from .env")
    return hosts

# Use it
hosts_to_ping = load_hosts_from_env()

# Optional: fallback if .env is missing
if not hosts_to_ping:
    print("No hosts loaded! Using emergency fallback...")
    hosts_to_ping = {'base.HQ': '41.139.176.50'}  # at least one

# Also load other settings
PING_COUNT = int(os.getenv("PING_COUNT", 10))
INTERVAL = int(os.getenv("PING_INTERVAL", 30))


# === Custom Prometheus Gauges (raw – works perfectly) ===
latency_gauge = Gauge('network_ping_latency_ms', 'Average ping latency in ms', ['host'])
loss_gauge    = Gauge('network_packet_loss_percent', 'Packet loss %', ['host'])
jitter_gauge  = Gauge('network_ping_jitter_ms', 'Ping jitter in ms', ['host'])
online_gauge  = Gauge('network_host_online', '1 = reachable', ['host'])



ping_results = {}
ping_stats   = {}
stats_lock   = Lock()


def ping(ip):
    param = '-n' if platform.system().lower() == 'windows' else '-c'
    cmd = ['ping', param, '1', '-w', '2', ip] if platform.system().lower() == 'windows' else ['ping', '-c', '1', '-W', '2', ip]
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
        if r.returncode == 0:
            m = re.search(r'time[=<](\d+\.?\d*)', r.stdout)
            return float(m.group(1)) if m else None, None
        return None, 'failed'
    except:
        return None, 'timeout'

def ping_host(ip):
    return [ping(ip) for _ in range(PING_COUNT)]

def compute_stats(results):
    lats = [r[0] for r in results if r[0] is not None]
    total = len(results)
    success = len(lats)
    loss = (total - success) / total * 100
    avg = np.mean(lats) if lats else 999999
    jitter = np.std(lats) if len(lats) > 1 else 0
    online = success > 0

    # === STABILITY LOGIC (this was missing!) ===
    if not online:
        stability = "Offline"
        color = "red"
    elif loss < 5 and jitter < 30:
        stability = "Stable"
        color = "green"
    elif loss < 20 and jitter < 80:
        stability = "Fair"
        color = "orange"
    else:
        stability = "Poor"
        color = "red"

    return {
        'avg_latency': round(avg, 2) if lats else None,
        'packet_loss': round(loss, 1),
        'jitter': round(jitter, 2),
        'is_online': online,
        'stability': stability,        # ← now defined
        'status_color': color          # ← green/orange/red
    }

def monitor():
    executor = ThreadPoolExecutor(max_workers=12)
    while True:
        print(f"[Monitor] Pinging {len(hosts_to_ping)} hosts...")
        futures = {executor.submit(ping_host, ip): name for name, ip in hosts_to_ping.items()}
        results = {futures[f]: f.result() for f in futures}
        ping_results.update(results)
        stats = {name: compute_stats(res) for name, res in results.items()}
        with stats_lock:
            ping_stats.update(stats)

        for host, s in stats.items():
            latency_gauge.labels(host).set(s['avg_latency'] or 999999)
            loss_gauge.labels(host).set(s['packet_loss'])
            jitter_gauge.labels(host).set(s['jitter'])
            online_gauge.labels(host).set(1 if s['is_online'] else 0)

        print("[Monitor] Done.")
        time.sleep(INTERVAL)

@app.route('/metrics')
def metrics_endpoint():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/ping_stats')
def stats():
    with stats_lock:
        return jsonify(ping_stats)

@app.route('/plot.png')
def plot():
    fig, ax = plt.subplots(figsize=(14, 8))
    with stats_lock:
        current = ping_stats.copy()

    for host, results in ping_results.items():
        y = [r[0] if r[0] is not None else -15 for r in results]
        x = np.arange(len(y))
        color = 'green' if current.get(host, {}).get('is_online', False) else 'red'
        if len(x) > 3:
            try:
                xnew = np.linspace(x.min(), x.max(), 300)
                spl = make_interp_spline(x, y, k=3)
                ax.plot(xnew, spl(xnew), label=host, color=color, linewidth=2)
            except:
                ax.plot(x, y, 'o-', label=host, color=color)
        else:
            ax.plot(x, y, 'o-', label=host, color=color)

    ax.axhline(-15, color='red', linestyle=':', label='Offline')
    ax.set_title('Network Latency Monitor')
    ax.set_ylabel('Latency (ms)')
    ax.grid(True, alpha=0.3)
    ax.legend(bbox_to_anchor=(1.05, 1), loc='upper left', fontsize='small')
    plt.tight_layout()

    output = io.BytesIO()
    FigureCanvas(fig).print_png(output)
    plt.close(fig)
    output.seek(0)
    return send_file(output, mimetype='image/png')

if __name__ == '__main__':
    Thread(target=monitor, daemon=True).start()
    print("Network Monitor STARTED – http://localhost:5000")
    print("Metrics: http://localhost:5000/metrics")
    app.run(host='0.0.0.0', port=5000, threaded=True)