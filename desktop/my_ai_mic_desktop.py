"""My AI Mic Desktop — Floating AAC bar with WDA_EXCLUDEFROMCAPTURE (Full-Screen Share Invisibility).

This standalone desktop app runs a Tkinter floating bar that stays visible to the user
but is 100% invisible to screen sharing/capture (Google Meet, Zoom, Teams, Discord, OBS)
when the "🛡️ Screen-Share Stealth" toggle is ON.

On Windows: uses ctypes.windll.user32.SetWindowDisplayAffinity(hwnd, 0x00000011)
(WDA_EXCLUDEFROMCAPTURE) to exclude the window from all capture/screenshot/streaming.

Usage:
    python desktop/my_ai_mic_desktop.py

The bar connects to the local Piper voice server (127.0.0.1:5000) for trained voices.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

import websockets

# ---------------------------------------------------------------------------
# Windows WDA_EXCLUDEFROMCAPTURE constant
# ---------------------------------------------------------------------------
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# Try to load SetWindowDisplayAffinity from user32.dll
try:
    _user32 = ctypes.windll.user32
    _SetWindowDisplayAffinity = _user32.SetWindowDisplayAffinity
    _SetWindowDisplayAffinity.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _SetWindowDisplayAffinity.restype = ctypes.c_bool
    HAS_WDA = True
except (AttributeError, OSError):
    HAS_WDA = False

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("my-ai-mic-desktop")

# ---------------------------------------------------------------------------
# Theme constants (match bar.py)
# ---------------------------------------------------------------------------
BG = "#0b0b0b"
PANEL = "#141414"
ACCENT = "#00ff41"
ACCENT_DIM = "#008a23"
TEXT = "#e0e0e0"
WARN = "#ff3b30"
WARN_DIM = "#8a1f1f"
LANG_BG = "#1a1a1a"

# ---------------------------------------------------------------------------
# TTS client (calls local Piper server HTTP /tts endpoint)
# ---------------------------------------------------------------------------
import urllib.request
import urllib.parse

PIPER_URL = "http://127.0.0.1:5000"

def tts_synthesize(text: str, voice: str = "default", lang: str = "en") -> bytes:
    """Call Piper local server /tts endpoint, return WAV bytes."""
    params = urllib.parse.urlencode({"voice": voice, "text": text})
    url = f"{PIPER_URL}/tts?{params}"
    try:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.read()
    except Exception as e:
        log.exception("TTS failed")
        raise

def tts_list_voices() -> list[str]:
    """Fetch available voices from Piper server."""
    try:
        with urllib.request.urlopen(f"{PIPER_URL}/voices", timeout=5) as resp:
            data = json.loads(resp.read().decode())
            return data.get("voices", [])
    except Exception:
        return []

# ---------------------------------------------------------------------------
# Audio playback (simple sounddevice playback)
# ---------------------------------------------------------------------------
try:
    import sounddevice as sd
    import numpy as np
    import struct
    import io
    HAS_SOUNDDEVICE = True
except ImportError:
    HAS_SOUNDDEVICE = False

def play_wav_bytes(wav_bytes: bytes) -> None:
    """Play WAV bytes via sounddevice."""
    if not HAS_SOUNDDEVICE:
        log.warning("sounddevice not installed; skipping playback")
        return
    # Parse WAV header
    buf = io.BytesIO(wav_bytes)
    riff = buf.read(4)
    if riff != b"RIFF":
        raise ValueError("Not a WAV file")
    buf.read(4)  # size
    wave = buf.read(4)
    if wave != b"WAVE":
        raise ValueError("Not a WAV file")
    fmt = buf.read(4)
    if fmt != b"fmt ":
        raise ValueError("Missing fmt chunk")
    fmt_size = struct.unpack("<I", buf.read(4))[0]
    fmt_data = buf.read(fmt_size)
    audio_fmt, channels, sample_rate, byte_rate, block_align, bits_per_sample = struct.unpack("<HHIIHH", fmt_data[:16])
    # Find data chunk
    while True:
        chunk_id = buf.read(4)
        if not chunk_id:
            break
        chunk_size = struct.unpack("<I", buf.read(4))[0]
        if chunk_id == b"data":
            data = buf.read(chunk_size)
            break
        buf.read(chunk_size)
    else:
        raise ValueError("No data chunk found")
    # Convert to float32
    if bits_per_sample == 16:
        arr = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32767.0
    elif bits_per_sample == 32:
        arr = np.frombuffer(data, dtype=np.float32)
    else:
        raise ValueError(f"Unsupported bit depth: {bits_per_sample}")
    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    sd.play(arr, sample_rate)
    sd.wait()

# ---------------------------------------------------------------------------
# WebSocket client for extension bridge
# ---------------------------------------------------------------------------
class ExtensionBridge:
    """WebSocket client that connects to the local server's /ws endpoint
    and forwards typed text, chips, hotkeys from the native bar to the extension.
    """

    def __init__(self, on_message: Callable[[dict], None]) -> None:
        self.on_message = on_message
        self.ws: Optional[websockets.WebSocketClientProtocol] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._run_loop, name="ws-bridge", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._loop and self.ws:
            asyncio.run_coroutine_threadsafe(self.ws.close(), self._loop)
        if self._thread:
            self._thread.join(timeout=2)

    def send(self, msg: dict) -> None:
        if self._loop and self.ws:
            asyncio.run_coroutine_threadsafe(self.ws.send(json.dumps(msg)), self._loop)

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._connect())
        self._loop.run_forever()

    async def _connect(self) -> None:
        uri = "ws://127.0.0.1:5000/ws"
        while not self._stop.is_set():
            try:
                log.info("Connecting to extension bridge at %s", uri)
                async with websockets.connect(uri) as ws:
                    self.ws = ws
                    log.info("Extension bridge connected")
                    async for msg in ws:
                        try:
                            data = json.loads(msg)
                            self.on_message(data)
                        except Exception:
                            log.exception("Failed to parse WS message")
            except Exception as e:
                if not self._stop.is_set():
                    log.warning("WS connection lost: %s; retrying in 3s", e)
                    await asyncio.sleep(3)

# ---------------------------------------------------------------------------
# Floating AAC Bar with Stealth Toggle
# ---------------------------------------------------------------------------
class StealthAacBar:
    """Tkinter floating bar with WDA_EXCLUDEFROMCAPTURE support."""

    def __init__(self) -> None:
        self.muted = False
        self.stealth_on = False
        self.selected_voice = "default"
        self.current_lang = "en"

        self._root = tk.Tk()
        self._root.title("My AI Mic — Desktop")
        self._root.configure(bg=BG)
        self._root.attributes("-topmost", True)
        self._root.overrideredirect(True)
        self._root.resizable(False, False)

        self._preloaded_text = ""
        self._preloaded_audio = None
        self._debounce_after: Optional[str] = None

        self._build_ui()
        self._bind_keys()

        # WebSocket bridge to extension
        self.bridge = ExtensionBridge(self._on_bridge_message)
        self.bridge.start()

        # Apply stealth if enabled on startup (persisted)
        if self.stealth_on and HAS_WDA:
            self._apply_stealth(True)

    def _build_ui(self) -> None:
        pad = 12
        container = tk.Frame(self._root, bg=PANEL, highlightthickness=2,
                             highlightcolor=ACCENT, highlightbackground=ACCENT)
        container.pack(padx=pad, pady=pad)

        # Header with title + stealth toggle
        header = tk.Frame(container, bg=PANEL)
        header.pack(fill="x", pady=(0, 8))

        title = tk.Label(header, text="MY AI MIC DESKTOP", bg=PANEL, fg=ACCENT,
                         font=("Segoe UI", 10, "bold"))
        title.pack(side="left")

        # Stealth toggle button
        self.stealth_btn = tk.Button(header, text="🛡️ Screen-Share Stealth: OFF",
                                     bg=PANEL, fg=WARN, activebackground="#2a2a2a",
                                     activeforeground=WARN, borderwidth=1,
                                     font=("Segoe UI", 9, "bold"), padx=10, pady=4,
                                     command=self._toggle_stealth)
        self.stealth_btn.pack(side="right")

        # Text input
        self._text = tk.Text(container, height=4, width=42, wrap="word",
                             bg=BG, fg=TEXT, insertbackground=ACCENT,
                             selectbackground=ACCENT, selectforeground=BG,
                             font=("Segoe UI", 12), padx=8, pady=8,
                             highlightthickness=1, highlightbackground="#333333",
                             highlightcolor=ACCENT, borderwidth=0)
        self._text.pack(pady=(0, 10))
        self._text.bind("<KeyRelease>", self._on_key)

        # Speak / Clear row
        row = tk.Frame(container, bg=PANEL)
        row.pack(pady=(0, 10))
        self._speak_btn = tk.Button(row, text="Speak (Ctrl+Enter)",
                                    bg=ACCENT, fg=BG, activebackground=ACCENT_DIM,
                                    activeforeground=BG, borderwidth=0,
                                    font=("Segoe UI", 11, "bold"), padx=18, pady=6,
                                    command=self.speak_typed)
        self._speak_btn.pack(side="left", padx=(0, 8))
        self._clear_btn = tk.Button(row, text="Clear",
                                    bg=PANEL, fg=TEXT, activebackground="#333333",
                                    activeforeground=TEXT, borderwidth=1,
                                    font=("Segoe UI", 10), padx=12, pady=6,
                                    command=self.clear_text)
        self._clear_btn.pack(side="left")

        # Floor controls
        fl = tk.Frame(container, bg=PANEL)
        fl.pack(pady=(0, 10))
        tk.Label(fl, text="Floor", bg=PANEL, fg="#888888",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        floor_row = tk.Frame(fl, bg=PANEL)
        floor_row.pack(pady=(4, 0))
        self._floor_btn("Typing...", "Typing… please wait.", ACCENT, floor_row)
        self._floor_btn("Mistake / Retry", "Sorry, wrong word — one second.", WARN, floor_row)
        self._floor_btn("Yes", "Yes.", ACCENT, floor_row)
        self._floor_btn("No", "No.", ACCENT, floor_row)
        self._mute_btn = self._floor_btn("Mute / Disarm", "", WARN, floor_row, toggle=True)

        # Quick replies
        ch = tk.Frame(container, bg=PANEL)
        ch.pack(pady=(0, 10))
        tk.Label(ch, text="Quick replies", bg=PANEL, fg="#888888",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self._chips_row = tk.Frame(ch, bg=PANEL)
        self._chips_row.pack(pady=(4, 0))
        self._chip_widgets: list = []
        self._add_chip("Sounds good to me.")
        self._add_chip("Can you repeat that?")
        self._add_chip("Give me a moment to reply.")

        # Bottom: language + voice select + status
        bot = tk.Frame(container, bg=PANEL)
        bot.pack(pady=(6, 0))

        self._lang_var = tk.StringVar(value="English")
        lang = tk.OptionMenu(bot, self._lang_var, "English", "Telugu", "Hindi",
                             command=self._on_language)
        lang.configure(bg=LANG_BG, fg=TEXT, activebackground="#333333",
                       activeforeground=TEXT, borderwidth=0, highlightthickness=0,
                       font=("Segoe UI", 10))
        lang["menu"].configure(bg=LANG_BG, fg=TEXT, font=("Segoe UI", 10))
        lang.pack(side="left")

        self._voice_var = tk.StringVar(value="default")
        self._voice_menu = tk.OptionMenu(bot, self._voice_var, "default")
        self._voice_menu.configure(bg=LANG_BG, fg=TEXT, activebackground="#333333",
                                   activeforeground=TEXT, borderwidth=0, highlightthickness=0,
                                   font=("Segoe UI", 10))
        self._voice_menu["menu"].configure(bg=LANG_BG, fg=TEXT, font=("Segoe UI", 10))
        self._voice_menu.pack(side="left", padx=(8, 0))

        self._refresh_btn = tk.Button(bot, text="↻", bg=PANEL, fg=ACCENT,
                                       activebackground="#2a2a2a", activeforeground=ACCENT,
                                       borderwidth=1, font=("Segoe UI", 10), padx=8, pady=2,
                                       command=self._refresh_voices)
        self._refresh_btn.pack(side="left", padx=(4, 0))

        self._status = tk.Label(bot, text="Ready  •  Offline TTS", bg=PANEL,
                                fg=ACCENT, font=("Segoe UI", 9))
        self._status.pack(side="left", padx=(10, 0))

        # Drag support
        self._root.bind("<Button-1>", self._start_drag)
        self._root.bind("<B1-Motion>", self._on_drag)

        # Initial voice list load
        self._refresh_voices()

    def _floor_btn(self, text, phrase, color, parent, toggle=False):
        btn = tk.Button(parent, text=text, bg=PANEL, fg=color,
                        activebackground="#2a2a2a", activeforeground=color,
                        borderwidth=1, font=("Segoe UI", 10, "bold"), padx=10, pady=5,
                        command=lambda: self._floor_action(phrase, btn, toggle))
        btn.pack(side="left", padx=4)
        return btn

    def _add_chip(self, text: str) -> None:
        btn = tk.Button(self._chips_row, text=text, bg=PANEL, fg=ACCENT,
                        activebackground="#2a2a2a", activeforeground=ACCENT,
                        borderwidth=1, font=("Segoe UI", 10), padx=10, pady=5,
                        command=lambda: self._speak_chip(text))
        btn.pack(side="left", padx=4, pady=2)
        self._chip_widgets.append(btn)

    def _on_key(self, event=None) -> None:
        if self._debounce_after:
            self._root.after_cancel(self._debounce_after)
        self._debounce_after = self._root.after(300, self._preload)

    def _preload(self) -> None:
        self._debounce_after = None
        text = self._text.get("1.0", "end-1c").strip()
        if not text:
            self._preloaded_text = ""
            self._preloaded_audio = None
            self._set_status("Ready  •  Offline TTS")
            return
        if text == self._preloaded_text:
            return
        threading.Thread(target=self._synthesize_preload, args=(text,), daemon=True).start()

    def _synthesize_preload(self, text: str) -> None:
        try:
            wav = tts_synthesize(text, voice=self.selected_voice, lang=self.current_lang)
        except Exception as exc:
            self._root.after(0, lambda exc=exc: self._set_status(f"TTS error: {exc}"))
            return
        self._preloaded_text = text
        self._preloaded_audio = wav
        self._root.after(0, lambda: self._set_status(f"Pre-loaded  •  {len(text)} chars"))

    def speak_typed(self) -> None:
        if self.muted:
            self._set_status("Muted — unmute first")
            return
        if not self._preloaded_audio or not self._preloaded_text:
            self._set_status("Nothing pre-loaded")
            return

        # Also send to extension bridge if connected
        self.bridge.send({"type": "speak", "text": self._preloaded_text, "voice": self.selected_voice})

        threading.Thread(target=lambda: play_wav_bytes(self._preloaded_audio), daemon=True).start()
        self._set_status("Speaking typed text…")

    def clear_text(self) -> None:
        self._text.delete("1.0", "end")
        self._preloaded_text = ""
        self._preloaded_audio = None
        self._set_status("Cleared")

    def _floor_action(self, phrase: str, btn, toggle: bool) -> None:
        if self.muted and not toggle:
            self._set_status("Muted — unmute first")
            return
        if toggle:
            self.muted = not self.muted
            btn.configure(fg=(WARN_DIM if self.muted else WARN),
                          text=("Unmute" if self.muted else "Mute / Disarm"))
            self._set_status("Muted — all speech blocked" if self.muted else "Unmuted")
            return
        # Send to extension bridge too
        self.bridge.send({"type": "floor", "phrase": phrase})
        threading.Thread(target=lambda: play_wav_bytes(tts_synthesize(phrase, self.selected_voice, self.current_lang)), daemon=True).start()
        self._set_status(f"Floor: {phrase}")

    def _speak_chip(self, reply: str) -> None:
        if self.muted:
            return
        self.bridge.send({"type": "chip", "text": reply})
        threading.Thread(target=lambda: play_wav_bytes(tts_synthesize(reply, self.selected_voice, self.current_lang)), daemon=True).start()
        self._set_status(f"Reply: {reply}")

    def _on_language(self, lang: str) -> None:
        lang_map = {"English": "en", "Telugu": "te", "Hindi": "hi"}
        self.current_lang = lang_map.get(lang, "en")
        self._set_status(f"Language: {lang}  •  Offline TTS")

    def _bind_keys(self) -> None:
        self._root.bind_all("<Control-Return>", lambda e: self.speak_typed())
        self._root.bind_all("<F8>", lambda e: self._floor_action("Typing… please wait.", None, False))
        self._root.bind_all("<F9>", lambda e: self._floor_action("Sorry, wrong word — one second.", None, False))
        self._root.bind_all("<F10>", lambda e: self._floor_action("Yes.", None, False))
        self._root.bind_all("<F11>", lambda e: self._floor_action("No.", None, False))
        self._root.bind_all("<F12>", lambda e: self._floor_action("", self._mute_btn, True))

    def _set_status(self, text: str) -> None:
        self._status.configure(text=text)

    def _start_drag(self, event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event) -> None:
        x = self._root.winfo_x() + event.x - self._drag_x
        y = self._root.winfo_y() + event.y - self._drag_y
        self._root.geometry(f"+{x}+{y}")

    def _refresh_voices(self) -> None:
        """Fetch voices from Piper server and update dropdown."""
        def worker():
            voices = tts_list_voices()
            self._root.after(0, lambda: self._update_voice_menu(voices))
        threading.Thread(target=worker, daemon=True).start()

    def _update_voice_menu(self, voices: list[str]) -> None:
        menu = self._voice_menu["menu"]
        menu.delete(0, "end")
        for v in ["default"] + voices:
            menu.add_command(label=v, command=lambda val=v: self._voice_var.set(val))
        # Keep current selection if still valid
        if self.selected_voice not in ["default"] + voices:
            self._voice_var.set("default")
            self.selected_voice = "default"
        else:
            self._voice_var.set(self.selected_voice)

    def _on_voice_change(self, *args) -> None:
        self.selected_voice = self._voice_var.get()
        self._set_status(f"Voice: {self.selected_voice}")

    def _toggle_stealth(self) -> None:
        """Toggle WDA_EXCLUDEFROMCAPTURE on/off."""
        if not HAS_WDA:
            self._set_status("Stealth not supported on this OS")
            return

        self.stealth_on = not self.stealth_on
        self._apply_stealth(self.stealth_on)

        if self.stealth_on:
            self.stealth_btn.configure(text="🛡️ Screen-Share Stealth: ON", fg=ACCENT)
            self._set_status("🛡️ Screen-Share Stealth ENABLED — invisible to Meet/Zoom/Teams/Discord/OBS")
        else:
            self.stealth_btn.configure(text="🛡️ Screen-Share Stealth: OFF", fg=WARN)
            self._set_status("Screen-Share Stealth disabled")

    def _apply_stealth(self, enable: bool) -> None:
        """Apply or remove WDA_EXCLUDEFROMCAPTURE on the Tkinter window."""
        hwnd = self._root.winfo_id()
        if enable:
            ok = _SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE)
            if not ok:
                err = ctypes.GetLastError()
                log.error("SetWindowDisplayAffinity failed: %s", err)
                self._set_status(f"Stealth failed (err={err})")
            else:
                log.info("WDA_EXCLUDEFROMCAPTURE applied to hwnd=%s", hwnd)
        else:
            ok = _SetWindowDisplayAffinity(hwnd, 0)  # WDA_NONE = 0
            if not ok:
                log.warning("Failed to remove WDA_EXCLUDEFROMCAPTURE")

    def _on_bridge_message(self, msg: dict) -> None:
        """Handle messages from extension via WebSocket."""
        log.info("Bridge received: %s", msg)
        msg_type = msg.get("type")
        if msg_type == "speak":
            text = msg.get("text", "")
            if text:
                self._root.after(0, lambda: self._speak_from_extension(text))
        elif msg_type == "floor":
            phrase = msg.get("phrase", "")
            if phrase:
                self._root.after(0, lambda: self._floor_action(phrase, None, False))
        elif msg_type == "chip":
            text = msg.get("text", "")
            if text:
                self._root.after(0, lambda: self._speak_chip(text))

    def _speak_from_extension(self, text: str) -> None:
        """Speak text received from extension bridge."""
        if self.muted:
            return
        try:
            wav = tts_synthesize(text, voice=self.selected_voice, lang=self.current_lang)
            threading.Thread(target=lambda: play_wav_bytes(wav), daemon=True).start()
            self._set_status(f"From extension: {text[:30]}...")
        except Exception as e:
            self._set_status(f"Extension TTS error: {e}")

    def run(self) -> None:
        self._root.mainloop()

    def destroy(self) -> None:
        self.bridge.stop()
        self._root.destroy()


def main() -> None:
    import sys
    stealth_mode = "--stealth-bar" in sys.argv

    if not HAS_WDA:
        log.warning("WDA_EXCLUDEFROMCAPTURE not available — stealth toggle will be disabled")

    bar = StealthAacBar()
    # If launched with --stealth-bar, enable stealth immediately
    if stealth_mode and HAS_WDA:
        bar.stealth_on = True
        # Apply after window is created
        bar._root.after(100, lambda: bar._apply_stealth(True))
        bar._root.after(150, lambda: bar.stealth_btn.configure(text="🛡️ Screen-Share Stealth: ON", fg=ACCENT))
        bar._root.after(200, lambda: bar._set_status("🛡️ Screen-Share Stealth ENABLED — invisible to Meet/Zoom/Teams/Discord/OBS"))

    try:
        bar.run()
    finally:
        bar.destroy()


if __name__ == "__main__":
    main()