"""Tier 2 training: retrain the verifier from all labeled clips and save a new model version.

Uses clips from:
  data/<label>/*.wav      clips recorded on the Pi with record_samples.py
  labeled/<label>/*.wav   detections you marked on the dashboard
  data_ei/<label>/*.wav   clips added in Edge Impulse Studio (download with: py import_ei.py)

Validation clips are chosen by file name, so a clip always stays on the same side
(train or validation) when new data is added. A new version becomes active only if
it scores at least as well as the active version ON THE SAME validation clips.

Run:  py train.py            (new version becomes active only if it is at least as accurate)
      py train.py --force    (always make the new version active)
"""
import argparse
import glob
import json
import os
import random
import time
import zlib
from datetime import datetime

import numpy as np
import torch
import torch.nn as nn

from verifier import (CLIP_SAMPLES, HERE, KEYWORDS, LABELS, MODELS_DIR, KeywordCNN,
                      load_registry, log_mel, read_wav, save_registry)

DATA_DIRS = [os.path.join(HERE, "data"), os.path.join(HERE, "labeled"), os.path.join(HERE, "data_ei")]
SEED = 42
VAL_FRACTION = 0.2


def collect_clips():
    clips = []
    for root in DATA_DIRS:
        for label in LABELS:
            for path in sorted(glob.glob(os.path.join(root, label, "*.wav"))):
                clips.append((path, LABELS.index(label)))
    return clips


def is_validation(path):
    """Fixed split: decided by the clip's name (without the label prefix), so it never
    changes when data is added or a clip is relabeled. About 20% go to validation."""
    key = os.path.splitext(os.path.basename(path))[0].split(".", 1)[-1]
    return zlib.crc32(key.encode("utf-8")) % 100 < VAL_FRACTION * 100


def stratified_split(clips):
    train = [x for x in clips if not is_validation(x[0])]
    val = [x for x in clips if is_validation(x[0])]
    return train, val


def augment(x, noise_bank, rng):
    """Random time shift, volume change and background-noise mixing."""
    # live detections can have the word anywhere in the 2 s window, so shift a lot
    shift = rng.integers(-int(0.7 * 16000), int(0.7 * 16000))
    x = np.roll(x, shift)
    if shift > 0:
        x[:shift] = 0
    elif shift < 0:
        x[shift:] = 0
    x = x * rng.uniform(0.5, 1.5)
    if noise_bank and rng.random() < 0.5:
        noise = noise_bank[rng.integers(len(noise_bank))]
        x = x + noise * rng.uniform(0.1, 0.6)
    return np.clip(x, -1, 1).astype(np.float32)


def spec_mask(feat, rng):
    """SpecAugment: blank out a random band of frequencies and a random stretch of time."""
    f = feat.copy()
    f0 = rng.integers(0, f.shape[0] - 6)
    f[f0:f0 + rng.integers(1, 6), :] = 0
    t0 = rng.integers(0, f.shape[1] - 20)
    f[:, t0:t0 + rng.integers(1, 20)] = 0
    return f


def evaluate(model, waves, labels):
    model.eval()
    with torch.no_grad():
        feats = torch.from_numpy(np.stack([log_mel(w) for w in waves]))[:, None]
        preds = model(feats).argmax(dim=1).numpy()
    labels = np.array(labels)
    n = len(LABELS)
    cm = np.zeros((n, n), dtype=int)
    for t, p in zip(labels, preds):
        cm[t, p] += 1
    kw = [LABELS.index(k) for k in KEYWORDS]
    non_kw = [i for i in range(n) if i not in kw]
    neg = np.isin(labels, non_kw)
    pos = np.isin(labels, kw)
    return {
        "accuracy": float((preds == labels).mean()),
        # how often background/other speech is mistaken for a keyword (fake notifications)
        "false_alarm_rate": float(np.isin(preds[neg], kw).mean()) if neg.any() else None,
        # how often a real keyword is missed
        "keyword_miss_rate": float((~np.isin(preds[pos], kw)).mean()) if pos.any() else None,
        "per_class_recall": {
            LABELS[i]: float(cm[i, i] / cm[i].sum()) if cm[i].sum() else None for i in range(n)
        },
        "confusion_matrix": cm.tolist(),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=40)
    ap.add_argument("--force", action="store_true", help="activate the new version even if worse")
    args = ap.parse_args()

    torch.manual_seed(SEED)
    rng = np.random.default_rng(SEED)

    clips = collect_clips()
    counts = {l: sum(1 for _, c in clips if c == i) for i, l in enumerate(LABELS)}
    print(f"Found {len(clips)} clips: {counts}")
    if any(v < 2 for v in counts.values()):
        raise SystemExit("Need at least 2 clips for every label. Record more data first.")

    train, val = stratified_split(clips)
    train_w = [read_wav(p) for p, _ in train]
    train_y = [c for _, c in train]
    val_w = [read_wav(p) for p, _ in val]
    val_y = [c for _, c in val]
    noise_bank = [w for w, y in zip(train_w, train_y) if LABELS[y] == "noise"]
    print(f"Train: {len(train)}  Validation: {len(val)}")

    model = KeywordCNN()
    n_params = sum(p.numel() for p in model.parameters())
    opt = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=args.epochs)
    # weight classes so a label with fewer clips still counts
    freq = np.bincount(train_y, minlength=len(LABELS)).astype(np.float32)
    loss_fn = nn.CrossEntropyLoss(weight=torch.tensor(freq.sum() / (len(LABELS) * freq)))

    best_acc, best_state, best_epoch = -1, None, 0
    t_start = time.time()
    for epoch in range(1, args.epochs + 1):
        model.train()
        order = rng.permutation(len(train_w))
        total = 0.0
        for i in range(0, len(order), 32):
            batch = order[i:i + 32]
            feats = [spec_mask(log_mel(augment(train_w[j].copy(), noise_bank, rng)), rng) for j in batch]
            xb = torch.from_numpy(np.stack(feats))[:, None]
            yb = torch.tensor([train_y[j] for j in batch])
            opt.zero_grad()
            loss = loss_fn(model(xb), yb)
            loss.backward()
            opt.step()
            total += loss.item() * len(batch)
        sched.step()
        acc = evaluate(model, val_w, val_y)["accuracy"]
        if acc >= best_acc:
            best_acc, best_epoch = acc, epoch
            best_state = {k: v.clone() for k, v in model.state_dict().items()}
        print(f"epoch {epoch:3d}  loss {total / len(train_w):.3f}  val_acc {acc:.3f}", flush=True)

    model.load_state_dict(best_state)
    metrics = evaluate(model, val_w, val_y)

    # latency of one 2-second clip on this machine
    model.eval()
    sample = torch.from_numpy(log_mel(val_w[0]))[None, None]
    t0 = time.time()
    with torch.no_grad():
        for _ in range(20):
            model(sample)
    latency_ms = (time.time() - t0) / 20 * 1000

    reg = load_registry()
    version = f"v{len(reg['versions']) + 1}"
    out_dir = os.path.join(MODELS_DIR, version)
    os.makedirs(out_dir, exist_ok=True)
    torch.save(model.state_dict(), os.path.join(out_dir, "model.pt"))
    info = {
        "version": version,
        "created": datetime.now().isoformat(timespec="seconds"),
        "n_train": len(train),
        "n_val": len(val),
        "clips_per_label": counts,
        "epochs": args.epochs,
        "best_epoch": best_epoch,
        "parameters": n_params,
        "train_seconds": round(time.time() - t_start, 1),
        "latency_ms": round(latency_ms, 2),
        **metrics,
    }
    with open(os.path.join(out_dir, "metrics.json"), "w") as f:
        json.dump(info, f, indent=2)

    # Compare with the active version on the SAME validation clips (not its old stored score).
    active = next((v for v in reg["versions"] if v["version"] == reg["active"]), None)
    active_acc = None
    if active is not None:
        old_path = os.path.join(MODELS_DIR, active["version"], "model.pt")
        if os.path.exists(old_path):
            old = KeywordCNN()
            old.load_state_dict(torch.load(old_path, map_location="cpu"))
            active_acc = evaluate(old, val_w, val_y)["accuracy"]
            print(f"Active {active['version']} on the same validation clips: {active_acc:.1%}")
    activate = args.force or active_acc is None or metrics["accuracy"] >= active_acc
    reg["versions"].append({k: info[k] for k in
                            ("version", "created", "n_train", "n_val", "accuracy",
                             "false_alarm_rate", "keyword_miss_rate", "latency_ms")})
    if activate:
        reg["active"] = version
    save_registry(reg)

    print("\n=== Result ===")
    print(f"{version}: accuracy {metrics['accuracy']:.1%}, false alarms {metrics['false_alarm_rate']:.1%}, "
          f"missed keywords {metrics['keyword_miss_rate']:.1%}, {latency_ms:.1f} ms per clip")
    print("Confusion matrix (rows = true, cols = predicted):", LABELS)
    for label, row in zip(LABELS, metrics["confusion_matrix"]):
        print(f"  {label:<8} {row}")
    if activate:
        print(f"{version} is now the ACTIVE model.")
    else:
        print(f"{version} was saved but NOT activated (active {reg['active']} is more accurate). "
              "Use the dashboard or --force to switch.")


if __name__ == "__main__":
    main()
