(() => {
  const TARGET_SR = 48000;
  let audioCtx = null;
  let virtualDest = null;
  let activeSource = null;
  let isMuted = false;
  let playbackRate = 1.3; // default faster until popup setting arrives

  function ensureAudioGraph() {
    if (!audioCtx) {
      audioCtx = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: TARGET_SR,
      });
      virtualDest = audioCtx.createMediaStreamDestination();
    }
    if (audioCtx.state === "suspended") {
      audioCtx.resume();
    }
    return virtualDest.stream;
  }

  const origGetUserMedia = navigator.mediaDevices.getUserMedia.bind(
    navigator.mediaDevices
  );

  navigator.mediaDevices.getUserMedia = async (constraints) => {
    if (!constraints || !constraints.audio) {
      return origGetUserMedia(constraints);
    }

    const vStream = ensureAudioGraph();

    if (constraints.video) {
      try {
        const videoOnly = await origGetUserMedia({
          video: constraints.video,
          audio: false,
        });
        videoOnly.getVideoTracks().forEach((track) => vStream.addTrack(track));
      } catch (err) {
        console.warn("[My AI Mic] Video track unavailable, audio-only.", err);
      }
    }

    console.log("[My AI Mic] Virtual 48 kHz microphone connected to call.");
    return vStream;
  };

  async function playIntoCall(arrayBuffer, interrupt = true) {
    if (isMuted) return;
    ensureAudioGraph();

    if (interrupt && activeSource) {
      try {
        activeSource.stop();
      } catch (_) {}
      activeSource = null;
    }

    const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer.slice(0));
    const source = audioCtx.createBufferSource();
    source.buffer = audioBuffer;
    source.playbackRate.value = playbackRate;
    source.connect(virtualDest);

    activeSource = source;
    source.onended = () => {
      if (activeSource === source) activeSource = null;
      window.postMessage({ type: "MY_AI_MIC_DONE" }, "*");
    };
    source.start(0);
  }

  window.addEventListener("message", async (event) => {
    if (event.source !== window || !event.data) return;

    if (event.data.type === "MY_AI_MIC_PLAY_AUDIO") {
      try {
        await playIntoCall(event.data.audio, event.data.interrupt);
      } catch (err) {
        console.error("[My AI Mic] playback failed", err);
        window.postMessage({ type: "MY_AI_MIC_ERROR", error: String(err) }, "*");
      }
    } else if (event.data.type === "MY_AI_MIC_STOP") {
      if (activeSource) {
        try {
          activeSource.stop();
        } catch (_) {}
        activeSource = null;
      }
    } else if (event.data.type === "MY_AI_MIC_MUTE") {
      isMuted = event.data.muted;
      if (isMuted && activeSource) {
        try {
          activeSource.stop();
        } catch (_) {}
        activeSource = null;
      }
    } else if (event.data.type === "MY_AI_MIC_RATE") {
      const r = Number(event.data.rate);
      if (Number.isFinite(r) && r > 0) playbackRate = r;
    }
  });
})();
