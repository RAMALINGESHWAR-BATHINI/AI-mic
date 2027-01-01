(() => {
  // Prevent double-injection
  if (document.getElementById("my-ai-mic-bar")) return;

  const DEBOUNCE_MS = 300;
  let debounceTimer = null;
  let preloadedText = "";
  let preloadedBytes = null;
  let currentLang = "auto";
  let currentRate = 1.3;
  let micEnabled = true;
  let isMuted = false;
  let speaking = false;
  let lastDetectedLang = "en";
  const AUTO_CYCLE = ["en", "te", "hi", "ta"];
  let autoIndex = 0;

  function activeLang() {
    return currentLang === "auto" ? lastDetectedLang : currentLang;
  }

  function detectLang(text) {
    if (/[\u0C00-\u0C7F]/.test(text)) return "te";
    if (/[\u0900-\u097F]/.test(text)) return "hi";
    if (/[\u0B80-\u0BFF]/.test(text)) return "ta";
    return "en";
  }

  function pushRate(rate) {
    window.postMessage({ type: "MY_AI_MIC_RATE", rate }, "*");
  }

  const FLOOR_PHRASES = {
    typing: { en: "", te: "", hi: "", ta: "" },
    yes: { en: "Yes.", te: "అవును.", hi: "हाँ।", ta: "ஆம்." },
    no: { en: "No.", te: "కాదు.", hi: "नहीं।", ta: "இல்லை." },
  };

  const audioCache = new Map();

  // TTS via background worker (bypasses page CORS). Returns ArrayBuffer.
  function synthesizeToArrayBuffer(text, lang = activeLang()) {
    const clean = text.trim();
    if (!clean) return Promise.resolve(null);
    const key = `${lang}:${clean}`;
    if (audioCache.has(key)) return Promise.resolve(audioCache.get(key));

    return new Promise((resolve, reject) => {
      chrome.runtime.sendMessage(
        { type: "MAM_TTS_FETCH", text: clean, lang, rate: currentRate },
        (res) => {
          if (chrome.runtime.lastError) {
            reject(new Error(chrome.runtime.lastError.message));
            return;
          }
          if (!res || !res.ok) {
            reject(new Error(res ? res.error : "no response"));
            return;
          }
          const buf = new Uint8Array(res.bytes).buffer;
          audioCache.set(key, buf);
          resolve(buf);
        }
      );
    });
  }

  // Warm floor phrases for instant playback
  function warmFloorPhrases() {
    const langs = currentLang === "auto" ? AUTO_CYCLE : [currentLang];
    Object.values(FLOOR_PHRASES).forEach((map) => {
      langs.forEach((lg) => synthesizeToArrayBuffer(map[lg], lg).catch(() => {}));
    });
  }

  // ======================================================================
  // FULL-SCREEN STEALTH BRIDGE — WebSocket to native cloaked overlay
  // ======================================================================
  let stealthWs = null;
  let stealthConnected = false;

  function connectStealthBridge() {
    if (stealthWs && stealthWs.readyState === WebSocket.OPEN) return;
    stealthWs = new WebSocket("ws://127.0.0.1:5000/ws");
    stealthWs.onopen = () => {
      stealthConnected = true;
      stealthWs.send(JSON.stringify({ type: "register", role: "extension" }));
      updateStealthButton(true);
    };
    stealthWs.onmessage = (e) => handleStealthMessage(JSON.parse(e.data));
    stealthWs.onclose = () => {
      stealthConnected = false;
      stealthWs = null;
      updateStealthButton(false);
      // Auto-reconnect after 2s
      setTimeout(connectStealthBridge, 2000);
    };
    stealthWs.onerror = () => {};
  }

  function disconnectStealthBridge() {
    if (stealthWs) {
      stealthWs.close();
      stealthWs = null;
    }
    stealthConnected = false;
    updateStealthButton(false);
  }

  function sendToStealth(msg) {
    if (stealthWs && stealthWs.readyState === WebSocket.OPEN) {
      stealthWs.send(JSON.stringify(msg));
    }
  }

  function handleStealthMessage(msg) {
    switch (msg.type) {
      case "floor":
        // Bridge floor phrase from native bar to TTS
        if (FLOOR_PHRASES[msg.key]) {
          const lg = activeLang();
          speakText(FLOOR_PHRASES[msg.key][lg], true);
        }
        break;
      case "chip":
        // Bridge quick chip from native bar to TTS
        speakText(msg.text, false);
        break;
      case "speak":
        // Bridge typed text from native bar to TTS
        speakText(msg.text, true);
        break;
      case "mute":
        // Bridge mute toggle from native bar
        toggleMute();
        break;
    }
  }

  function updateStealthButton(active) {
    const btn = document.getElementById("mam-stealth");
    if (!btn) return;
    if (active) {
      btn.classList.add("active");
      btn.textContent = "SHOW";
      btn.title = "Show bar and disable stealth overlay";
    } else {
      btn.classList.remove("active");
      btn.textContent = "HIDE";
      btn.title = "Hide bar and use native stealth overlay";
    }
  }

  function toggleStealth() {
    if (stealthConnected) {
      disconnectStealthBridge();
      // Show DOM bar when stealth mode deactivates
      const bar = document.getElementById("my-ai-mic-bar");
      if (bar) bar.style.display = "";
    } else {
      // Hide DOM bar when stealth mode activates
      const bar = document.getElementById("my-ai-mic-bar");
      if (bar) bar.style.display = "none";
      connectStealthBridge();
    }
  }

  // ---------- BAR CREATION / REMOVAL ----------
  function initBar(cfg) {
    if (cfg !== undefined) {
      micEnabled = cfg.micEnabled;
      currentLang = cfg.lang;
      currentRate = cfg.rate;
    }

    // Remove existing bar if disabled
    if (!micEnabled) {
      const existing = document.getElementById("my-ai-mic-bar");
      if (existing) existing.remove();
      return;
    }

    // Avoid duplicate
    if (document.getElementById("my-ai-mic-bar")) return;

    const bar = document.createElement("div");
    bar.id = "my-ai-mic-bar";
    bar.innerHTML = `
      <div class="mam-header">
        <span id="mam-status" class="mam-status ready">● VIRTUAL MIC READY (48 kHz)</span>
        <div class="mam-top-controls">
          <select id="mam-lang" title="Voice Language">
            <option value="auto">AUTO (bilingual)</option>
            <option value="en">English (EN)</option>
            <option value="te">తెలుగు (TE)</option>
            <option value="hi">हिन्दी (HI)</option>
            <option value="ta">தமிழ் (TA)</option>
          </select>
          <button id="mam-mute" class="mam-btn-danger">MUTE (Esc)</button>
          <button id="mam-stealth" class="mam-btn-stealth" title="Hide bar and use native stealth overlay">HIDE</button>
          <button id="mam-collapse" title="Minimize bar">—</button>
          <button id="mam-close" title="Close bar">×</button>
        </div>
      </div>

      <div class="mam-input-row">
        <input id="mam-input" type="text" placeholder="Type here... pre-renders automatically as you type (Enter to speak)" autocomplete="off" />
        <button id="mam-speak" class="mam-btn-primary">SPEAK</button>
      </div>

      <div class="mam-floor-row">
        <button class="mam-floor" data-key="typing">Alt+1: Typing...</button>
        <button class="mam-floor mam-floor-ai" data-key="listen" id="mam-listen-btn">Alt+2: Listen & AI Answer</button>
        <button class="mam-floor" data-key="yes">Alt+3: Yes</button>
        <button class="mam-floor" data-key="no">Alt+4: No</button>
      </div>

      <div class="mam-answer-panel" id="mam-answer-panel" hidden>
        <div class="mam-answer-head">
          <span class="mam-answer-title" id="mam-answer-title">AI ANSWER</span>
          <button id="mam-answer-close" title="Close">×</button>
        </div>
        <div class="mam-heard-row" id="mam-heard-row" hidden>
          <span class="mam-label">Heard:</span> <span id="mam-heard"></span>
        </div>
        <textarea id="mam-answer-text" rows="2" placeholder="AI answer will appear here — edit it before speaking..."></textarea>
        <div class="mam-answer-actions">
          <button id="mam-answer-retry" class="mam-btn-secondary" title="Ask the AI again">RETRY AI</button>
          <button id="mam-answer-speak" class="mam-btn-primary">▶ SPEAK THIS</button>
        </div>
      </div>

      <div class="mam-chips-row">
        <span class="mam-label">Quick Chips:</span>
        <button class="mam-chip">Sounds good to me.</button>
        <button class="mam-chip">Can you repeat that?</button>
        <button class="mam-chip">Give me a moment to reply.</button>
      </div>
    `;
    document.body.appendChild(bar);

    // --- Element references ---
    const statusEl = document.getElementById("mam-status");
    const inputEl = document.getElementById("mam-input");
    const speakBtn = document.getElementById("mam-speak");
    const muteBtn = document.getElementById("mam-mute");
    const langSelect = document.getElementById("mam-lang");
    const closeBtn = document.getElementById("mam-close");

    function setStatus(text, stateClass) {
      statusEl.textContent = text;
      statusEl.className = `mam-status ${stateClass}`;
    }

    langSelect.value = currentLang;
    pushRate(currentRate);
    warmFloorPhrases();

    // --- Close button: hides bar (does NOT sync storage; popup toggle stays ON) ---
    closeBtn.addEventListener("click", () => {
      bar.remove();
    });

    // --- Stealth button: toggles native cloaked overlay ---
    const stealthBtn = document.getElementById("mam-stealth");
    stealthBtn.addEventListener("click", toggleStealth);

    // --- Minimize ---
    document.getElementById("mam-collapse").addEventListener("click", () => {
      bar.classList.toggle("mam-collapsed");
    });

    // --- Drag by header ---
    const headerEl = bar.querySelector(".mam-header");
    headerEl.addEventListener("mousedown", (e) => {
      if (e.target.closest("button, select, input")) return;
      const rect = bar.getBoundingClientRect();
      const offX = e.clientX - rect.left;
      const offY = e.clientY - rect.top;
      bar.style.bottom = "auto";
      bar.style.transform = "none";

      function onMove(ev) {
        const w = bar.offsetWidth, h = bar.offsetHeight;
        const left = Math.min(Math.max(4, ev.clientX - offX), window.innerWidth - w - 4);
        const top = Math.min(Math.max(4, ev.clientY - offY), window.innerHeight - h - 4);
        bar.style.left = left + "px";
        bar.style.top = top + "px";
      }
      function onUp() {
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", cancelDrag);
      }
      document.addEventListener("mousemove", onMove);
      document.addEventListener("mouseup", onUp);
      window.addEventListener("mouseup", onUp);
      window.addEventListener("blur", cancelDrag);
      e.preventDefault();

      function cancelDrag() {
        document.removeEventListener("mousemove", onMove);
        document.removeEventListener("mouseup", onUp);
        window.removeEventListener("mouseup", onUp);
        window.removeEventListener("blur", cancelDrag);
      }
    });

    // --- Input pre-render ---
    inputEl.addEventListener("input", () => {
      const text = inputEl.value.trim();
      clearTimeout(debounceTimer);
      if (!text) {
        setStatus("● VIRTUAL MIC READY (48 kHz)", "ready");
        return;
      }
      setStatus("● PRE-RENDERING IN RAM...", "rendering");
      debounceTimer = setTimeout(async () => {
        try {
          const buf = await synthesizeToArrayBuffer(text, currentLang);
          if (inputEl.value.trim() === text && buf) {
            preloadedText = text;
            preloadedBytes = buf;
            setStatus("● BUFFERED & READY (0ms FIRE)", "buffered");
          }
        } catch (err) {
          setStatus("● RENDER ERROR", "error");
        }
      }, DEBOUNCE_MS);
    });

    async function speakText(text, interrupt = true) {
      const clean = text.trim();
      if (!clean || isMuted || !micEnabled) return;

      if (currentLang === "auto") {
        lastDetectedLang = detectLang(clean);
      }

      let buf = null;
      if (clean === preloadedText && preloadedBytes) {
        buf = preloadedBytes;
        preloadedText = "";
        preloadedBytes = null;
      } else {
        setStatus("● SYNTHESIZING...", "rendering");
        try {
          buf = await synthesizeToArrayBuffer(clean, activeLang());
        } catch (err) {
          setStatus("● RENDER ERROR", "error");
          return;
        }
      }

      if (buf) {
        setStatus("● SPEAKING INTO CALL...", "speaking");
        speaking = true;
        stopListening();
        window.postMessage(
          { type: "MY_AI_MIC_PLAY_AUDIO", audio: buf, interrupt },
          "*"
        );
      }
    }

    function speakFromInput() {
      const text = inputEl.value;
      inputEl.value = "";
      speakText(text, false);
    }

    speakBtn.addEventListener("click", speakFromInput);
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        speakFromInput();
      }
    });

    // --- Floor phrases ---
    bar.querySelectorAll(".mam-floor").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.dataset.key === "listen") { startListenFlow(); return; }
        const lg = activeLang();
        speakText(FLOOR_PHRASES[btn.dataset.key][lg], true);
      });
    });

    // --- Listen & AI Answer flow ---
    const answerPanel = document.getElementById("mam-answer-panel");
    const answerText = document.getElementById("mam-answer-text");
    const answerTitle = document.getElementById("mam-answer-title");
    const answerSpeak = document.getElementById("mam-answer-speak");
    const answerRetry = document.getElementById("mam-answer-retry");
    const answerClose = document.getElementById("mam-answer-close");
    const heardRow = document.getElementById("mam-heard-row");
    const heardEl = document.getElementById("mam-heard");
    const listenBtn = document.getElementById("mam-listen-btn");
    let lastHeard = "";
    let recognition = null;
    let answering = false;

    function askAI(question) {
      answering = true;
      answerText.value = "";
      answerText.placeholder = "AI is thinking...";
      answerTitle.textContent = "AI THINKING...";
      setStatus("● ASKING AI...", "rendering");
      chrome.runtime.sendMessage(
        { type: "MAM_AI_ANSWER", text: question, lang: currentLang === "auto" ? "auto" : currentLang },
        (res) => {
          answering = false;
          if (chrome.runtime.lastError || !res || !res.ok) {
            answerText.placeholder = "AI failed — type your reply here, or RETRY.";
            answerTitle.textContent = "AI ANSWER (edit & speak)";
            setStatus("● AI ERROR", "error");
            return;
          }
          answerText.value = res.answer;
          answerTitle.textContent = "AI ANSWER (edit & speak)";
          answerText.focus();
          answerText.select();
          setStatus("● ANSWER READY — EDIT & CLICK SPEAK", "buffered");
          synthesizeToArrayBuffer(res.answer, activeLang()).catch(() => {});
        }
      );
    }

    function startListenFlow() {
      if (recognition || speaking) return;
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        heardRow.hidden = false;
        heardEl.textContent = "Speech recognition not supported in this browser.";
        return;
      }
      recognition = new SR();
      const lg = activeLang();
      recognition.lang = { en: "en-US", te: "te-IN", hi: "hi-IN", ta: "ta-IN" }[lg] || "en-US";
      recognition.interimResults = true;
      recognition.maxAlternatives = 1;
      recognition.continuous = false;
      heardRow.hidden = false;
      heardEl.textContent = "Listening...";
      listenBtn.textContent = "LISTENING...";
      listenBtn.classList.add("mam-listening");
      setStatus("● LISTENING TO THE CALL...", "listening");
      let finalText = "";

      recognition.onresult = (e) => {
        let interim = "";
        for (let i = e.resultIndex; i < e.results.length; i++) {
          if (e.results[i].isFinal) finalText += e.results[i][0].transcript;
          else interim += e.results[i][0].transcript;
        }
        heardEl.textContent = finalText + interim;
      };
      recognition.onerror = (e) => {
        if (e.error !== "aborted") {
          heardEl.textContent = "Mic error: " + e.error + " — check your real microphone / speaker audio.";
        }
      };
      recognition.onend = () => {
        recognition = null;
        listenBtn.textContent = "Alt+2: Listen & AI Answer";
        listenBtn.classList.remove("mam-listening");
        const heard = (lastHeard = finalText.trim());
        if (!heard) return;
        if (currentLang === "auto") lastDetectedLang = detectLang(heard);
        answerPanel.hidden = false;
        askAI(heard);
      };
      try { recognition.start(); } catch (_) { recognition = null; }
    }

    function stopListening() {
      if (recognition) {
        try { recognition.stop(); } catch (_) {}
      }
    }

    answerRetry.addEventListener("click", () => {
      const q = lastHeard || answerText.value.trim();
      if (q) { answerPanel.hidden = false; askAI(q); }
    });

    answerSpeak.addEventListener("click", () => {
      const text = answerText.value.trim();
      if (!text) return;
      answerPanel.hidden = true;
      speakText(text, true);
    });

    answerClose.addEventListener("click", () => {
      answerPanel.hidden = true;
    });

    answerText.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        answerSpeak.click();
      }
    });

    // --- Quick chips ---
    bar.querySelectorAll(".mam-chip").forEach((chip) => {
      chip.addEventListener("click", () => speakText(chip.textContent, false));
    });

    // --- Mute ---
    function toggleMute() {
      isMuted = !isMuted;
      window.postMessage({ type: "MY_AI_MIC_MUTE", muted: isMuted }, "*");
      if (isMuted) {
        muteBtn.textContent = "UNMUTE";
        muteBtn.classList.add("active");
        setStatus("● MIC MUTED", "error");
      } else {
        muteBtn.textContent = "MUTE (Esc)";
        muteBtn.classList.remove("active");
        setStatus("● VIRTUAL MIC READY (48 kHz)", "ready");
      }
    }
    muteBtn.addEventListener("click", toggleMute);

    // --- Keyboard shortcuts ---
    window.addEventListener("keydown", (e) => {
      if (e.altKey && ["1", "2", "3", "4"].includes(e.key)) {
        e.preventDefault();
        if (e.key === "2") { startListenFlow(); return; }
        const map = { "1": "typing", "3": "yes", "4": "no" };
        const lg = activeLang();
        speakText(FLOOR_PHRASES[map[e.key]][lg], true);
      } else if (e.key === "Escape") {
        stopListening();
        window.postMessage({ type: "MY_AI_MIC_STOP" }, "*");
        setStatus("● STOPPED", "error");
      }
    });

    // --- Audio playback messages ---
    window.addEventListener("message", (event) => {
      if (event.source !== window || !event.data) return;
      if (event.data.type === "MY_AI_MIC_DONE" && !isMuted) {
        speaking = false;
        setStatus("● VIRTUAL MIC READY (48 kHz)", "ready");
      } else if (event.data.type === "MY_AI_MIC_ERROR") {
        speaking = false;
        setStatus("● PLAYBACK ERROR", "error");
      }
    });

    // --- Language change ---
    langSelect.addEventListener("change", (e) => {
      currentLang = e.target.value;
      preloadedText = "";
      preloadedBytes = null;
      warmFloorPhrases();
    });

    // ======================================================================
    // VOICE BANK — train your own voice for free on Google Colab, then speak
    // with it locally via the Piper CPU server on 127.0.0.1:5000.
    // ======================================================================

    const VOICE_BANK_PROMPTS = [
      "The quick brown fox jumps over the lazy dog.",
      "I wanted to call you last night, but I fell asleep early.",
      "Weather like this makes me want to stay indoors all day.",
      "Could you please repeat that one more time?",
      "This is my real voice, recorded one sentence at a time.",
      "ఈ రోజు వాతావరణం చాలా బాగుంది.",
      "నేను మీతో మాట్లాడటానికి ఎప్పుడూ సంతోషంగా ఉంటాను.",
      "आज का मौसम बहुत अच्छा है।",
      "मुझे आपसे बात करके हमेशा खुशी होती है।",
      "இன்று வானிலை மிகவும் அழகாக உள்ளது.",
    ];

    const voiceBank = {
      clips: [],
      recording: false,
      mediaRecorder: null,
      recordStream: null,
      recordChunks: [],
      currentPromptIndex: 0,
      voiceName: null,
      serverUp: false,
    };

    let selectedVoice = "default";
    try { selectedVoice = localStorage.getItem("mamVoice") || "default"; } catch (_) {}

    const voiceServer = {
      async listVoices() {
        return new Promise((resolve) => {
          try {
            chrome.runtime.sendMessage({ type: "MAM_LOCAL_VOICES" }, (res) => {
              if (chrome.runtime.lastError || !res || !res.ok) return resolve([]);
              resolve(res.voices || []);
            });
          } catch (_) { resolve([]); }
        });
      },
    };

    function refreshVoiceStatus() {
      const el = document.getElementById("mam-voice-status");
      if (!el) return;
      if (selectedVoice !== "default") {
        el.textContent = voiceBank.serverUp
          ? `● CUSTOM VOICE: ${selectedVoice} (local server up)`
          : `● CUSTOM VOICE: ${selectedVoice} — server down, using free TTS`;
        el.className = "mam-voice-status " + (voiceBank.serverUp ? "ok" : "warn");
      } else {
        el.textContent = "● FREE BUILT-IN VOICE (Google TTS)";
        el.className = "mam-voice-status ok";
      }
    }

    async function refreshVoiceList() {
      const sel = document.getElementById("mam-voice-select");
      if (!sel) return;
      const voices = await voiceServer.listVoices();
      voiceBank.serverUp = voices.length > 0;
      sel.innerHTML = "";
      const def = document.createElement("option");
      def.value = "default";
      def.textContent = "Free built-in voice (Google TTS)";
      sel.appendChild(def);
      voices.forEach((v) => {
        const name = typeof v === "string" ? v : v.name || String(v);
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name + " (trained)";
        sel.appendChild(opt);
      });
      sel.value = [...sel.options].some((o) => o.value === selectedVoice)
        ? selectedVoice
        : "default";
      if (sel.value === "default") selectedVoice = "default";
      refreshVoiceStatus();
    }

    function setSelectedVoice(name) {
      selectedVoice = name;
      try { localStorage.setItem("mamVoice", name); } catch (_) {}
      refreshVoiceStatus();
    }

    // Route every TTS call through the custom voice when one is selected.
    const baseSynthesize = synthesizeToArrayBuffer;
    synthesizeToArrayBuffer = function (text, lang = activeLang()) {
      const clean = text.trim();
      if (!clean) return Promise.resolve(null);
      const isCustom = selectedVoice !== "default";
      const key = `${isCustom ? "v:" + selectedVoice : "g:" + lang}:${clean}`;
      if (audioCache.has(key)) return Promise.resolve(audioCache.get(key));

      return new Promise((resolve, reject) => {
        chrome.runtime.sendMessage(
          {
            type: isCustom ? "MAM_LOCAL_TTS" : "MAM_TTS_FETCH",
            text: clean,
            lang,
            rate: currentRate,
            voice: isCustom ? selectedVoice : undefined,
          },
          (res) => {
            if (chrome.runtime.lastError) {
              reject(new Error(chrome.runtime.lastError.message));
              return;
            }
            if (!res || !res.ok) {
              reject(new Error(res ? res.error : "no response"));
              return;
            }
            const buf = new Uint8Array(res.bytes).buffer;
            audioCache.set(key, buf);
            resolve(buf);
          }
        );
      });
    };

    // ---------- WAV utilities: resample to 22050 Hz mono 16-bit ----------
    function encodeWav16(pcmFloat32, sampleRate) {
      const n = pcmFloat32.length;
      const buf = new ArrayBuffer(44 + n * 2);
      const view = new DataView(buf);
      const wstr = (off, s) => {
        for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
      };
      wstr(0, "RIFF");
      view.setUint32(4, 36 + n * 2, true);
      wstr(8, "WAVE");
      wstr(12, "fmt ");
      view.setUint32(16, 16, true);
      view.setUint16(20, 1, true);
      view.setUint16(22, 1, true);
      view.setUint32(24, sampleRate, true);
      view.setUint32(28, sampleRate * 2, true);
      view.setUint16(32, 2, true);
      view.setUint16(34, 16, true);
      wstr(36, "data");
      view.setUint32(40, n * 2, true);
      let off = 44;
      for (let i = 0; i < n; i++) {
        let s = Math.max(-1, Math.min(1, pcmFloat32[i]));
        view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7fff, true);
        off += 2;
      }
      return new Uint8Array(buf);
    }

    async function resampleTo22050(blob) {
      const rawCtx = new (window.AudioContext || window.webkitAudioContext)();
      const decoded = await rawCtx.decodeAudioData(await blob.arrayBuffer());
      const srcRate = decoded.sampleRate;
      const srcCh = decoded.numberOfChannels;
      const targetLen = Math.ceil(decoded.length * 22050 / srcRate);
      const off = new OfflineAudioContext(1, targetLen, 22050);
      const srcNode = off.createBufferSource();
      const mono = new Float32Array(decoded.length);
      for (let c = 0; c < srcCh; c++) {
        const d = decoded.getChannelData(c);
        for (let i = 0; i < decoded.length; i++) mono[i] += d[i] / srcCh;
      }
      const monoBuf = off.createBuffer(1, decoded.length, srcRate);
      monoBuf.copyToChannel(mono, 0);
      srcNode.buffer = monoBuf;
      srcNode.connect(off.destination);
      srcNode.start(0);
      const rendered = await off.startRendering();
      rawCtx.close();
      return rendered.getChannelData(0);
    }

    // ---------- Pure-JS ZIP writer (store, no compression, no CDN) ----------
    function crc32(bytes) {
      let c;
      const table = crc32._t || (crc32._t = (() => {
        const t = new Uint32Array(256);
        for (let n = 0; n < 256; n++) {
          c = n;
          for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
          t[n] = c >>> 0;
        }
        return t;
      })());
      c = 0xffffffff;
      for (let i = 0; i < bytes.length; i++) c = table[(c ^ bytes[i]) & 0xff] ^ (c >>> 8);
      return (c ^ 0xffffffff) >>> 0;
    }

    function buildZip(files) {
      const enc = new TextEncoder();
      const chunks = [];
      const central = [];
      let offset = 0;
      files.forEach((f) => {
        const nameBytes = enc.encode(f.name);
        const crc = crc32(f.bytes);
        const local = new Uint8Array(30 + nameBytes.length);
        const lv = new DataView(local.buffer);
        lv.setUint32(0, 0x04034b50, true);
        lv.setUint16(4, 20, true);
        lv.setUint16(6, 0, true);
        lv.setUint16(8, 0, true);
        lv.setUint16(10, 0, true); lv.setUint16(12, 0, true);
        lv.setUint32(14, crc, true);
        lv.setUint32(18, f.bytes.length, true);
        lv.setUint32(22, f.bytes.length, true);
        lv.setUint16(26, nameBytes.length, true);
        lv.setUint16(28, 0, true);
        local.set(nameBytes, 30);
        chunks.push(local, f.bytes);

        const cen = new Uint8Array(46 + nameBytes.length);
        const cv = new DataView(cen.buffer);
        cv.setUint32(0, 0x02014b50, true);
        cv.setUint16(4, 20, true); cv.setUint16(6, 20, true);
        cv.setUint16(8, 0, true); cv.setUint16(10, 0, true);
        cv.setUint16(12, 0, true); cv.setUint16(14, 0, true);
        cv.setUint32(16, crc, true);
        cv.setUint32(20, f.bytes.length, true);
        cv.setUint32(24, f.bytes.length, true);
        cv.setUint16(28, nameBytes.length, true);
        cv.setUint32(42, offset, true);
        cen.set(nameBytes, 46);
        central.push(cen);
        offset += local.length + f.bytes.length;
      });
      let centralSize = 0;
      central.forEach((c) => (centralSize += c.length));
      const end = new Uint8Array(22);
      const ev = new DataView(end.buffer);
      ev.setUint32(0, 0x06054b50, true);
      ev.setUint16(8, files.length, true);
      ev.setUint16(10, files.length, true);
      ev.setUint32(12, centralSize, true);
      ev.setUint32(16, offset, true);
      const total = offset + centralSize + 22;
      const out = new Uint8Array(total);
      let pos = 0;
      chunks.forEach((c) => { out.set(c, pos); pos += c.length; });
      central.forEach((c) => { out.set(c, pos); pos += c.length; });
      out.set(end, pos);
      return out;
    }

    function downloadZip() {
      if (!voiceBank.clips.length) return;
      const files = voiceBank.clips.map((clip, i) => ({
        name: `wavs/clip${String(i + 1).padStart(3, "0")}.wav`,
        bytes: clip.bytes,
      }));
      const csv = voiceBank.clips
        .map((clip, i) => `wavs/clip${String(i + 1).padStart(3, "0")}.wav|${clip.transcript.replace(/\|/g, " ").trim()}`)
        .join("\n");
      files.push({ name: "metadata.csv", bytes: new TextEncoder().encode(csv) });
      const zipBytes = buildZip(files);
      const blob = new Blob([zipBytes], { type: "application/zip" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "my_dataset.zip";
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      refreshClipList();
    }

    // ---------- Guided live recorder ----------
    async function startRecordingClip(transcript) {
      if (voiceBank.recording) return;
      const status = document.getElementById("mam-vb-status");
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        voiceBank.recordStream = stream;
        voiceBank.recordChunks = [];
        voiceBank.mediaRecorder = new MediaRecorder(stream);
        voiceBank.mediaRecorder.ondataavailable = (e) => {
          if (e.data && e.data.size) voiceBank.recordChunks.push(e.data);
        };
        voiceBank.mediaRecorder.onstop = async () => {
          const blob = new Blob(voiceBank.recordChunks, { type: "audio/webm" });
          voiceBank.recordStream.getTracks().forEach((t) => t.stop());
          voiceBank.recording = false;
          try {
            const pcm = await resampleTo22050(blob);
            voiceBank.clips.push({ transcript, bytes: encodeWav16(pcm, 22050) });
            refreshClipList();
            if (status) status.textContent = `Clip ${voiceBank.clips.length} saved.`;
          } catch (err) {
            if (status) status.textContent = "Clip failed: " + err.message;
          }
          updateVbButtons();
        };
        voiceBank.mediaRecorder.start();
        voiceBank.recording = true;
        if (status) status.textContent = "● RECORDING — read the prompt aloud now.";
        updateVbButtons();
      } catch (err) {
        voiceBank.recording = false;
        if (status) status.textContent = "Mic permission denied: " + err.message;
        updateVbButtons();
      }
    }

    function stopRecordingClip() {
      if (!voiceBank.recording || !voiceBank.mediaRecorder) return;
      voiceBank.mediaRecorder.stop();
    }

    function updateVbButtons() {
      const rec = document.getElementById("mam-vb-record");
      const stop = document.getElementById("mam-vb-stop");
      const dl = document.getElementById("mam-vb-download");
      const clear = document.getElementById("mam-vb-clear");
      const train = document.getElementById("mam-vb-train");
      if (rec) rec.disabled = voiceBank.recording;
      if (stop) stop.disabled = !voiceBank.recording;
      if (dl) dl.disabled = !voiceBank.clips.length;
      if (clear) clear.disabled = !voiceBank.clips.length;
      if (train) train.disabled = !voiceBank.clips.length;
      
      // Recording indication: change button text and add pulsing class
      if (rec) {
        if (voiceBank.recording) {
          rec.textContent = "● RECORDING…";
          rec.classList.add("mam-recording");
        } else {
          rec.textContent = "● RECORD";
          rec.classList.remove("mam-recording");
        }
      }
    }

    function refreshClipList() {
      const list = document.getElementById("mam-vb-clips");
      if (!list) return;
      list.innerHTML = "";
      voiceBank.clips.forEach((clip, i) => {
        const row = document.createElement("div");
        row.className = "mam-vb-clip-row";
        const num = document.createElement("span");
        num.className = "mam-vb-clip-num";
        num.textContent = `#${i + 1}`;
        const inp = document.createElement("input");
        inp.type = "text";
        inp.value = clip.transcript;
        inp.addEventListener("change", () => {
          clip.transcript = inp.value.trim() || clip.transcript;
        });
        const del = document.createElement("button");
        del.textContent = "×";
        del.title = "Remove clip";
        del.addEventListener("click", () => {
          voiceBank.clips.splice(i, 1);
          refreshClipList();
        });
        row.append(num, inp, del);
        list.appendChild(row);
      });
      const cnt = document.getElementById("mam-vb-count");
      if (cnt) cnt.textContent = String(voiceBank.clips.length);
      updateVbButtons();
    }

    // ---------- File upload with editable transcripts ----------
    function wireUpload() {
      const up = document.getElementById("mam-vb-upload");
      if (!up) return;
      up.addEventListener("change", async () => {
        const files = [...up.files];
        console.log("[MyAI Mic] Upload files selected:", files.map(f => f.name + " (" + f.type + ")"));
        up.value = "";
        const status = document.getElementById("mam-vb-status");
        let imported = 0;
        for (const f of files) {
          console.log("[MyAI Mic] Processing:", f.name, "type:", f.type, "size:", f.size);
          if (!/\.(wav|mp3|m4a|ogg|webm|flac)$/i.test(f.name)) {
            console.log("[MyAI Mic] Skipped (extension):", f.name);
            continue;
          }
          try {
            const pcm = await resampleTo22050(f);
            voiceBank.clips.push({
              transcript: f.name.replace(/\.[^.]+$/, "").replace(/[_-]+/g, " "),
              bytes: encodeWav16(pcm, 22050),
            });
            imported++;
            console.log("[MyAI Mic] Imported:", f.name);
          } catch (err) {
            console.error("[MyAI Mic] Failed to import:", f.name, err);
            status.textContent = `Failed ${f.name}: ${err.message}`;
          }
        }
        if (imported > 0) {
          status.textContent = `Imported ${imported} file(s) — edit the transcripts below.`;
        }
        refreshClipList();
      });
    }

    // ---------- Model upload (trained .onnx + .onnx.json) ----------
    function wireModelUpload() {
      const up = document.getElementById("mam-vb-model-upload");
      if (!up) return;
      up.addEventListener("change", async () => {
        const files = [...up.files];
        console.log("[MyAI Mic] Model files selected:", files.map(f => f.name + " (" + f.type + ")"));
        up.value = "";
        const status = document.getElementById("mam-vb-status");

        const onnxFiles = files.filter(f => f.name.endsWith(".onnx"));
        const jsonFiles = files.filter(f => f.name.endsWith(".onnx.json") || f.name.endsWith(".json"));

        if (onnxFiles.length === 0 || jsonFiles.length === 0) {
          status.textContent = "Please select both .onnx and .onnx.json files together";
          return;
        }

        const formData = new FormData();
        for (const f of files) {
          formData.append("files", f);
        }

        try {
          status.textContent = "Uploading model...";
          const resp = await fetch("http://127.0.0.1:5000/upload-model", {
            method: "POST",
            body: formData,
          });
          const result = await resp.json();
          if (resp.ok) {
            status.textContent = `✅ ${result.message} — click ↻ to refresh voice list`;
            console.log("[MyAI Mic] Model upload result:", result);
          } else {
            status.textContent = "Upload failed: " + (result.detail || "Unknown error");
            console.error("[MyAI Mic] Model upload failed:", result);
          }
        } catch (err) {
          console.error("[MyAI Mic] Model upload error:", err);
          status.textContent = "Upload error: " + err.message + " (is server running?)";
        }
      });
    }

    // ---------- Drawer UI ----------
    const vbDrawer = document.createElement("div");
    vbDrawer.id = "mam-voice-bank";
    vbDrawer.hidden = true;
    vbDrawer.innerHTML = `
      <div class="mam-vb-head">
        <span class="mam-vb-title">VOICE BANK — train your own voice (free)</span>
        <button id="mam-vb-close" title="Close">×</button>
      </div>

      <div class="mam-vb-section">
        <div class="mam-vb-label">ACTIVE VOICE</div>
        <div id="mam-vb-status" class="mam-voice-status ok">● READY — press RECORD</div>
        <div class="mam-vb-row">
          <select id="mam-voice-select"></select>
          <button id="mam-vb-refresh" class="mam-btn-secondary" title="Re-scan local voice server">↻</button>
        </div>
        <div id="mam-voice-status" class="mam-voice-status ok">● FREE BUILT-IN VOICE (Google TTS)</div>
        <div class="mam-vb-hint">Trained voices come from the local Piper server on
        127.0.0.1:5000 — start it with <b>server/piper_local_server.py</b>.</div>
      </div>

      <div class="mam-vb-section">
        <div class="mam-vb-label">1 · LIVE RECORDER — read each prompt aloud</div>
        <div class="mam-vb-prompt" id="mam-vb-prompt">${VOICE_BANK_PROMPTS[0]}</div>
        <div class="mam-vb-row">
          <button id="mam-vb-record" class="mam-btn-primary">● RECORD</button>
          <button id="mam-vb-stop" class="mam-btn-secondary" disabled>■ STOP</button>
          <button id="mam-vb-next" class="mam-btn-secondary">NEXT PROMPT →</button>
        </div>
        <div class="mam-vb-hint">Aim for 10–20 clips (30+ is even better). More clips = closer to your real voice.</div>
        <div class="mam-vb-label" style="margin-top: 12px;">CLIPS (<span id="mam-vb-count">0</span>) — check the transcripts</div>
        <div id="mam-vb-clips" class="mam-vb-clips"></div>
        <div class="mam-vb-row">
          <button id="mam-vb-clear" class="mam-btn-secondary" disabled>CLEAR ALL</button>
          <button id="mam-vb-download" class="mam-btn-primary" disabled>⬇ DOWNLOAD TRAINING ZIP (my_dataset.zip)</button>
        </div>
      </div>

      <div class="mam-vb-section">
        <div class="mam-vb-label">2 · UPLOAD AUDIO FILES FOR TRAINING (wav, mp3, m4a, ogg, flac...)</div>
        <input type="file" id="mam-vb-upload" multiple accept="audio/*" />
      </div>

      <div class="mam-vb-section">
        <div class="mam-vb-label">3 · UPLOAD TRAINED MODEL (.onnx + .onnx.json)</div>
        <input type="file" id="mam-vb-model-upload" multiple accept=".onnx,.json" />
        <div class="mam-vb-hint">Select both .onnx and .onnx.json files together. They'll be copied to the local server's voices folder.</div>
      </div>

      <div class="mam-vb-section">
        <div class="mam-vb-label">4 · TRAIN ON GOOGLE COLAB (free T4 GPU)</div>
        <div class="mam-vb-row">
          <button id="mam-vb-train" class="mam-btn-primary" disabled>🚀 TRAIN MY VOICE ON COLAB</button>
        </div>
        <div class="mam-vb-hint">Records go through noise cancellation before training. Download your ZIP,
        open Colab via the button above, upload it, click Train, then download your ONNX voice.</div>
      </div>
    `;
    bar.appendChild(vbDrawer);

    document.getElementById("mam-vb-close").addEventListener("click", () => {
      vbDrawer.hidden = true;
    });

    document.getElementById("mam-vb-refresh").addEventListener("click", refreshVoiceList);

    document.getElementById("mam-voice-select").addEventListener("change", (e) => {
      setSelectedVoice(e.target.value);
    });

    document.getElementById("mam-vb-record").addEventListener("click", async () => {
      const transcript = document.getElementById("mam-vb-prompt").textContent.trim();
      try { await startRecordingClip(transcript); } catch (err) {
        const status = document.getElementById("mam-vb-status");
        if (status) status.textContent = "Record error: " + err.message;
      }
    });

    document.getElementById("mam-vb-stop").addEventListener("click", stopRecordingClip);

    document.getElementById("mam-vb-next").addEventListener("click", () => {
      voiceBank.currentPromptIndex = (voiceBank.currentPromptIndex + 1) % VOICE_BANK_PROMPTS.length;
      document.getElementById("mam-vb-prompt").textContent = VOICE_BANK_PROMPTS[voiceBank.currentPromptIndex];
    });

    document.getElementById("mam-vb-clear").addEventListener("click", () => {
      voiceBank.clips = [];
      refreshClipList();
      document.getElementById("mam-vb-status").textContent = "Cleared all clips.";
    });

    document.getElementById("mam-vb-download").addEventListener("click", downloadZip);

    const COLAB_URL = "https://colab.research.google.com/github/RAMALINGESHWAR-BATHINI/AI-mic/blob/main/colab/train_my_voice.ipynb";

    document.getElementById("mam-vb-train").addEventListener("click", () => {
      console.log("[MyAI Mic] Train button clicked, clips:", voiceBank.clips.length);
      if (!voiceBank.clips.length) {
        console.log("[MyAI Mic] No clips to train");
        return;
      }
      try {
        const zipBytes = buildZip(
          voiceBank.clips.map((clip, i) => ({
            name: `wavs/clip${String(i + 1).padStart(3, "0")}.wav`,
            bytes: clip.bytes,
          }))
        );
        console.log("[MyAI Mic] ZIP built, size:", zipBytes.length);
        const blob = new Blob([zipBytes], { type: "application/zip" });

        // Auto-download the zip
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = "my_dataset.zip";
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 5000);

        // Open Colab
        window.open(COLAB_URL, "_blank");

        // Update status
        const status = document.getElementById("mam-vb-status");
        if (status) status.textContent = "✅ Dataset downloaded as my_dataset.zip — upload it in Colab";
      } catch (err) {
        console.error("[MyAI Mic] Train error:", err);
        const status = document.getElementById("mam-vb-status");
        if (status) status.textContent = "Train error: " + err.message;
      }
    });

    wireUpload();
    wireModelUpload();

    const vbBtn = document.createElement("button");
    vbBtn.id = "mam-voicebank-btn";
    vbBtn.className = "mam-btn-secondary mam-vb-toggle";
    vbBtn.textContent = "🎙 VOICE BANK";
    vbBtn.addEventListener("click", () => {
      vbDrawer.hidden = !vbDrawer.hidden;
      if (!vbDrawer.hidden) {
        refreshVoiceList();
        refreshClipList();
      }
    });
    document.querySelector(".mam-chips-row").appendChild(vbBtn);

    refreshVoiceList();
  }

  // ---- INITIAL LOAD: read settings, then create bar if enabled ----
  try {
    chrome.storage.sync.get({ micEnabled: true, lang: "auto", rate: 1.3 }, initBar);

    // ---- STORAGE LISTENER: react to popup toggles ----
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "sync") return;
      if (changes.lang) {
        currentLang = changes.lang.newValue;
        warmFloorPhrases();
      }
      if (changes.rate) {
        currentRate = changes.rate.newValue;
        pushRate(currentRate);
      }
      if (changes.micEnabled) {
        const newVal = changes.micEnabled.newValue;
        if (newVal) {
          // Toggle ON: re-read all settings and create bar
          chrome.storage.sync.get({ micEnabled: true, lang: "auto", rate: 1.3 }, initBar);
        } else {
          // Toggle OFF: remove bar
          const bar = document.getElementById("my-ai-mic-bar");
          if (bar) bar.remove();
        }
      }
    });
  } catch (_) {}
})();