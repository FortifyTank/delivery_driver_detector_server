"""Record 2-second training clips on the Raspberry Pi.

Usage:  python3 record_samples.py <label>      e.g.  python3 record_samples.py taopo
Clips are saved to data/<label>/<label>.<timestamp>.wav next to this script,
named so Edge Impulse can infer the label from the filename.
"""
import os
import subprocess
import sys
from datetime import datetime

MIC = "plughw:2,0"   # card number from 'arecord -l'
HERE = os.path.dirname(os.path.abspath(__file__))

label = sys.argv[1] if len(sys.argv) > 1 else input("Label: ").strip()
out = os.path.join(HERE, "data", label)
os.makedirs(out, exist_ok=True)

n = len(os.listdir(out))
print(f"Recording '{label}'. Press Enter, then speak right away (2 seconds). Type q + Enter to quit.")
while True:
    if input(f"[{n} clips] Enter to record > ").strip().lower() == "q":
        break
    fname = os.path.join(out, f"{label}.{datetime.now():%Y%m%d_%H%M%S_%f}.wav")
    subprocess.run(["arecord", "-D", MIC, "-f", "S16_LE", "-r", "16000",
                    "-c", "1", "-d", "2", "-q", fname])
    n += 1
    print("  saved")
