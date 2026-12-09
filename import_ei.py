"""Download clips from Edge Impulse that the PC does not have yet (for the PC verifier).

Your friends can record clips straight into Edge Impulse Studio. Those clips help the
Pi model, but the PC verifier only trains on folders on this PC. This script copies
them into data_ei/<label>/ so that "Retrain now" (train.py) uses them too.

It skips every clip that already exists on this PC, so nothing is counted twice:
  - clips cloud_sync.py uploaded (their sample IDs are in pi_models/uploaded.json)
  - clips uploaded by hand from data/ or labeled/ (matched by file name)

Usage (desktop Command Prompt, in this folder):
  py import_ei.py            download new clips
  py import_ei.py --dry-run  only show what would be downloaded

Needs ei_config.json, the same file cloud_sync.py uses.
"""
import argparse
import json
import os
import sys

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "ei_config.json")
UPLOADED = os.path.join(HERE, "pi_models", "uploaded.json")
OUT_DIR = os.path.join(HERE, "data_ei")
LOCAL_DIRS = ["data", "labeled"]
LABELS = ["noise", "shopee", "taopo", "unknown"]
STUDIO = "https://studio.edgeimpulse.com/v1/api"
PAGE = 100


def load_config():
    if not os.path.exists(CONFIG):
        sys.exit("ei_config.json not found (see docs/SETUP_GUIDE.md, Part 8).")
    with open(CONFIG, encoding="utf-8-sig") as f:
        cfg = json.load(f)
    if not cfg.get("project_id") or not str(cfg.get("api_key", "")).startswith("ei_"):
        sys.exit("ei_config.json needs \"project_id\" and \"api_key\" (starts with ei_).")
    return cfg


def local_stems():
    """Name parts of clips already on this PC, e.g. '20261201_175819_569049' or 'det120'."""
    stems = set()
    for src in LOCAL_DIRS:
        for label in LABELS:
            d = os.path.join(HERE, src, label)
            if os.path.isdir(d):
                for name in os.listdir(d):
                    if name.lower().endswith(".wav"):
                        stem = os.path.splitext(name)[0]
                        stems.add(stem.split(".", 1)[-1])
    return stems


def known_sample_ids():
    if not os.path.exists(UPLOADED):
        return set()
    with open(UPLOADED, encoding="utf-8") as f:
        return {v["sample_id"] for v in json.load(f).values() if v.get("sample_id")}


def list_samples(s, pid):
    for category in ("training", "testing"):
        offset = 0
        while True:
            r = s.get(f"{STUDIO}/{pid}/raw-data", timeout=60,
                      params={"category": category, "limit": PAGE, "offset": offset,
                              "excludeSensors": "true"})
            if r.status_code == 401:
                sys.exit("Edge Impulse says the API key is wrong (401). Check ei_config.json.")
            r.raise_for_status()
            samples = r.json().get("samples", [])
            for smp in samples:
                yield category, smp
            if len(samples) < PAGE:
                break
            offset += PAGE


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    cfg = load_config()
    pid = cfg["project_id"]
    s = requests.Session()
    s.headers.update({"x-api-key": cfg["api_key"]})

    stems = local_stems()
    ids = known_sample_ids()
    have = set()
    for label in LABELS:
        d = os.path.join(OUT_DIR, label)
        if os.path.isdir(d):
            have.update(os.listdir(d))

    new, skipped_local, skipped_have, skipped_label = [], 0, 0, {}
    for category, smp in list_samples(s, pid):
        label, name, sid = smp.get("label"), smp.get("filename", ""), smp["id"]
        if label not in LABELS:
            skipped_label[label] = skipped_label.get(label, 0) + 1
            continue
        if smp.get("isDisabled"):
            continue
        if sid in ids or any(st and st in name for st in stems):
            skipped_local += 1
            continue
        out_name = f"{label}.ei{sid}.wav"
        if out_name in have:
            skipped_have += 1
            continue
        new.append((label, sid, out_name, category, name))

    print(f"Already on this PC: {skipped_local}   already downloaded: {skipped_have}   new: {len(new)}")
    for label, n in sorted(skipped_label.items(), key=lambda x: str(x[0])):
        print(f"  skipped {n} clip(s) with label {label!r} (not one of {LABELS})")
    if args.dry_run or not new:
        for label, sid, out_name, category, name in new[:20]:
            print(f"  would get {label:<8} {name} ({category})")
        return

    got = 0
    for label, sid, out_name, category, name in new:
        r = s.get(f"{STUDIO}/{pid}/raw-data/{sid}/wav", params={"axisIx": 0}, timeout=60)
        if r.status_code != 200 or r.content[:4] != b"RIFF":
            print(f"  FAILED {name}: HTTP {r.status_code}")
            continue
        os.makedirs(os.path.join(OUT_DIR, label), exist_ok=True)
        with open(os.path.join(OUT_DIR, label, out_name), "wb") as f:
            f.write(r.content)
        got += 1
    counts = {lb: len(os.listdir(os.path.join(OUT_DIR, lb))) if os.path.isdir(os.path.join(OUT_DIR, lb)) else 0
              for lb in LABELS}
    print(f"Downloaded {got} clips into data_ei/. Now in data_ei: {counts}")
    print("Next: click \"Retrain now\" on the dashboard (or run: py train.py).")


if __name__ == "__main__":
    try:
        main()
    except requests.RequestException as e:
        sys.exit(f"Network error talking to Edge Impulse: {e}")
