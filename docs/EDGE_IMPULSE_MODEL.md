# Pi Model (Edge Impulse): Design and Version History

This page records how the Tier 1 keyword model was built in Edge Impulse, how each
version performed, and what changed between versions. It collects the numbers for the
report's design and results sections in one place.

Edge Impulse project: `delivery_driver_detector` (project ID 1178952).
Raw numbers: [`pi_models/registry.json`](../pi_models/registry.json).

---

## 1. Why Edge Impulse for Tier 1

- **Runs on the Pi 3 in real time.** The exported `model.eim` checks a 2-second window
  in 33–74 ms on our Pi 3. The Pi checks every 0.5 s, so it keeps up with live audio.
- **Small.** The network is 13 KB. The Edge Impulse estimate (Pi 4) is 18.6 KB RAM and
  46 KB flash. `model.eim` is 13.5 MB only because it bundles the runtime.
- **Cloud training.** Training, testing and building happen in the Edge Impulse cloud,
  which gives the project its Cloud environment alongside the two Edge tiers.
- **API.** `cloud_sync.py` uploads labeled clips, retrains, tests, builds and deploys
  the model to the Pi without anyone opening Studio.

## 2. Impulse design (kept the same across versions)

| Block | Settings |
|---|---|
| Input | 2000 ms window at 16 kHz, zero-padded, 500 ms stride in training |
| Features: MFCC | 13 coefficients per 20 ms frame (20 ms stride), 32 mel filters, FFT 256, pre-emphasis 0.98 → 1,300 values |
| Classifier | reshape to 13 columns → 1D conv/pool (8 filters, kernel 3) → dropout 0.25 → 1D conv/pool (16 filters, kernel 3) → dropout 0.25 → flatten → 4-class softmax |
| Training | 100 cycles, learning rate 0.005, CPU, no data augmentation |
| Deployment | Linux (AARCH64) `model.eim`, **float32** (int8 was the same speed, so float32 was kept for accuracy) |
| Labels | `taopo`, `shopee`, `unknown` (other talking), `noise` (no talking) |

The 2-second window was chosen because 1-second clips cut off drawn-out calls like
"tao poooo".

## 3. Version history

| Version | Date | Data | Test windows | Test accuracy | taopo | shopee | noise | unknown | How it was made |
|---|---|---|---|---|---|---|---|---|---|
| v1 | Dec 1 | 206 clips, 1 voice | 37 | 86.5% | – | – | – | – | by hand in Studio |
| v2 | Dec 8 | 356 clips (+150 real detections) | 75 | 66.7% | 94.7% | 59.1% | 76.5% | 35.3% | cloud loop, 6.1 min |
| v3 | Dec 8 | 405 clips (+49) | 85 | 70.6% | 95.2% | 68.0% | 72.7% | 41.2% | cloud loop, 5.4 min |
| **v4** | Dec 9 | 753 recordings (25 min of audio; group members' Studio recordings added) | 161 | **85.1%** | 98.1% | 85.0% | 79.2% | 60.9% | cloud loop, 4.6 min |

v4 is the model on the Pi. Checked in Edge Impulse Studio on Dec 9 (float32 model):

| v4 metric | Test set (161 windows) | Validation set |
|---|---|---|
| Accuracy | 85.09% | 84.9% (loss 0.41) |
| Weighted F1 | 0.89 | 0.85 |
| Weighted precision / recall | 0.89 / 0.89 | 0.85 / 0.85 |
| ROC AUC | 0.97 | 0.97 |

Dataset in Studio: 753 samples, 25 min 6 s of audio, split 592 training / 161 test (79% / 21%).

![Pi model test accuracy by version](figures/Figure%202%20pi%20model%20accuracy.png)

![Pi model accuracy per label](figures/Figure%203%20pi%20model%20per%20label.png)

## 4. What the numbers show

- **The v1 → v2 drop is the test set getting harder, not the model getting worse.**
  v1 was tested on 37 clean clips from one voice. From v2 on, the test set includes
  real detections from the gate, with background noise and other voices. v1 is not
  directly comparable with v2–v4.
- **More voices fixed most of it.** Between v3 and v4, adding every group member's
  recordings raised test accuracy from 70.6% to 85.1% on a test set almost twice as big.
- **`taopo` was easy from the start** (95–98%). It is a two-syllable call with a clear
  shape.
- **`shopee` improved the most** (59% → 85%). Early versions often mistook typing and
  table tapping for "shopee", so those sounds are a target for more `noise` clips.
- **`unknown` is still the weakest label** (61%). Words that sound like the keywords,
  such as "tapos", "taho", "ano po" and "hatdog", get mistaken for keywords. This is the
  label to collect more data for.
- **The PC verifier covers this weakness.** The Pi model lets some false triggers
  through; in live use (Dec 1–9) the Tier 2 verifier blocked 84% of them before a
  notification appeared.

## 5. Where v4 goes wrong (confusion matrix)

![Pi model v4 confusion matrix](figures/Figure%204%20pi%20model%20confusion%20matrix.png)

| Really said ↓ / predicted → | noise | shopee | taopo | unknown | uncertain | F1 |
|---|---|---|---|---|---|---|
| noise | **79.2%** | 0% | 4.2% | 4.2% | 12.5% | 0.83 |
| shopee | 1.7% | **85.0%** | 1.7% | 6.7% | 5.0% | 0.89 |
| taopo | 0% | 0% | **98.1%** | 0% | 1.9% | 0.96 |
| unknown | 8.7% | 13.0% | 4.3% | **60.9%** | 13.0% | 0.67 |

- **Many errors are "uncertain", not wrong.** For `noise`, most of the misses (12.5%) are
  windows where no label was confident enough, rather than a wrong label. An uncertain
  window does not trigger a clip, so it causes no false alarm.
- **The costly error is `unknown` → `shopee` (13%).** These are ordinary words that the
  Pi mistakes for "Shopee", so they send a clip to the PC. This is the main source of
  false triggers the verifier has to block.
- **`taopo` is almost never missed** (98.1%, nothing predicted as another label), which
  matters most for a doorbell: a missed visitor is worse than a blocked false alarm.

## 6. On-device performance (Edge Impulse estimate)

| | Value |
|---|---|
| Engine | EON Compiler (RAM optimized) |
| Inference time (network only) | 1 ms |
| Peak RAM | 18.6 KB |
| Flash | 46.3 KB |

The project's target in Studio is set to **Raspberry Pi 4**, so these are Pi 4 estimates.
On our Pi 3, the full check (MFCC + network) measured 33–74 ms.

## 7. How a new version is accepted

`cloud_sync.py` deploys a new version to the Pi only if its test accuracy is no more
than 2 points below the version currently on the Pi (`TOLERANCE = 0.02`). The small
allowance exists because the Edge Impulse test set grows with every upload. Every
version is kept in `pi_models/vN/`, and any of them can be put back with
`py cloud_sync.py --deploy vN`.

## 8. Still to add from Edge Impulse Studio

- [ ] Screenshot of the **Feature explorer** (Model testing page, bottom) → `figures/`. It shows how well the MFCC features separate the 4 labels.
