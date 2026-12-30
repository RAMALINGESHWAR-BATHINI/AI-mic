"""Entry point for My AI Mic v1.

Wires the pluggable TTS engine, priority mixer, and floating AAC bar together,
then runs the Tkinter event loop. Default output device is the system default
(change DEFAULT_OUTPUT_DEVICE in ai_mic/config.py to route to VB-CABLE Input so
Meet / Zoom / Teams / Discord / WhatsApp Desktop read it as their mic).
"""

from __future__ import annotations

from ai_mic.config import SAMPLE_RATE
from ai_mic.mixer import Mixer
from ai_mic.tts import make_engine
from ai_mic.bar import AacBar


def main() -> None:
    tts = make_engine("auto")
    print(f"[ai mic] voice engine: {getattr(tts, 'mode', 'offline')}"
          + (f" ({tts.voice_name})" if hasattr(tts, "voice_name") else ""))
    mixer = Mixer(sample_rate=SAMPLE_RATE)
    mixer.start()

    def on_playing(label: str) -> None:
        print(f"[ai mic] playing: {label}")

    def on_idle() -> None:
        print("[ai mic] idle")

    mixer.on_playing = on_playing
    mixer.on_idle = on_idle

    bar = AacBar(tts=tts, mixer=mixer)
    try:
        bar.start_hotkeys()
        bar.run()
    finally:
        bar.stop_hotkeys()
        mixer.stop()


if __name__ == "__main__":
    main()
