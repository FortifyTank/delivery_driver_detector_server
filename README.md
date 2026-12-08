# Delivery Driver Detector

A two-tier machine learning system that listens at the gate and notifies a PC when a delivery rider or visitor calls out **"Tao po!"** or **"Shopee!"**.

CEMCLRN / MAC-LRN end-of-term project: multi-tier ML system (Edge + Server).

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
 └───────────────────────────────────────────────────────────────────────────────────────┘
```

| | Pi model (Tier 1) | PC verifier (Tier 2) |
|---|---|---|
| Purpose | Fast, light first filter that is always listening | Accurate second check before notifying |
| Trained in | Edge Impulse (MFCC + 1D CNN) | `train.py` on the PC (log-mel + 2D CNN, PyTorch) |
| How it changes | Retrain in Edge Impulse, copy new `model.eim` to the Pi | Dashboard **Retrain now** (uses your labels) |

**Labels:** `taopo`, `shopee`, `unknown` (other talking), `noise` (no talking).

---

## Folder structure

```
delivery_driver_detector_server/        ← this repo (runs on the desktop PC)
├── server.py           Tier 2 server + dashboard
├── verifier.py         verifier model: features, CNN, version registry
├── train.py            trains a new verifier version
├── cloud_sync.py       cloud loop: upload clips → retrain in Edge Impulse → deploy model.eim to the Pi
├── ei_config.json      Edge Impulse project ID + API key (you create it; NOT in Git)
├── pi_models/          Pi model versions (vN/model.eim not in Git; registry.json in Git)
├── docs/               setup guide, project spec, project context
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
├── detections/         every clip the Pi sent
├── detections.db       dashboard history
└── models/vN/          verifier versions (model.pt + metrics.json), registry.json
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
```

### Shutting down

1. Pi: **Ctrl+C**, then `sudo shutdown now`. Wait for the green LED to stop before unplugging.
2. Desktop: **Ctrl+C** in the server window. Everything is already saved.

---

## Improving the models (maintenance)

### A. Label detections and retrain the PC verifier (do this often)

1. On the dashboard, **play each new clip** and click what was really said:
   - contains "tao po" anywhere (e.g. *"may tao po?"*) → `taopo`
   - contains "Shopee" → `shopee`
   - talking without either keyword (including "tao" or "po" alone, "hatdog") → `unknown`
   - no talking (typing, tapping, fan, dog, motorcycle) → `noise`
2. After about **30–50 new labels**, click **Retrain now** (takes a few minutes).
3. The new version becomes **ACTIVE** automatically if it does at least as well as the current one **on the same test clips**. Otherwise it is saved and you can click **Activate** yourself.
4. Nothing needs restarting — the server switches to the new version by itself.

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
| `server.py` | `VERIFY_THRESHOLD` | `0.5` | PC must give the keyword this probability to notify. Raise to `0.7` for fewer false alarms |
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

---

## Git rules for the team

- Every member must commit their **own** work (at least one commit each). For shared work, add a line in the commit message: `Co-authored-by: Name <email>`.
- Write meaningful messages, e.g. `Add cooldown after blocked detections`, not `update`.
- **Never commit** audio clips, `detections.db`, `model.pt` or `model.eim` — `.gitignore` already blocks them. Share data through Google Drive instead.
- Never commit passwords.

---

## Results log (fill in as you go)

| Date | Model | Data | Accuracy | False alarms | Notes |
|---|---|---|---|---|---|
| 2026-12-01 | Edge Impulse v1 | 206 clips, 1 voice | 86.5% (test) | `unknown` only 50% correct | typing detected as shopee |
| 2026-12-01 | Verifier v1–v4 | data + 116 dashboard labels | see dashboard | see dashboard | 3-s clips fixed cut-off words |
