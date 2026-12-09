"""Delivery Driver Detector - Tier 2 server (desktop).

- Receives detections + 2-second audio clips from the Raspberry Pi (Tier 1)
- Double-checks each clip with the larger verifier model before notifying you
- Dashboard at http://localhost:5000 to listen, label clips, retrain and manage model versions
"""
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
from datetime import datetime

from flask import Flask, jsonify, redirect, render_template_string, request, send_from_directory
from plyer import notification

<<<<<<< HEAD
from verifier import HERE, KEYWORDS, LABELS, Verifier, load_registry, read_wav, save_registry
=======
from verifier import HERE, LABELS, Verifier, load_registry, read_wav, save_registry
>>>>>>> verifier-fail-open-and-fixed-test-set

try:   # cloud loop for the Pi model (needs `py -m pip install requests`)
    import cloud_sync
    CLOUD_ERROR = None
except ImportError as e:
    cloud_sync, CLOUD_ERROR = None, f"{e} - run: py -m pip install requests"

DB = os.path.join(HERE, "detections.db")
CLIPS_DIR = os.path.join(HERE, "detections")
LABELED_DIR = os.path.join(HERE, "labeled")
TRAIN_LOG = os.path.join(HERE, "train.log")
CLOUD_LOG = os.path.join(HERE, "cloud.log")
VERIFY_THRESHOLD = 0.5   # verifier must give the Pi's keyword at least this probability

MESSAGES = {
    "taopo": "Someone said 'Tao po' at the gate",
    "shopee": "Shopee delivery at the gate!",
}

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.WARNING)   # hide per-request log lines
verifier = Verifier()
verifier_lock = threading.Lock()
train_proc = None
cloud_proc = None
os.makedirs(CLIPS_DIR, exist_ok=True)


def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


with db() as conn:
    conn.execute("""CREATE TABLE IF NOT EXISTS detections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        time TEXT, source TEXT,
        edge_label TEXT, edge_conf REAL,
        verifier_label TEXT, verifier_conf REAL, verifier_version TEXT,
        status TEXT, true_label TEXT, clip TEXT)""")


def notify(title, msg):
    try:
        notification.notify(title=title, message=msg, timeout=5)
    except Exception as e:
        print(f"(Notification failed: {e})")


# ---------- endpoints used by the Pi ----------

@app.route("/event", methods=["POST"])
def event():
    """Old simple endpoint: just show a message (kept for send_test.py)."""
    data = request.get_json(force=True)
    msg = data.get("message", "(no message)")
    print(f"[{datetime.now():%H:%M:%S}] From {request.remote_addr}: {msg}")
    notify("Delivery Driver Detector", msg)
    return {"status": "ok"}


@app.route("/detection", methods=["POST"])
def detection():
    """Pi sends: form fields label + confidence, and the 2-second WAV as 'audio'."""
    edge_label = request.form.get("label", "")
    edge_conf = float(request.form.get("confidence", 0))
    now = datetime.now()

    clip_name = f"{now:%Y%m%d_%H%M%S_%f}_{edge_label}.wav"
    clip_path = os.path.join(CLIPS_DIR, clip_name)
    request.files["audio"].save(clip_path)

<<<<<<< HEAD
    with verifier_lock:
        probs = verifier.predict(read_wav(clip_path))
=======
    try:
        wave_data = read_wav(clip_path)
    except Exception as e:      # unreadable clip: don't fail the Pi's request
        print(f"(could not read {clip_name}: {e})")
        wave_data = None
    with verifier_lock:
        probs = verifier.predict(wave_data) if wave_data is not None else None
>>>>>>> verifier-fail-open-and-fixed-test-set
        version = verifier.version

    if probs is None:
        v_label, v_conf, status = None, None, "unverified"   # no verifier trained yet
    else:
        v_label = max(probs, key=probs.get)
        v_conf = probs[v_label]
        status = "notified" if probs.get(edge_label, 0) >= VERIFY_THRESHOLD else "blocked"
    if status == "unverified":
        status = "notified"
        version = None

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO detections (time, source, edge_label, edge_conf, verifier_label, verifier_conf,"
            " verifier_version, status, clip) VALUES (?,?,?,?,?,?,?,?,?)",
            (now.isoformat(timespec="seconds"), request.remote_addr, edge_label, edge_conf,
             v_label, v_conf, version, status, clip_name))
        det_id = cur.lastrowid

    v_text = f"verifier {v_label} {v_conf:.2f} ({version})" if v_label else "no verifier yet"
    print(f"[{now:%H:%M:%S}] #{det_id} Pi heard {edge_label} {edge_conf:.2f} | {v_text} -> {status.upper()}")

    if status == "notified":
        notify("Delivery Driver Detector",
               f"{MESSAGES.get(edge_label, edge_label)} ({edge_conf:.0%} sure)")
    return jsonify({"id": det_id, "status": status, "verifier_label": v_label,
                    "verifier_conf": v_conf, "verifier_version": version})


# ---------- dashboard ----------

@app.route("/")
def dashboard():
    with db() as conn:
        rows = conn.execute("SELECT * FROM detections ORDER BY id DESC LIMIT 100").fetchall()
        stats = conn.execute(
            "SELECT COUNT(*) total, SUM(status='notified') notified, SUM(status='blocked') blocked,"
            " SUM(true_label IS NOT NULL) labeled FROM detections").fetchone()
    reg = load_registry()
    return render_template_string(PAGE, rows=rows, stats=stats, labels=LABELS,
                                  versions=list(reversed(reg["versions"])), active=reg["active"],
                                  training=is_training(), latest=rows[0]["id"] if rows else 0,
                                  cloud=cloud_info(), cloud_running=is_cloud_running())


@app.route("/clips/<path:name>")
def clip(name):
    return send_from_directory(CLIPS_DIR, name)


@app.route("/label/<int:det_id>", methods=["POST"])
def label(det_id):
    """Mark the true label of a detection and copy the clip into the training set."""
    true_label = request.form["true_label"]
    if true_label not in LABELS:
        return "bad label", 400
    with db() as conn:
        row = conn.execute("SELECT * FROM detections WHERE id=?", (det_id,)).fetchone()
        if row is None:
            return "not found", 404
        for old in LABELS:   # remove a previous label of this clip, if any
            p = os.path.join(LABELED_DIR, old, f"{old}.det{det_id}.wav")
            if os.path.exists(p):
                os.remove(p)
        dest_dir = os.path.join(LABELED_DIR, true_label)
        os.makedirs(dest_dir, exist_ok=True)
        shutil.copy(os.path.join(CLIPS_DIR, row["clip"]),
                    os.path.join(dest_dir, f"{true_label}.det{det_id}.wav"))
        conn.execute("UPDATE detections SET true_label=? WHERE id=?", (true_label, det_id))
    return {"status": "ok"}


# ---------- training + model versions ----------

def is_training():
    return train_proc is not None and train_proc.poll() is None


@app.route("/retrain", methods=["POST"])
def retrain():
    global train_proc
    if not is_training():
        log = open(TRAIN_LOG, "w")
        train_proc = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "train.py")],
                                      cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    return {"status": "started"}


@app.route("/train_status")
def train_status():
    text = open(TRAIN_LOG).read() if os.path.exists(TRAIN_LOG) else ""
    return {"training": is_training(), "log": text[-4000:]}


@app.route("/activate/<version>", methods=["POST"])
def activate(version):
    reg = load_registry()
    if any(v["version"] == version for v in reg["versions"]):
        reg["active"] = version
        save_registry(reg)
    return redirect("/")


# ---------- cloud loop for the Pi model (Edge Impulse) ----------

def is_cloud_running():
    return cloud_proc is not None and cloud_proc.poll() is None


def cloud_info():
    """What the dashboard shows about the Pi model versions."""
    if cloud_sync is None:
        return {"error": CLOUD_ERROR, "versions": [], "active": None, "pending": 0}
    reg = cloud_sync.read_json(cloud_sync.REGISTRY, {"active": None, "versions": []})
    error = None if os.path.exists(cloud_sync.CONFIG) else "ei_config.json is missing (see docs/SETUP_GUIDE.md)"
    try:
        pending = cloud_sync.pending_count()
    except Exception:
        pending = 0
    return {"error": error, "versions": list(reversed(reg["versions"])), "active": reg["active"],
            "pending": pending}


def start_cloud(args):
    global cloud_proc
    if cloud_sync is None or is_cloud_running():
        return
    log = open(CLOUD_LOG, "w")
    cloud_proc = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "cloud_sync.py"), *args],
                                  cwd=HERE, stdout=log, stderr=subprocess.STDOUT)


@app.route("/cloud_sync", methods=["POST"])
def cloud_sync_start():
    start_cloud([])
    return {"status": "started"}


@app.route("/pi_deploy/<version>", methods=["POST"])
def pi_deploy(version):
    if version in {v["version"] for v in cloud_info()["versions"]}:
        start_cloud(["--deploy", version])
    return {"status": "started"}


@app.route("/cloud_status")
def cloud_status():
    text = open(CLOUD_LOG).read() if os.path.exists(CLOUD_LOG) else ""
    return {"running": is_cloud_running(), "log": text[-4000:]}


@app.route("/api/state")
def state():
    with db() as conn:
        latest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM detections").fetchone()[0]
    return {"latest": latest, "training": is_training()}


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Delivery Driver Detector</title>
<style>
 :root{color-scheme:dark;--bg:#1b2838;--top:#171a21;--panel:#16202d;--panel2:#1e2a38;--line:#2a475e;
   --text:#c7d5e0;--dim:#8f98a0;--blue:#66c0f4;--green:#a4d007;--red:#c94c4c}
 *{box-sizing:border-box}
 body{font-family:"Motiva Sans",Arial,Helvetica,sans-serif;margin:0;color:var(--text);
   background:radial-gradient(ellipse at top,#2a475e 0%,var(--bg) 55%) fixed;min-height:100vh}
 .topbar{background:var(--top);display:flex;align-items:center;gap:28px;padding:0 32px;height:64px;
   box-shadow:0 2px 8px #0008;position:sticky;top:0;z-index:5}
 .brand{font-size:20px;font-weight:700;letter-spacing:2px;text-transform:uppercase;color:#dcdedf}
 .brand span{color:var(--blue)}
 .topbar a{color:var(--dim);text-decoration:none;font-size:13px;letter-spacing:1px;text-transform:uppercase;padding:22px 0;border-bottom:3px solid transparent}
 .topbar a:hover{color:#fff;border-color:var(--blue)}
 .wrap{max-width:1200px;margin:0 auto;padding:28px 32px 60px}
 h1{margin:0 0 4px;font-weight:300;font-size:30px;color:#fff}
 h2{margin:36px 0 6px;font-size:14px;font-weight:400;letter-spacing:2px;text-transform:uppercase;color:#fff;
   padding-bottom:6px;border-bottom:1px solid var(--line)}
 .muted{color:var(--dim);font-size:13px}
 .stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px;margin:22px 0}
 .card{background:linear-gradient(135deg,#1e2a38 0%,#16202d 100%);border:1px solid #ffffff0d;border-radius:3px;
   padding:14px 18px;font-size:12px;text-transform:uppercase;letter-spacing:1px;color:var(--dim)}
 .card b{font-size:28px;font-weight:300;display:block;color:var(--blue);letter-spacing:0;text-transform:none}
 table{border-collapse:collapse;width:100%;background:#0e141bb3;border-radius:3px;overflow:hidden;margin-top:10px}
 th,td{padding:9px 12px;text-align:left;font-size:13px;vertical-align:middle}
 th{background:#0e141b;color:var(--dim);font-weight:400;font-size:11px;text-transform:uppercase;letter-spacing:1px}
 tr:nth-child(even) td{background:#ffffff05}
 tr:hover td{background:#66c0f414}
 td:first-child{color:var(--dim)}
 .notified,.blocked,.unverified{font-size:11px;text-transform:uppercase;letter-spacing:1px;font-weight:700}
 .notified{color:var(--green)} .blocked{color:var(--red)}
 button{font:inherit;font-size:12px;border:0;border-radius:2px;padding:5px 10px;cursor:pointer;margin:1px;
   color:#c7d5e0;background:#2a3f5a;transition:background .15s,color .15s}
 button:hover{background:#4c6b22;color:#fff}
 button.sel{background:linear-gradient(to bottom,#75b022 5%,#588a1b 95%);color:#fff}
 button.primary{background:linear-gradient(to bottom,#75b022 5%,#588a1b 95%);color:#d2efa9;font-size:15px;padding:10px 22px}
 button.primary:hover{background:linear-gradient(to bottom,#8ed629 5%,#6aa621 95%);color:#fff}
 button:disabled{background:#3d4450;color:var(--dim);cursor:default}
 .pending{color:var(--blue);font-weight:700}
 .active{background:linear-gradient(to right,#75b022,#588a1b);color:#fff;border-radius:2px;padding:3px 8px;font-size:11px;letter-spacing:1px}
 pre{background:#0e141b;color:#a4d007;border:1px solid var(--line);padding:12px;border-radius:3px;max-height:260px;overflow:auto;font-size:12px}
 audio{height:30px;border-radius:15px}
 ::-webkit-scrollbar{width:10px} ::-webkit-scrollbar-thumb{background:#2a475e;border-radius:5px} ::-webkit-scrollbar-track{background:var(--top)}
</style></head><body>
<div class="topbar">
 <div class="brand">Delivery <span>Detector</span></div>
 <a href="#detections">Detections</a>
 <a href="#models">Verifier</a>
 <a href="#pimodel">Pi model</a>
</div>
<div class="wrap">
<h1>Dashboard</h1>
<div class="muted">Tier 2 server: verifies detections from the Raspberry Pi, collects labels, retrains the verifier.</div>

<div class="stats">
 <div class="card"><b>{{ stats.total or 0 }}</b>detections</div>
 <div class="card"><b>{{ stats.notified or 0 }}</b>notified</div>
 <div class="card"><b>{{ stats.blocked or 0 }}</b>blocked by verifier</div>
 <div class="card"><b>{{ stats.labeled or 0 }}</b>labeled</div>
 <div class="card"><b>{{ active or "none" }}</b>active verifier</div>
</div>

<h2 id="detections">Detections</h2>
<div class="muted">Listen to each clip and click what was really said. Labeled clips are added to the training data.</div>
<table>
<tr><th>#</th><th>Time</th><th>Pi model</th><th>Verifier</th><th>Result</th><th>Clip</th><th>What was it really?</th></tr>
{% for r in rows %}
<tr>
 <td>{{ r.id }}</td>
 <td>{{ r.time.replace("T"," ") }}</td>
 <td>{{ r.edge_label }} {{ "%.2f"|format(r.edge_conf) }}</td>
 <td>{% if r.verifier_label %}{{ r.verifier_label }} {{ "%.2f"|format(r.verifier_conf) }} <span class="muted">{{ r.verifier_version }}</span>{% else %}<span class="muted">-</span>{% endif %}</td>
 <td class="{{ r.status }}">{{ r.status }}</td>
 <td><audio controls preload="none" src="/clips/{{ r.clip }}"></audio></td>
 <td>{% for l in labels %}<button class="{{ 'sel' if r.true_label == l else '' }}" onclick="setLabel({{ r.id }}, '{{ l }}')">{{ l }}</button>{% endfor %}</td>
</tr>
{% else %}
<tr><td colspan="7" class="muted">No detections yet. Start detector.py on the Pi.</td></tr>
{% endfor %}
</table>

<h2 id="models">Verifier model versions</h2>
<p><button class="primary" id="retrain" onclick="retrain()" {{ 'disabled' if training }}>
 {{ 'Training...' if training else 'Retrain now' }}</button>
 <span class="muted">Trains a new version from data/ (Pi recordings) + labeled/ (dashboard labels).</span></p>
<pre id="log" style="display:{{ 'block' if training else 'none' }}"></pre>
<table>
<<<<<<< HEAD
<tr><th>Version</th><th>Created</th><th>Train / val clips</th><th>Accuracy</th><th>False alarms</th><th>Missed keywords</th><th>Latency</th><th></th></tr>
{% for v in versions %}
<tr>
 <td>{{ v.version }}</td><td>{{ v.created.replace("T"," ") }}</td><td>{{ v.n_train }} / {{ v.n_val }}</td>
=======
<tr><th>Version</th><th>Created</th><th>Train / val / test clips</th><th>Accuracy</th><th>False alarms</th><th>Missed keywords</th><th>Latency</th><th></th></tr>
{% for v in versions %}
<tr>
 <td>{{ v.version }}</td><td>{{ v.created.replace("T"," ") }}</td><td>{{ v.n_train }} / {{ v.n_val }} / {{ v.n_test if v.n_test is defined else "old" }}</td>
>>>>>>> verifier-fail-open-and-fixed-test-set
 <td>{{ "%.1f"|format(v.accuracy*100) }}%</td>
 <td>{{ "%.1f"|format(v.false_alarm_rate*100) }}%</td>
 <td>{{ "%.1f"|format(v.keyword_miss_rate*100) }}%</td>
 <td>{{ v.latency_ms }} ms</td>
 <td>{% if v.version == active %}<span class="active">ACTIVE</span>{% else %}
   <form method="post" action="/activate/{{ v.version }}" style="margin:0"><button>Activate</button></form>{% endif %}</td>
</tr>
{% else %}
<tr><td colspan="8" class="muted">No versions yet. Click "Retrain now" to train v1.</td></tr>
{% endfor %}
</table>

<h2 id="pimodel">Pi model versions (Edge Impulse cloud)</h2>
{% if cloud.error %}<p class="muted">Cloud loop not ready: {{ cloud.error }}</p>{% else %}
<p><button class="primary" id="cloudbtn" onclick="cloudSync()" {{ 'disabled' if cloud_running }}>
 {{ 'Working...' if cloud_running else 'Update Pi model (cloud)' }}</button>
 <span class="muted"><b class="pending">{{ cloud.pending }}</b> new clips waiting.
 Uploads them to Edge Impulse, retrains there, and deploys the new model to the Pi if it is not worse (about 5-15 min).</span></p>
{% endif %}
<pre id="cloudlog" style="display:{{ 'block' if cloud_running else 'none' }}"></pre>
<table>
<tr><th>Version</th><th>Created</th><th>Clips in cloud</th><th>Test windows</th><th>Accuracy</th><th>Per class</th><th></th></tr>
{% for v in cloud.versions %}
<tr>
 <td>{{ v.version }}</td><td>{{ v.created.replace("T"," ") }}</td>
 <td>{{ v.uploaded_total }}{% if v.new_clips %} <span class="muted">(+{{ v.new_clips }})</span>{% endif %}</td>
 <td>{{ v.test_samples }}</td>
 <td>{{ "%.1f"|format(v.accuracy*100) }}%</td>
 <td class="muted">{% for k, a in v.per_class|dictsort %}{{ k }} {{ "%.0f"|format(a*100) }}%{{ "  " if not loop.last }}{% else %}{{ v.note or "-" }}{% endfor %}</td>
 <td>{% if v.version == cloud.active %}<span class="active">ON PI</span>{% else %}
   <button onclick="deployPi('{{ v.version }}')" {{ 'disabled' if cloud_running }}>Deploy to Pi</button>{% endif %}</td>
</tr>
{% else %}
<tr><td colspan="7" class="muted">No versions yet. Click "Update Pi model (cloud)". The model on the Pi now is saved as v1 first.</td></tr>
{% endfor %}
</table>

<script>
const latest = {{ latest }};
async function setLabel(id, label) {
  const body = new URLSearchParams({true_label: label});
  await fetch('/label/' + id, {method: 'POST', body});
  location.reload();
}
async function retrain() {
  await fetch('/retrain', {method: 'POST'});
  document.getElementById('retrain').disabled = true;
  document.getElementById('retrain').textContent = 'Training...';
  pollTraining();
}
async function pollTraining() {
  const log = document.getElementById('log');
  log.style.display = 'block';
  const s = await (await fetch('/train_status')).json();
  log.textContent = s.log; log.scrollTop = log.scrollHeight;
  if (s.training) setTimeout(pollTraining, 1500); else setTimeout(() => location.reload(), 2500);
}
// refresh when a new detection arrives (unless audio is playing)
setInterval(async () => {
  const s = await (await fetch('/api/state')).json();
  const playing = [...document.querySelectorAll('audio')].some(a => !a.paused);
  if (s.latest !== latest && !playing) location.reload();
}, 3000);
async function cloudSync() {
  await fetch('/cloud_sync', {method: 'POST'});
  document.getElementById('cloudbtn').disabled = true;
  document.getElementById('cloudbtn').textContent = 'Working...';
  pollCloud();
}
async function deployPi(v) {
  if (!confirm('Copy ' + v + ' to the Raspberry Pi?')) return;
  await fetch('/pi_deploy/' + v, {method: 'POST'});
  pollCloud();
}
async function pollCloud() {
  const log = document.getElementById('cloudlog');
  log.style.display = 'block';
  const s = await (await fetch('/cloud_status')).json();
  log.textContent = s.log; log.scrollTop = log.scrollHeight;
  if (s.running) setTimeout(pollCloud, 2000); else setTimeout(() => location.reload(), 4000);
}
{% if training %}pollTraining();{% endif %}
{% if cloud_running %}pollCloud();{% endif %}
</script>
</div>
</body></html>"""


if __name__ == "__main__":
    print("Dashboard: http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, threaded=True)
