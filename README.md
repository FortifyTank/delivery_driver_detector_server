# Delivery Driver Detector

A multi-tier machine learning system that listens at the gate and notifies a PC when a delivery rider or visitor calls out **"Tao po!"** or **"Shopee!"**.

CEMCLRN / MAC-LRN end-of-term project: multi-tier ML system (**Edge** device + **Edge server** + **Cloud** training).

**Team (De La Salle University):** Matthew Drew Fabregas, Paul John Placer, David Angelo Obar, Kane Joshua Ibanez, John Albert Teoxon.

**Quick start:** on the desktop run `py server.py` and open http://localhost:5000; on the Pi run `python3 detector.py` in `~/delivery_driver_detector`. First time? See [`docs/SETUP_GUIDE.md`](docs/SETUP_GUIDE.md). Final paper: [`docs/Grp-4_CEMCLRN_Final-Paper.pdf`](docs/Grp-4_CEMCLRN_Final-Paper.pdf).
---

## How the system works

```
 ┌──────────────────────────── TIER 1: EDGE (Raspberry Pi 3) ────────────────────────────┐
 │  USB mic (Maono) ──► Edge Impulse keyword model (model.eim)                           │
 │                      checks the last 2 s of audio every 0.5 s  (~33 ms per check)     │
 │                      if "taopo" or "shopee" ≥ 80% sure ──► records 1 s more           │
 │                      ──► sends a 3-second clip over Wi-Fi                             │
 └───────────────────────────────────────────┬───────────────────────────────────────────┘
                                             │  HTTP POST /detection  (label + WAV clip)
 ┌───────────────────────────────────────────▼───────────── TIER 2: SERVER (desktop PC) ─┐
 │  server.py (Flask)                                                                    │
 │   1. saves the clip                                                                   │
 │   2. VERIFIER model (PyTorch CNN, larger than the edge model) double-checks it        │
 │        agrees  ──► Windows notification       disagrees ──► "blocked", no popup       │
 │   3. dashboard (http://localhost:5000): listen to clips, label what was really said   │
 │   4. "Retrain now" ──► train.py trains a new verifier version from all labeled clips  │
 │   5. every version is kept (v1, v2, …) with its accuracy; the best one is ACTIVE      │
 │   6. "Update Pi model (cloud)" ──► cloud_sync.py (below)                              │
 └───────────────────────────────────────────┬───────────────────────────────────────────┘
                                             │  labeled clips (loudest 2 s) via Edge Impulse API
 ┌───────────────────────────────────────────▼──────────── CLOUD: Edge Impulse Studio ───┐
 │   retrain the Pi model ──► test it (accuracy) ──► build Linux AARCH64 model.eim        │
 └───────────────────────────────────────────┬───────────────────────────────────────────┘
                                             │  desktop downloads model.eim, keeps it as pi_models/vN,
                                             │  copies it to the Pi over SSH if it is not worse
                                             ▼
                     Pi: detector.py notices the new model.eim and reloads it (no restart)
```

| | Pi model (Tier 1) | PC verifier (Tier 2) |
|---|---|---|
| Purpose | Fast, light first filter that is always listening | Accurate second check before notifying |
| Trained in | Edge Impulse cloud (MFCC + neural network) | `train.py` on the PC (log-mel + 2D CNN, PyTorch) |
| How it changes | Dashboard **Update Pi model (cloud)** (`cloud_sync.py`) | Dashboard **Retrain now** (uses your labels) |
| Versions kept in | `pi_models/` (v1, v2, …; ON PI marks the one in use) | `models/` (v1, v2, …; ACTIVE marks the one in use) |
| Current version | **v4**: 85.1% test accuracy (161 windows) | **v7**: 92.1% validation accuracy (151 clips) |

**Labels:** `taopo`, `shopee`, `unknown` (other talking), `noise` (no talking).

### How the two models work

Both sort a 2-second sound into the 4 labels in two steps: turn the audio into a grid of features, then let a neural network read the grid.

**Pi model (Edge Impulse, Tier 1)**

| Step | Settings |
|---|---|
| Window | 2000 ms at 16 kHz, zero-padded, 500 ms stride in training |
| Features: MFCC | 13 coefficients per 20 ms frame (20 ms stride), 32 mel filters, FFT 256, pre-emphasis 0.98 → 1,300 values |
| Network | reshape to 13 columns → 1D conv/pool (8 filters, kernel 3) → dropout 0.25 → 1D conv/pool (16 filters, kernel 3) → dropout 0.25 → flatten → 4-class softmax |
| Training | 100 cycles, learning rate 0.005, CPU, no data augmentation |
| Size / speed (Edge Impulse estimate, Pi 4) | MFCC 8 ms + network 1 ms; 18.6 KB RAM, 46 KB flash (float32). Network file 13 KB; `model.eim` 13.5 MB because it includes the runtime. Measured on our Pi 3: 33–74 ms per check |
| Deployed as | Linux (AARCH64) `model.eim`, **float32** |
| Data (v4) | 753 recordings, 25 min of audio, 592 train / 161 test |
| Results (v4) | test 85.1%: taopo 98%, shopee 85%, noise 79%, unknown 61%. Validation 84.9%, weighted F1 0.85, ROC AUC 0.97 |

<img width="1240" height="680" alt="Figure 2 pi model accuracy" src="https://github.com/user-attachments/assets/d432b59b-f33b-4072-a48f-020ca87249c4" />


*Figure 2. Test accuracy of each Pi model version trained in Edge Impulse. The drop from v1 to v2 comes from a harder test set (noisy real detections from the gate were added), not a worse model. Adding every group member's voice brought v4 back up to 85.1% on a test set twice as large.*

<img width="1240" height="720" alt="Figure 3 pi model per label" src="https://github.com/user-attachments/assets/f0f3f825-6295-4a11-96c8-2cc35541efbb" />


*Figure 3. Test accuracy for each label, v2 to v4. "Tao po" stays near 98%, "Shopee" improves the most (59% → 85%), and "unknown" (other talking) remains the weakest at 61%.*

<img width="1240" height="720" alt="Figure 4 pi model confusion matrix" src="https://github.com/user-attachments/assets/a26a0c1f-b255-46bb-909d-89971cfd97fa" />


*Figure 4. Confusion matrix of the Pi model v4 on the Edge Impulse test set (161 windows). "Tao po" is almost never missed. The costliest error is ordinary talk heard as "Shopee" (13%), which the PC verifier then has to block. "Uncertain" windows send no clip, so they cause no false alarm.*

Full Pi model history, confusion matrix and on-device performance: [`docs/EDGE_IMPULSE_MODEL.md`](docs/EDGE_IMPULSE_MODEL.md).

**PC verifier (PyTorch, Tier 2)**: `verifier.py` and `train.py`

| Step | Settings |
|---|---|
| Window | first 2 s of the 3-second clip (the same window that triggered the Pi) |
| Features: log-mel | 32 ms frames every 10 ms, 40 mel bands, log, then normalized → 40 × 197 |
| Network (`KeywordCNN`) | 3 blocks of [3×3 conv → batch norm → ReLU → 3×3 conv → batch norm → ReLU → 2×2 max-pool] with 16, 32, 64 filters → global average pool → dropout 0.3 → 4 classes. 72,500 parameters |
| Augmentation | time shift up to ±0.7 s, volume ×0.5–1.5, mixed background noise, SpecAugment (frequency and time masking) |
| Training | Adam (lr 0.001, weight decay 0.0001), cosine schedule, 40 epochs, batch 32, class-weighted cross-entropy; keeps the best epoch |
| Validation | about 20% of clips, chosen by a hash of the file name, so the split never reshuffles; a new version must beat the active one **on the same clips** |
| Data (v7) | 783 clips from `data/`, `labeled/` and `data_ei/` (116 noise, 262 shopee, 266 taopo, 139 unknown) |
| Results (v7) | 92.1% accuracy, 2.3% false alarms, 4.7% missed keywords, 2.2 ms per clip (v6 scored 79.5% on the same validation clips) |
| Decision | notify only if the verifier gives the Pi's keyword ≥ 0.5 |

---

## Folder structure

```
delivery_driver_detector_server/        ← this repo (runs on the desktop PC)
├── server.py           Tier 2 server + dashboard
├── verifier.py         verifier model: features, CNN, version registry (fails open if no model.pt)
├── audio_utils.py      shared 2 s "loudest window" crop (verifier, training, cloud upload)
├── train.py            trains a new verifier version; evaluates on a fixed test set (models/split.json)
├── import_ei.py        downloads clips added in Edge Impulse Studio into data_ei/ (skips clips the PC already has)
├── cloud_sync.py       cloud loop: upload clips → retrain in Edge Impulse → deploy model.eim to the Pi
├── ei_config.json      Edge Impulse project ID + API key (you create it; NOT in Git)
├── pi_models/          Pi model versions (vN/model.eim not in Git; registry.json in Git)
├── docs/               setup guide, project spec, project context, Pi model history (EDGE_IMPULSE_MODEL.md)
├── requirements.txt    Python packages for the PC
├── .gitignore          keeps audio, database and model files out of Git
├── pi/                 files that run on the Raspberry Pi
│   ├── detector.py         Tier 1: listen → classify → send clips
│   ├── ei_runner.py        talks to the Edge Impulse model (from Edge Impulse's SDK)
│   ├── record_samples.py   records 2-second training clips
│   └── model.eim           Edge Impulse model (download it, not in Git)
│
│   (created while running — NOT in Git)
├── data/<label>/       clips recorded on the Pi (training data)
├── labeled/<label>/    clips labeled on the dashboard (training data)
├── data_ei/<label>/    clips imported from Edge Impulse with import_ei.py (training data)
├── detections/         every clip the Pi sent
├── detections.db       dashboard history
└── models/vN/          verifier versions (model.pt + metrics.json), registry.json
    models/split.json   which clips are train / val / test (keep it in Git so versions stay comparable)
```

---

## Hardware

- Raspberry Pi 3 Model B, Raspberry Pi OS 64-bit, user `fortifytank`
- Maono AU-PM422 USB microphone (shows up as **card 2** in `arecord -l`)
- Power supply: 5 V 3 A (borderline — see Troubleshooting)
- Desktop PC (Windows) on the **same Wi-Fi** as the Pi

**Current addresses** (these can change — see Troubleshooting):

| Device | IP |
|---|---|
| Desktop PC (server) | `192.168.254.103` |
| Raspberry Pi | `192.168.254.118` |

---

## First-time setup

> **New here?** Follow the full step-by-step guide in [`docs/SETUP_GUIDE.md`](docs/SETUP_GUIDE.md). It includes controlling the Pi from the desktop with SSH. The summary below is the short version.

### Desktop PC

1. Install Python 3 from python.org (tick **Add python.exe to PATH**).
2. Open a Command Prompt in this folder (type `cmd` in File Explorer's address bar) and install the packages:
   ```
   py -m pip install -r requirements.txt
   ```
3. Windows Firewall: the first time you run the server, click **Allow access**. If you clicked Cancel, go to *Allow an app through Windows Firewall* → tick **Private** and **Public** for `python.exe`.

### Raspberry Pi

1. Enable SSH once (on the Pi itself): `sudo systemctl enable --now ssh`
2. From the desktop, connect: `ssh fortifytank@192.168.254.118`
3. Make sure numpy is installed: `sudo apt install -y python3-numpy python3-requests`
4. Check the mic's card number: `arecord -l` → if it isn't card 2, change `MIC = "plughw:2,0"` in `detector.py` and `record_samples.py`.
5. Download the Edge Impulse model (see *Updating the Pi model*) and save it as `pi/model.eim`.
6. Copy the Pi files over (from the desktop, in this folder):
   ```
   scp pi\* fortifytank@192.168.254.118:~/delivery_driver_detector/
   ```
7. On the Pi: `chmod +x ~/delivery_driver_detector/model.eim`

---

## Daily use — starting the system

Always start in this order:

1. **Desktop** — Command Prompt in this folder:
   ```
   py server.py
   ```
   Open **http://localhost:5000** in a browser. Leave the window open.
2. **Pi** — plug in the mic *before* powering on, then from the desktop:
   ```
   ssh fortifytank@192.168.254.118
   cd ~/delivery_driver_detector
   python3 detector.py
   ```
3. Say **"Tao po!"** or **"Shopee!"** → the Pi prints `DETECTED …`, the dashboard shows a new row, and a notification pops up if the verifier agrees.

### Reading the Pi's output

```
taopo    0.98   (33 ms)                         ← live: top label, confidence, model latency
DETECTED taopo (0.98) - recording 1 s more, then sending clip
  -> server: NOTIFIED (verifier says taopo 0.92)   ← PC agreed, popup shown
  -> server: BLOCKED (verifier says noise 0.80)    ← PC disagreed, no popup
(heard taopo 0.95 but in cooldown for 7 more s)    ← skipped: just notified
New model.eim found - reloaded it                  ← a new Pi model arrived from the cloud loop
```

### Shutting down

1. Pi: **Ctrl+C**, then `sudo shutdown now` (from the desktop: `ssh -t raspi "sudo shutdown now"`). Wait for the green LED to stop before unplugging.
2. Desktop: **Ctrl+C** in the server window. Everything is already saved.

---

## Improving the models (maintenance)

### A. Label detections and retrain the PC verifier (do this often)

1. On the dashboard, **play each new clip** and click what was really said:
   - contains "tao po" anywhere (e.g. *"may tao po?"*) → `taopo`
   - contains "Shopee" → `shopee`
   - talking without either keyword (including "tao" or "po" alone, "hatdog") → `unknown`
   - no talking (typing, tapping, fan, dog, motorcycle) → `noise`
2. If group members recorded clips directly in Edge Impulse Studio, first bring them to the PC:
   ```
   py import_ei.py --dry-run
   py import_ei.py
   ```
3. After about **30–50 new labels**, click **Retrain now** (takes a few minutes).
4. The new version becomes **ACTIVE** automatically if it does at least as well as the current one **on the same test clips**. Otherwise it is saved and you can click **Activate** yourself.
5. Nothing needs restarting — the server switches to the new version by itself.

Tips: keep the labels balanced (record some keywords too, not only `unknown`), and screenshot the versions table for the report.

### B. Record new training clips on the Pi

```
cd ~/delivery_driver_detector
python3 record_samples.py taopo      # or shopee / unknown / noise
```

Press **Enter**, then speak right away (2-second clip). Type `q` + Enter to stop. Aim for **150+ clips per label** with **every group member's voice**, different volumes and distances.

Copy them to the desktop (from this folder on the desktop):
```
scp -r fortifytank@192.168.254.118:~/delivery_driver_detector/data .
```
They go into `data/<label>/` and are used by the next **Retrain now**.

### C. Update the Pi model (Edge Impulse)

> **Automatic way (cloud loop):** click **Update Pi model (cloud)** on the dashboard, or run `py cloud_sync.py`. It uploads new labeled clips, retrains in Edge Impulse, and deploys the new `model.eim` to the Pi by itself. Setup and details: [`docs/SETUP_GUIDE.md`](docs/SETUP_GUIDE.md), Part 8. The manual steps below still work.

Project: Edge Impulse Studio → `delivery_driver_detector`.

1. **Data acquisition → Upload data**: upload new clips from `data/` *and* from `labeled/` (real detections — the most useful). Choose **Automatically split** and **Infer from filename**.
2. Impulse settings (keep these): window size **2000 ms**, frequency 16000 Hz, zero-pad ✅, **Audio (MFCC)** + **Classification**.
3. **MFCC → Generate features**, **Classifier → Save & train**, **Model testing → Classify all**. Write down accuracy and the confusion matrix.
4. **Deployment** → **Linux (AARCH64)** → select **Unoptimized (float32)** → **Build**.
5. Rename the download to `model.eim`, put it in `pi/`, then:
   ```
   scp pi\model.eim fortifytank@192.168.254.118:~/delivery_driver_detector/
   ```
6. On the Pi: `chmod +x model.eim`, then restart `python3 detector.py`.

Known weaknesses to target: typing / table tapping detected as `shopee` → add those sounds to `noise`; words like "hatdog", "tapos", "taho", "ano po" → add to `unknown`.

Version history, test results, confusion matrix and on-device performance of every Pi model: [`docs/EDGE_IMPULSE_MODEL.md`](docs/EDGE_IMPULSE_MODEL.md).

---

## Settings you can tune

| File | Setting | Default | Effect |
|---|---|---|---|
| `pi/detector.py` | `DESKTOP_IP` | `192.168.254.103` | Address of the PC running `server.py` |
| `pi/detector.py` | `MIC` | `plughw:2,0` | Mic card from `arecord -l` |
| `pi/detector.py` | `THRESHOLD` | `0.80` | Pi must be this sure before sending a clip |
| `pi/detector.py` | `CONSECUTIVE` | `1` | Checks in a row that must agree |
| `pi/detector.py` | `COOLDOWN` | `10` | Seconds of silence after a **notified** detection |
| `pi/detector.py` | `BLOCKED_COOLDOWN` | `2` | Seconds of pause after a **blocked** detection |
| `pi/detector.py` | `RELOAD_EVERY` | `60` | Checks (× 0.5 s = 30 s) between looks for a new `model.eim` |
| `server.py` | `VERIFY_THRESHOLD` | `0.5` | PC must give the keyword this probability to notify. Raise to `0.7` for fewer false alarms |
| `cloud_sync.py` | `TOLERANCE` | `0.02` | A new Pi model is deployed only if its accuracy dropped by at most 2 points |
| `ei_config.json` | `pi_host` / `pi_dir` | `raspi` / `~/delivery_driver_detector` | Where the cloud loop copies the new model |
| `train.py` | `--epochs` | `40` | Training length (`py train.py --epochs 60`) |

After editing `detector.py` on the desktop, copy it to the Pi again and restart it. After editing `server.py`, restart the server.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Pi says `send failed` / can't reach the server | Desktop IP probably changed: run `ipconfig` on the desktop and update `DESKTOP_IP` in `detector.py`. Check `curl http://<desktop-ip>:5000/` from the Pi. Check the firewall (see setup). |
| `ssh` can't connect | Pi IP changed: on the Pi run `hostname -I`. Check the username spelling: `fortifytank`. |
| `Mic stopped - check the card number` | Run `arecord -l` and fix `MIC`. Plug the mic in before booting. |
| Low-voltage warning / `vcgencmd get_throttled` shows `0x50005` | Power supply is too weak. Use the official Pi 3 supply (5.1 V 2.5 A) or a short thick cable. Avoid long runs until fixed. |
| Keyword shows high confidence on the Pi but nothing is sent | Look for `in cooldown` lines — it was just notified. |
| Too many false notifications | Label them on the dashboard and retrain; or raise `VERIFY_THRESHOLD`. |
| Real keywords get blocked | Label them correctly and retrain; record more keyword clips with different voices. |
| `pip` not recognized | Use `py -m pip …` instead. |
| `python` opens the Microsoft Store | Use `py` instead of `python` on Windows. |
| Cloud loop errors (`401`, `scp failed`, `build failed`) | See [`docs/SETUP_GUIDE.md`](docs/SETUP_GUIDE.md), Part 8.4. |

---

## Git rules for the team

- Every member must commit their **own** work (at least one commit each). For shared work, add a line in the commit message: `Co-authored-by: Name <email>`.
- Write meaningful messages, e.g. `Add cooldown after blocked detections`, not `update`.
- **Never commit** audio clips, `detections.db`, `model.pt`, `model.eim` or `ei_config.json` (API key) — `.gitignore` already blocks them. Share data through Google Drive instead.
- Never commit passwords.

---

## Results log (fill in as you go)

| Date | Model | Data | Accuracy | False alarms | Notes |
|---|---|---|---|---|---|
| 2026-12-01 | Edge Impulse v1 | 206 clips, 1 voice | 86.5% (test) | `unknown` only 50% correct | typing detected as shopee |
| 2026-12-01 | Verifier v1–v4 | data + 116 dashboard labels | 88.5–100% (val) | 0–15.6% | 3-s clips fixed cut-off words; random val splits, not comparable |
| 2026-12-08 | Verifier v5 | 285 / 71 clips | 93.0% (val) | 8.6% | random val split |
| 2026-12-08 | Verifier v6 | 324 / 81 clips | 93.8% (val) | 4.9% | missed keywords 2.5%, 3.0 ms per clip |
| 2026-12-08 | Edge Impulse v2 (cloud) | 356 clips, +150 real detections | 66.7% (test, 75 windows) | – | test set now includes noisy real clips; not comparable with v1 |
| 2026-12-08 | Edge Impulse v3 (cloud) | 405 clips | 70.6% (test, 85 windows) | – | taopo 95%, shopee 68%, unknown 41%, noise 73%; ON PI |
| 2026-12-09 | Edge Impulse v4 (cloud) | 753 recordings (592 / 161), group members' Studio recordings added | 85.1% (test, 161 windows) | – | taopo 98%, shopee 85%, noise 79%, unknown 61%; ON PI |
| 2026-12-09 | Verifier v7 | 632 / 151 clips, incl. 346 from Edge Impulse (`import_ei.py`) | 92.1% (val) | 2.3% | missed keywords 4.7%, 2.2 ms per clip; first version with the fixed val split (v6: 79.5% on the same clips); ACTIVE |
| 2026-12-01 → 09 | Live operation | 277 detections (276 labeled) | 79% of notifications correct | verifier blocked 84% of false triggers | edge model alone: 51% correct; 57 of 142 real keywords blocked (40%) |
