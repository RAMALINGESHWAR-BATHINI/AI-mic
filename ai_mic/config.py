"""Configuration for the My AI Mic v1 prototype."""

# Audio format the virtual mic / mixer renders at (locked to 48 kHz PCM per spec).
SAMPLE_RATE = 48000
CHANNELS = 1
DTYPE = "float32"

# Priority levels (higher wins; can preempt lower).
P_EMERGENCY = 5  # floor control / mute-all / "hold on"
P_TYPED = 4      # pre-rendered typed speech (fired on hotkey)
P_DRAFT = 3      # hotkey-approved reply chip
P_AUTO = 2       # optional auto-reply (off by default)
P_PASSTHROUGH = 1  # real mic passthrough

DEBOUNCE_MS = 300  # type-while-preloading debounce

# Global hotkeys: name -> (modifier_flags, virtual_key_code, description)
# Modifier flags: 1=ALT, 2=CONTROL, 4=SHIFT, 8=WIN. 0 = none.
HOTKEYS = {
    "speak_typed": (2, 0x0D, "Ctrl+Enter — speak pre-rendered typed text"),
    "typing_floor": (0, 0x77, "F8 — announce 'Typing...'"),
    "mistake": (0, 0x78, "F9 — mistake / retry last utterance"),
    "yes": (0, 0x79, "F10 — speak 'Yes'"),
    "no": (0, 0x7A, "F11 — speak 'No'"),
    "mute_all": (0, 0x7B, "F12 — mute all / disarm"),
}

# Default output device: None = system default. Set to an index (from
# sounddevice.query_devices()) to route to VB-CABLE Input so Meet/Zoom/etc.
# can read it as their mic via CABLE Output.
DEFAULT_OUTPUT_DEVICE = None

# Offline (SAPI) voice tweaks.
SAPI_RATE = 0  # -10..10, 0 normal
SAPI_VOLUME = 100  # 0..100

# Cloud TTS placeholder (wired but not active by default).
CLOUD_TTS_ENABLED = False
CLOUD_TTS_BASE_URL = "http://localhost:8080/tts"
CLOUD_TTS_VOICE_ID = "default"
