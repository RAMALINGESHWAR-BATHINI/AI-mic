// Background service worker: fetches TTS audio so page CORS cannot block it.
// Free zero-key endpoint: Google Translate TTS (en, te, hi, ta supported).
// If the user has trained a personal voice (Piper .onnx) and the local voice
// server is running on 127.0.0.1:5000, that voice is used automatically with
// Google TTS as fallback.

const TTS_URL = (text, lang) =>
  `https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=${encodeURIComponent(
    lang
  )}&q=${encodeURIComponent(text)}`;

const LOCAL_TTS_URL = (voice, text) =>
  `http://127.0.0.1:5000/tts?voice=${encodeURIComponent(
    voice
  )}&text=${encodeURIComponent(text)}`;

const LOCAL_UPLOAD_URL = "http://127.0.0.1:5000/upload-model";
const LOCAL_HEALTH_URL = "http://127.0.0.1:5000/health";

const AI_URL = "https://gen.pollinations.ai/v1/chat/completions";

function sysPrompt(lang) {
  const langRule =
    lang === "auto"
      ? "Reply in the SAME language the question was asked in."
      : "Match this language: " + (lang || "en") + ".";
  return (
    "You assist a non-speaking person replying in a live call. " +
    "Reply with ONE short, natural sentence that can be spoken aloud. " +
    "No lists, no markdown, no emoji. " + langRule
  );
}

// Primary: Chrome's built-in on-device model (Prompt API). Works offline,
// no key, available in extension service workers on Chrome 138+.
async function localAI(sys, user) {
  if (typeof self.LanguageModel === "undefined") {
    throw new Error("no local model");
  }
  const session = await LanguageModel.create({
    initialPrompts: [{ role: "system", content: sys }],
  });
  try {
    const out = await session.prompt(user);
    if (!out || !out.trim()) throw new Error("empty local answer");
    return out.trim();
  } finally {
    try { session.destroy(); } catch (_) {}
  }
}

// Fallback: free keyless web endpoint. It intermittently returns 401
// "API key required", so retry — it succeeds on a later attempt.
async function webAI(sys, user) {
  let lastErr;
  for (let i = 0; i < 4; i++) {
    try {
      const res = await fetch(AI_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model: "openai",
          messages: [
            { role: "system", content: sys },
            { role: "user", content: user },
          ],
        }),
      });
      if (!res.ok) throw new Error("AI fetch failed: " + res.status);
      const data = await res.json();
      const answer = data?.choices?.[0]?.message?.content?.trim();
      if (!answer) throw new Error("empty AI answer");
      return answer;
    } catch (err) {
      lastErr = err;
      await new Promise((r) => setTimeout(r, 350 * (i + 1)));
    }
  }
  throw lastErr;
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg?.type === "MAM_LOCAL_VOICES") {
    (async () => {
      try {
        const res = await fetch("http://127.0.0.1:5000/voices");
        if (!res.ok) throw new Error("voices fetch failed: " + res.status);
        const data = await res.json();
        sendResponse({ ok: true, voices: Array.isArray(data.voices) ? data.voices : [] });
      } catch (err) {
        sendResponse({ ok: false, voices: [] });
      }
    })();
    return true;
  }

  if (msg?.type === "MAM_UPLOAD_MODEL") {
    (async () => {
      try {
        // Reconstruct FormData from serialized file data
        const formData = new FormData();
        for (const f of msg.files || []) {
          formData.append("files", new Blob([f.data], { type: f.type }), f.name);
        }
        const res = await fetch(LOCAL_UPLOAD_URL, {
          method: "POST",
          body: formData,
        });
        const result = await res.json();
        if (res.ok) {
          sendResponse({ ok: true, ...result });
        } else {
          sendResponse({ ok: false, error: result.detail || "Upload failed" });
        }
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    })();
    return true;
  }

  if (msg?.type === "MAM_LOCAL_TTS") {
    (async () => {
      try {
        const res = await fetch(LOCAL_TTS_URL(msg.voice, msg.text));
        if (!res.ok) throw new Error("local TTS fetch failed: " + res.status);
        const buf = await res.arrayBuffer();
        sendResponse({ ok: true, bytes: Array.from(new Uint8Array(buf)) });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    })();
    return true;
  }

  if (msg?.type === "MAM_AI_ANSWER") {
    (async () => {
      const sys = sysPrompt(msg.lang);
      try {
        let answer;
        try {
          answer = await localAI(sys, msg.text);
        } catch (_) {
          answer = await webAI(sys, msg.text);
        }
        sendResponse({ ok: true, answer });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    })();
    return true;
  }

  if (msg?.type !== "MAM_TTS_FETCH") return;

  (async () => {
    try {
      let bytes = null;

      // Custom trained voice (if selected and the local Piper server is up).
      if (msg.voice && msg.voice !== "default") {
        try {
          const local = await fetch(LOCAL_TTS_URL(msg.voice, msg.text));
          if (local.ok) {
            const lb = await local.arrayBuffer();
            bytes = Array.from(new Uint8Array(lb));
          }
        } catch (_) {
          // server down / voice missing — fall through to Google TTS
        }
      }

      if (!bytes) {
        let url = TTS_URL(msg.text, msg.lang);
        if (msg.rate && msg.rate !== 1) {
          // Google TTS has no rate param; playbackRate at playback time
          // handles the actual speed — this param is harmless if dropped.
          url += `&rate=${encodeURIComponent(msg.rate)}`;
        }
        const res = await fetch(url);
        if (!res.ok) throw new Error("TTS fetch failed: " + res.status);
        const buf = await res.arrayBuffer();
        // ArrayBuffer is not structured-cloneable across messaging in all
        // contexts — send as a plain byte array.
        bytes = Array.from(new Uint8Array(buf));
      }

      sendResponse({ ok: true, bytes });
    } catch (err) {
      sendResponse({ ok: false, error: String(err) });
    }
  })();

  return true; // async sendResponse
});
