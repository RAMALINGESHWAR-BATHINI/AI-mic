# My AI Mic v1

System-wide, zero-lag voice layer for non-speaking and speech-impaired people to talk naturally inside live calls (Meet, Zoom, Teams, Discord, WhatsApp Desktop, OBS) — with a **free built-in voice out of the box** and a **trained version of your own voice** that runs 100% offline on CPU.

## What it is

A floating, always-on-top high-contrast AAC bar that speaks what you type, plus floor-control phrases (Typing… / Mistake–Retry / Yes / No / Mute), into a system virtual microphone locked to 48 kHz PCM. Ships in three parts:

| Part | Where | What it does |
|---|---|---|
| **Browser extension** | [my-ai-mic-extension/](my-ai-mic-extension/) | Floating AAC bar *inside* Meet/Zoom/Teams/Discord/WhatsApp Web. Listen → AI answer → edit → Speak-approve. Bilingual AUTO mode (en/te/hi/ta). Speaks via free Google TTS **or your trained voice** through the local server. Includes the **🎙 Voice Bank** drawer for recording/uploading your voice. |
| **Voice trainer** | [colab/train_my_voice.ipynb](colab/train_my_voice.ipynb) | Free Google Colab T4 notebook that fine-tunes a Piper VITS checkpoint on your recordings (~1.5 hr) and auto-downloads `my_custom_voice.onnx`. |
| **Local voice server + desktop app** | [server/](server/), [main.py](main.py), [ai_mic/](ai_mic/) | FastAPI server on `127.0.0.1:5000` that speaks any text in your trained voice offline on CPU (<50 ms). The Windows desktop bar auto-uses the trained voice too. |

**Zero paid APIs. Zero GPU at runtime. Zero internet needed after setup.**

---

## Quick start (free default voice, no training)

### 1. Browser extension

1. Edge → `edge://extensions` → enable **Developer mode** → **Load unpacked** → pick `my-ai-mic-extension/`.
2. Open any Google Meet / Teams / Discord call. The dark AAC bar appears — drag it anywhere.
3. Type → **Speak** speaks in the free default voice (English/Telugu/Hindi/Tamil). Alt+1–4 fire floor phrases; chips give instant replies.

### 2. Desktop bar (optional)

```
python main.py
```

Uses Windows SAPI offline. Route to calls via VB-CABLE (see [Routing into calls](#routing-into-calls-vb-cable)).

---

## Train your own voice (free, ~1.5 hr, no local GPU)

### Step 1 — Record your voice in the extension

1. Click **🎙 VOICE BANK** on the bar.
2. Record the 10 guided sentences (read each aloud) — or **upload** audio files you already have and fix the transcripts.
3. Click **⬇ DOWNLOAD TRAINING ZIP** → `my_dataset.zip` (22050 Hz mono WAVs + `metadata.csv`).

> More clips = better voice. 10–20 sentences works; 30+ sounds great.

### Step 2 — Train on free Colab T4

1. Click **🚀 TRAIN MY VOICE ON COLAB** in the extension's Voice Bank drawer — it opens the notebook at `https://colab.research.google.com/github/RamaAI/AI-mic/blob/main/colab/train_my_voice.ipynb` (auto-works once this repo is pushed to GitHub).  
   *Or*: swap any public Google Drive link by editing `COLAB_URL` in `my-ai-mic-extension/content.js:939`.
2. **Runtime ▸ Change runtime type ▸ T4 GPU**, then **Runtime ▸ Run all**.
3. Cell 3 asks you to upload `my_dataset.zip` (built by the extension).
4. Pick the base language in cell 4 (en / te / hi / ta — closest to your recordings).
5. Wait ~1.5 hours. Cell 7 auto-downloads **`my_custom_voice.onnx`** + **`my_custom_voice.onnx.json`**.

### Step 3 — Run your voice offline

1. Drop both files into `server/voices/`.
2. Install and start the server:

```powershell
pip install -r server/requirements.txt
python server/piper_local_server.py
```

3. In the extension's 🎙 VOICE BANK, click **↻** — your voice appears in the dropdown. Select it and **every chip, floor phrase and typed message speaks in your own voice, fully offline on your CPU** (<50 ms latency). If the server is off, the extension silently falls back to the free default voice.
4. The Windows desktop bar picks it up automatically too — `python main.py` now prints `voice engine: piper (my_custom_voice)` and speaks in your voice. Without a trained voice or piper-tts installed it falls back to SAPI.

---

## Distribution (₹0 / free)

### Publish the extension on the Microsoft Edge Add-ons Store

1. Zip the *contents* of `my-ai-mic-extension/` (manifest.json at the zip root, not inside a subfolder).
2. Go to [Partner Center](https://partner.microsoft.com/dashboard/microsoftedge) — a free Microsoft account is enough. **Create new extension**, upload the zip.
3. Choose **Public** (listed in the store) or **Unlisted** (only people with the link / your community can install) — both are **free**.
4. Fill in the store listing (description, icon 128×128, screenshots) and submit for review (usually 1–3 business days).
5. **Auto-updates for free**: bump `version` in `manifest.json` for every release, upload the new zip to the same Partner Center entry — installed users get updates automatically. No hosting, no fees, no signing keys to manage.

### Bundle the local server as a single .exe (optional)

For users who shouldn't need Python installed:

```powershell
pip install pyinstaller
pyinstaller --onefile --name piper_local_server server/piper_local_server.py
```

Copy `dist/piper_local_server.exe` next to a `voices/` folder containing your `.onnx` + `.onnx.json` — double-click and the server runs with no Python at all. Users just install the extension from the store, drop in the voice files, and run the exe.

---

## Desktop app details

```
main.py            # entry point: TTS + mixer + bar
ai_mic/config.py   # sample rate, priorities, debounce, hotkeys, SAPI settings, cloud TTS toggle
ai_mic/tts.py      # TtsEngine ABC, PiperTts (trained voice), OfflineTts (SAPI), CloudTts stub, make_engine factory
ai_mic/mixer.py    # MixerItem / Mixer priority-mixer core engine
ai_mic/bar.py      # AacBar Tkinter floating bar + HotkeyManager (RegisterHotKey pump)
```

`make_engine("auto")` (the default) prefers your trained Piper voice and falls back to Windows SAPI. `make_engine("piper" | "offline" | "cloud")` forces a specific engine.

## Controls (desktop bar)

| UI / hotkey | Action |
|---|---|
| Type box | Debounced (~300 ms) pre-render to PCM |
| Speak / `Ctrl+Enter` | Speak pre-loaded typed text (`P_TYPED_SPEECH`) |
| Typing… / `F8` | "Typing… please wait." floor phrase |
| Mistake / Retry / `F9` | "Sorry, wrong word — one second." |
| Yes / `F10` | "Yes." |
| No / `F11` | "No." |
| Mute / Disarm / `F12` | Toggle mute — blocks all speech until unmuted |
| Quick-reply chips | Spoken reply injected when a question lands (`P_REPLY_DRAFT`) |

Priority order (highest → lowest): `P_FLOOR` > `P_TYPED_SPEECH` > `P_REPLY_DRAFT` > `P_AUTO_REPLY` > `P_PASSTHRU`.

## Controls (browser extension)

| Key | Action |
|---|---|
| Alt+1 | "Hold on, I am typing" (floor) |
| Alt+2 | Listen to the call → AI drafts an answer → edit → Speak to approve |
| Alt+3 / Alt+4 | Yes / No |
| Escape | Stop speaking / mute |
| Type box | 300 ms debounced pre-render, then Speak |
| Chips | Instant quick replies in your selected voice |

## Privacy

- Voice recording and training files never leave your machine except the `my_dataset.zip` **you** upload to your own free Colab session.
- The trained voice runs locally — speech synthesis after training needs **no internet**.
- The AI answer feature calls Google's/Chrome's free built-in AI and a free fallback endpoint; no paid keys involved.
