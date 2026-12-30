"""Priority audio mixer — the core engine of My AI Mic.

A single playback loop feeds the output device in strict priority order so two
voices never collide:

  1. Emergency / floor-control keys ("Hold on, typing", "Mistake", "Mute all")
  2. Pre-rendered typed speech (Ctrl+Enter fires the buffered utterance)
  3. Hotkey-approved reply drafts (2-3 short chips when a question lands)
  4. Optional auto-reply mode (off by default)
  5. Real mic passthrough (lowest; users with partial speech)

Each item carries a priority and an audio buffer. The mixer always plays the
highest-priority pending item to completion before dropping to the next, and a
higher-priority arrival preempts anything lower currently playing.
"""

from __future__ import annotations

import heapq
import threading
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

from .config import (
    SAMPLE_RATE,
    CHANNELS,
    DTYPE,
    P_EMERGENCY,
    P_TYPED,
    P_DRAFT,
    P_AUTO,
    P_PASSTHROUGH,
    DEFAULT_OUTPUT_DEVICE,
)

# Convenience names matching the UI labels.
P_FLOOR = P_EMERGENCY
P_TYPED_SPEECH = P_TYPED
P_REPLY_DRAFT = P_DRAFT
P_AUTO_REPLY = P_AUTO
P_PASSTHRU = P_PASSTHROUGH


class MixerItem:
    """One queued utterance with a priority and PCM buffer."""

    __slots__ = ("priority", "seq", "audio", "label", "preemptible", "done")

    def __init__(
        self,
        priority: int,
        audio: np.ndarray,
        label: str = "",
        preemptible: bool = True,
    ) -> None:
        self.priority = priority
        self.seq = 0
        self.audio = audio.astype(np.float32).reshape(-1)
        self.label = label
        self.preemptible = preemptible
        self.done = False

    def __lt__(self, other: "MixerItem") -> bool:
        if self.priority != other.priority:
            return self.priority > other.priority
        return self.seq < other.seq


class Mixer:
    """Single-loop priority playback engine."""

    def __init__(
        self,
        sample_rate: int = SAMPLE_RATE,
        device: Optional[int] = DEFAULT_OUTPUT_DEVICE,
        on_playing: Optional[Callable[[str], None]] = None,
        on_idle: Optional[Callable[[], None]] = None,
    ) -> None:
        self.sample_rate = sample_rate
        self.device = device
        self.on_playing = on_playing
        self.on_idle = on_idle

        self._heap: list[MixerItem] = []
        self._heap_lock = threading.Lock()
        self._seq_counter = 0
        self._notifier = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._current: Optional[MixerItem] = None
        self._play_pos = 0

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="ai-mic-mixer", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._notifier.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._thread = None

    def enqueue(
        self,
        audio: np.ndarray,
        priority: int = P_TYPED_SPEECH,
        label: str = "",
        preemptible: bool = True,
    ) -> None:
        """Push an utterance onto the priority queue and wake the mixer."""
        item = MixerItem(priority, audio, label=label, preemptible=preemptible)
        with self._heap_lock:
            self._seq_counter += 1
            item.seq = self._seq_counter
            heapq.heappush(self._heap, item)
        self._notifier.set()

    def clear_lower_than(self, priority: int) -> None:
        """Drop queued items below ``priority`` (used by Mistake / Mute all)."""
        with self._heap_lock:
            self._heap = [i for i in self._heap if i.priority >= priority]
            heapq.heapify(self._heap)

    def _run(self) -> None:
        while not self._stop.is_set():
            item = self._pop()
            if item is None:
                self._wait_or_stop()
                continue

            self._current = item
            if self.on_playing:
                try:
                    self.on_playing(item.label)
                except Exception:
                    pass

            self._play_pos = 0
            audio = item.audio
            stream = sd.OutputStream(
                samplerate=self.sample_rate,
                channels=CHANNELS,
                dtype=DTYPE,
                device=self.device,
                blocksize=0,
                latency="low",
            )
            with stream:
                while self._play_pos < len(audio) and not self._stop.is_set():
                    higher = self._peek_higher_than(item.priority)
                    if higher is not None and item.preemptible:
                        break
                    chunk = audio[self._play_pos : self._play_pos + 4096]
                    if len(chunk) == 0:
                        break
                    stream.write(chunk)
                    self._play_pos += len(chunk)

            item.done = True
            self._current = None

            if self.on_idle and self._is_empty():
                try:
                    self.on_idle()
                except Exception:
                    pass

    def _pop(self) -> Optional[MixerItem]:
        with self._heap_lock:
            if not self._heap:
                return None
            return heapq.heappop(self._heap)

    def _peek_higher_than(self, priority: int) -> Optional[MixerItem]:
        with self._heap_lock:
            if not self._heap:
                return None
            top = self._heap[0]
            if top.priority > priority:
                return top
            return None

    def _is_empty(self) -> bool:
        with self._heap_lock:
            return len(self._heap) == 0

    def _wait_or_stop(self) -> None:
        self._notifier.wait(timeout=0.05)
        self._notifier.clear()

    def is_playing(self) -> bool:
        return self._current is not None

    def current_label(self) -> Optional[str]:
        return self._current.label if self._current else None
