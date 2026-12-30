"""My AI Mic — local Piper voice server.

Serves your trained voices (my_custom_voice.onnx) fully offline on CPU.
Place .onnx + matching .onnx.json files into server/voices/, then:

    pip install -r requirements.txt
    python piper_local_server.py

Endpoints (bound to localhost only):
    GET /voices                 -> {"voices": ["my_custom_voice", ...]}
    GET /tts?voice=<name>&text=<text>  -> 16-bit PCM WAV audio
"""
from __future__ import annotations

import io
import logging
import struct
import threading
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from piper import PiperVoice

VOICES_DIR = Path(__file__).resolve().parent / "voices"
SAMPLE_RATE = 22050

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("my-ai-mic-server")

app = FastAPI(title="My AI Mic Local Voice Server")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_voices: dict[str, PiperVoice] = {}
_lock = threading.Lock()


def scan_voices() -> dict[str, PiperVoice]:
    """(Re)load every .onnx/.onnx.json pair found in voices/."""
    with _lock:
        loaded: dict[str, PiperVoice] = {}
        if VOICES_DIR.is_dir():
            for onnx in sorted(VOICES_DIR.glob("*.onnx")):
                cfg = onnx.with_suffix(".onnx.json")
                if not cfg.exists():
                    log.warning("skipping %s — no matching .onnx.json", onnx.name)
                    continue
                name = onnx.stem
                try:
                    loaded[name] = PiperVoice.load(str(onnx))
                    log.info("loaded voice: %s", name)
                except Exception:
                    log.exception("failed to load voice %s", onnx.name)
        _voices.clear()
        _voices.update(loaded)
    return _voices


def wav_bytes(pcm: np.ndarray, sample_rate: int) -> bytes:
    """Wrap float32 mono samples into a 16-bit PCM WAV file."""
    pcm16 = np.clip(pcm, -1.0, 1.0)
    pcm16 = (pcm16 * 32767.0).astype("<i2")
    buf = io.BytesIO()
    n = pcm16.size
    data_bytes = n * 2
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_bytes))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    buf.write(struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_bytes))
    buf.write(pcm16.tobytes())
    return buf.getvalue()


@app.on_event("startup")
def _startup() -> None:
    VOICES_DIR.mkdir(exist_ok=True)
    found = scan_voices()
    if not found:
        log.warning(
            "no voices loaded yet — drop your trained my_custom_voice.onnx + "
            "my_custom_voice.onnx.json into %s and restart",
            VOICES_DIR,
        )


@app.get("/voices")
def list_voices():
    return {"voices": sorted(_voices.keys())}


@app.get("/tts")
def tts(voice: str, text: str):
    name = voice.strip()
    pv = _voices.get(name)
    if pv is None:
        # maybe a new file was dropped in without a restart
        scan_voices()
        pv = _voices.get(name)
    if pv is None:
        raise HTTPException(status_code=404, detail=f"voice not found: {name}")
    if not text.strip():
        raise HTTPException(status_code=400, detail="empty text")

    chunks: list[np.ndarray] = []
    try:
        for chunk in pv.synthesize_stream_raw(text):
            arr = np.frombuffer(chunk, dtype=np.int16).astype(np.float32) / 32767.0
            chunks.append(arr)
    except Exception:
        log.exception("synthesis failed for voice=%s", name)
        raise HTTPException(status_code=500, detail="synthesis failed")
    pcm = np.concatenate(chunks) if chunks else np.zeros(1, dtype=np.float32)
    sample_rate = SAMPLE_RATE
    try:
        sample_rate = pv.config.sample_rate
    except AttributeError:
        pass
    return Response(content=wav_bytes(pcm, sample_rate), media_type="audio/wav")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=5000, log_level="info")
