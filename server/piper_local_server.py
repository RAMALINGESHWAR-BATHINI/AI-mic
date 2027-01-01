"""My AI Mic — local Piper voice server with WebSocket bridge for extension.

Serves your trained voices (my_custom_voice.onnx) fully offline on CPU.
Place .onnx + matching .onnx.json files into server/voices/, then:

    pip install -r requirements.txt
    python piper_local_server.py

Endpoints (bound to localhost only):
    GET /voices                 -> {"voices": ["my_custom_voice", ...]}
    GET /tts?voice=<name>&text=<text>  -> 16-bit PCM WAV audio
    WS  /ws                     -> WebSocket bridge for extension <-> desktop bar
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import struct
import threading
from pathlib import Path
from typing import Callable, Optional

import numpy as np
from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from piper_tts import PiperVoice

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

# WebSocket bridge for extension <-> desktop bar communication
class WSBridge:
    def __init__(self):
        self.extension_ws: Optional[WebSocket] = None
        self.desktop_ws: Optional[WebSocket] = None
        self._lock = asyncio.Lock()

    async def register_extension(self, ws: WebSocket):
        async with self._lock:
            self.extension_ws = ws
            log.info("Extension connected to bridge")

    async def register_desktop(self, ws: WebSocket):
        async with self._lock:
            self.desktop_ws = ws
            log.info("Desktop bar connected to bridge")

    async def unregister_extension(self, ws: WebSocket):
        async with self._lock:
            if self.extension_ws is ws:
                self.extension_ws = None
                log.info("Extension disconnected from bridge")

    async def unregister_desktop(self, ws: WebSocket):
        async with self._lock:
            if self.desktop_ws is ws:
                self.desktop_ws = None
                log.info("Desktop bar disconnected from bridge")

    async def forward_to_extension(self, msg: dict):
        async with self._lock:
            if self.extension_ws:
                try:
                    await self.extension_ws.send_json(msg)
                except Exception as e:
                    log.warning("Failed to forward to extension: %s", e)

    async def forward_to_desktop(self, msg: dict):
        async with self._lock:
            if self.desktop_ws:
                try:
                    await self.desktop_ws.send_json(msg)
                except Exception as e:
                    log.warning("Failed to forward to desktop: %s", e)


ws_bridge = WSBridge()


def scan_voices() -> dict[str, PiperVoice]:
    """Load any new .onnx/.onnx.json pairs found in voices/ (incremental scan)."""
    with _lock:
        if VOICES_DIR.is_dir():
            for onnx in sorted(VOICES_DIR.glob("*.onnx")):
                name = onnx.stem
                # Skip already loaded voices
                if name in _voices:
                    continue
                cfg = onnx.with_suffix(".onnx.json")
                if not cfg.exists():
                    log.warning("skipping %s — no matching .onnx.json", onnx.name)
                    continue
                try:
                    _voices[name] = PiperVoice.load(str(onnx))
                    log.info("loaded voice: %s", name)
                except Exception:
                    log.exception("failed to load voice %s", onnx.name)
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


@app.get("/health")
def health():
    return {"status": "ok", "voices_loaded": len(_voices)}


@app.get("/voices")
def list_voices():
    # Auto-rescan to pick up any newly added model files
    scan_voices()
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
        for chunk in pv.synthesize(text):
            if hasattr(chunk, 'audio_int16_array'):
                chunks.append(chunk.audio_int16_array.astype(np.float32) / 32767.0)
            elif hasattr(chunk, 'audio_float_array'):
                chunks.append(chunk.audio_float_array)
            else:
                # fallback for raw bytes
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


@app.post("/upload-model")
async def upload_model(files: list[UploadFile] = File(...)):
    """Upload trained model files (.onnx + .onnx.json) to voices directory."""
    onnx_files = [f for f in files if f.filename.endswith(".onnx")]
    json_files = [f for f in files if f.filename.endswith(".onnx.json") or f.filename.endswith(".json")]

    if not onnx_files or not json_files:
        return {"detail": "Need both .onnx and .onnx.json files"}

    saved = []
    for f in files:
        dest = VOICES_DIR / f.filename
        content = await f.read()
        dest.write_bytes(content)
        saved.append(f.filename)
        log.info("Saved model file: %s", dest)

    # Rescan voices
    scan_voices()

    return {"message": f"Model uploaded: {', '.join(saved)}", "voices": sorted(_voices.keys())}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    """WebSocket bridge: extension <-> desktop bar.

    Message types:
    - {"type": "register", "role": "extension"}  -> extension identifies itself
    - {"type": "register", "role": "desktop"}    -> desktop bar identifies itself
    - {"type": "speak", "text": "...", "voice": "..."}  -> speak text
    - {"type": "floor", "phrase": "..."}         -> floor phrase
    - {"type": "chip", "text": "..."}            -> quick reply chip
    - {"type": "mute", "enabled": true/false}    -> mute toggle
    """
    await ws.accept()
    role = None

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type")

            if msg_type == "register":
                role = data.get("role")
                if role == "extension":
                    await ws_bridge.register_extension(ws)
                elif role == "desktop":
                    await ws_bridge.register_desktop(ws)
                else:
                    await ws.send_json({"type": "error", "message": "Invalid role"})
                    await ws.close()
                    return
                log.info("WS client registered as %s", role)

            elif msg_type == "speak":
                # Forward speak request to the other side
                if role == "desktop":
                    await ws_bridge.forward_to_extension(data)
                else:
                    await ws_bridge.forward_to_desktop(data)

            elif msg_type == "floor":
                if role == "desktop":
                    await ws_bridge.forward_to_extension(data)
                else:
                    await ws_bridge.forward_to_desktop(data)

            elif msg_type == "chip":
                if role == "desktop":
                    await ws_bridge.forward_to_extension(data)
                else:
                    await ws_bridge.forward_to_desktop(data)

            elif msg_type == "mute":
                if role == "desktop":
                    await ws_bridge.forward_to_extension(data)
                else:
                    await ws_bridge.forward_to_desktop(data)

    except WebSocketDisconnect:
        if role == "extension":
            await ws_bridge.unregister_extension(ws)
        elif role == "desktop":
            await ws_bridge.unregister_desktop(ws)
    except Exception as e:
        log.exception("WS error: %s", e)
        if role == "extension":
            await ws_bridge.unregister_extension(ws)
        elif role == "desktop":
            await ws_bridge.unregister_desktop(ws)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=5000, log_level="info")
