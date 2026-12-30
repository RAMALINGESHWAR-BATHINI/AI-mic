"""Pluggable text-to-speech backend.

Two engines ship by default:

* ``OfflineTts`` — Windows SAPI via ``win32com``. Zero cost, zero network, works
  immediately on any Windows machine. This is the default so the "free local
  voice" promise is honoured out of the box.
* ``CloudTts`` — pluggable low-latency cloud TTS (Cartesia / ElevenLabs style)
  behind the same ``synthesize(text) -> (rate, samples)`` interface. Wired but
  disabled by default; flip ``CLOUD_TTS_ENABLED`` and point the base URL to
  activate.

Every engine exposes ``synthesize(text) -> (int, numpy.ndarray)`` returning a
sample rate and float32 mono PCM so the mixer can treat every voice identically.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Tuple

import numpy as np

from .config import (
    SAPI_RATE,
    SAPI_VOLUME,
    SAMPLE_RATE,
    CLOUD_TTS_ENABLED,
    CLOUD_TTS_BASE_URL,
    CLOUD_TTS_VOICE_ID,
)

VOICES_DIR = Path(__file__).resolve().parent.parent / "server" / "voices"

Audio = Tuple[int, np.ndarray]


class TtsEngine(ABC):
    """Interface every TTS backend implements."""

    @abstractmethod
    def synthesize(self, text: str) -> Audio:
        """Render ``text`` to float32 mono PCM at ``SAMPLE_RATE``."""
        raise NotImplementedError

    def warmup(self) -> None:
        """Optional one-time initialization (e.g. load model, open connection)."""
        return None


class OfflineTts(TtsEngine):
    """Windows SAPI text-to-speech via win32com.client.

    Renders to a WAV in memory, decodes the 16-bit PCM with numpy, and converts
    to float32 mono at 48 kHz so output is uniform across engines.
    """

    def __init__(self) -> None:
        import win32com.client  # noqa: WPS433 - optional Windows dependency

        self._speaker = win32com.client.Dispatch("SAPI.SpVoice")
        self._speaker.Rate = SAPI_RATE
        self._speaker.Volume = SAPI_VOLUME
        self._fmt = win32com.client.Dispatch("SAPI.SpAudioFormat")
        self._fmt.Type = 35  # SAFT22kHz16BitMono

    def _new_stream(self):
        import win32com.client  # noqa: WPS433 - optional Windows dependency
        stream = win32com.client.Dispatch("SAPI.SpMemoryStream")
        stream.Format = self._fmt
        return stream

    def synthesize(self, text: str) -> Audio:
        """Speak ``text`` through SAPI and return PCM as float32 mono."""
        if not text:
            return SAMPLE_RATE, np.zeros(0, dtype=np.float32)

        stream = self._new_stream()
        self._speaker.AudioOutputStream = stream
        self._speaker.Speak(text, 0)  # SVSFDefault: writes to the output stream
        data = stream.GetData()

        pcm = np.frombuffer(data, dtype=np.int16).astype(np.float32)
        pcm /= 32768.0
        return SAMPLE_RATE, pcm


class CloudTts(TtsEngine):
    """Pluggable cloud TTS (stub).

    Expects a POST to ``{base_url}/tts`` with JSON ``{"text": ..., "voice": ...}``
    returning either raw audio bytes (wav) or JSON ``{"audio_b64": ...}``.
    Set ``CLOUD_TTS_ENABLED`` in config to use.
    """

    def __init__(self) -> None:
        import base64
        import io
        import wave

        self._base64 = base64
        self._io = io
        self._wave = wave

    def synthesize(self, text: str) -> Audio:
        import requests

        if not CLOUD_TTS_ENABLED:
            raise RuntimeError("Cloud TTS is disabled; set CLOUD_TTS_ENABLED=True")

        payload = {"text": text, "voice": CLOUD_TTS_VOICE_ID}
        resp = requests.post(f"{CLOUD_TTS_BASE_URL}/tts", json=payload, timeout=10)
        resp.raise_for_status()

        body = resp.content
        ct = resp.headers.get("content-type", "")
        if "application/json" in ct or body.startswith(b"{"):
            obj = resp.json()
            b64 = obj.get("audio_b64") or obj.get("audio_base64")
            if not b64:
                raise RuntimeError(f"Cloud TTS returned no audio: {obj}")
            body = self._base64.b64decode(b64)

        return self._decode_wav(body)

    def _decode_wav(self, body: bytes) -> Audio:
        with self._wave.open(self._io.BytesIO(body), "rb") as wf:
            rate = wf.getframerate()
            n_ch = wf.getnchannels()
            samp_w = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())

        if samp_w == 2:
            pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        elif samp_w == 1:
            pcm = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128) / 128.0
        else:
            raise RuntimeError(f"Unsupported sample width {samp_w}")

        if n_ch > 1:
            pcm = pcm.reshape(-1, n_ch).mean(axis=1)
        return rate, pcm.astype(np.float32)


class PiperTts(TtsEngine):
    """Your own trained voice — Piper VITS .onnx model, 100% offline on CPU.

    Loads every ``*.onnx`` + ``*.onnx.json`` pair found in ``server/voices/``
    (drop the files downloaded from the Colab notebook there). Speaks with the
    first voice found; falls back to Windows SAPI if piper-tts isn't installed
    or no trained voice is present.
    """

    def __init__(self) -> None:
        from piper import PiperVoice  # piper-tts package

        self._piper = PiperVoice
        self._models = {}
        onnx_files = sorted(VOICES_DIR.glob("*.onnx")) if VOICES_DIR.is_dir() else []
        if not onnx_files:
            raise RuntimeError(f"No trained voices found in {VOICES_DIR}")

        for onnx_path in onnx_files:
            cfg_path = onnx_path.with_suffix(".onnx.json")
            if not cfg_path.exists():
                continue
            try:
                self._models[onnx_path.stem] = self._piper.load(str(onnx_path))
            except Exception:
                continue

        if not self._models:
            raise RuntimeError(f"No loadable .onnx/.onnx.json pairs in {VOICES_DIR}")

        self._voice_name, self._voice = next(iter(self._models.items()))

    @property
    def voice_name(self) -> str:
        return self._voice_name

    def synthesize(self, text: str) -> Audio:
        if not text:
            return SAMPLE_RATE, np.zeros(0, dtype=np.float32)

        import io
        import wave as _wave

        buf = io.BytesIO()
        with _wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self._voice.config.sample_rate)
            self._voice.synthesize(text, wf)

        pcm = np.frombuffer(buf.getvalue()[44:], dtype=np.int16).astype(np.float32)
        pcm /= 32768.0
        return self._voice.config.sample_rate, pcm.astype(np.float32)


class AutoTts(TtsEngine):
    """Prefers a trained Piper voice when available, else Windows SAPI."""

    def __init__(self) -> None:
        self._piper: TtsEngine | None = None
        self._fallback: TtsEngine | None = None
        try:
            self._piper = PiperTts()
        except Exception:
            self._piper = None
        self.mode = "piper" if self._piper else "sapi"

    @property
    def voice_name(self) -> str:
        if self._piper is not None:
            return self._piper.voice_name
        return "Windows SAPI (default)"

    def synthesize(self, text: str) -> Audio:
        if self._piper is not None:
            try:
                return self._piper.synthesize(text)
            except Exception:
                # Piper failed on this phrase — remember the failure and fall back
                self._fallback = self._fallback or OfflineTts()
                self._piper = None
                self.mode = "sapi-fallback"
        if self._fallback is None:
            self._fallback = OfflineTts()
        return self._fallback.synthesize(text)

    def warmup(self) -> None:
        if self._piper is not None:
            self._piper.warmup()


def make_engine(engine_name: str | None = None) -> TtsEngine:
    """Factory picking the TTS engine by name or config default.

    ``"auto"`` uses your trained Piper voice when one is present in
    ``server/voices/`` and silently falls back to Windows SAPI otherwise.
    """
    name = (engine_name or "auto").lower()
    if name == "auto":
        return AutoTts()
    if name == "piper":
        return PiperTts()
    if name == "offline":
        return OfflineTts()
    if name == "cloud":
        return CloudTts()
    raise ValueError(f"Unknown TTS engine: {name}")
