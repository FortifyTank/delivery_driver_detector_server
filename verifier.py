"""Tier 2 verifier model: log-mel spectrogram + small 2D CNN.

Shared by train.py (training) and server.py (checking clips from the Pi).
"""
import json
import os
import wave

import numpy as np
import torch
import torch.nn as nn

<<<<<<< HEAD
RATE = 16000
CLIP_SAMPLES = 2 * RATE          # 2-second clips, same as the edge model
=======
from audio_utils import CLIP_SAMPLES, RATE, loudest_window
>>>>>>> verifier-fail-open-and-fixed-test-set
N_FFT = 512                      # 32 ms frames
HOP = 160                        # 10 ms hop
N_MELS = 40
LABELS = ["noise", "shopee", "taopo", "unknown"]
KEYWORDS = {"taopo", "shopee"}

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(HERE, "models")
REGISTRY = os.path.join(MODELS_DIR, "registry.json")


# ---------- audio + features ----------

def read_wav(path):
<<<<<<< HEAD
    """Read a 16-bit mono WAV and return float32 samples in [-1, 1], exactly 2 s long."""
=======
    """Read a 16-bit mono WAV and return float32 samples in [-1, 1], exactly 2 s long.

    A longer clip (the Pi sends 3 s) is cut to its loudest 2 s, not its first 2 s,
    so a word that ends late in the clip is not chopped off.
    """
>>>>>>> verifier-fail-open-and-fixed-test-set
    with wave.open(path, "rb") as w:
        raw = w.readframes(w.getnframes())
        channels = w.getnchannels()
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768
    if channels > 1:
        x = x.reshape(-1, channels).mean(axis=1)
    return fix_length(x)


def fix_length(x):
    if len(x) >= CLIP_SAMPLES:
<<<<<<< HEAD
        return x[:CLIP_SAMPLES]
=======
        return loudest_window(x)
>>>>>>> verifier-fail-open-and-fixed-test-set
    return np.pad(x, (0, CLIP_SAMPLES - len(x)))


def _mel_filterbank():
    def hz_to_mel(f):
        return 2595 * np.log10(1 + f / 700)

    def mel_to_hz(m):
        return 700 * (10 ** (m / 2595) - 1)

    mels = np.linspace(hz_to_mel(20), hz_to_mel(RATE / 2), N_MELS + 2)
    bins = np.floor((N_FFT + 1) * mel_to_hz(mels) / RATE).astype(int)
    fb = np.zeros((N_MELS, N_FFT // 2 + 1), dtype=np.float32)
    for i in range(1, N_MELS + 1):
        left, center, right = bins[i - 1], bins[i], bins[i + 1]
        for k in range(left, center):
            fb[i - 1, k] = (k - left) / max(center - left, 1)
        for k in range(center, right):
            fb[i - 1, k] = (right - k) / max(right - center, 1)
    return fb


_FB = _mel_filterbank()
_WINDOW = np.hanning(N_FFT).astype(np.float32)


def log_mel(x):
    """2-second waveform -> normalized log-mel spectrogram, shape (N_MELS, frames)."""
    n_frames = 1 + (len(x) - N_FFT) // HOP
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n_frames)[:, None]
    frames = x[idx] * _WINDOW
    power = np.abs(np.fft.rfft(frames, axis=1)) ** 2
    mel = np.log(power @ _FB.T + 1e-6).T
    return ((mel - mel.mean()) / (mel.std() + 1e-6)).astype(np.float32)


# ---------- model ----------

class KeywordCNN(nn.Module):
    """Three conv blocks + global pooling. Larger than the edge model and trained with augmentation."""

    def __init__(self, n_classes=len(LABELS)):
        super().__init__()

        def block(c_in, c_out):
            return nn.Sequential(
                nn.Conv2d(c_in, c_out, 3, padding=1),
                nn.BatchNorm2d(c_out),
                nn.ReLU(),
                nn.Conv2d(c_out, c_out, 3, padding=1),
                nn.BatchNorm2d(c_out),
                nn.ReLU(),
                nn.MaxPool2d(2),
            )

        self.features = nn.Sequential(block(1, 16), block(16, 32), block(32, 64))
        self.head = nn.Sequential(
            nn.AdaptiveAvgPool2d(1), nn.Flatten(), nn.Dropout(0.3), nn.Linear(64, n_classes)
        )

    def forward(self, x):
        return self.head(self.features(x))


# ---------- model registry ----------

def load_registry():
    if not os.path.exists(REGISTRY):
        return {"active": None, "versions": []}
    with open(REGISTRY) as f:
        return json.load(f)


def save_registry(reg):
    os.makedirs(MODELS_DIR, exist_ok=True)
    tmp = REGISTRY + ".tmp"
    with open(tmp, "w") as f:
        json.dump(reg, f, indent=2)
    os.replace(tmp, REGISTRY)


class Verifier:
<<<<<<< HEAD
    """Loads the active model version and classifies 2-second clips."""
=======
    """Loads the active model version and classifies 2-second clips.

    It never raises: if the active model cannot be loaded (e.g. model.pt is not in
    Git, so a fresh clone has the registry but no weights) it logs one warning,
    keeps whatever model it already had, and predict() returns None so the
    server fails open ("unverified") instead of returning HTTP 500 to the Pi.
    """
>>>>>>> verifier-fail-open-and-fixed-test-set

    def __init__(self):
        self.version = None
        self.model = None
        self._registry_mtime = None
<<<<<<< HEAD
=======
        self._last_warning = None

    def _warn(self, msg):
        if msg != self._last_warning:      # once per distinct problem, not once per clip
            self._last_warning = msg
            print(f"[verifier] WARNING: {msg}")
>>>>>>> verifier-fail-open-and-fixed-test-set

    def refresh(self):
        """Reload if the active version changed (e.g. after retraining)."""
        if not os.path.exists(REGISTRY):
            return
        mtime = os.path.getmtime(REGISTRY)
        if mtime == self._registry_mtime:
            return
<<<<<<< HEAD
        self._registry_mtime = mtime
        active = load_registry().get("active")
        if active and active != self.version:
            model = KeywordCNN()
            path = os.path.join(MODELS_DIR, active, "model.pt")
            model.load_state_dict(torch.load(path, map_location="cpu"))
            model.eval()
            self.model, self.version = model, active
            print(f"[verifier] loaded {active}")

    def predict(self, x):
        """Return {label: probability} for a waveform, or None if no model is trained yet."""
        self.refresh()
        if self.model is None:
            return None
        feats = torch.from_numpy(log_mel(fix_length(x)))[None, None]
        with torch.no_grad():
            probs = torch.softmax(self.model(feats), dim=1)[0].numpy()
        return {label: float(p) for label, p in zip(LABELS, probs)}
=======
        active = load_registry().get("active")
        if not active or active == self.version:
            self._registry_mtime = mtime
            return
        path = os.path.join(MODELS_DIR, active, "model.pt")
        if not os.path.exists(path):
            # mtime is NOT recorded, so this is retried as soon as the file appears
            self._warn(f"active version {active} has no model.pt ({path}); "
                       f"running {'with ' + self.version if self.version else 'without a verifier'}. "
                       "Retrain, or copy model.pt into place.")
            return
        try:
            model = KeywordCNN()
            model.load_state_dict(torch.load(path, map_location="cpu"))
            model.eval()
        except Exception as e:
            self._warn(f"could not load {active}: {e}")
            return
        self.model, self.version = model, active
        self._registry_mtime = mtime
        self._last_warning = None
        print(f"[verifier] loaded {active}")

    def predict(self, x):
        """Return {label: probability} for a waveform, or None if no usable model."""
        try:
            self.refresh()
            if self.model is None:
                return None
            feats = torch.from_numpy(log_mel(fix_length(x)))[None, None]
            with torch.no_grad():
                probs = torch.softmax(self.model(feats), dim=1)[0].numpy()
            return {label: float(p) for label, p in zip(LABELS, probs)}
        except Exception as e:
            self._warn(f"prediction failed: {e}")
            return None
>>>>>>> verifier-fail-open-and-fixed-test-set
