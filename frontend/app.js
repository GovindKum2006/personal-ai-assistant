/* J.A.R.V.I.S. Responsive Web & Android PWA Controller
 * Real two-way Web Speech + Web Audio VAD + Barge-In Interruption + FastAPI Client
 */

(() => {
  "use strict";

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition || null;

  const state = {
    apiBase: "",
    language: localStorage.getItem("jarvis_lang") || "auto",
    voiceProfile: localStorage.getItem("jarvis_voice_profile") || "auto",
    voiceRate: parseInt(localStorage.getItem("jarvis_voice_rate") || "175", 10),
    continuousEnabled: true,
    voiceRunning: false,
    muted: false,
    isSpeaking: false,
    speakingStartedAt: 0,
    lastSpeechEndedAt: 0,
    lastSpokenText: "",
    uiState: "idle", // idle | listening | processing | speaking | interrupted
    aiMode: "ONLINE AI",
    micEnergy: 0,
    speakerEnergy: 0,
    noiseFloor: 0.025,
    bargeStreak: 0,
    lastSentNorm: "",
    lastSentAt: 0,
    inFlight: false,
    deferredInstallPrompt: null,
    activeTab: "tasks",
  };

  // Audio & recognition handles
  let audioCtx = null;
  let micStream = null;
  let micAnalyser = null;
  let micDataArray = null;
  let recognition = null;
  let activeAudio = null;
  let activeAudioUrl = null;
  let ttsAbortController = null;
  let wavePhase = 0;

  // DOM helpers
  const $ = (id) => document.getElementById(id);
  const el = {
    sidebar: $("sidebar"),
    sidebarOverlay: $("sidebarOverlay"),
    openSidebarBtn: $("openSidebarBtn"),
    closeSidebarBtn: $("closeSidebarBtn"),
    voiceStateBadge: $("voiceStateBadge"),
    voiceStateDetail: $("voiceStateDetail"),
    connPill: $("connPill"),
    jarvisOrb: $("jarvisOrb"),
    waveformCanvas: $("waveformCanvas"),
    startVoiceBtn: $("startVoiceBtn"),
    stopVoiceBtn: $("stopVoiceBtn"),
    continuousToggle: $("continuousToggle"),
    muteToggle: $("muteToggle"),
    stopSpeakingBtn: $("stopSpeakingBtn"),
    langGroup: $("langGroup"),
    openMemoryBtn: $("openMemoryBtn"),
    openSettingsBtn: $("openSettingsBtn"),
    installPwaBtn: $("installPwaBtn"),
    sidebarAiStatus: $("sidebarAiStatus"),
    greetingTitle: $("greetingTitle"),
    mobileSubStatus: $("mobileSubStatus"),
    aiModePill: $("aiModePill"),
    activityPill: $("activityPill"),
    chatFeed: $("chatFeed"),
    confirmBanner: $("confirmBanner"),
    confirmPromptText: $("confirmPromptText"),
    confirmYesBtn: $("confirmYesBtn"),
    confirmNoBtn: $("confirmNoBtn"),
    liveTranscript: $("liveTranscript"),
    pttMicBtn: $("pttMicBtn"),
    textInput: $("textInput"),
    sendBtn: $("sendBtn"),
    settingsModal: $("settingsModal"),
    closeSettingsBtn: $("closeSettingsBtn"),
    backendUrlInput: $("backendUrlInput"),
    voiceProfileSelect: $("voiceProfileSelect"),
    voiceRateSlider: $("voiceRateSlider"),
    voiceRateVal: $("voiceRateVal"),
    testBackendBtn: $("testBackendBtn"),
    saveSettingsBtn: $("saveSettingsBtn"),
    memoryModal: $("memoryModal"),
    closeMemoryBtn: $("closeMemoryBtn"),
    memoryBody: $("memoryBody"),
  };

  // ------------------------------------------------------------------
  // Initialization & Config
  // ------------------------------------------------------------------

  function initApiBase() {
    const params = new URLSearchParams(window.location.search);
    const paramApi = (params.get("api") || "").trim().replace(/\/+$/, "");
    if (paramApi) {
      localStorage.setItem("jarvis_api_url", paramApi);
    }
    const saved = (localStorage.getItem("jarvis_api_url") || "").trim().replace(/\/+$/, "");
    const fallback = ((window.JARVIS_CONFIG && window.JARVIS_CONFIG.DEFAULT_BACKEND_URL) || "").trim().replace(/\/+$/, "");
    state.apiBase = saved || fallback;
  }

  function apiUrl(path) {
    return `${state.apiBase}${path}`;
  }

  function registerPWA() {
    if ("serviceWorker" in navigator) {
      navigator.serviceWorker.register("/sw.js").catch(() => {});
    }
    window.addEventListener("beforeinstallprompt", (e) => {
      e.preventDefault();
      state.deferredInstallPrompt = e;
      el.installPwaBtn.classList.remove("hidden");
    });
    el.installPwaBtn.addEventListener("click", async () => {
      if (!state.deferredInstallPrompt) return;
      state.deferredInstallPrompt.prompt();
      await state.deferredInstallPrompt.userChoice;
      state.deferredInstallPrompt = null;
      el.installPwaBtn.classList.add("hidden");
    });
  }

  // ------------------------------------------------------------------
  // UI Status & Chat Rendering
  // ------------------------------------------------------------------

  function setUiState(mode, detail) {
    state.uiState = mode;
    const labels = {
      idle: ["● IDLE", "READY", "state-ready"],
      listening: ["● LISTENING", "LISTENING", "state-listening"],
      processing: ["● THINKING", "THINKING...", "state-thinking"],
      speaking: ["● SPEAKING", "SPEAKING", "state-speaking"],
      interrupted: ["● INTERRUPTED", "INTERRUPTED", "state-listening"],
    };
    const [badge, pill, pillClass] = labels[mode] || labels.idle;
    el.voiceStateBadge.textContent = badge;
    el.voiceStateBadge.className = `status-dot ${mode}`;
    el.jarvisOrb.className = `jarvis-orb ${mode}`;
    el.activityPill.textContent = pill;
    el.activityPill.className = `pill ${pillClass}`;
    if (detail) {
      el.voiceStateDetail.textContent = detail;
      el.mobileSubStatus.textContent = detail;
    }
  }

  function updateAiModeUi(mode, modelName = "", apiError = "") {
    state.aiMode = mode || "ONLINE AI";
    el.aiModePill.textContent = state.aiMode;
    el.aiModePill.classList.remove("mode-online", "mode-backup", "mode-local");
    if (state.aiMode === "ONLINE AI") {
      el.aiModePill.classList.add("mode-online");
      el.sidebarAiStatus.textContent = `ONLINE AI • ${modelName || "Gemini"}`;
    } else if (state.aiMode === "BACKUP AI") {
      el.aiModePill.classList.add("mode-backup");
      el.sidebarAiStatus.textContent = "BACKUP AI • Free Cloud";
    } else {
      el.aiModePill.classList.add("mode-local");
      el.sidebarAiStatus.textContent = apiError ? `LOCAL MODE • ${apiError}` : "LOCAL MODE • Offline Ready";
    }
  }

  function appendMessage(role, text, timestamp = null) {
    const wrap = document.createElement("div");
    wrap.className = `msg-wrap ${role === "user" ? "user" : "assistant"}`;

    const bubble = document.createElement("div");
    bubble.className = "msg-bubble";

    const meta = document.createElement("div");
    meta.className = "msg-meta";
    const ts = timestamp || new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    meta.textContent = `${role === "user" ? "GOVIND" : "JARVIS"} • ${ts}`;

    const body = document.createElement("div");
    body.textContent = text;

    bubble.appendChild(meta);
    bubble.appendChild(body);
    wrap.appendChild(bubble);
    el.chatFeed.appendChild(wrap);
    el.chatFeed.scrollTop = el.chatFeed.scrollHeight;
  }

  function showConfirmBanner(prompt) {
    el.confirmPromptText.textContent = prompt;
    el.confirmBanner.classList.remove("hidden");
  }

  function hideConfirmBanner() {
    el.confirmBanner.classList.add("hidden");
  }

  // ------------------------------------------------------------------
  // Backend Health & Initial Load
  // ------------------------------------------------------------------

  async function checkBackendHealth() {
    try {
      const resp = await fetch(apiUrl("/api/health"));
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      el.connPill.textContent = window.location.protocol === "https:" ? "HTTPS Connected" : "Connected";
      el.connPill.style.color = "var(--green)";
      el.greetingTitle.textContent = `Welcome back, ${data.user_name || "Govind Kumar"}`;
      updateAiModeUi(data.mode, data.model, data.api_error);
      return true;
    } catch (err) {
      el.connPill.textContent = "Backend Offline";
      el.connPill.style.color = "var(--red)";
      el.sidebarAiStatus.textContent = "Set Render Backend URL in Settings";
      return false;
    }
  }

  async function loadInitialChat() {
    try {
      const resp = await fetch(apiUrl("/api/memory"));
      if (!resp.ok) throw new Error("Failed");
      const data = await resp.json();
      el.chatFeed.innerHTML = "";
      const history = data.history || [];
      if (history.length === 0) {
        appendMessage(
          "assistant",
          `Hello ${data.user_name || "Govind Kumar"}! Welcome back. Tap "Start Voice" for continuous two-way conversation, or type below.`
        );
      } else {
        for (const item of history.slice(-12)) {
          appendMessage(item.role, item.content, item.created_at);
        }
      }
    } catch {
      el.chatFeed.innerHTML = "";
      appendMessage(
        "assistant",
        "Hello Govind Kumar! Connect your FastAPI backend in ⚙ Settings (if hosted separately) or start talking."
      );
    }
  }

  // ------------------------------------------------------------------
  // Real Web Audio API (Mic VAD, Barge-In & Waveform Visualizer)
  // ------------------------------------------------------------------

  function ensureAudioContext() {
    if (!audioCtx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        audioCtx = new AudioCtx();
      }
    }
    if (audioCtx && audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }
  }

  async function startMicAnalyser() {
    ensureAudioContext();
    if (micStream) return true;
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Microphone API requires HTTPS or localhost.");
    }
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
    if (audioCtx) {
      const source = audioCtx.createMediaStreamSource(micStream);
      micAnalyser = audioCtx.createAnalyser();
      micAnalyser.fftSize = 256;
      source.connect(micAnalyser);
      micDataArray = new Uint8Array(micAnalyser.fftSize);
    }
    return true;
  }

  function stopMicAnalyser() {
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
    micAnalyser = null;
    micDataArray = null;
    state.micEnergy = 0;
  }

  function sampleMicAndDetectBargeIn() {
    if (!micAnalyser || !micDataArray) {
      state.micEnergy *= 0.85;
      return;
    }
    micAnalyser.getByteTimeDomainData(micDataArray);
    let sumSq = 0;
    for (let i = 0; i < micDataArray.length; i++) {
      const norm = (micDataArray[i] - 128) / 128;
      sumSq += norm * norm;
    }
    const rms = Math.sqrt(sumSq / micDataArray.length);
    state.micEnergy = Math.min(1.0, Math.max(0, (rms - state.noiseFloor) * 6.5));

    if (!state.isSpeaking && rms < state.noiseFloor * 1.8) {
      state.noiseFloor = Math.max(0.01, Math.min(0.12, state.noiseFloor * 0.96 + rms * 0.04));
    }

    // Real-time Barge-In VAD while JARVIS is speaking
    if (state.isSpeaking && state.voiceRunning) {
      const elapsedMs = performance.now() - state.speakingStartedAt;
      if (elapsedMs > 400) {
        const bargeThresh = Math.max(state.noiseFloor * 4.0, 0.11);
        if (rms > bargeThresh) {
          state.bargeStreak += 1;
          if (state.bargeStreak >= 10) {
            state.bargeStreak = 0;
            interruptSpeaking("Voice barge-in detected — listening to you...");
          }
        } else {
          state.bargeStreak = 0;
        }
      }
    } else {
      state.bargeStreak = 0;
    }
  }

  function animateWaveform() {
    sampleMicAndDetectBargeIn();
    const canvas = el.waveformCanvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    const midY = h / 2;

    ctx.clearRect(0, 0, w, h);

    const bars = 26;
    const spacing = w / (bars + 1);
    const barW = Math.max(3, spacing * 0.52);

    const colors = {
      idle: "#334155",
      listening: "#10B981",
      processing: "#F59E0B",
      speaking: "#8B5CF6",
      interrupted: "#00E5FF",
    };
    ctx.fillStyle = colors[state.uiState] || "#00E5FF";

    let amp = 0.14;
    let speed = 0.06;
    if (state.uiState === "listening" || state.uiState === "interrupted") {
      amp = 0.35 + state.micEnergy * 0.65;
      speed = 0.22;
    } else if (state.uiState === "processing") {
      amp = 0.45;
      speed = 0.3;
    } else if (state.uiState === "speaking") {
      amp = 0.45 + state.speakerEnergy * 0.55;
      speed = 0.34;
    }
    wavePhase += speed;
    state.speakerEnergy *= 0.9;

    for (let i = 0; i < bars; i++) {
      const x = (i + 1) * spacing;
      const env = Math.sin((i / (bars - 1)) * Math.PI);
      const wave = 0.5 + 0.5 * Math.sin(wavePhase + i * 0.55);
      const barH = Math.max(5, h * 0.8 * amp * env * (0.32 + 0.68 * wave));
      ctx.fillRect(x - barW / 2, midY - barH / 2, barW, barH);
    }

    requestAnimationFrame(animateWaveform);
  }

  // ------------------------------------------------------------------
  // Female TTS Playback + Instant Interruption
  // ------------------------------------------------------------------

  function interruptSpeaking(reason = "Speech stopped — listening...") {
    if (ttsAbortController) {
      ttsAbortController.abort();
      ttsAbortController = null;
    }
    if (activeAudio) {
      try {
        activeAudio.pause();
        activeAudio.currentTime = 0;
      } catch {}
      activeAudio = null;
    }
    if (activeAudioUrl) {
      URL.revokeObjectURL(activeAudioUrl);
      activeAudioUrl = null;
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    if (state.isSpeaking) {
      state.isSpeaking = false;
      state.lastSpeechEndedAt = performance.now();
    }
    setUiState(state.voiceRunning ? "interrupted" : "idle", reason);
    el.liveTranscript.textContent = `⚡ ${reason}`;
  }

  async function speakFemaleResponse(text, language) {
    if (!text || state.muted) {
      if (state.muted) {
        el.liveTranscript.textContent = "🔇 Voice muted — toggle Mute OFF to hear JARVIS";
      }
      return;
    }

    interruptSpeaking("Preparing response...");
    ensureAudioContext();

    state.lastSpokenText = text;
    state.isSpeaking = true;
    state.speakingStartedAt = performance.now();
    setUiState("speaking", "Speaking... (talk anytime to interrupt)");

    ttsAbortController = new AbortController();
    try {
      const resp = await fetch(apiUrl("/api/tts"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text,
          language,
          voice_profile: state.voiceProfile,
          rate: state.voiceRate,
        }),
        signal: ttsAbortController.signal,
      });

      if (!resp.ok) throw new Error(`TTS HTTP ${resp.status}`);
      const blob = await resp.blob();
      if (!state.isSpeaking) return; // Interrupted while fetching

      activeAudioUrl = URL.createObjectURL(blob);
      const audio = new Audio(activeAudioUrl);
      activeAudio = audio;

      // Connect real speaker PCM analyser if AudioContext is active
      if (audioCtx) {
        try {
          const src = audioCtx.createMediaElementSource(audio);
          const spkAnalyser = audioCtx.createAnalyser();
          spkAnalyser.fftSize = 128;
          src.connect(spkAnalyser);
          spkAnalyser.connect(audioCtx.destination);
          const buf = new Uint8Array(spkAnalyser.fftSize);
          const pumpSpeakerWave = () => {
            if (!state.isSpeaking || activeAudio !== audio) return;
            spkAnalyser.getByteTimeDomainData(buf);
            let sq = 0;
            for (let i = 0; i < buf.length; i++) {
              const v = (buf[i] - 128) / 128;
              sq += v * v;
            }
            state.speakerEnergy = Math.min(1.0, Math.sqrt(sq / buf.length) * 5.0);
            requestAnimationFrame(pumpSpeakerWave);
          };
          requestAnimationFrame(pumpSpeakerWave);
        } catch {}
      }

      await new Promise((resolve) => {
        audio.onended = resolve;
        audio.onerror = resolve;
        audio.onpause = resolve;
        audio.play().catch(resolve);
      });
    } catch (err) {
      if (err.name === "AbortError") return;
      // Fallback to browser female SpeechSynthesis if cloud TTS failed
      await speakBrowserFallback(text, language);
    } finally {
      if (activeAudioUrl) {
        URL.revokeObjectURL(activeAudioUrl);
        activeAudioUrl = null;
      }
      activeAudio = null;
      state.isSpeaking = false;
      state.lastSpeechEndedAt = performance.now();
      if (state.voiceRunning) {
        setUiState("listening", "Two-way voice active — listening");
      } else {
        setUiState("idle", "Ready");
      }
    }
  }

  function speakBrowserFallback(text, language) {
    return new Promise((resolve) => {
      if (!("speechSynthesis" in window)) {
        resolve();
        return;
      }
      const cleaned = text.replace(/```[\s\S]*?```/g, " Check the code on screen. ").replace(/[*_`#]/g, "");
      const utter = new SpeechSynthesisUtterance(cleaned);
      const voices = window.speechSynthesis.getVoices() || [];
      const female = voices.find((v) =>
        /neerja|swara|zira|heera|samantha|google.*female|aria|jenny|karen|veena/i.test(v.name)
      );
      if (female) utter.voice = female;
      utter.lang = language === "hi" ? "hi-IN" : "en-IN";
      utter.rate = Math.max(0.75, Math.min(1.4, state.voiceRate / 175));
      utter.onend = resolve;
      utter.onerror = resolve;
      window.speechSynthesis.speak(utter);
    });
  }

  // ------------------------------------------------------------------
  // Real Web Speech API (Two-Way Continuous Recognition)
  // ------------------------------------------------------------------

  function isSpeakerEcho(text) {
    if (performance.now() - state.lastSpeechEndedAt > 4200 && !state.isSpeaking) return false;
    if (!state.lastSpokenText) return false;
    const heard = text.toLowerCase().match(/[\w\u0900-\u097F]+/g) || [];
    if (!heard.length || heard.length > 6) return false;
    if (heard.some((w) => ["jarvis", "ruko", "stop", "wait", "yes", "no", "confirm", "cancel"].includes(w))) {
      return false;
    }
    const spoken = new Set(state.lastSpokenText.toLowerCase().match(/[\w\u0900-\u097F]+/g) || []);
    return heard.every((w) => spoken.has(w));
  }

  function cleanStutter(text) {
    return text.replace(/\b([\w\u0900-\u097F]+)(?:\s+\1\b)+/gi, "$1").replace(/\s+/g, " ").trim();
  }

  function startRecognitionInstance(singleShot = false) {
    if (!SpeechRecognition) {
      el.liveTranscript.textContent = "⚠ SpeechRecognition unsupported in this browser — use Chrome on Android/Desktop or type below.";
      return;
    }
    if (recognition) {
      try { recognition.abort(); } catch {}
      recognition = null;
    }

    const rec = new SpeechRecognition();
    rec.lang = state.language === "hi" ? "hi-IN" : "en-IN";
    rec.interimResults = true;
    rec.continuous = !singleShot;
    rec.maxAlternatives = 1;

    rec.onspeechstart = () => {
      if (state.isSpeaking) {
        interruptSpeaking("Interrupted — listening to you...");
      }
      setUiState("listening", "Speech detected — listening...");
    };

    rec.onresult = (event) => {
      let interim = "";
      let finalChunk = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const res = event.results[i];
        const txt = res[0] ? res[0].transcript : "";
        if (res.isFinal) {
          finalChunk += " " + txt;
        } else {
          interim += " " + txt;
        }
      }

      if (interim.trim()) {
        el.liveTranscript.textContent = `🎙 Hearing: "${interim.trim()}"`;
      }

      const finalized = cleanStutter(finalChunk);
      if (finalized) {
        if (isSpeakerEcho(finalized)) {
          return;
        }
        el.liveTranscript.textContent = `🎙 Finalized: "${finalized}"`;
        if (singleShot) {
          el.pttMicBtn.classList.remove("active");
        }
        sendMessage(finalized);
      }
    };

    rec.onerror = (event) => {
      if (event.error === "no-speech" || event.error === "aborted") {
        return;
      }
      if (event.error === "not-allowed" || event.error === "service-not-allowed") {
        el.liveTranscript.textContent = "⚠ Microphone permission denied. Please allow mic access in browser settings.";
        stopTwoWayVoice();
      } else {
        el.liveTranscript.textContent = `⚠ Mic recognition error: ${event.error}`;
      }
    };

    rec.onend = () => {
      el.pttMicBtn.classList.remove("active");
      if (state.voiceRunning && state.continuousEnabled && !singleShot) {
        setTimeout(() => {
          if (state.voiceRunning && state.continuousEnabled) {
            startRecognitionInstance(false);
          }
        }, 180);
      }
    };

    recognition = rec;
    try {
      rec.start();
    } catch {}
  }

  async function startTwoWayVoice() {
    ensureAudioContext();
    try {
      await startMicAnalyser();
      state.voiceRunning = true;
      el.startVoiceBtn.disabled = true;
      el.stopVoiceBtn.disabled = false;
      setUiState("listening", "Two-way voice active — speak naturally");
      el.liveTranscript.textContent = "🎙 Listening continuously in English, Hindi, or Hinglish...";
      startRecognitionInstance(false);
      // Speak friendly greeting if chat was just opened
      if (el.chatFeed.children.length <= 1 && !state.muted) {
        speakFemaleResponse("Hello Govind! Welcome back. How can I help you?", "en");
      }
    } catch (err) {
      setUiState("idle", err.message);
      el.liveTranscript.textContent = `⚠ ${err.message}`;
    }
  }

  function stopTwoWayVoice() {
    state.voiceRunning = false;
    el.startVoiceBtn.disabled = false;
    el.stopVoiceBtn.disabled = true;
    if (recognition) {
      try { recognition.abort(); } catch {}
      recognition = null;
    }
    stopMicAnalyser();
    interruptSpeaking("Voice assistant stopped");
    setUiState("idle", "Voice stopped");
  }

  // ------------------------------------------------------------------
  // Chat & Confirmation API Calls
  // ------------------------------------------------------------------

  async function sendMessage(rawText) {
    const clean = (rawText || "").trim();
    if (!clean) return;

    const norm = clean.toLowerCase().replace(/\s+/g, " ");
    const now = performance.now();
    if (norm === state.lastSentNorm && now - state.lastSentAt < 3500) {
      return; // Prevent duplicate triggers
    }
    if (state.inFlight) return;

    state.lastSentNorm = norm;
    state.lastSentAt = now;
    state.inFlight = true;

    appendMessage("user", clean);
    setUiState("processing", "Thinking...");

    try {
      const resp = await fetch(apiUrl("/api/chat"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: clean, language: state.language }),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();

      updateAiModeUi(data.mode, "", data.api_error);
      if (data.user_name) {
        el.greetingTitle.textContent = `Welcome back, ${data.user_name}`;
      }

      if (data.reply) {
        appendMessage("assistant", data.reply);
        speakFemaleResponse(data.reply, data.language || state.language);
      }

      if (data.requires_confirmation) {
        showConfirmBanner(data.confirmation_prompt);
      } else {
        hideConfirmBanner();
      }

      if (data.open_url) {
        window.open(data.open_url, "_blank", "noopener");
      }
    } catch (err) {
      const errMsg = `Could not reach JARVIS backend (${err.message}). Check ⚙ Settings.`;
      appendMessage("assistant", errMsg);
      setUiState("idle", "Backend unreachable");
    } finally {
      state.inFlight = false;
      if (!state.isSpeaking) {
        setUiState(state.voiceRunning ? "listening" : "idle", state.voiceRunning ? "Listening..." : "Ready");
      }
    }
  }

  async function sendConfirm(accepted) {
    hideConfirmBanner();
    try {
      const resp = await fetch(apiUrl("/api/confirm"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ confirm: accepted, language: state.language }),
      });
      const data = await resp.json();
      if (data.reply) {
        appendMessage("assistant", data.reply);
        speakFemaleResponse(data.reply, data.language || state.language);
      }
    } catch {}
  }

  // ------------------------------------------------------------------
  // Memory Vault Modal
  // ------------------------------------------------------------------

  async function renderMemoryTab(tabName) {
    state.activeTab = tabName;
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === tabName);
    });
    el.memoryBody.innerHTML = `<p class="hint-text">Loading ${tabName}...</p>`;

    try {
      const resp = await fetch(apiUrl("/api/memory"));
      const data = await resp.json();
      el.memoryBody.innerHTML = "";

      if (tabName === "tasks") {
        const form = document.createElement("div");
        form.className = "mem-form";
        form.innerHTML = `
          <input id="newTaskInput" class="field-input" style="flex:1" placeholder="New task or reminder..." />
          <button id="addTaskBtn" class="btn btn-green btn-sm">Add</button>
        `;
        el.memoryBody.appendChild(form);
        form.querySelector("#addTaskBtn").onclick = async () => {
          const title = form.querySelector("#newTaskInput").value.trim();
          if (!title) return;
          await fetch(apiUrl("/api/memory/tasks"), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title }),
          });
          renderMemoryTab("tasks");
        };

        for (const t of data.tasks || []) {
          const row = document.createElement("div");
          row.className = "mem-row";
          const done = t.status === "completed";
          row.innerHTML = `
            <div class="mem-info">
              <div class="mem-title">#${t.id} ${t.title}</div>
              <div class="mem-sub">Status: ${t.status}</div>
            </div>
            <button class="btn btn-sm ${done ? "btn-slate" : "btn-green"}">${done ? "Reopen" : "Done"}</button>
            <button class="btn btn-sm btn-red">Del</button>
          `;
          const [toggleBtn, delBtn] = row.querySelectorAll("button");
          toggleBtn.onclick = async () => {
            await fetch(apiUrl(`/api/memory/tasks/${t.id}`), {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ status: done ? "pending" : "completed" }),
            });
            renderMemoryTab("tasks");
          };
          delBtn.onclick = async () => {
            await fetch(apiUrl(`/api/memory/tasks/${t.id}`), { method: "DELETE" });
            renderMemoryTab("tasks");
          };
          el.memoryBody.appendChild(row);
        }
      } else if (tabName === "notes") {
        const form = document.createElement("div");
        form.className = "mem-form";
        form.innerHTML = `
          <input id="newNoteTitle" class="field-input" style="width:140px" placeholder="Title" />
          <input id="newNoteContent" class="field-input" style="flex:1" placeholder="Note content..." />
          <button id="addNoteBtn" class="btn btn-blue btn-sm">Save</button>
        `;
        el.memoryBody.appendChild(form);
        form.querySelector("#addNoteBtn").onclick = async () => {
          const title = form.querySelector("#newNoteTitle").value.trim() || "Note";
          const content = form.querySelector("#newNoteContent").value.trim();
          if (!content) return;
          await fetch(apiUrl("/api/memory/notes"), {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title, content }),
          });
          renderMemoryTab("notes");
        };

        for (const n of data.notes || []) {
          const row = document.createElement("div");
          row.className = "mem-row";
          row.innerHTML = `
            <div class="mem-info">
              <div class="mem-title">${n.title}</div>
              <div class="mem-sub">${n.content}</div>
            </div>
            <button class="btn btn-sm btn-red">Del</button>
          `;
          row.querySelector("button").onclick = async () => {
            await fetch(apiUrl(`/api/memory/notes/${n.id}`), { method: "DELETE" });
            renderMemoryTab("notes");
          };
          el.memoryBody.appendChild(row);
        }
      } else if (tabName === "prefs") {
        for (const p of data.preferences || []) {
          const row = document.createElement("div");
          row.className = "mem-row";
          row.innerHTML = `
            <div class="mem-info">
              <div class="mem-title">${p.key}</div>
              <div class="mem-sub">${p.value}</div>
            </div>
          `;
          el.memoryBody.appendChild(row);
        }
      } else if (tabName === "history") {
        const clearBtn = document.createElement("button");
        clearBtn.className = "btn btn-red btn-sm";
        clearBtn.textContent = "Clear Conversation History";
        clearBtn.onclick = async () => {
          await fetch(apiUrl("/api/memory/history"), { method: "DELETE" });
          loadInitialChat();
          renderMemoryTab("history");
        };
        el.memoryBody.appendChild(clearBtn);

        for (const m of (data.history || []).slice().reverse()) {
          const row = document.createElement("div");
          row.className = "mem-row";
          row.innerHTML = `
            <div class="mem-info">
              <div class="mem-title">${m.role.toUpperCase()} • ${m.created_at}</div>
              <div class="mem-sub">${m.content.slice(0, 140)}</div>
            </div>
          `;
          el.memoryBody.appendChild(row);
        }
      }
    } catch {
      el.memoryBody.innerHTML = `<p class="hint-text">Could not load memory from backend.</p>`;
    }
  }

  // ------------------------------------------------------------------
  // Event Wiring
  // ------------------------------------------------------------------

  function closeSidebar() {
    el.sidebar.classList.remove("open");
    el.sidebarOverlay.classList.add("hidden");
  }

  function wireEvents() {
    el.openSidebarBtn.addEventListener("click", () => {
      el.sidebar.classList.add("open");
      el.sidebarOverlay.classList.remove("hidden");
    });
    el.closeSidebarBtn.addEventListener("click", closeSidebar);
    el.sidebarOverlay.addEventListener("click", closeSidebar);

    el.startVoiceBtn.addEventListener("click", () => {
      closeSidebar();
      startTwoWayVoice();
    });
    el.stopVoiceBtn.addEventListener("click", stopTwoWayVoice);

    el.pttMicBtn.addEventListener("click", async () => {
      ensureAudioContext();
      if (state.isSpeaking) {
        interruptSpeaking("Interrupted — listening...");
      }
      if (state.voiceRunning) return;
      try {
        await startMicAnalyser();
        el.pttMicBtn.classList.add("active");
        setUiState("listening", "Speak now...");
        startRecognitionInstance(true);
      } catch (err) {
        el.liveTranscript.textContent = `⚠ ${err.message}`;
      }
    });

    el.continuousToggle.addEventListener("change", () => {
      state.continuousEnabled = el.continuousToggle.checked;
      if (!state.continuousEnabled && state.voiceRunning) {
        stopTwoWayVoice();
      }
    });

    el.muteToggle.addEventListener("change", () => {
      state.muted = el.muteToggle.checked;
      if (state.muted) interruptSpeaking("Voice responses muted");
    });

    el.stopSpeakingBtn.addEventListener("click", () => {
      interruptSpeaking("Speech stopped — ready");
    });

    el.langGroup.querySelectorAll(".seg-btn").forEach((btn) => {
      if (btn.dataset.lang === state.language) btn.classList.add("active");
      else btn.classList.remove("active");
      btn.addEventListener("click", () => {
        el.langGroup.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.language = btn.dataset.lang;
        localStorage.setItem("jarvis_lang", state.language);
        if (state.voiceRunning && state.continuousEnabled) {
          startRecognitionInstance(false);
        }
      });
    });

    document.querySelectorAll(".chip-btn").forEach((chip) => {
      chip.addEventListener("click", () => {
        closeSidebar();
        ensureAudioContext();
        sendMessage(chip.dataset.cmd);
      });
    });

    el.sendBtn.addEventListener("click", () => {
      ensureAudioContext();
      const val = el.textInput.value;
      el.textInput.value = "";
      sendMessage(val);
    });
    el.textInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        ensureAudioContext();
        const val = el.textInput.value;
        el.textInput.value = "";
        sendMessage(val);
      }
    });

    el.confirmYesBtn.addEventListener("click", () => sendConfirm(true));
    el.confirmNoBtn.addEventListener("click", () => sendConfirm(false));

    // Settings modal
    el.openSettingsBtn.addEventListener("click", () => {
      closeSidebar();
      el.backendUrlInput.value = state.apiBase;
      el.voiceProfileSelect.value = state.voiceProfile;
      el.voiceRateSlider.value = String(state.voiceRate);
      el.voiceRateVal.textContent = String(state.voiceRate);
      el.settingsModal.classList.remove("hidden");
    });
    el.closeSettingsBtn.addEventListener("click", () => el.settingsModal.classList.add("hidden"));
    el.voiceRateSlider.addEventListener("input", () => {
      el.voiceRateVal.textContent = el.voiceRateSlider.value;
    });
    el.testBackendBtn.addEventListener("click", async () => {
      const candidate = el.backendUrlInput.value.trim().replace(/\/+$/, "");
      state.apiBase = candidate;
      const ok = await checkBackendHealth();
      alert(ok ? "Connected to JARVIS backend successfully!" : "Could not reach backend URL.");
    });
    el.saveSettingsBtn.addEventListener("click", () => {
      const nextUrl = el.backendUrlInput.value.trim().replace(/\/+$/, "");
      if (nextUrl) localStorage.setItem("jarvis_api_url", nextUrl);
      else localStorage.removeItem("jarvis_api_url");
      state.apiBase = nextUrl;
      state.voiceProfile = el.voiceProfileSelect.value;
      state.voiceRate = parseInt(el.voiceRateSlider.value, 10);
      localStorage.setItem("jarvis_voice_profile", state.voiceProfile);
      localStorage.setItem("jarvis_voice_rate", String(state.voiceRate));
      el.settingsModal.classList.add("hidden");
      checkBackendHealth();
      loadInitialChat();
    });

    // Memory modal
    el.openMemoryBtn.addEventListener("click", () => {
      closeSidebar();
      el.memoryModal.classList.remove("hidden");
      renderMemoryTab(state.activeTab);
    });
    el.closeMemoryBtn.addEventListener("click", () => el.memoryModal.classList.add("hidden"));
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => renderMemoryTab(btn.dataset.tab));
    });
  }

  // Bootstrap
  initApiBase();
  registerPWA();
  wireEvents();
  animateWaveform();
  checkBackendHealth();
  loadInitialChat();
})();
