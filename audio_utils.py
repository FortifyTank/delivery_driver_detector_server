"""Audio helpers shared by the verifier, training and the cloud upload (numpy only).

Keeping the 2-second crop in one place guarantees that the clip the verifier
checks, the clip it was trained on and the clip uploaded to Edge Impulse are
all cut the same way.
"""
import numpy as np

RATE = 16000
CLIP_SAMPLES = 2 * RATE


def loudest_window(x, length=CLIP_SAMPLES, step=RATE // 20):
    """Return the loudest `length`-sample part of x (searched in 50 ms steps).

    Clips that are already `length` or shorter are returned unchanged.
    Uses a running sum, so it is O(n) instead of a 32,000-sample convolution.
    """
    if len(x) <= length:
        return x
    csum = np.concatenate(([0.0], np.cumsum(np.square(x, dtype=np.float64))))
    energy = csum[length:] - csum[:-length]
    start = int(np.argmax(energy[::step])) * step
    return x[start:start + length]
