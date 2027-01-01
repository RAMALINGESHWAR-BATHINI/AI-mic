# My AI Mic — Browser Extension (Zero-Lag Web AAC)

Virtual microphone + floating AAC bar for **Google Meet, Discord Web, WhatsApp Web, Zoom Web, Teams**.
No VB-CABLE, no Python, no background process — everything runs inside Chrome/Edge.

## One-click run

Double-click **`Start My AI Mic.bat`** (in the folder above this one).
It launches Chrome/Edge with the extension already loaded. First time only,
click **Add extension** if the browser asks.

## Permanent install (recommended after first try)

1. Open `chrome://extensions` (or `edge://extensions`)
2. Turn on **Developer mode** (top-right)
3. Click **Load unpacked** → select this `my-ai-mic-extension` folder

## Files

| File | Purpose |
|---|---|
| `manifest.json` | MV3 config; injects the mic hook on call sites |
| `inject.js` | Hooks `getUserMedia` — hands calls a clean 48 kHz Web Audio stream; plays TTS into the call |
| `background.js` | Fetches TTS audio bytes (bypasses page CORS); **the TTS URL lives here** |
| `content.js` | Floating AAC bar UI: debounced type-while-preloading, floor controls, chips, hotkeys |
| `styles.css` | High-contrast dark theme |

## Which voice is used?

Free **Google Translate TTS** (`translate_tts` endpoint) — zero API key, zero setup,
supports **English, Telugu, Hindi, Tamil**. Audio bytes are fetched by the background
worker and piped straight into the call's mic input.

To switch voices, edit one line in `background.js`:

- **Local offline (Piper/Kokoro):** `http://localhost:5000/tts?text=...&lang=...`
- **Cloud (ElevenLabs, Cartesia, Azure…):** their streaming TTS URL

## Controls

| Action | Input |
|---|---|
| Speak typed text | Enter or SPEAK button |
| Pre-render while typing | automatic, 300 ms debounce |
| Typing… ("Hold on, I am typing") | Alt+1 or button |
| Listen to call → AI answer → edit → Speak | Alt+2 or the purple **Listen & AI Answer** button |
| Yes / No | Alt+3 / Alt+4 or buttons |
| Stop current audio | Esc |
| Mute virtual mic | MUTE button |

## Listen & AI Answer

1. Click **Listen & AI Answer** (or press Alt+2) — the bar listens through your
   real microphone to the caller's voice coming out of your speakers.
2. What it hears appears under **Heard**, then the AI drafts a one-sentence reply.
   It uses Chrome's built-in on-device AI when available, and falls back to a
   free keyless web endpoint (with automatic retries) — so failures are rare.
3. Edit the draft in the answer box, then click **▶ SPEAK THIS** (or Enter) to
   speak it into the call. RETRY AI asks again; × closes the panel.

The extension never listens to its own spoken audio — recognition is paused
while the bar is speaking, so clicked options (Yes / No / Typing…) are not
re-read or re-answered.

## Bilingual AUTO mode

Set **Voice language** to **AUTO** (default) and the extension detects the
language automatically:

- Heard speech is matched to English, Telugu, Hindi or Tamil, and the AI
  answer + voice follow the detected language.
- Replies in AUTO mode answer in the same language the question was asked in.

Speaking speed is set in the popup (Normal up to Max 2×) — it is applied at
playback, so it takes effect immediately with no re-render. Default is 1.3×.


## Limitations

- Browser-only: works on web call apps, not desktop `.exe` apps (native WhatsApp, OBS).
  For those, use the Python + VB-CABLE version in the parent folder.
- Google Translate TTS needs internet. For fully offline speech, point `background.js`
  at a local Piper/Kokoro server.
