"""Delivery Driver Detector - Tier 1 (Raspberry Pi).

Listens on the USB mic, runs the Edge Impulse keyword model every 0.5 s on the
last 2 s of audio, and sends a 3 s clip to the desktop server (Tier 2) when it
hears a keyword. The server double-checks it and decides whether to notify.
"""
import io
import os
import subprocess
import time
import wave

import numpy as np
import requests

from ei_runner import ImpulseRunner

DESKTOP_IP = "192.168.254.103"
MIC = "plughw:2,0"
HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "model.eim")

RATE = 16000
WINDOW = 2 * RATE        # 2-second window, same as in Edge Impulse
STEP = RATE // 2         # classify every 0.5 s
THRESHOLD = 0.80         # only notify when the model is at least 80% sure
COOLDOWN = 10            # seconds to wait after a NOTIFIED detection
BLOCKED_COOLDOWN = 2     # short pause after a BLOCKED one, so a false trigger can't swallow a real keyword
CONSECUTIVE = 1          # same keyword must win this many checks in a row
HISTORY = 3 * RATE       # clip sent to the server: 3 s, so the whole word fits
AFTER = RATE             # after a detection, keep recording 1 s more before sending
RELOAD_EVERY = 60        # checks (x 0.5 s = 30 s) between looks for a new model.eim from cloud_sync.py

KEYWORDS = {
    "taopo": "Someone said 'Tao po' at the gate",
    "shopee": "Shopee delivery at the gate!",
}


def to_wav_bytes(samples):
    """Pack int16 samples into an in-memory WAV file."""
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples.astype(np.int16).tobytes())
    return out.getvalue()


def send_detection(label, confidence, samples):
    """Send the detection and its 3-second clip to the Tier 2 server, which verifies it."""
    try:
        r = requests.post(
            f"http://{DESKTOP_IP}:5000/detection",
            data={"label": label, "confidence": round(confidence, 3)},
            files={"audio": ("clip.wav", to_wav_bytes(samples), "audio/wav")},
            timeout=5,
        )
        res = r.json()
        v = res.get("verifier_label")
        v_text = f"verifier says {v} {res['verifier_conf']:.2f}" if v else "no verifier yet"
        print(f"  -> server: {res['status'].upper()} ({v_text})")
        return res["status"]
    except (requests.RequestException, ValueError, KeyError) as e:
        print("  -> send failed:", e)
        return None


def model_signature():
    """Changes when cloud_sync.py swaps in a new model.eim."""
    st = os.stat(MODEL)
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def main():
    model_sig = model_signature()
    checks = 0
    runner = ImpulseRunner(MODEL)
    info = runner.init()
    params = info.get("model_parameters", {})
    labels = params.get("labels")
    n_inputs = params.get("input_features_count")
    print(f"Model loaded. Labels: {labels}. Expects {n_inputs} samples.")
    if n_inputs and n_inputs != WINDOW:
        print(f"WARNING: model expects {n_inputs} samples but WINDOW is {WINDOW}. "
              "Check the window size in Edge Impulse.")

    proc = subprocess.Popen(
        ["arecord", "-D", MIC, "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw", "-q"],
        stdout=subprocess.PIPE,
    )

    buf = np.zeros(HISTORY, dtype=np.int16)   # last 3 s of audio
    cooldown_until = 0   # no new clips are sent before this time
    streak, streak_label = 0, None
    print("Listening... press Ctrl+C to stop")
    try:
        while True:
            data = proc.stdout.read(STEP * 2)
            if len(data) < STEP * 2:
                print("\nMic stopped - check the card number")
                break
            buf = np.concatenate([buf[STEP:], np.frombuffer(data, dtype=np.int16)])

            t0 = time.time()
            res = runner.classify(buf[-WINDOW:].astype(np.float32).tolist())
            ms = (time.time() - t0) * 1000

            # a new model.eim was deployed from the cloud: load it without stopping
            checks += 1
            if checks % RELOAD_EVERY == 0:
                try:
                    sig = model_signature()
                except OSError:
                    sig = model_sig
                if sig != model_sig:
                    model_sig = sig
                    try:
                        new_runner = ImpulseRunner(MODEL)
                        new_runner.init()
                        runner.stop()
                        runner = new_runner
                        print("\nNew model.eim found - reloaded it")
                    except Exception as e:
                        print(f"\nNew model.eim could not load ({e}) - keeping the old one")

            scores = res["result"]["classification"]
            top = max(scores, key=scores.get)
            conf = scores[top]
            print(f"\r{top:<8} {conf:.2f}   ({ms:.0f} ms)      ", end="", flush=True)

            # Count how many checks in a row agree on the same keyword
            if top in KEYWORDS and conf >= THRESHOLD:
                streak = streak + 1 if top == streak_label else 1
                streak_label = top
            else:
                streak, streak_label = 0, None

            if streak >= CONSECUTIVE and time.time() < cooldown_until:
                left = cooldown_until - time.time()
                print(f"\n(heard {top} {conf:.2f} but in cooldown for {left:.0f} more s)")
                streak, streak_label = 0, None
            elif streak >= CONSECUTIVE:
                streak, streak_label = 0, None
                print(f"\nDETECTED {top} ({conf:.2f}) - recording 1 s more, then sending clip")
                # the word may still be going on: grab 1 more second so the clip holds all of it
                extra = proc.stdout.read(AFTER * 2)
                buf = np.concatenate([buf, np.frombuffer(extra, dtype=np.int16)])[-HISTORY:]
                status = send_detection(top, conf, buf.copy())
                # long cooldown only after a real notification; a blocked or failed
                # send gets a short one so the next real "tao po" isn't missed
                wait = COOLDOWN if status == "notified" else BLOCKED_COOLDOWN
                cooldown_until = time.time() + wait
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        proc.terminate()
        runner.stop()


if __name__ == "__main__":
    main()
