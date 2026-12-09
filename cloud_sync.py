"""Cloud loop for the Pi model (Edge -> Edge server -> Cloud -> Edge).

Runs on the desktop. One full run does:
  1. UPLOAD   new labeled clips (data/ + labeled/) to Edge Impulse. 3-second
              detection clips are cut to their loudest 2 s, because the Pi
              model uses 2-second windows. Edge Impulse splits them into
              training / testing by itself.
  2. RETRAIN  the Pi model in the Edge Impulse cloud (same impulse settings).
  3. TEST     it on Edge Impulse's test set and read the accuracy.
  4. BUILD    a new Linux (AARCH64) float32 model.eim and download it.
  5. DEPLOY   it to the Pi over SSH if it is not worse than the current one.
              detector.py notices the new file and reloads it by itself.

Every version is kept in pi_models/vN/model.eim with its accuracy in
pi_models/registry.json, so you can deploy an older one again.

Usage (desktop Command Prompt, in this folder):
  py cloud_sync.py               full loop
  py cloud_sync.py --upload-only only send new clips to Edge Impulse
  py cloud_sync.py --no-deploy   train + download, but don't touch the Pi
  py cloud_sync.py --force       deploy even if accuracy went down
  py cloud_sync.py --deploy v2   copy a stored version to the Pi

Needs ei_config.json (never committed):
  {"project_id": 1234, "api_key": "ei_..."}
Optional keys: "pi_host" (default "raspi"), "pi_dir"
(default "~/delivery_driver_detector"), "engine" (default "tflite").
"""
import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import time
import wave
import zipfile
from datetime import datetime

import numpy as np
import requests

<<<<<<< HEAD
=======
from audio_utils import loudest_window

>>>>>>> verifier-fail-open-and-fixed-test-set
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "ei_config.json")
PI_MODELS = os.path.join(HERE, "pi_models")
REGISTRY = os.path.join(PI_MODELS, "registry.json")
UPLOADED = os.path.join(PI_MODELS, "uploaded.json")
DESKTOP_EIM = os.path.join(HERE, "pi", "model.eim")

LABELS = ["noise", "shopee", "taopo", "unknown"]
SOURCES = ["data", "labeled"]     # data/<label>/*.wav (Pi recordings), labeled/<label>/*.wav (dashboard)
RATE = 16000
WINDOW = 2 * RATE                 # Edge Impulse window: 2000 ms
DEPLOY_TYPE = "runner-linux-aarch64"
MODEL_TYPE = "float32"
TOLERANCE = 0.02                  # deploy if accuracy dropped by at most 2 points (test set grows each time)

STUDIO = "https://studio.edgeimpulse.com/v1/api"
INGESTION = "https://ingestion.edgeimpulse.com/api/split/files"


def log(msg=""):
    print(msg, flush=True)


# ---------- config + local state ----------

def load_config():
    if not os.path.exists(CONFIG):
        sys.exit("ei_config.json not found. See docs/SETUP_GUIDE.md (cloud part).")
    with open(CONFIG, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if not cfg.get("project_id") or not str(cfg.get("api_key", "")).startswith("ei_"):
        sys.exit("ei_config.json needs \"project_id\" and \"api_key\" (starts with ei_).")
    cfg.setdefault("pi_host", "raspi")
    cfg.setdefault("pi_dir", "~/delivery_driver_detector")
    cfg.setdefault("engine", "tflite")
    return cfg


def read_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def load_registry():
    reg = read_json(REGISTRY, None)
    if reg is None:
        # First run: register the model that is on the Pi now (built by hand in Edge Impulse Studio).
        reg = {"active": None, "versions": []}
        if os.path.exists(DESKTOP_EIM):
            os.makedirs(os.path.join(PI_MODELS, "v1"), exist_ok=True)
            shutil.copy2(DESKTOP_EIM, os.path.join(PI_MODELS, "v1", "model.eim"))
            reg["versions"].append({
                "version": "v1",
                "created": datetime.fromtimestamp(os.path.getmtime(DESKTOP_EIM)).isoformat(timespec="seconds"),
                "uploaded_total": 206,
                "test_samples": 37, "accuracy": 0.8649, "per_class": {},
                "note": "built by hand in Edge Impulse Studio"})
            reg["active"] = "v1"
        write_json(REGISTRY, reg)
    return reg


def all_clips():
    """Every labeled clip on the desktop: {relative path: label}."""
    clips = {}
    for src in SOURCES:
        for label in LABELS:
            d = os.path.join(HERE, src, label)
            if os.path.isdir(d):
                for name in sorted(os.listdir(d)):
                    if name.lower().endswith(".wav"):
                        clips[f"{src}/{label}/{name}"] = label
    return clips


def load_uploaded():
    """{relative path: {"label", "sample_id"}} of clips already in Edge Impulse."""
    up = read_json(UPLOADED, None)
    if up is None:
        # First run: data/ clips older than the current model.eim were uploaded by hand
        # to build Edge Impulse v1, so don't send them twice.
        up = {}
        if os.path.exists(DESKTOP_EIM):
            cutoff = os.path.getmtime(DESKTOP_EIM)
            for rel, label in all_clips().items():
                if rel.startswith("data/") and os.path.getmtime(os.path.join(HERE, rel)) < cutoff:
                    up[rel] = {"label": label, "sample_id": None, "note": "uploaded by hand"}
        write_json(UPLOADED, up)
    return up


def pending_count():
    """How many clips are waiting to be uploaded (used by the dashboard)."""
    up = load_uploaded()
    return sum(1 for rel in all_clips() if rel not in up)


# ---------- audio ----------

def loudest_2s_wav(path):
    """Read a WAV and return (wav bytes, seconds) of its loudest 2-second part."""
    with wave.open(path, "rb") as w:
        rate, ch = w.getframerate(), w.getnchannels()
        x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1).astype(np.int16)
    if rate != RATE:
        raise ValueError(f"{path}: {rate} Hz, expected {RATE}")
<<<<<<< HEAD
    if len(x) > WINDOW:
        energy = np.convolve(x.astype(np.float32) ** 2, np.ones(WINDOW, np.float32), "valid")
        start = int(np.argmax(energy[::RATE // 20])) * (RATE // 20)   # search in 50 ms steps
        x = x[start:start + WINDOW]
=======
    x = loudest_window(x, WINDOW)   # same crop the verifier uses (audio_utils.py)
>>>>>>> verifier-fail-open-and-fixed-test-set
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(x.tobytes())
    return out.getvalue()


# ---------- Edge Impulse API ----------

class EdgeImpulse:
    def __init__(self, cfg):
        self.pid = cfg["project_id"]
        self.s = requests.Session()
        self.s.headers.update({"x-api-key": cfg["api_key"]})

    def api(self, method, path, **kw):
        r = self.s.request(method, f"{STUDIO}/{self.pid}/{path}", timeout=120, **kw)
        if r.status_code == 401:
            sys.exit("Edge Impulse says the API key is wrong (401). Check ei_config.json.")
        r.raise_for_status()
        if "application/json" in r.headers.get("Content-Type", ""):
            body = r.json()
            if body.get("success") is False:
                raise RuntimeError(f"{path}: {body.get('error')}")
            return body
        return r

    def upload(self, label, files):
        """files: list of (name, wav bytes). Returns one dict per file from Edge Impulse."""
        r = self.s.post(INGESTION, timeout=120,
                        headers={"x-label": label, "x-disallow-duplicates": "1"},
                        files=[("data", (n, b, "audio/wav")) for n, b in files])
        if r.status_code == 401:
            sys.exit("Edge Impulse says the API key is wrong (401). Check ei_config.json.")
        try:
            body = r.json()
        except ValueError:
            raise RuntimeError(f"upload failed ({r.status_code}): {r.text[:300]}")
        return body.get("files") or [{"success": False, "error": body.get("error", r.text[:200])}] * len(files)

    def delete_sample(self, sample_id):
        self.api("DELETE", f"raw-data/{sample_id}")

    def wait_job(self, job_id, what, limit_min=40):
        t0, last = time.time(), ""
        while True:
            time.sleep(5)
            job = self.api("GET", f"jobs/{job_id}/status")["job"]
            try:
                lines = self.api("GET", f"jobs/{job_id}/stdout").get("stdout", [])
                line = (lines[0].get("data", "") if lines else "").strip().splitlines()
                line = line[-1][:110] if line else ""
            except Exception:
                line = ""
            if line and line != last:
                log(f"    [{int(time.time() - t0):>4} s] {line}")
                last = line
            if job.get("finished"):
                if not job.get("finishedSuccessful"):
                    raise RuntimeError(f"{what} job {job_id} failed in Edge Impulse (see Studio > Jobs)")
                log(f"    {what} done in {int(time.time() - t0)} s")
                return
            if time.time() - t0 > limit_min * 60:
                raise RuntimeError(f"{what} job {job_id} took over {limit_min} min")


# ---------- steps ----------

def step_upload(ei):
    log("1/5 UPLOAD new labeled clips to Edge Impulse")
    uploaded = load_uploaded()
    clips = all_clips()

    # A clip moved to another label on the dashboard: remove the old sample first.
    for rel, info in list(uploaded.items()):
        if rel not in clips:
            if info.get("sample_id"):
                try:
                    ei.delete_sample(info["sample_id"])
                    log(f"    removed {rel} (relabeled or deleted)")
                except Exception as e:
                    log(f"    could not remove sample {info['sample_id']}: {e}")
            del uploaded[rel]

    new = [rel for rel in clips if rel not in uploaded]
    if not new:
        log("    nothing new to upload")
        write_json(UPLOADED, uploaded)
        return 0

    sent = dup = failed = 0
    for label in LABELS:
        todo = [rel for rel in new if clips[rel] == label]
        for i in range(0, len(todo), 10):
            batch = todo[i:i + 10]
            files = []
            for rel in batch:
                src, _, name = rel.split("/")
                stem = os.path.splitext(name)[0].split(".", 1)[-1]
                files.append((f"{label}.{src}.{stem}.wav", loudest_2s_wav(os.path.join(HERE, rel))))
            results = ei.upload(label, files)
            by_name = {r.get("fileName"): r for r in results if r.get("fileName")}
            for (fname, _), rel, res in zip(files, batch, results):
                res = by_name.get(fname, res)
                if res.get("success"):
                    uploaded[rel] = {"label": label, "sample_id": res.get("sampleId")}
                    sent += 1
                elif "duplicate" in str(res.get("error", "")).lower():
                    uploaded[rel] = {"label": label, "sample_id": None, "note": "duplicate"}
                    dup += 1
                else:
                    failed += 1
                    log(f"    FAILED {rel}: {res.get('error')}")
            write_json(UPLOADED, uploaded)
        if todo:
            log(f"    {label:<8} {len(todo)} clips")
    log(f"    uploaded {sent}, already there {dup}, failed {failed}")
    return sent


def step_retrain(ei):
    log("2/5 RETRAIN the Pi model in the Edge Impulse cloud")
    job = ei.api("POST", "jobs/retrain")["id"]
    ei.wait_job(job, "retrain")


def step_test(ei):
    log("3/5 TEST it on Edge Impulse's test set")
    job = ei.api("POST", "jobs/classify", json={"modelVariants": [MODEL_TYPE]})["id"]
    ei.wait_job(job, "model testing")
    res = ei.api("GET", "classify/all/result", params={"variant": MODEL_TYPE})
    acc = res["accuracy"]
    good, bad = acc["totalSummary"]["good"], acc["totalSummary"]["bad"]
    per_class = {k: round(v["good"] / max(v["good"] + v["bad"], 1), 4)
                 for k, v in acc.get("summaryPerClass", {}).items()}
    accuracy = good / max(good + bad, 1)
    log(f"    accuracy {accuracy:.1%} on {good + bad} test windows   "
        + "  ".join(f"{k} {v:.0%}" for k, v in sorted(per_class.items())))
    return accuracy, per_class, good + bad


def step_build(ei, cfg, version):
    log(f"4/5 BUILD the Linux AARCH64 {MODEL_TYPE} model.eim")
    try:
        body = ei.api("POST", "jobs/build-ondevice-model", params={"type": DEPLOY_TYPE},
                      json={"engine": cfg["engine"], "modelType": MODEL_TYPE})
    except Exception:
        targets = ei.api("GET", "deployment/targets").get("targets", [])
        log("    build failed. Linux targets in this project: "
            + ", ".join(t["format"] for t in targets if "linux" in t.get("format", "")))
        raise
    ei.wait_job(body["id"], "build")
    if body.get("deploymentVersion"):
        r = ei.api("GET", f"deployment/history/{body['deploymentVersion']}/download")
    else:
        r = ei.api("GET", "deployment/download", params={"type": DEPLOY_TYPE, "modelType": MODEL_TYPE})
    data = r.content
    if data[:2] == b"PK":   # a zip: take the .eim out of it
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            name = next(n for n in z.namelist() if n.endswith(".eim"))
            data = z.read(name)
    if data[:4] != b"\x7fELF":
        raise RuntimeError("download is not a Linux program (.eim); check the deployment in Studio")
    dest = os.path.join(PI_MODELS, version, "model.eim")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(data)
    log(f"    saved pi_models/{version}/model.eim ({len(data) / 1e6:.1f} MB)")


def deploy(version, cfg, reg):
    """Copy pi_models/<version>/model.eim to the Pi without stopping detector.py."""
    log(f"5/5 DEPLOY {version} to the Pi ({cfg['pi_host']})")
    src = os.path.join(PI_MODELS, version, "model.eim")
    if not os.path.exists(src):
        raise RuntimeError(f"{src} not found")
    host, pdir = cfg["pi_host"], cfg["pi_dir"]
    ssh_opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=10"]

    def run(cmd):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"{' '.join(cmd[:1])} failed: {(r.stderr or r.stdout).strip()}\n"
                               "    Is the Pi on? Does `ssh raspi` work without a password?")
        return r.stdout.strip()

    # Upload next to the old one, then swap with one rename: a running model.eim is never overwritten.
    run(["scp", "-q", *ssh_opts, src, f"{host}:{pdir}/model.eim.new"])
    run(["ssh", *ssh_opts, host,
         f"cd {pdir} && chmod +x model.eim.new && "
         f"(cp -p model.eim model.eim.bak 2>/dev/null || true) && mv -f model.eim.new model.eim"])
    shutil.copy2(src, DESKTOP_EIM)   # keep the desktop copy in step with the Pi
    reg["active"] = version
    for v in reg["versions"]:
        if v["version"] == version:
            v["deployed"] = datetime.now().isoformat(timespec="seconds")
    write_json(REGISTRY, reg)
    log(f"    {version} is now on the Pi (old one kept as model.eim.bak).")
    log("    detector.py reloads it by itself within about 30 s.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--upload-only", action="store_true")
    ap.add_argument("--no-deploy", action="store_true")
    ap.add_argument("--force", action="store_true", help="deploy even if accuracy went down")
    ap.add_argument("--deploy", metavar="VERSION", help="copy a stored version (e.g. v2) to the Pi")
    args = ap.parse_args()

    cfg = load_config()
    reg = load_registry()
    started = time.time()

    if args.deploy:
        deploy(args.deploy, cfg, reg)
        return

    ei = EdgeImpulse(cfg)
    n_new = step_upload(ei)
    if args.upload_only:
        return

    nums = [int(v["version"][1:]) for v in reg["versions"]] or [0]
    version = f"v{max(nums) + 1}"
    step_retrain(ei)
    accuracy, per_class, n_test = step_test(ei)
    step_build(ei, cfg, version)

    active = next((v for v in reg["versions"] if v["version"] == reg["active"]), None)
    best_before = active["accuracy"] if active else 0
    entry = {"version": version, "created": datetime.now().isoformat(timespec="seconds"),
             "new_clips": n_new, "uploaded_total": len(read_json(UPLOADED, {})),
             "test_samples": n_test, "accuracy": round(accuracy, 4), "per_class": per_class,
             "minutes": round((time.time() - started) / 60, 1)}
    reg["versions"].append(entry)
    write_json(REGISTRY, reg)

    log("")
    log(f"{version}: {accuracy:.1%}   (on the Pi now: {reg['active'] or 'none'} {best_before:.1%})")
    if args.no_deploy:
        log("Not deploying (--no-deploy). Use the dashboard or: py cloud_sync.py --deploy " + version)
    elif accuracy + TOLERANCE >= best_before or args.force:
        deploy(version, cfg, reg)
    else:
        log(f"Not deploying: {version} scored lower. It is saved; deploy it from the dashboard if you want.")
    log(f"Finished in {(time.time() - started) / 60:.1f} min.")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as e:
        sys.exit(f"Network error talking to Edge Impulse: {e}")
    except RuntimeError as e:
        sys.exit(f"ERROR: {e}")
