"""Floating AAC bar — the always-on-top high-contrast UI of My AI Mic.

Built with Tkinter (no extra deps). It owns:

* A type-while-preloading box: debounces typing (~300 ms) and pre-renders the
  typed text to PCM in memory so Ctrl+Enter starts speaking immediately.
* Permanent floor-control buttons: Typing..., Mistake/Retry, Yes, No, Mute.
* Live question chips: 2-3 short spoken replies injected when a question lands.
* Language toggle (English / Telugu / Hindi) and a global Mute/Disarm.
* Global hotkeys (Ctrl+Enter to speak, F8-F12 floor controls).

The bar talks to a :class:`Mixer` and a :class:`TtsEngine`; nothing here is
Windows-specific except the hotkey registration, which lives in
:class:`HotkeyManager`.
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from .config import DEBOUNCE_MS, HOTKEYS, SAMPLE_RATE
from .mixer import Mixer, P_FLOOR, P_TYPED_SPEECH, P_REPLY_DRAFT, P_AUTO_REPLY
from .tts import TtsEngine

# High-contrast dark theme for eye-tracking / low-vision users.
BG = "#0b0b0b"
PANEL = "#141414"
ACCENT = "#00ff41"   # high-contrast green
ACCENT_DIM = "#008a23"
TEXT = "#e0e0e0"
WARN = "#ff3b30"
WARN_DIM = "#8a1f1f"
LANG_BG = "#1a1a1a"


class HotkeyManager:
    """Registers global Windows hotkeys and forwards presses as callbacks.

    Runs a dedicated message thread (RegisterHotKey / GetMessage) so hotkeys
    fire even when the Tkinter window doesn't have focus — essential for use
    inside Meet / Zoom / WhatsApp Desktop.
    """

    def __init__(self) -> None:
        import win32api
        import win32con
        import win32gui

        self._win32api = win32api
        self._win32con = win32con
        self._win32gui = win32gui
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._next_id = 1
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._hwnd = None
        self._pending: list = []

    def register(self, modifiers: int, vk: int, callback: Callable[[], None]) -> int:
        hid = self._next_id
        self._next_id += 1
        self._callbacks[hid] = callback
        fs = 0
        if modifiers & 1:
            fs |= self._win32con.MOD_ALT
        if modifiers & 2:
            fs |= self._win32con.MOD_CONTROL
        if modifiers & 4:
            fs |= self._win32con.MOD_SHIFT
        if modifiers & 8:
            fs |= self._win32con.MOD_WIN
        self._pending.append((hid, fs, vk, callback))
        return hid

    def start(self) -> None:
        import win32con
        import win32gui

        self._win32con = win32con
        self._win32gui = win32gui

        # Message-only window to receive hotkey notifications.
        self._hwnd = self._win32gui.CreateWindow(
            "STATIC", "AiMicHotkeyWnd", 0, 0, 0, 0, 0, 0, 0, 0, None
        )
        self._win32gui.SetWindowLong(
            self._hwnd, self._win32con.GWL_WNDPROC, self._wnd_proc
        )

        for hid, fs, vk, _ in self._pending:
            try:
                self._win32gui.RegisterHotKey(self._hwnd, hid, fs, vk)
            except self._win32api.error:
                pass  # hotkey already in use; silently skip
        self._pending.clear()

        self._stop.clear()
        self._thread = threading.Thread(target=self._pump, name="ai-mic-hotkeys", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._hwnd:
            self._win32gui.PostMessage(self._hwnd, self._win32con.WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=2)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == self._win32con.WM_HOTKEY:
            cb = self._callbacks.get(wparam)
            if cb:
                try:
                    cb()
                except Exception:
                    pass
            return 0
        return self._win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    def _pump(self) -> None:
        import pythoncom

        pythoncom.CoInitialize()
        try:
            while not self._stop.is_set():
                try:
                    msg = self._win32gui.GetMessage(None, 0, 0)
                except self._win32api.error:
                    break
                if msg is None:
                    break
                self._win32gui.TranslateMessage(msg)
                self._win32gui.DispatchMessage(msg)
        finally:
            pythoncom.CoUninitialize()


class AacBar:
    """The floating AAC bar window."""

    def __init__(
        self,
        tts: TtsEngine,
        mixer: Mixer,
        on_mute_changed: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self.tts = tts
        self.mixer = mixer
        self.on_mute_changed = on_mute_changed
        self.muted = False

        self._root = tk.Tk()
        self._root.title("My AI Mic")
        self._root.configure(bg=BG)
        self._root.attributes("-topmost", True)
        self._root.overrideredirect(True)  # borderless, always on top
        self._root.resizable(False, False)

        self._preloaded_text = ""
        self._preloaded_audio = None
        self._debounce_after: Optional[str] = None
        self._last_spoken: Optional[str] = None

        self._build_ui()
        self._bind_keys()
        self.hotkeys = HotkeyManager()
        self._register_hotkeys()

    def _build_ui(self) -> None:
        pad = 12
        container = tk.Frame(self._root, bg=PANEL, highlightthickness=2,
                             highlightcolor=ACCENT, highlightbackground=ACCENT)
        container.pack(padx=pad, pady=pad)

        title = tk.Label(container, text="MY AI MIC", bg=PANEL, fg=ACCENT,
                         font=("Segoe UI", 10, "bold"))
        title.pack(anchor="w", pady=(0, 8))

        self._text = tk.Text(container, height=4, width=42, wrap="word",
                             bg=BG, fg=TEXT, insertbackground=ACCENT,
                             selectbackground=ACCENT, selectforeground=BG,
                             font=("Segoe UI", 12), padx=8, pady=8,
                             highlightthickness=1, highlightbackground="#333333",
                             highlightcolor=ACCENT, borderwidth=0)
        self._text.pack(pady=(0, 10))
        self._text.bind("<KeyRelease>", self._on_key)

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

        fl = tk.Frame(container, bg=PANEL)
        fl.pack(pady=(0, 10))
        tk.Label(fl, text="Floor", bg=PANEL, fg="#888888",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        floor_row = tk.Frame(fl, bg=PANEL)
        floor_row.pack(pady=(4, 0))
        self._floor_btn("Typing...",  P_FLOOR, "Typing… please wait.", ACCENT, floor_row)
        self._floor_btn("Mistake / Retry", P_FLOOR, "Sorry, wrong word — one second.", WARN, floor_row)
        self._floor_btn("Yes", P_FLOOR, "Yes.", ACCENT, floor_row)
        self._floor_btn("No", P_FLOOR, "No.", ACCENT, floor_row)
        self._mute_btn = self._floor_btn("Mute / Disarm", P_FLOOR, "", WARN, floor_row, toggle=True)

        ch = tk.Frame(container, bg=PANEL)
        ch.pack(pady=(0, 10))
        tk.Label(ch, text="Quick replies", bg=PANEL, fg="#888888",
                 font=("Segoe UI", 9, "bold")).pack(anchor="w")
        self._chips_row = tk.Frame(ch, bg=PANEL)
        self._chips_row.pack(pady=(4, 0))
        self._chip_widgets: list = []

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
        self._status = tk.Label(bot, text="Ready  •  Offline TTS", bg=PANEL,
                                fg=ACCENT, font=("Segoe UI", 9))
        self._status.pack(side="left", padx=(10, 0))

        self._root.bind("<Button-1>", self._start_drag)
        self._root.bind("<B1-Motion>", self._on_drag)

    def _floor_btn(self, text, priority, phrase, color, parent, toggle=False):
        btn = tk.Button(parent, text=text, bg=PANEL, fg=color,
                        activebackground="#2a2a2a", activeforeground=color,
                        borderwidth=1, font=("Segoe UI", 10, "bold"), padx=10, pady=5,
                        command=lambda: self._floor_action(priority, phrase, btn, toggle))
        btn.pack(side="left", padx=4)
        return btn

    def _on_key(self, event=None) -> None:
        if self._debounce_after:
            self._root.after_cancel(self._debounce_after)
        self._debounce_after = self._root.after(DEBOUNCE_MS, self._preload)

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
            rate, audio = self.tts.synthesize(text)
        except Exception as exc:
            self._root.after(0, lambda exc=exc: self._set_status(f"TTS error: {exc}"))
            return
        self._preloaded_text = text
        self._preloaded_audio = audio
        self._root.after(0, lambda: self._set_status(f"Pre-loaded  •  {len(text)} chars"))

    def speak_typed(self) -> None:
        if self.muted:
            self._set_status("Muted — unmute first")
            return
        if self._preloaded_audio is None or not self._preloaded_text:
            self._set_status("Nothing pre-loaded")
            return
        self.mixer.enqueue(self._preloaded_audio, priority=P_TYPED_SPEECH,
                           label=self._preloaded_text)
        self._last_spoken = self._preloaded_text
        self._set_status("Speaking typed text…")

    def clear_text(self) -> None:
        self._text.delete("1.0", "end")
        self._preloaded_text = ""
        self._preloaded_audio = None
        self._set_status("Cleared")

    def _floor_action(self, priority, phrase, btn, toggle) -> None:
        if self.muted and not toggle:
            self._set_status("Muted — unmute first")
            return
        if toggle:
            self.muted = not self.muted
            btn.configure(fg=(WARN_DIM if self.muted else WARN),
                          text=("Unmute" if self.muted else "Mute / Disarm"))
            if self.on_mute_changed:
                self.on_mute_changed(self.muted)
            self._set_status("Muted — all speech blocked" if self.muted else "Unmuted")
            return
        self.mixer.enqueue(self._synth_phrase(phrase), priority=priority, label=phrase,
                           preemptible=True)
        self._set_status(f"Floor: {phrase}")

    def _synth_phrase(self, phrase: str):
        try:
            rate, audio = self.tts.synthesize(phrase)
            return audio
        except Exception:
            import numpy as np
            return np.zeros(int(SAMPLE_RATE * 0.3), dtype=np.float32)

    def set_chips(self, replies: list[str]) -> None:
        """Replace the quick-reply chips (called when a question lands on the call)."""
        for w in self._chip_widgets:
            w.destroy()
        self._chip_widgets.clear()
        for i, reply in enumerate(replies[:3]):
            btn = tk.Button(self._chips_row, text=reply, bg=PANEL, fg=ACCENT,
                            activebackground="#2a2a2a", activeforeground=ACCENT,
                            borderwidth=1, font=("Segoe UI", 10), padx=10, pady=5,
                            command=lambda r=reply: self._speak_chip(r))
            btn.pack(side="left", padx=4, pady=2)
            self._chip_widgets.append(btn)

    def _speak_chip(self, reply: str) -> None:
        if self.muted:
            return
        self.mixer.enqueue(self._synth_phrase(reply), priority=P_REPLY_DRAFT,
                           label=reply)
        self._set_status(f"Reply: {reply}")

    def _on_language(self, lang: str) -> None:
        self._set_status(f"Language: {lang}  •  Offline TTS")

    def _bind_keys(self) -> None:
        self._root.bind_all("<Control-Return>", lambda e: self.speak_typed())
        self._root.bind_all("<F8>", lambda e: self._floor_action(
            P_FLOOR, "Typing… please wait.", None, False))
        self._root.bind_all("<F9>", lambda e: self._floor_action(
            P_FLOOR, "Sorry, wrong word — one second.", None, False))
        self._root.bind_all("<F10>", lambda e: self._floor_action(
            P_FLOOR, "Yes.", None, False))
        self._root.bind_all("<F11>", lambda e: self._floor_action(
            P_FLOOR, "No.", None, False))
        self._root.bind_all("<F12>", lambda e: self._floor_action(
            P_FLOOR, "", self._mute_btn, True))

    def _register_hotkeys(self) -> None:
        def speak() -> None:
            self._root.after(0, self.speak_typed)

        def floor_typing() -> None:
            self._root.after(0, lambda: self._floor_action(
                P_FLOOR, "Typing… please wait.", None, False))

        def floor_mistake() -> None:
            self._root.after(0, lambda: self._floor_action(
                P_FLOOR, "Sorry, wrong word — one second.", None, False))

        def floor_yes() -> None:
            self._root.after(0, lambda: self._floor_action(
                P_FLOOR, "Yes.", None, False))

        def floor_no() -> None:
            self._root.after(0, lambda: self._floor_action(
                P_FLOOR, "No.", None, False))

        def floor_mute() -> None:
            self._root.after(0, lambda: self._floor_action(
                P_FLOOR, "", self._mute_btn, True))

        mods_desc = {
            "speak_typed": speak,
            "typing_floor": floor_typing,
            "mistake": floor_mistake,
            "yes": floor_yes,
            "no": floor_no,
            "mute_all": floor_mute,
        }
        for name, (mods, vk, _desc) in HOTKEYS.items():
            self.hotkeys.register(mods, vk, mods_desc[name])

    def _set_status(self, text: str) -> None:
        self._status.configure(text=text)

    def _start_drag(self, event) -> None:
        self._drag_x = event.x
        self._drag_y = event.y

    def _on_drag(self, event) -> None:
        x = self._root.winfo_x() + event.x - self._drag_x
        y = self._root.winfo_y() + event.y - self._drag_y
        self._root.geometry(f"+{x}+{y}")

    def start_hotkeys(self) -> None:
        self.hotkeys.start()

    def stop_hotkeys(self) -> None:
        self.hotkeys.stop()

    def run(self) -> None:
        self._root.mainloop()

    def destroy(self) -> None:
        self.stop_hotkeys()
        self._root.destroy()
