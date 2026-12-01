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

from verifier import HERE, KEYWORDS, LABELS, Verifier, load_registry, read_wav, save_registry

DB = os.path.join(HERE, "detections.db")
CLIPS_DIR = os.path.join(HERE, "detections")
LABELED_DIR = os.path.join(HERE, "labeled")
TRAIN_LOG = os.path.join(HERE, "train.log")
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

    with verifier_lock:
        probs = verifier.predict(read_wav(clip_path))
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
                                  training=is_training(), latest=rows[0]["id"] if rows else 0)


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


@app.route("/api/state")
def state():
    with db() as conn:
        latest = conn.execute("SELECT COALESCE(MAX(id), 0) FROM detections").fetchone()[0]
    return {"latest": latest, "training": is_training()}


PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Delivery Driver Detector</title>
<style>
 body{font-family:system-ui,Segoe UI,sans-serif;margin:24px;background:#f6f7f9;color:#222}
 h1{margin:0 0 4px} h2{margin-top:28px}
 .muted{color:#777;font-size:14px}
 .stats{display:flex;gap:12px;margin:16px 0}
 .card{background:#fff;border-radius:10px;padding:12px 18px;box-shadow:0 1px 3px #0001}
 .card b{font-size:22px;display:block}
 table{border-collapse:collapse;width:100%;background:#fff;border-radius:10px;overflow:hidden;box-shadow:0 1px 3px #0001}
 th,td{padding:8px 10px;border-bottom:1px solid #eee;text-align:left;font-size:14px;vertical-align:middle}
 th{background:#fafafa}
 .notified{color:#0a7a3d;font-weight:600} .blocked{color:#b3261e;font-weight:600}
 button{border:1px solid #ccc;background:#fff;border-radius:6px;padding:4px 8px;cursor:pointer;margin:1px}
 button.sel{background:#2563eb;color:#fff;border-color:#2563eb}
 button.primary{background:#2563eb;color:#fff;border-color:#2563eb;padding:8px 14px}
 .active{background:#0a7a3d;color:#fff;border-radius:6px;padding:2px 8px;font-size:12px}
 pre{background:#111;color:#ddd;padding:12px;border-radius:8px;max-height:260px;overflow:auto;font-size:12px}
 audio{height:30px}
</style></head><body>
<h1>Delivery Driver Detector</h1>
<div class="muted">Tier 2 server: verifies detections from the Raspberry Pi, collects labels, retrains the verifier.</div>

<div class="stats">
 <div class="card"><b>{{ stats.total or 0 }}</b>detections</div>
 <div class="card"><b>{{ stats.notified or 0 }}</b>notified</div>
 <div class="card"><b>{{ stats.blocked or 0 }}</b>blocked by verifier</div>
 <div class="card"><b>{{ stats.labeled or 0 }}</b>labeled</div>
 <div class="card"><b>{{ active or "none" }}</b>active verifier</div>
</div>

<h2>Detections</h2>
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

<h2>Verifier model versions</h2>
<p><button class="primary" id="retrain" onclick="retrain()" {{ 'disabled' if training }}>
 {{ 'Training...' if training else 'Retrain now' }}</button>
 <span class="muted">Trains a new version from data/ (Pi recordings) + labeled/ (dashboard labels).</span></p>
<pre id="log" style="display:{{ 'block' if training else 'none' }}"></pre>
<table>
<tr><th>Version</th><th>Created</th><th>Train / val clips</th><th>Accuracy</th><th>False alarms</th><th>Missed keywords</th><th>Latency</th><th></th></tr>
{% for v in versions %}
<tr>
 <td>{{ v.version }}</td><td>{{ v.created.replace("T"," ") }}</td><td>{{ v.n_train }} / {{ v.n_val }}</td>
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
{% if training %}pollTraining();{% endif %}
</script>
</body></html>"""


if __name__ == "__main__":
    print("Dashboard: http://localhost:5000")
    app.run(host="0.0.0.0", port=5000, threaded=True)
