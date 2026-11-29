(() => {
  const audioCache = new Map();
  let activeAudio = null, voiceRequest = 0;
  const voice = { available: true, cancel() {
    voiceRequest++;
    if (activeAudio) { activeAudio.pause(); activeAudio = null; }
  }};
  function loadCue(cue) {
    if (!audioCache.has(cue)) {
      const pending = fetch(`/breathwork/voice/${cue}`).then(async response => {
        if (!response.ok || !response.headers.get('content-type')?.includes('audio/')) throw new Error('Voice unavailable');
        return URL.createObjectURL(await response.blob());
      }).catch(error => { audioCache.delete(cue); throw error; });
      audioCache.set(cue, pending);
    }
    return audioCache.get(cue);
  }
  function playVoice(url) {
    activeAudio = new Audio(url);
    activeAudio.play().catch(() => {
      document.getElementById('camera-status').textContent = 'Voice could not play. Visual guidance is still available.';
    });
  }
  // Cache these short clips in the same server voice used by Silent Sit.
  ['inhale', 'exhale', 'prepare', 'pause', 'resume', 'stop', 'complete'].forEach(cue => loadCue(cue).catch(() => {}));
  const voiceOptions = {
    guidance: document.getElementById('guidance-voice-enabled'),
  };
  let activeVoiceCategory = null;
  let cueMode = 'voice';
  try {
    const saved = sessionStorage.getItem('breathwork-cue-mode');
    cueMode = ['voice', 'beep', 'off'].includes(saved) ? saved
      : sessionStorage.getItem('breathwork-voice-breathing') === 'off' ? 'off' : 'voice';
  } catch (_) {}
  let beepContext = null, activeBeep = null;
  function stopBeep() {
    if (activeBeep) { try { activeBeep.stop(); } catch (_) {} activeBeep = null; }
  }
  function unlockBeep() {
    try {
      const AudioContext = window.AudioContext || window.webkitAudioContext;
      if (!beepContext && AudioContext) beepContext = new AudioContext();
      if (beepContext?.state === 'suspended') beepContext.resume().catch(() => {});
    } catch (_) {}
  }
  function playBeep() {
    if (!beepContext || beepContext.state !== 'running') return;
    stopBeep();
    const oscillator = beepContext.createOscillator(), gain = beepContext.createGain();
    const now = beepContext.currentTime;
    oscillator.type = 'sine'; oscillator.frequency.value = 660;
    gain.gain.setValueAtTime(0, now);
    gain.gain.linearRampToValueAtTime(0.35, now + 0.025);
    gain.gain.setValueAtTime(0.35, now + 0.12);
    gain.gain.linearRampToValueAtTime(0, now + 0.3);
    oscillator.connect(gain); gain.connect(beepContext.destination);
    activeBeep = oscillator;
    oscillator.onended = () => {
      oscillator.disconnect(); gain.disconnect();
      if (activeBeep === oscillator) activeBeep = null;
    };
    oscillator.start(now); oscillator.stop(now + 0.32);
  }
  const modeButtons = document.querySelectorAll('[data-breathing-sound]');
  const updateMode = () => modeButtons.forEach(button => {
    button.setAttribute('aria-pressed', String(button.dataset.breathingSound === cueMode));
  });
  updateMode();
  modeButtons.forEach(button => button.addEventListener('click', () => {
    cueMode = button.dataset.breathingSound;
    stopBeep();
    if (activeVoiceCategory === 'breathing') { voice.cancel(); activeVoiceCategory = null; }
    if (cueMode === 'beep') unlockBeep();
    updateMode();
    try { sessionStorage.setItem('breathwork-cue-mode', cueMode); } catch (_) {}
  }));
  const voiceEnabled = (category) => category === 'breathing' ? cueMode === 'voice'
    : voiceOptions[category].getAttribute('aria-pressed') === 'true';
  for (const [category, button] of Object.entries(voiceOptions)) {
    const update = (enabled) => {
      button.setAttribute('aria-pressed', String(enabled));
      button.title = enabled ? 'Mute voice' : 'Turn voice on';
      button.querySelector('.voice-toggle-state').textContent = enabled ? 'On' : 'Off';
    };
    try { update(sessionStorage.getItem(`breathwork-voice-${category}`) !== 'off'); } catch (_) { update(true); }
    button.addEventListener('click', () => {
      const enabled = !voiceEnabled(category);
      update(enabled);
      try { sessionStorage.setItem(`breathwork-voice-${category}`, enabled ? 'on' : 'off'); } catch (_) {}
      if (!enabled && activeVoiceCategory === category) {
        voice?.cancel(); activeVoiceCategory = null;
      }
    });
  }
  const speak = async (cue, category = 'guidance') => {
    if (!voiceEnabled(category)) return;
    voice.cancel();
    activeVoiceCategory = category;
    const request = voiceRequest, requestedAt = performance.now();
    try {
      const url = await loadCue(cue);
      if (request !== voiceRequest || !voiceEnabled(category)) return;
      // Never play a late inhale/exhale instruction in the wrong phase.
      if (category === 'breathing' && performance.now() - requestedAt > 1200) return;
      playVoice(url);
    } catch (_) {
      if (request === voiceRequest) document.getElementById('camera-status').textContent = 'Voice is temporarily unavailable. Visual guidance is still available.';
    }
  };
  let spokenBreath = null;
  const $ = (id) => document.getElementById(id);
  const video = $('camera-preview'), music = $('meditation-music');
  const overlay = $('breathwork-pose-overlay'), context = overlay.getContext('2d');
  const placeholder = $('breathwork-camera-placeholder');
  const connections = [[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[24,26],[25,27],[26,28],[27,29],[28,30],[29,31],[30,32],[27,31],[28,32]];
  const drawPose = (landmarks) => {
    context.clearRect(0, 0, overlay.width, overlay.height);
    if (!landmarks?.length) return;
    context.lineWidth = Math.max(3, overlay.width / 180);
    context.strokeStyle = "#31d158";
    for (const [a, b] of connections) {
      if ((landmarks[a]?.visibility ?? 0) < 0.55 || (landmarks[b]?.visibility ?? 0) < 0.55) continue;
      context.beginPath();
      context.moveTo(landmarks[a].x * overlay.width, landmarks[a].y * overlay.height);
      context.lineTo(landmarks[b].x * overlay.width, landmarks[b].y * overlay.height);
      context.stroke();
    }
    context.fillStyle = "#2563eb";
    for (const point of landmarks) {
      if ((point.visibility ?? 0) < 0.55) continue;
      context.beginPath();
      context.arc(point.x * overlay.width, point.y * overlay.height, Math.max(4, overlay.width / 110), 0, Math.PI * 2);
      context.fill();
    }
  };

  const start = $('camera-start'), stop = $('camera-stop'), pause = $('breathwork-pause');
  const phase = $('breathing-phase'), count = $('breathing-count'), status = $('camera-status');
  const total = Number(document.body.dataset.sessionDuration) * 60000;
  const capture = document.createElement('canvas'), ctx = capture.getContext('2d');
  let stream = null, socket = null, state = 'idle', elapsed = 0, lastTick = 0;
  let readySince = null, lastResult = 0, lastSent = 0, pending = false, generation = 0;
  let sessionHasStarted = false, personVisible = true;
  let previousPhase = '';
  const breathingStages = [
    { label: 'Breathe in', cue: 'inhale', duration: 5 },
    { label: 'Breathe in', cue: null, duration: 0.5 },
    { label: 'Breathe out', cue: 'exhale', duration: 5 },
    { label: 'Breathe out', cue: null, duration: 0.5 },
  ];
  const cycleSeconds = breathingStages.reduce((sum, stage) => sum + stage.duration, 0);
  function breathingFrame(seconds) {
    const time = Math.max(0, seconds);
    let phaseTime = time % cycleSeconds;
    let index = 0;
    while (index < breathingStages.length - 1 && phaseTime >= breathingStages[index].duration) {
      phaseTime -= breathingStages[index].duration;
      index++;
    }
    const duration = breathingStages[index].duration;
    const eased = (1 - Math.cos(Math.PI * phaseTime / duration)) / 2;
    // The transition delays the next cue, without instructing a breath hold.
    const expansion = index === 0 ? eased : index === 1 ? 1 : index === 2 ? 1 - eased : 0;
    return { index, radius: 55 + 78 * expansion, remaining: Math.max(1, Math.ceil(duration - phaseTime - 1e-9)),
      phaseKey: Math.floor(time / cycleSeconds) * breathingStages.length + index };
  }
  function draw(seconds) {
    // The session clock is the only animation clock, so pauses freeze the circle.
    const frame = breathingFrame(seconds);
    $('breathing-disc').setAttribute('r', frame.radius.toFixed(3));
    $('breathing-circle').dataset.phase = String(frame.index);
  }
  function label(text) { if (previousPhase !== text) { phase.textContent = text; previousPhase = text; } }
  function render() {
    const remaining = Math.ceil(Math.max(0, total - elapsed) / 1000);
    $('meditation-timer').textContent = `${String(Math.floor(remaining / 60)).padStart(2, '0')}:${String(remaining % 60).padStart(2, '0')}`;
    $('meditation-progress').style.width = `${Math.min(100, elapsed / total * 100)}%`;
    draw(elapsed / 1000);
    if (state === 'running') {
      const frame = breathingFrame(elapsed / 1000);
      const stage = breathingStages[frame.index];
      label(stage.label);
      if (spokenBreath !== frame.phaseKey) {
        spokenBreath = frame.phaseKey;
        if (stage.cue) {
          if (cueMode === 'beep') playBeep();
          else if (cueMode === 'voice') speak(stage.cue, 'breathing');
        }
      }
      const seconds = stage.cue ? frame.remaining : 1;
      count.textContent = `${seconds} ${seconds === 1 ? 'second' : 'seconds'}`;
    }
  }
  function release() {
    stopBeep();
    voice?.cancel();
    generation++;
    socket?.disconnect(); socket = null;
    stream?.getTracks().forEach(track => track.stop()); stream = null;
    video.srcObject = null; pending = false; readySince = null;
    music?.pause();
    drawPose(null); placeholder.hidden = false;
  }
  function finish(completed) {
    state = completed ? 'complete' : 'stopped';
    release(); start.disabled = false; start.textContent = 'Start again';
    stop.disabled = true; pause.disabled = true; pause.textContent = 'Pause';
    label(completed ? 'Session complete' : 'Session stopped');
    speak(completed ? 'complete' : 'stop');
    count.textContent = 'Return to your natural breathing.';
    status.textContent = 'Camera is off';
    $('timer-caption').textContent = completed ? 'Breathwork complete.' : 'Session ended.';
    $('tracking-message').textContent = 'Posture tracking has stopped.';
  }
  function freeze(reason) {
    stopBeep();
    if (state !== 'running' && state !== 'preparing') return;
    voice?.cancel();
    state = 'paused'; readySince = null; music?.pause();
    label('Paused'); count.textContent = reason;
    speak('pause');
    pause.textContent = 'Resume'; pause.disabled = false;
    $('timer-caption').textContent = 'Timer and breathing guide paused together.';
  }
  function resultReceived(result, now) {
    drawPose(result?.error ? null : result?.landmarks);
    if (result?.error) { readySince = null; freeze(result.error); status.textContent = result.error; return; }
    personVisible = result?.pose_detected !== false;
    lastResult = now;
    const posture = result?.posture || {};
    document.querySelectorAll('#meditation-readiness-list [data-check]').forEach(item => {
      const value = posture[item.dataset.check];
      item.dataset.state = value === true ? 'good' : value === false ? 'adjust' : 'unavailable';
      item.querySelector('i').textContent = value === true ? '✓' : value === false ? '•' : '–';
    });
    $('tracking-message').textContent = posture.message || result?.message || 'Keep your seated posture visible.';
    $('meditation-stability-status').textContent = posture.body_stable ? 'Body steady' : 'Checking body stability';
    if (state !== 'preparing') return;
    if (!posture.posture_good) {
      readySince = null; count.textContent = 'Waiting for a comfortable, steady seated posture.'; return; }
    readySince ??= now;
    const readyRemaining = Math.ceil((5000 - (now - readySince)) / 1000);
    count.textContent = `Hold your seated posture · ${Math.max(0, readyRemaining)} seconds`;
    if (readyRemaining <= 0) {
      sessionHasStarted = true;
      socket?.emit('coach_event', {event: 'meditation_tracking_started'});
      spokenBreath = null;
      state = 'running'; lastTick = performance.now(); pause.disabled = false; pause.textContent = 'Pause';
      status.textContent = 'Breathwork started · camera tracking active';
      $('timer-caption').textContent = 'Timer and breathing guide are synchronized.';
      if (music) { music.volume = 0.35; music.play().catch(() => { status.textContent = 'Breathwork started. Music playback was blocked by the browser.'; }); }
    }
  }
  function tick(now) {
    if (state === 'running') {
      if (document.hidden || !socket?.connected || now - lastResult > 3000) freeze('Tracking interrupted. Resume when you are ready.');
      else { elapsed = Math.min(total, elapsed + Math.max(0, now - lastTick)); if (elapsed >= total) finish(true); }
    }
    lastTick = now;
    if (state === 'preparing' && now - lastResult > 1500) readySince = null;
    render();
    if (stream && socket?.connected && !pending && now - lastSent >= 150 && video.readyState >= 2 && video.videoWidth) {
      lastSent = now; pending = true;
      const token = generation;
      capture.width = 480; capture.height = Math.max(1, Math.round(video.videoHeight * 480 / video.videoWidth));
      ctx.drawImage(video, 0, 0, capture.width, capture.height);
      socket.timeout(3000).emit('video_frame', {frame: capture.toDataURL('image/jpeg', .62)}, (error, result) => {
        if (token !== generation) return;
        pending = false;
        if (error) { readySince = null; freeze('Tracking timed out. Resume to try again.'); return; }
        resultReceived(result, performance.now());
      });
    }
    requestAnimationFrame(tick);
  }
  start.addEventListener('click', async () => {
    if (cueMode === 'beep') unlockBeep();
    release(); const token = generation;
    sessionHasStarted = false; personVisible = true;
    elapsed = 0; state = 'preparing'; start.disabled = true; stop.disabled = false;
    label('Settle into your seat'); count.textContent = 'The circle starts only after your posture is ready.';
    spokenBreath = null;
    speak('prepare');
    status.textContent = voice?.available ? 'Requesting camera access…' : 'Voice is unavailable in this browser. Visual guidance will still work.';
    try {
      if (!window.io) throw new Error('Live tracking could not load. Refresh and try again.');
      const acquired = await navigator.mediaDevices.getUserMedia({video: {width: {ideal: 640}, height: {ideal: 480}, facingMode: 'user'}, audio: false});
      if (token !== generation) { acquired.getTracks().forEach(track => track.stop()); return; }
      stream = acquired; video.srcObject = stream; await video.play();
      if (token !== generation) return;
      overlay.width = video.videoWidth; overlay.height = video.videoHeight;
      video.parentElement.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
      placeholder.hidden = true;
      if (music) music.currentTime = 0;
      socket = window.io({transports: ['websocket', 'polling']});
      // Receive the same server-generated seated guidance as Silent Sit.
      socket.on('coach_voice', (payload) => {
        if (sessionHasStarted && (payload?.event !== 'meditation_out_of_frame' || personVisible)) return;
        if (!voiceEnabled('guidance') || !payload?.text || !['preparing', 'running'].includes(state)) return;
        if (!payload.audio) return; // Keep one voice even when server speech fails.
        voice.cancel();
        activeVoiceCategory = 'guidance';
        playVoice(`data:${payload.content_type || 'audio/mpeg'};base64,${payload.audio}`);
      });
      socket.on('connect', () => { lastResult = performance.now(); readySince = null; status.textContent = 'Camera active · checking seated posture'; if (sessionHasStarted) socket.emit('coach_event', {event: 'meditation_tracking_started'}); });
      socket.on('disconnect', () => { drawPose(null); pending = false; readySince = null; freeze('Tracking disconnected. Resume after reconnecting.'); });
      socket.on('connect_error', () => { freeze('Could not connect to tracking. Check the server and retry.'); });
      stream.getVideoTracks()[0]?.addEventListener('ended', () => finish(false));
    } catch (error) {
      if (token !== generation) return;
      finish(false); status.textContent = error.name === 'NotAllowedError' ? 'Camera access denied. Allow camera access and try again.' : error.message;
    }
  });
  pause.addEventListener('click', () => {
    if (cueMode === 'beep') unlockBeep();
    if (state === 'running') freeze('Resume when you are ready.');
    else if (state === 'paused') {
      state = 'preparing'; readySince = null; pause.disabled = true; label('Settle into your seat');
      count.textContent = 'Checking seated posture before resuming.';
      speak('resume');
    }
  });
  stop.addEventListener('click', () => finish(false));
  document.addEventListener('visibilitychange', () => { if (document.hidden) freeze('Session paused while this tab is hidden.'); });
  window.addEventListener('pagehide', release);
  draw(0); requestAnimationFrame(tick);
})();

