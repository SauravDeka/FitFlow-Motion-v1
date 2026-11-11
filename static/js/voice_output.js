(() => {
  const speech = window.speechSynthesis;
  if (!speech) {
    window.fitflowVoice = {
      available: false,
      announce: () => false,
      playServerAudio: (audio, text, contentType = "audio/mpeg") => {
        if (audio) {
          const player = new Audio(`data:${contentType};base64,${audio}`);
          player.play().catch(() => {});
          return true;
        }
        return false;
      },
      cancel: () => {},
    };
    return;
  }

  let candidateKey = "";
  let candidateSamples = 0;
  let lastSpokenKey = "";
  let lastSpokenAt = 0;
  let activeAudio = null;

  const announce = (text, options = {}) => {
    const message = String(text || "").replace(/[·•]/g, ", ").replace(/\s+/g, " ").trim();
    if (!message) return false;

    const key = options.key || message.toLowerCase();
    const requiredSamples = options.requiredSamples ?? 1;
    if (key === candidateKey) candidateSamples += 1;
    else {
      candidateKey = key;
      candidateSamples = 1;
    }
    if (!options.priority && candidateSamples < requiredSamples) return false;

    const now = Date.now();
    const cooldown = options.cooldownMs ?? 15_000;
    const minimumGap = options.minimumGapMs ?? 8_000;
    if (!options.priority && key === lastSpokenKey && now - lastSpokenAt < cooldown) return false;
    if (!options.priority && now - lastSpokenAt < minimumGap) return false;
    if (speech.speaking && !options.priority) return false;
    if (options.priority) speech.cancel();

    const utterance = new SpeechSynthesisUtterance(message);
    utterance.lang = "en-US";
    utterance.rate = options.calm ? 0.88 : 0.96;
    utterance.pitch = options.calm ? 0.92 : 1;
    const voices = speech.getVoices();
    const preferredVoice = voices.find((voice) => /^en-US/i.test(voice.lang))
      || voices.find((voice) => /^en/i.test(voice.lang));
    if (preferredVoice) utterance.voice = preferredVoice;
    speech.speak(utterance);

    lastSpokenKey = key;
    lastSpokenAt = now;
    candidateKey = "";
    candidateSamples = 0;
    return true;
  };

  const playServerAudio = (audio, text, contentType = "audio/mpeg") => {
    if (!audio) return announce(text, { priority: true });
    speech.cancel();
    if (activeAudio) activeAudio.pause();
    activeAudio = new Audio(`data:${contentType};base64,${audio}`);
    activeAudio.play().catch(() => announce(text, { priority: true }));
    return true;
  };

  window.fitflowVoice = {
    available: true,
    announce,
    playServerAudio,
    cancel: () => {
      speech.cancel();
      if (activeAudio) activeAudio.pause();
      activeAudio = null;
    },
  };
})();
