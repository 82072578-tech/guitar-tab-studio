/* GuitarTab Studio 前端逻辑：原生 JavaScript，无构建步骤、无第三方依赖、无外部请求。 */
'use strict';

(function () {
  const API_TRANSCRIBE = '/api/transcribe';
  const API_HEALTH = '/api/health';
  const API_EXPORT_PDF = '/api/export/pdf';
  // 离线模式：Android APK 内由本地 HTTP 服务提供 /static/offline.js + /pyodide/，
  // 全部计算（Pyodide/numpy）在本机完成；网页/桌面版仍走 HTTP 后端。
  const OFFLINE_MODE = (() => {
    try {
      return new URLSearchParams(window.location.search).get('offline') === '1';
    } catch (error) {
      return false;
    }
  })();
  const OFFLINE_SCRIPT = '/static/offline.js';
  let offlineScriptPromise = null;
  // 演示音频：优先 SPEC §8.2 规定的 assets/demo_riff.wav；旧版前端仍保留
  // /static/demo.wav 作为兼容回退（t10 F4/F10）。两个路径都不存在时给出修复命令。
  const DEMO_URLS = ['/assets/demo_riff.wav', '/static/demo.wav'];
  const ALLOWED_EXTENSIONS = ['wav', 'mp3', 'flac', 'm4a', 'ogg', 'webm'];
  const MAX_FILE_BYTES = 64 * 1024 * 1024;
  const BPM_MIN = 30;
  const BPM_MAX = 300;
  const CAPO_MAX = 12;
  const QUANTIZE_CHOICES = [0, 4, 8, 16, 32];
  const QUANTIZE_LABELS = { 0: '关闭', 4: '1/4', 8: '1/8', 16: '1/16', 32: '1/32' };
  const TUNING_LABELS = {
    standard: '标准调弦',
    drop_d: 'Drop D',
    eb_standard: '降半音（Eb）',
    d_standard: 'D 标准调弦',
    dadgad: 'DADGAD（木吉他）',
    open_d: 'Open D（木吉他）',
    open_g: 'Open G（木吉他）',
  };
  const TUNING_NAMES = {
    standard: ['e', 'B', 'G', 'D', 'A', 'E'],
    drop_d: ['e', 'B', 'G', 'D', 'A', 'D'],
    eb_standard: ['Eb', 'Bb', 'Gb', 'Db', 'Ab', 'Eb'],
    d_standard: ['D', 'A', 'F', 'C', 'G', 'D'],
    dadgad: ['D', 'A', 'G', 'D', 'A', 'D'],
    open_d: ['D', 'A', 'F#', 'D', 'A', 'D'],
    open_g: ['D', 'B', 'G', 'D', 'G', 'D'],
  };
  const INSTRUMENT_LABELS = {
    electric: '电吉他',
    acoustic: '木吉他（原声）',
  };
  const DEMO_URLS_BY_INSTRUMENT = {
    electric: ['/assets/demo_riff.wav', '/static/demo.wav'],
    acoustic: ['/assets/demo_acoustic.wav', '/static/demo_acoustic.wav'],
  };
  const STEP_NAMES = ['decode', 'denoise', 'onset', 'pitch', 'tab'];
  const NOTE_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const VERSION = '1.0.0';
  const EFFECT_PARAM_LABELS = {
    drive: '失真 / 过载',
    tone: '音色（高中低频）',
    reverb: '混响',
    delay: '延迟 / 回声',
    compression: '压缩',
    noise_gate: '噪声门',
  };
  const EFFECT_LEVEL_LABELS = {
    clean: '偏干净',
    edge: '轻度过载',
    crunch: '明显失真',
    heavy: '重度失真',
  };

  function effectLevelText(level) {
    const text = String(level || '').trim();
    return EFFECT_LEVEL_LABELS[text] || text;
  }
  const COLLAPSE_STORAGE_KEY = 'gts-collapsed-cards';
  const MODE_STORAGE_KEY = 'gts-play-mode';
  const MODE_SESSION_KEY = 'gts-play-mode';
  const MODE_LABELS = { electric: '电吉他模式', acoustic: '木吉他模式' };
  const MODE_HINTS = {
    electric: '电吉他模式 · 效果器分析优先：先看失真、音色、延迟和建议效果链；TAB、和弦与指板仍可查看。',
    acoustic: '木吉他模式 · 参数与和弦解读优先：先看调弦、变调夹、和弦进行和指法；效果器分析只作音色参考。',
  };
  const MODE_CAPABILITIES = {
    electric: [
      '查看失真、音色、混响、延迟等效果器分析',
      '查看建议效果链，并导出效果器分析 PDF',
      '查看六线 TAB、指板，和弦解读仍可展开',
    ],
    acoustic: [
      '调整原声调弦、变调夹与开放调弦',
      '查看和弦进行、按法图和指板位置',
      '效果器分析仅作音色参考，可导出 TAB 谱 PDF',
    ],
  };
  const MODE_BRAND = {
    electric: '电吉他模式 · 效果器分析与六线 TAB · 本地离线运行',
    acoustic: '木吉他模式 · 和弦解读与原声参数 · 本地离线运行',
  };
  const MODE_PARAM_BADGE = {
    electric: '效果器音频 · 标准调弦常用',
    acoustic: '原声参数 · 开放调弦常用',
  };
  const MODE_PARAM_HINT = {
    electric: 'BPM 留空 = 自动检测（30–300）；量化只影响 TAB 渲染列。电吉他模式优先看效果器分析，标准 / Drop D 调弦最常用。',
    acoustic: 'BPM 留空 = 自动检测（30–300）；量化只影响 TAB 渲染列。木吉他模式优先看调弦、变调夹与和弦，DADGAD / Open D / Open G 更常用。',
  };
  const MODE_UPLOAD_HINT = {
    electric: '选择文件后会自动分析一次；导入或录音后会先做底噪抑制再转写。切换模式会清空旧结果并按当前模式重算。电吉他模式适合拾音或效果器录音，重点看效果器分析与 TAB。',
    acoustic: '选择文件后会自动分析一次；导入或录音后会先做底噪抑制再转写。切换模式会清空旧结果并按当前模式重算。木吉他模式适合原声弹唱或指弹，重点看和弦、调弦与指法。',
  };
  const KEEP_WORDS = [
    '效果器分析', '和弦解读', '建议效果链', '开放调弦', '电吉他模式', '木吉他模式',
    '自动检测', '效果器', '和弦', '解读',
    '建议', '效果链', '调弦', '变调夹', '指法', '指板', '音色', '参考', '失真',
    '延迟', '混响', '木吉他', '电吉他', '模式', '参数', '优先', '进行', '查看',
    '六线', '分析', '录音', '弹唱', '指弹', '底噪抑制',
  ].sort(function (a, b) { return b.length - a.length; });
  const HINT_BREAK_AFTER = '：，、；。';
  const SAMPLE_HISTORY_LIMIT = 5;
  const SAMPLE_DB_NAME = 'gts-samples';
  const SAMPLE_DB_VERSION = 1;
  const SAMPLE_STORE_NAME = 'samples';
  let sampleDbPromise = null;

  // 调试接口 window.GTS 仅在 `?debug=1` 时挂载（t10 F12；README「调试」章节）。
  function isDebugMode() {
    try {
      return new URLSearchParams(window.location.search).get('debug') === '1';
    } catch (error) {
      return false;
    }
  }

  const state = {
    file: null,
    fileUrl: '',
    duration: 0,
    result: null,
    params: null,
    busy: false,
    requestSeq: 0,
    controller: null,
    health: null,
    peaks: null,
    activeIndex: -1,
    activeEls: [],
    tabCells: new Map(),
    noteRows: [],
    fretCells: new Map(),
    downloads: [],
    paramTimer: 0,
    stepTimer: 0,
    toastTimer: 0,
    lastError: '',
    rafId: 0,
    recordSession: null,
    recordTimer: 0,
    history: [],
    environment: null,
    mode: 'electric',
    modeWarning: '',
  };

  let els = {};

  const $ = (id) => document.getElementById(id);

  /* ------------------------------------------------------------------ 工具 */

  function midiToName(midi) {
    const value = Math.round(Number(midi));
    if (!Number.isFinite(value)) return '—';
    const name = NOTE_NAMES[((value % 12) + 12) % 12];
    const octave = Math.floor(value / 12) - 1;
    return name + octave;
  }

  function formatTime(seconds) {
    const total = Math.max(0, Number(seconds) || 0);
    const minutes = Math.floor(total / 60);
    const rest = total - minutes * 60;
    return String(minutes) + ':' + rest.toFixed(1).padStart(4, '0');
  }

  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 * 1024) return (value / (1024 * 1024)).toFixed(1) + ' MB';
    if (value >= 1024) return (value / 1024).toFixed(1) + ' KB';
    return String(value) + ' B';
  }

  function pad2(value) {
    return String(value).padStart(2, '0');
  }

  function formatDateStamp(date) {
    return String(date.getFullYear()) + pad2(date.getMonth() + 1) + pad2(date.getDate()) +
      '-' + pad2(date.getHours()) + pad2(date.getMinutes()) + pad2(date.getSeconds());
  }

  function escapeHtml(text) {
    return String(text)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function formatKeepWords(text) {
    const source = String(text || '');
    let index = 0;
    let html = '';
    while (index < source.length) {
      const current = source.charAt(index);
      if (HINT_BREAK_AFTER.indexOf(current) !== -1) {
        html += escapeHtml(current) + '<wbr>';
        index += 1;
        continue;
      }
      let matched = '';
      for (let i = 0; i < KEEP_WORDS.length; i += 1) {
        if (source.indexOf(KEEP_WORDS[i], index) === index) {
          matched = KEEP_WORDS[i];
          break;
        }
      }
      if (matched) {
        html += '<span class="keep-word">' + escapeHtml(matched) + '</span>';
        index += matched.length;
      } else {
        html += escapeHtml(current);
        index += 1;
      }
    }
    return html;
  }

  function formatIsoLocal(date) {
    return String(date.getFullYear()) + '-' + pad2(date.getMonth() + 1) + '-' + pad2(date.getDate()) +
      'T' + pad2(date.getHours()) + ':' + pad2(date.getMinutes()) + ':' + pad2(date.getSeconds());
  }

  function baseName(name) {
    const text = String(name || '').trim();
    const lastDot = text.lastIndexOf('.');
    const base = lastDot > 0 ? text.slice(0, lastDot) : text;
    return base || 'tab';
  }

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function debounce(fn, delay) {
    let timer = 0;
    return function debounced() {
      const args = arguments;
      clearTimeout(timer);
      timer = window.setTimeout(function () {
        fn.apply(null, args);
      }, delay);
    };
  }

  function stepEl(name) {
    return document.querySelector('.step[data-step="' + name + '"]');
  }

  /* ------------------------------------------------------------ 运行环境适配 */

  function detectEnvironment() {
    const ua = String(navigator.userAgent || '');
    const platformHint = String(
      (navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || ''
    );
    let os = '未知系统';
    if (/Android/i.test(ua)) os = 'Android';
    else if (/iPhone|iPad|iPod/i.test(ua)) os = 'iOS';
    else if (/Windows/i.test(ua) || /Win/i.test(platformHint)) os = 'Windows';
    else if (/Mac OS X|Macintosh/i.test(ua) || /Mac/i.test(platformHint)) os = 'macOS';
    else if (/Linux/i.test(ua) || /Linux/i.test(platformHint)) os = 'Linux';
    let browser = '浏览器';
    if (/Edg\//.test(ua)) browser = 'Edge';
    else if (/OPR\//.test(ua)) browser = 'Opera';
    else if (/Firefox\//.test(ua)) browser = 'Firefox';
    else if (/Chrome\//.test(ua)) browser = 'Chrome';
    else if (/Safari\//.test(ua)) browser = 'Safari';
    const recordReason = recordSupportError();
    const hostName = String(window.location.hostname || '');
    const localHost = hostName === 'localhost' || hostName === '127.0.0.1' || hostName === '::1' || hostName === '';
    return {
      mode: OFFLINE_MODE ? 'offline' : 'server',
      os: os,
      browser: browser,
      online: navigator.onLine !== false,
      secure: window.isSecureContext !== false,
      localHost: localHost,
      touch: 'ontouchstart' in window || (navigator.maxTouchPoints || 0) > 0,
      standalone: (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone === true,
      recording: !recordReason,
      recordingReason: recordReason,
      storage: 'indexedDB' in window,
    };
  }

  function environmentLabel(env) {
    if (!env) return '正在检测运行环境…';
    const mode = env.mode === 'offline'
      ? '离线版（本机完成）'
      : (env.localHost ? '本机服务' : '局域网服务');
    let text = '运行环境：' + mode + ' · ' + env.os + ' · ' + env.browser;
    if (!env.online) text += ' · 网络已断开';
    text += env.recording ? ' · 麦克风可用' : ' · 麦克风不可用';
    if (!env.storage) text += ' · 历史样本不可用';
    return text;
  }

  function updateUploadHint(env) {
    if (!els.uploadHint || !env) return;
    if (env.mode === 'offline') {
      els.uploadHint.textContent = '离线版：全部分析在本机完成，无需电脑；支持 wav / mp3 / flac / m4a / ogg / webm。切换模式会清空旧结果并按当前模式重算。';
    } else if (window.isSecureContext === false && !env.localHost) {
      els.uploadHint.textContent = '手机访问提示：当前通过局域网 http 打开，浏览器会禁用麦克风；请用手机系统录音机录好后上传，或在本机用 localhost 打开页面录音。';
    } else {
      els.uploadHint.innerHTML = formatKeepWords(MODE_UPLOAD_HINT[state.mode] || MODE_UPLOAD_HINT.electric);
    }
  }

  function renderEnvironment() {
    const env = detectEnvironment();
    state.environment = env;
    if (els.envLine) {
      els.envLine.textContent = environmentLabel(env);
      els.envLine.classList.toggle('is-warn', !env.online || !env.recording);
      els.envLine.title = env.recording
        ? '麦克风录音可用（HTTPS 或 localhost 安全上下文）'
        : env.recordingReason;
    }
    if (els.btnRecord) {
      els.btnRecord.title = env.recording
        ? '使用麦克风录音并分析'
        : env.recordingReason;
    }
    updateUploadHint(env);
    return env;
  }

  /* -------------------------------------------------------------- 界面状态 */

  function showError(message) {
    state.lastError = String(message || '');
    if (!els.errorBar) return;
    els.errorText.textContent = state.lastError;
    els.errorBar.hidden = false;
    if (els.status) { /* 状态文本另行设置 */ }
  }

  function hideError() {
    state.lastError = '';
    if (els.errorBar) els.errorBar.hidden = true;
  }

  function showToast(message) {
    if (!els.toast) return;
    els.toast.textContent = String(message || '');
    els.toast.hidden = false;
    clearTimeout(state.toastTimer);
    state.toastTimer = window.setTimeout(function () {
      els.toast.hidden = true;
    }, 2600);
  }

  function setStatus(message) {
    if (els.status) els.status.textContent = String(message || '');
  }

  function resetSteps() {
    clearInterval(state.stepTimer);
    state.stepTimer = 0;
    STEP_NAMES.forEach(function (name) {
      const el = stepEl(name);
      if (el) el.className = 'step';
    });
  }

  function startStepProgress() {
    let index = 0;
    STEP_NAMES.forEach(function (name, idx) {
      const el = stepEl(name);
      if (!el) return;
      el.className = 'step' + (idx === 0 ? ' is-active' : '');
    });
    clearInterval(state.stepTimer);
    state.stepTimer = window.setInterval(function () {
      if (index >= STEP_NAMES.length - 1) return;
      const current = stepEl(STEP_NAMES[index]);
      if (current) current.className = 'step is-done';
      index += 1;
      const next = stepEl(STEP_NAMES[index]);
      if (next) next.className = 'step is-active';
    }, 380);
  }

  function finishSteps() {
    clearInterval(state.stepTimer);
    state.stepTimer = 0;
    STEP_NAMES.forEach(function (name) {
      const el = stepEl(name);
      if (el) el.className = 'step is-done';
    });
  }

  function failSteps() {
    clearInterval(state.stepTimer);
    state.stepTimer = 0;
    STEP_NAMES.forEach(function (name) {
      const el = stepEl(name);
      if (!el) return;
      if (el.classList.contains('is-active')) el.className = 'step is-error';
    });
  }

  function chineseMessage(message, fallback) {
    const text = String(message || '').trim();
    if (!text) return fallback;
    if (/[\u4e00-\u9fff]/.test(text)) return text;
    return fallback + text;
  }

  function resultMatchesDisplayedParams(result) {
    const parsed = readParams();
    if (!parsed.ok || !result || !result.meta) return false;
    const meta = result.meta;
    if (parseMode(meta.instrument) !== parsed.params.instrument) return false;
    if (String(meta.tuning || '') !== parsed.params.tuning) return false;
    if (Number(meta.capo) !== Number(parsed.params.capo)) return false;
    if (Number(meta.quantize) !== Number(parsed.params.quantize)) return false;
    if (parsed.params.bpm !== null && Math.abs(Number(meta.tempo_bpm) - parsed.params.bpm) > 0.05) return false;
    return true;
  }

  function setResultActionsEnabled(enabled) {
    const on = !!enabled && !!state.result && resultMatchesCurrentMode(state.result);
    const tabReady = on && state.result.tab && Array.isArray(state.result.tab.ascii) && state.result.tab.ascii.length;
    const effects = on && state.result.analysis && state.result.analysis.effects;
    const effectsReady = !!(effects && effects.available === true);
    if (els.btnCopy) els.btnCopy.disabled = !tabReady;
    if (els.btnExportTxt) els.btnExportTxt.disabled = !on;
    if (els.btnExportJson) els.btnExportJson.disabled = !on;
    if (els.btnExportPdf) els.btnExportPdf.disabled = !on;
    if (els.btnExportEffectsPdf) els.btnExportEffectsPdf.disabled = !effectsReady;
    if (els.btnPlay) els.btnPlay.disabled = !on;
    if (els.seek) els.seek.disabled = !on;
  }

  function markResultsStale(stale) {
    if (els.results) els.results.classList.toggle('is-stale', !!stale);
    const summary = document.getElementById('card-summary');
    if (summary) summary.classList.toggle('is-stale', !!stale);
  }

  function restoreOrClearResultsAfterFailure() {
    if (state.result && resultMatchesCurrentMode(state.result) && resultMatchesDisplayedParams(state.result)) {
      renderEffects(state.result.analysis && state.result.analysis.effects);
      setResultActionsEnabled(true);
      markResultsStale(false);
      return;
    }
    resetResults();
  }

  function setBusy(busy, message, failed) {
    state.busy = !!busy;
    if (els.app) {
      els.app.classList.toggle('is-busy', state.busy);
      els.app.setAttribute('aria-busy', state.busy ? 'true' : 'false');
    }
    if (els.loading) els.loading.hidden = !state.busy;
    if (els.loadingText) els.loadingText.textContent = message || '正在分析…';
    if (els.btnSample) els.btnSample.disabled = state.busy;
    if (els.btnTranscribe) els.btnTranscribe.disabled = state.busy || !state.file;
    markResultsStale(state.busy && !!state.result);
    if (state.busy) {
      setResultActionsEnabled(false);
      resetSteps();
      startStepProgress();
    } else if (failed) {
      failSteps();
    } else {
      finishSteps();
    }
  }

  /* ------------------------------------------------------------ 音频/波形 */

  function loadAudioMetadata(file) {
    return new Promise(function (resolve) {
      const audio = els.audio;
      const url = URL.createObjectURL(file);
      if (state.fileUrl) URL.revokeObjectURL(state.fileUrl);
      state.fileUrl = url;
      let settled = false;
      const finish = function (duration) {
        if (settled) return;
        settled = true;
        audio.removeEventListener('loadedmetadata', handleMeta);
        audio.removeEventListener('error', handleError);
        clearTimeout(timer);
        resolve(Number.isFinite(duration) && duration > 0 ? duration : 0);
      };
      const handleMeta = function () {
        finish(audio.duration);
      };
      const handleError = function () {
        finish(0);
      };
      const timer = window.setTimeout(function () {
        finish(Number.isFinite(audio.duration) ? audio.duration : 0);
      }, 4000);
      audio.addEventListener('loadedmetadata', handleMeta);
      audio.addEventListener('error', handleError);
      audio.src = url;
      audio.load();
    });
  }

  function decodeWaveform(file) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return Promise.resolve(false);
    return file.arrayBuffer().then(function (buffer) {
      const ctx = new AudioCtx();
      return new Promise(function (resolve) {
        let settled = false;
        const done = function (audioBuffer) {
          if (settled) return;
          settled = true;
          try {
            if (audioBuffer) {
              state.peaks = computePeaks(audioBuffer, 900);
              if (!state.duration && audioBuffer.duration) {
                state.duration = audioBuffer.duration;
                if (els.timeTotal) els.timeTotal.textContent = formatTime(state.duration);
                if (els.waveBadge) els.waveBadge.textContent = formatTime(audioBuffer.duration);
                if (els.playhead) els.playhead.hidden = false;
              }
              drawWaveform();
              if (els.waveEmpty) els.waveEmpty.hidden = true;
              resolve(true);
            } else {
              resolve(false);
            }
          } finally {
            if (ctx && typeof ctx.close === 'function') ctx.close().catch(function () {});
          }
        };
        try {
          const maybe = ctx.decodeAudioData(buffer, done, function () { done(null); });
          if (maybe && typeof maybe.then === 'function') {
            maybe.then(done, function () { done(null); });
          }
        } catch (error) {
          done(null);
        }
      });
    }).catch(function () {
      return false;
    });
  }

  function computePeaks(audioBuffer, bucketCount) {
    const channel = audioBuffer.getChannelData(0);
    const block = Math.max(1, Math.floor(channel.length / bucketCount));
    const peaks = new Float32Array(bucketCount);
    let maxPeak = 0;
    for (let i = 0; i < bucketCount; i += 1) {
      let max = 0;
      const start = i * block;
      const end = Math.min(channel.length, start + block);
      for (let j = start; j < end; j += 2) {
        const value = Math.abs(channel[j]);
        if (value > max) max = value;
      }
      peaks[i] = max;
      if (max > maxPeak) maxPeak = max;
    }
    if (maxPeak > 0) {
      for (let i = 0; i < peaks.length; i += 1) peaks[i] = peaks[i] / maxPeak;
    }
    return { peaks: peaks, duration: audioBuffer.duration };
  }

  function drawWaveform() {
    const canvas = els.waveform;
    const wrap = els.waveWrap;
    if (!canvas || !wrap) return;
    const width = Math.max(280, Math.round(wrap.clientWidth - 2));
    const height = 158;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.height = height + 'px';
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i += 1) {
      const y = Math.round((height / 4) * i) + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(width, y);
      ctx.stroke();
    }
    const acoustic = state.mode === 'acoustic';
    ctx.strokeStyle = acoustic ? 'rgba(125, 206, 160, 0.22)' : 'rgba(76, 194, 255, 0.18)';
    ctx.beginPath();
    ctx.moveTo(0, height / 2 + 0.5);
    ctx.lineTo(width, height / 2 + 0.5);
    ctx.stroke();
    if (!state.peaks) {
      if (els.waveEmpty) els.waveEmpty.hidden = false;
      return;
    }
    if (els.waveEmpty) els.waveEmpty.hidden = true;
    const peaks = state.peaks.peaks;
    const mid = height / 2;
    const step = width / peaks.length;
    const barWidth = Math.max(1, step * 0.72);
    ctx.fillStyle = acoustic ? 'rgba(125, 206, 160, 0.86)' : 'rgba(76, 194, 255, 0.82)';
    for (let i = 0; i < peaks.length; i += 1) {
      const amplitude = Math.max(0.6, peaks[i] * (height / 2 - 4));
      ctx.fillRect(i * step, mid - amplitude, barWidth, amplitude * 2);
    }
  }

  /* --------------------------------------------------------------- 分析请求 */

  // 空格快捷键只在焦点不在交互元素时生效（t14 F1）。
  const SPACE_GUARD_SELECTOR = 'button, a, [role="button"], input, select, textarea, ' +
    '[contenteditable="true"], #drop-zone';

  function isInteractiveTarget(target) {
    if (!target || typeof target.closest !== 'function') return false;
    return Boolean(target.closest(SPACE_GUARD_SELECTOR));
  }

  function validateFile(file) {
    const name = String((file && file.name) || '');
    const dot = name.lastIndexOf('.');
    const ext = dot >= 0 ? name.slice(dot + 1).toLowerCase() : '';
    if (ALLOWED_EXTENSIONS.indexOf(ext) < 0) {
      return {
        ok: false,
        message: '不支持的文件类型：仅支持 wav / mp3 / flac / m4a / ogg / webm 音频文件（收到「' + (name || '未命名') + '」）。',
      };
    }
    if (!file.size) {
      return { ok: false, message: '文件为空：请选择有效的音频文件。' };
    }
    if (file.size > MAX_FILE_BYTES) {
      return {
        ok: false,
        message: '文件过大：上限 64 MB（当前 ' + formatBytes(file.size) + '），请先裁剪或压缩音频。',
      };
    }
    return { ok: true };
  }

  function readParams() {
    const instrument = parseMode(state.mode) || (els.instrument ? els.instrument.value : 'electric');
    const tuning = els.tuning.value;
    const capo = Number.parseInt(els.capo.value, 10);
    const quantize = Number.parseInt(els.quantize.value, 10);
    if (INSTRUMENT_LABELS[instrument] === undefined) {
      return { ok: false, message: '乐器参数非法，请重新选择电吉他或木吉他。' };
    }
    if (els.instrument && els.instrument.value !== instrument) {
      els.instrument.value = instrument;
    }
    if (TUNING_LABELS[tuning] === undefined) {
      return { ok: false, message: '调弦参数非法，请重新选择。' };
    }
    if (!Number.isFinite(capo) || capo < 0 || capo > CAPO_MAX) {
      return { ok: false, message: '变调夹范围：0–12 品，请重新选择。' };
    }
    if (QUANTIZE_CHOICES.indexOf(quantize) < 0) {
      return { ok: false, message: '量化参数非法，请重新选择。' };
    }
    let bpm = null;
    const rawBpm = String(els.bpm.value || '').trim();
    if (rawBpm !== '') {
      bpm = Number(rawBpm);
      if (!Number.isFinite(bpm) || bpm < BPM_MIN || bpm > BPM_MAX) {
        return {
          ok: false,
          message: 'BPM 超出范围：请输入 ' + BPM_MIN + '–' + BPM_MAX + ' 之间的数字（留空则自动检测）。',
        };
      }
      bpm = Math.round(bpm * 10) / 10;
    }
    return {
      ok: true,
      params: { instrument: instrument, tuning: tuning, capo: capo, quantize: quantize, bpm: bpm },
    };
  }

  function errorMessageFor(status, payload) {
    const serverMessage = payload && payload.error && typeof payload.error.message === 'string'
      ? payload.error.message
      : '';
    if (status === 400) return serverMessage || '请求参数有误：请检查调弦、变调夹、量化与 BPM 设置。';
    if (status === 404) return serverMessage || '接口不存在（HTTP 404），请确认后端版本与页面一致。';
    if (status === 413) return serverMessage || '文件过大：音频上限为 64 MB，请先裁剪或压缩。';
    if (status === 415) return serverMessage || '请求格式不支持：请上传 wav / mp3 / flac / m4a / ogg / webm 音频文件。';
    if (status >= 500) return '服务异常（HTTP ' + status + '）：' + (serverMessage || '请查看服务端日志后重试。');
    return serverMessage || '请求失败（HTTP ' + status + '）。';
  }

  function requestTranscribe(options) {
    const opts = options || {};
    if (state.recordSession) {
      setStatus('正在录音，请先停止录音后再分析…');
      return Promise.resolve({ ok: false, message: 'recording' });
    }
    if (!state.file) {
      setStatus('请先选择音频文件。');
      return Promise.resolve({ ok: false, message: 'no-file' });
    }
    const parsed = readParams();
    if (!parsed.ok) {
      showError(parsed.message);
      setStatus(parsed.message);
      return Promise.resolve({ ok: false, message: parsed.message });
    }
    state.params = parsed.params;
    state.requestSeq += 1;
    const seq = state.requestSeq;
    setResultActionsEnabled(false);
    markResultsStale(!!state.result);
    clearEffectsPanel('正在重新进行效果器分析，旧结果已清除。');
    if (OFFLINE_MODE) {
      return transcribeOffline(seq, opts);
    }
    if (state.controller) {
      try { state.controller.abort(); } catch (error) { /* 忽略 */ }
    }
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    state.controller = controller;
    setBusy(true, '正在请求转写…');
    hideError();
    setStatus('正在分析：解码 → 底噪抑制 → 起音 → 音高 → TAB…（30 秒音频通常在 2 秒内完成）');
    const startedAt = (window.performance && performance.now) ? performance.now() : Date.now();
    const query = new URLSearchParams();
    query.set('filename', state.file.name || 'upload.wav');
    query.set('instrument', parsed.params.instrument);
    query.set('tuning', parsed.params.tuning);
    query.set('capo', String(parsed.params.capo));
    query.set('quantize', String(parsed.params.quantize));
    if (parsed.params.bpm !== null) query.set('bpm', String(parsed.params.bpm));
    return fetch(API_TRANSCRIBE + '?' + query.toString(), {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: state.file,
      cache: 'no-store',
      signal: controller ? controller.signal : undefined,
    }).then(function (response) {
      return response.text().then(function (text) {
        let payload = null;
        try { payload = text ? JSON.parse(text) : null; } catch (error) { payload = null; }
        const wallMs = ((window.performance && performance.now) ? performance.now() : Date.now()) - startedAt;
        if (seq !== state.requestSeq) return { ok: false, stale: true };
        if (!response.ok) {
          const message = errorMessageFor(response.status, payload);
          showError(message);
          setStatus('分析失败：' + message);
          clearEffectsPanel('效果器分析失败：' + message);
          setBusy(false, undefined, true);
          restoreOrClearResultsAfterFailure();
          return { ok: false, status: response.status, message: message };
        }
        if (!payload || payload.ok !== true) {
          const message = '服务返回了无法识别的响应（缺少 ok/meta/tab 字段）。';
          showError(message);
          setStatus('分析失败：' + message);
          clearEffectsPanel('效果器分析失败：' + message);
          setBusy(false, undefined, true);
          restoreOrClearResultsAfterFailure();
          return { ok: false, message: message };
        }
        setBusy(false);
        finishSteps();
        renderResult(payload, wallMs);
        return { ok: true, result: payload, wallMs: wallMs, reason: opts.reason || '' };
      });
    }).catch(function (error) {
      if (seq !== state.requestSeq) return { ok: false, stale: true };
      if (error && error.name === 'AbortError') return { ok: false, stale: true };
      const detail = chineseMessage((error && error.message) || '', '网络错误：');
      const message = '无法连接后端服务（' + detail + '）。请确认已运行 guitar-tab\\start.cmd，并从 http://127.0.0.1:8765 打开页面。';
      showError(message);
      setStatus('分析失败：网络错误');
      clearEffectsPanel('效果器分析失败：' + message);
      setBusy(false, undefined, true);
      restoreOrClearResultsAfterFailure();
      return { ok: false, message: message };
    });
  }

  function loadOfflineEngine() {
    if (!offlineScriptPromise) {
      offlineScriptPromise = new Promise(function (resolve, reject) {
        const script = document.createElement('script');
        script.src = OFFLINE_SCRIPT;
        script.async = true;
        script.onload = function () {
          if (window.GTSOffline && typeof window.GTSOffline.transcribe === 'function') {
            resolve(window.GTSOffline);
          } else {
            reject(new Error('离线引擎脚本未正确初始化'));
          }
        };
        script.onerror = function () {
          reject(new Error('无法加载离线引擎 ' + OFFLINE_SCRIPT));
        };
        document.head.appendChild(script);
      });
      offlineScriptPromise.catch(function () { offlineScriptPromise = null; });
    }
    return offlineScriptPromise;
  }

  function transcribeOffline(seq, opts) {
    const startedAt = (window.performance && performance.now) ? performance.now() : Date.now();
    setBusy(true, '正在启动离线引擎…');
    hideError();
    setStatus('离线分析：首次加载 Python 运行时需要几秒钟…');
    return loadOfflineEngine().then(function (engine) {
      if (seq !== state.requestSeq) return { ok: false, stale: true };
      return engine.transcribe(state.file, state.params, function (message) {
        if (seq === state.requestSeq) setStatus(message);
      }).then(function (payload) {
        if (seq !== state.requestSeq) return { ok: false, stale: true };
        const wallMs = ((window.performance && performance.now) ? performance.now() : Date.now()) - startedAt;
        setBusy(false);
        finishSteps();
        setStatus('离线分析完成：' + payload.meta.note_count + ' 个音符 · ' +
          (payload.meta.elapsed_ms || 0) + ' ms（本机计算）');
        renderResult(payload, wallMs);
        return { ok: true, result: payload, wallMs: wallMs, reason: opts.reason || '' };
      });
    }).catch(function (error) {
      if (seq !== state.requestSeq) return { ok: false, stale: true };
      const detail = chineseMessage((error && error.message) || '', '分析失败：');
      const message = '离线分析失败：' + detail;
      showError(message);
      setStatus(message);
      clearEffectsPanel('效果器分析失败：' + message);
      setBusy(false, undefined, true);
      restoreOrClearResultsAfterFailure();
      return { ok: false, message: message };
    });
  }

  function scheduleReanalyze(delay, pendingText) {
    if (!state.file) return;
    clearEffectsPanel(pendingText || '参数已更改，正在重新进行效果器分析。');
    clearTimeout(state.paramTimer);
    state.paramTimer = window.setTimeout(function () {
      state.paramTimer = 0;
      if (state.file) requestTranscribe({ reason: 'params' });
    }, typeof delay === 'number' ? delay : 340);
  }

  /* --------------------------------------------------------------- 演奏模式 */

  function parseMode(mode) {
    return mode === 'acoustic' || mode === 'electric' ? mode : '';
  }

  function normalizeMode(mode) {
    return parseMode(mode) || 'electric';
  }

  function resultMode(result) {
    const meta = result && result.meta;
    return parseMode(meta && meta.instrument);
  }

  function resultMatchesCurrentMode(result) {
    return !!result && resultMode(result) === state.mode;
  }

  function persistMode(mode) {
    try { window.sessionStorage.setItem(MODE_SESSION_KEY, mode); } catch (error) { /* 隐私模式忽略 */ }
    try { window.localStorage.setItem(MODE_STORAGE_KEY, mode); } catch (error) { /* 隐私模式忽略 */ }
  }

  function readStoredMode() {
    let candidate = '';
    try { candidate = window.sessionStorage.getItem(MODE_SESSION_KEY) || ''; } catch (error) { candidate = ''; }
    if (parseMode(candidate)) return { mode: candidate, invalid: '' };
    const sessionInvalid = candidate;
    try { candidate = window.localStorage.getItem(MODE_STORAGE_KEY) || ''; } catch (error) { candidate = ''; }
    if (parseMode(candidate)) return { mode: candidate, invalid: sessionInvalid };
    return { mode: '', invalid: sessionInvalid || candidate };
  }

  function applyModeUi(mode) {
    const active = normalizeMode(mode);
    if (els.app) els.app.setAttribute('data-mode', active);
    document.documentElement.setAttribute('data-mode', active);
    if (els.btnModeElectric) {
      const on = active === 'electric';
      els.btnModeElectric.classList.toggle('is-active', on);
      els.btnModeElectric.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    if (els.btnModeAcoustic) {
      const on = active === 'acoustic';
      els.btnModeAcoustic.classList.toggle('is-active', on);
      els.btnModeAcoustic.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    if (els.modeCurrent) els.modeCurrent.textContent = '当前：' + MODE_LABELS[active];
    if (els.modeHint) els.modeHint.innerHTML = formatKeepWords(MODE_HINTS[active]);
    if (els.brandSub) els.brandSub.innerHTML = formatKeepWords(MODE_BRAND[active]);
    if (els.paramBadge) els.paramBadge.textContent = MODE_PARAM_BADGE[active];
    if (els.paramHint) els.paramHint.innerHTML = formatKeepWords(MODE_PARAM_HINT[active]);
    if (els.chordsTitle) els.chordsTitle.textContent = active === 'acoustic' ? '和弦解读 · 本模式重点' : '和弦解读';
    if (els.effectsTitle) els.effectsTitle.textContent = active === 'electric' ? '效果器分析 · 本模式重点' : '效果器分析 · 音色参考';
    if (els.modeCapabilities) {
      els.modeCapabilities.textContent = '';
      (MODE_CAPABILITIES[active] || []).forEach(function (text) {
        const item = document.createElement('li');
        item.textContent = text;
        els.modeCapabilities.appendChild(item);
      });
    }
    if (els.uploadHint && state.environment && state.environment.mode !== 'offline' &&
        !(window.isSecureContext === false && state.environment.localHost === false)) {
      els.uploadHint.innerHTML = formatKeepWords(MODE_UPLOAD_HINT[active]);
    }
    try { document.title = 'GuitarTab Studio · ' + MODE_LABELS[active]; } catch (error) { /* 忽略 */ }
    try {
      const theme = document.querySelector('meta[name="theme-color"]');
      if (theme) theme.setAttribute('content', active === 'acoustic' ? '#0c100d' : '#0b0f14');
    } catch (error) { /* 忽略 */ }
    // 模式调整重点卡片顺序与视觉强调，不隐藏 TAB / 和弦 / 效果器结果。
    const chords = els.cardChords;
    const effects = els.cardEffects;
    const container = chords && chords.parentNode;
    if (container && chords && effects) {
      if (active === 'electric') container.insertBefore(effects, chords);
      else container.insertBefore(chords, effects);
    }
    [els.cardParams, els.cardChords, els.cardEffects].forEach(function (card) {
      if (!card) return;
      card.classList.remove('is-mode-focus');
      card.classList.remove('is-mode-secondary');
    });
    if (active === 'acoustic') {
      if (els.cardParams) els.cardParams.classList.add('is-mode-focus');
      if (els.cardChords) els.cardChords.classList.add('is-mode-focus');
      if (els.cardEffects) els.cardEffects.classList.add('is-mode-secondary');
    } else {
      if (els.cardEffects) els.cardEffects.classList.add('is-mode-focus');
      if (els.cardChords) els.cardChords.classList.add('is-mode-secondary');
    }
    drawWaveform();
  }

  function discardMismatchedResults() {
    if (state.result && !resultMatchesCurrentMode(state.result)) {
      resetResults();
    }
  }

  function setMode(mode, options) {
    const opts = options || {};
    const next = parseMode(mode);
    if (!next) {
      const message = '模式无效：请选择电吉他模式或木吉他模式。';
      showError(message);
      setStatus(message);
      applyModeUi(state.mode);
      return state.mode;
    }
    const changed = state.mode !== next;
    state.mode = next;
    if (els.instrument && opts.syncInstrument !== false && els.instrument.value !== next) {
      els.instrument.value = next;
    }
    if (opts.persist !== false) persistMode(next);
    applyModeUi(next);
    if (changed) {
      discardMismatchedResults();
      if (state.file && opts.reanalyze !== false) {
        if (state.recordSession) {
          const message = '正在录音，请先停止录音后再按' + MODE_LABELS[next] + '分析。';
          showError(message);
          setStatus(message);
        } else {
          setStatus('已切换到' + MODE_LABELS[next] + '，正在按当前模式重新分析…');
          requestTranscribe({ reason: 'mode' });
        }
      } else {
        setStatus('已切换到' + MODE_LABELS[next] + '。');
      }
    }
    return next;
  }

  function initialMode() {
    let query = '';
    try { query = new URLSearchParams(window.location.search).get('mode') || ''; } catch (error) { query = ''; }
    if (query && !parseMode(query)) {
      state.modeWarning = '网址中的模式无效，已回到电吉他模式。请使用 ?mode=electric 或 ?mode=acoustic。';
      return 'electric';
    }
    if (parseMode(query)) {
      return query;
    }
    const stored = readStoredMode();
    if (stored.invalid && !parseMode(stored.mode)) {
      state.modeWarning = '本机保存的模式无效，已回到电吉他模式。';
    }
    return normalizeMode(stored.mode);
  }

  function requireCurrentModeResult(emptyMessage) {
    if (!state.result) {
      showError(emptyMessage || '还没有可导出的结果，请先分析音频。');
      return false;
    }
    if (!resultMatchesCurrentMode(state.result)) {
      const message = '当前结果不属于' + MODE_LABELS[state.mode] + '，请先按当前模式重新分析再导出。';
      showError(message);
      setStatus(message);
      resetResults();
      return false;
    }
    return true;
  }

  /* --------------------------------------------------------------- 结果渲染 */

  function updateJumpResultsButton() {
    if (!els.btnJumpResults) return;
    if (!state.result) {
      els.btnJumpResults.hidden = true;
      return;
    }
    const mobile = window.matchMedia('(max-width: 1023px)').matches;
    if (!mobile) {
      els.btnJumpResults.hidden = true;
      return;
    }
    function cardInView(card) {
      if (!card || typeof card.getBoundingClientRect !== 'function') return false;
      const rect = card.getBoundingClientRect();
      return rect.top < window.innerHeight - 24 && rect.bottom > 72;
    }
    const blocked = cardInView(els.results) || cardInView(els.cardEffects) || cardInView(els.cardChords) || cardInView(els.cardNotes) || cardInView(els.cardUpload) || cardInView(els.cardPlayback) || cardInView(els.cardParams) || cardInView(els.cardWaveform);
    els.btnJumpResults.hidden = window.scrollY < 160 || blocked;
  }

  function resetResults() {
    state.result = null;
    state.activeIndex = -1;
    state.activeEls = [];
    state.tabCells = new Map();
    state.noteRows = [];
    state.fretCells = new Map();
    if (els.btnJumpResults) els.btnJumpResults.hidden = true;
    updateJumpResultsButton();
    if (els.emptyState) els.emptyState.hidden = false;
    if (els.emptyResult) els.emptyResult.hidden = true;
    if (els.noteList) els.noteList.textContent = '';
    if (els.noteEmpty) els.noteEmpty.hidden = false;
    if (els.noteCountBadge) els.noteCountBadge.textContent = '0 个';
    if (els.tabAscii) els.tabAscii.textContent = '';
    if (els.tabScroll) els.tabScroll.scrollLeft = 0;
    if (els.warningList) { els.warningList.textContent = ''; els.warningList.hidden = true; }
    if (els.engineNote) { els.engineNote.textContent = ''; els.engineNote.hidden = true; }
    if (els.engineBadge) els.engineBadge.textContent = '—';
    const stats = [els.statNotes, els.statMeasures, els.statDuration, els.statBpm, els.statTuning, els.statCapo, els.statInstrument];
    stats.forEach(function (node) { if (node) node.textContent = '—'; });
    if (els.metaLine) els.metaLine.textContent = '';
    if (els.elapsed) els.elapsed.textContent = '—';
    if (els.playState) els.playState.textContent = '未就绪';
    if (els.playIcon) els.playIcon.textContent = '▶';
    if (els.btnPlay) { els.btnPlay.disabled = true; els.btnPlay.setAttribute('aria-label', '播放'); }
    if (els.seek) {
      els.seek.disabled = true;
      els.seek.value = '0';
      els.seek.max = '1';
      els.seek.style.backgroundSize = '0 100%';
    }
    if (els.timeNow) els.timeNow.textContent = '00:00.0';
    if (els.timeTotal) els.timeTotal.textContent = '00:00.0';
    if (els.playhead) els.playhead.style.left = '0%';
    if (els.btnCopy) els.btnCopy.disabled = true;
    if (els.btnExportTxt) els.btnExportTxt.disabled = true;
    if (els.btnExportJson) els.btnExportJson.disabled = true;
    if (els.btnExportPdf) els.btnExportPdf.disabled = true;
    if (els.btnExportEffectsPdf) els.btnExportEffectsPdf.disabled = true;
    if (els.waveBadge) {
      els.waveBadge.textContent = state.file && state.duration > 0 ? formatTime(state.duration) : '—';
    }
    if (els.chordTimeline) els.chordTimeline.textContent = '';
    if (els.chordGrid) els.chordGrid.textContent = '';
    if (els.chordBadge) els.chordBadge.textContent = '实验性';
    if (els.chordKeyLine) els.chordKeyLine.textContent = '分析后显示调性与和弦进行（每 2 个八分音符聚合）。';
    if (els.chordEmpty) els.chordEmpty.hidden = false;
    clearEffectsPanel(state.mode === 'acoustic'
      ? '分析后显示音色参考；木吉他模式不做箱头/效果器建模。'
      : '分析后显示音色、失真、混响、延迟等效果器分析结果；百分比仅供参考。');
    renderFretboard(null);
  }

  function clearEffectsPanel(summaryText) {
    if (els.effectsList) els.effectsList.textContent = '';
    renderEffectChain([]);
    renderEffectWarnings([]);
    if (els.effectsBadge) els.effectsBadge.textContent = '启发式分析';
    if (els.effectsSummary) {
      els.effectsSummary.textContent = summaryText || '分析后显示音色、失真、混响、延迟等效果器分析结果；百分比仅供参考。';
    }
    if (els.effectsEmpty) {
      els.effectsEmpty.hidden = false;
      els.effectsEmpty.textContent = '上传音频并分析后显示效果器分析结果。';
    }
    if (els.btnExportEffectsPdf) els.btnExportEffectsPdf.disabled = true;
  }

  function renderResult(payload, wallMs) {
    const incoming = resultMode(payload);
    if (!incoming || incoming !== state.mode) {
      const message = '分析结果与当前' + MODE_LABELS[state.mode] + '不一致，已丢弃，请重新分析。';
      showError(message);
      setStatus(message);
      resetResults();
      return;
    }
    state.result = payload;
    state.activeIndex = -1;
    state.activeEls = [];
    state.tabCells = new Map();
    state.noteRows = [];
    const meta = payload.meta || {};
    const notes = Array.isArray(payload.notes) ? payload.notes : [];
    const tab = payload.tab || {};
    const positions = Array.isArray(tab.positions) ? tab.positions : [];
    const measures = Array.isArray(tab.measures) ? tab.measures : [];
    if (meta.duration && Number.isFinite(Number(meta.duration))) {
      state.duration = Number(meta.duration);
    }
    if (els.emptyState) els.emptyState.hidden = true;
    if (els.btnJumpResults) els.btnJumpResults.hidden = false;
    updateJumpResultsButton();
    if (els.statNotes) els.statNotes.textContent = String(meta.note_count != null ? meta.note_count : notes.length);
    if (els.statMeasures) els.statMeasures.textContent = String(measures.length);
    if (els.statDuration) els.statDuration.textContent = Number(meta.duration || 0).toFixed(2) + ' s';
    if (els.statBpm) {
      els.statBpm.textContent = Number(meta.tempo_bpm || 0).toFixed(1) + ' BPM' +
        (meta.tempo_source === 'user' ? ' · 手动' : '');
    }
    if (els.statTuning) els.statTuning.textContent = meta.tuning_label || TUNING_LABELS[meta.tuning] || '—';
    if (els.statCapo) els.statCapo.textContent = String(Number(meta.capo) || 0) + ' 品';
    if (els.statInstrument) {
      els.statInstrument.textContent = MODE_LABELS[incoming] || meta.instrument_label || INSTRUMENT_LABELS[incoming] || '—';
    }
    if (els.waveBadge) {
      els.waveBadge.textContent = state.duration > 0 ? formatTime(state.duration) : '—';
    }
    const engineName = (meta.engine && meta.engine.name) || 'numpy';
    if (els.engineBadge) els.engineBadge.textContent = engineName;
    if (els.engineNote) {
      const reason = meta.engine && meta.engine.fallback_reason;
      if (reason) {
        els.engineNote.hidden = false;
        els.engineNote.textContent = String(reason);
      } else {
        els.engineNote.hidden = true;
        els.engineNote.textContent = '';
      }
    }
    if (els.warningList) {
      const warnings = Array.isArray(meta.warnings) ? meta.warnings : [];
      els.warningList.textContent = '';
      els.warningList.hidden = warnings.length === 0;
      warnings.forEach(function (text) {
        const item = document.createElement('p');
        item.className = 'warning-item';
        item.textContent = '⚠ ' + String(text);
        els.warningList.appendChild(item);
      });
    }
    if (els.elapsed) {
      const serverMs = Number(meta.elapsed_ms) || 0;
      const wall = Number(wallMs) || 0;
      els.elapsed.textContent = '服务端 ' + (serverMs / 1000).toFixed(2) + ' s / 总 ' + (wall / 1000).toFixed(2) + ' s';
    }
    if (els.metaLine) {
      const parts = [
        '采样率 ' + (meta.sr != null ? meta.sr : '—') + ' Hz',
        '样本 ' + (meta.samples != null ? Number(meta.samples).toLocaleString('en-US') : '—'),
        '起音 ' + (meta.onset_count != null ? meta.onset_count : '—'),
        '调弦 ' + (meta.tuning || '—'),
        '变调夹 ' + (Number(meta.capo) || 0) + ' 品',
        '量化 ' + (QUANTIZE_LABELS[meta.quantize] || String(meta.quantize)),
        MODE_LABELS[incoming] || '',
      ];
      els.metaLine.textContent = parts.join(' · ');
    }
    if (els.noteCountBadge) els.noteCountBadge.textContent = String(notes.length) + ' 个';
    renderNotes(notes, positions);
    renderTab(tab);
    renderFretboard(tab);
    renderChords(payload.analysis && payload.analysis.chords);
    renderEffects(payload.analysis && payload.analysis.effects);
    setResultActionsEnabled(true);
    markResultsStale(false);
    if (els.seek) {
      els.seek.disabled = false;
      els.seek.min = '0';
      els.seek.max = String(Math.max(0.01, state.duration || 1));
      els.seek.value = '0';
      els.seek.step = '0.01';
    }
    if (els.timeTotal) els.timeTotal.textContent = formatTime(state.duration);
    if (els.playState) els.playState.textContent = '就绪';
    if (els.btnTranscribe) els.btnTranscribe.textContent = '重新分析';
    const empty = notes.length === 0;
    if (els.emptyResult) els.emptyResult.hidden = !empty;
    if (els.noteEmpty) els.noteEmpty.hidden = !empty;
    if (empty) {
      setStatus('分析完成：未检测到可用音符，请调整参数或更换更清晰的单声部录音。');
    } else {
      setStatus('分析完成：' + notes.length + ' 个音符，' + measures.length + ' 个小节。');
    }
    drawWaveform();
    updateSyncOnce();
  }

  function renderNotes(notes, positions) {
    const tbody = els.noteList;
    if (!tbody) return;
    tbody.textContent = '';
    state.noteRows = [];
    const positionMap = new Map();
    positions.forEach(function (position) {
      if (!position || typeof position.start !== 'number') return;
      positionMap.set(Number(position.start).toFixed(6) + ':' + position.midi, position);
    });
    notes.forEach(function (note, index) {
      const row = document.createElement('tr');
      row.dataset.noteIndex = String(index);
      const position = positionMap.get(Number(note.start).toFixed(6) + ':' + note.midi) ||
        nearestPosition(positions, note);
      const cells = [
        String(index + 1),
        midiToName(note.midi),
        Number(note.start).toFixed(2) + ' s',
        Number(note.duration).toFixed(2) + ' s',
        position ? (position.string + ' 弦 ' + position.fret + ' 品') : '—',
        String(note.velocity),
      ];
      cells.forEach(function (text) {
        const td = document.createElement('td');
        td.textContent = text;
        row.appendChild(td);
      });
      tbody.appendChild(row);
      state.noteRows.push({ el: row, note: note, position: position });
    });
  }

  function nearestPosition(positions, note) {
    let best = null;
    let bestDistance = Infinity;
    positions.forEach(function (position) {
      const distance = Math.abs(Number(position.start) - Number(note.start));
      if (position.midi === note.midi && distance < bestDistance) {
        best = position;
        bestDistance = distance;
      }
    });
    return bestDistance <= 0.02 ? best : null;
  }

  function renderTab(tab) {
    const host = els.tabAscii;
    if (!host) return;
    host.textContent = '';
    state.tabCells = new Map();
    const lines = tab && Array.isArray(tab.ascii) ? tab.ascii : [];
    const rawQuantize = tab ? Number(tab.quantize) : 16;
    const gridQ = QUANTIZE_CHOICES.indexOf(rawQuantize) >= 0 && rawQuantize !== 0 ? rawQuantize : 16;
    const bpm = (tab && Number(tab.bpm)) || 120;
    const slotSeconds = (60 / bpm) * 4 / gridQ;
    const slotsPerMeasure = Math.max(1, Math.round(gridQ * 4 / 4));
    const measureCount = tab && Array.isArray(tab.measures) ? tab.measures.length : 0;
    lines.forEach(function (line, lineIndex) {
      const lineEl = document.createElement('span');
      lineEl.className = 'tab-line';
      const barPos = line.indexOf('|');
      if (barPos < 0) {
        lineEl.textContent = line;
        host.appendChild(lineEl);
        return;
      }
      const keyEl = document.createElement('span');
      keyEl.className = 'tab-key';
      keyEl.textContent = line.slice(0, barPos + 1);
      lineEl.appendChild(keyEl);
      const rest = line.slice(barPos + 1);
      const measureParts = rest.split('|');
      const parsedMeasures = Math.max(0, measureParts.length - 1);
      for (let m = 0; m < parsedMeasures; m += 1) {
        const segment = measureParts[m];
        for (let c = 0; c < slotsPerMeasure; c += 1) {
          const text = segment.slice(c * 3, c * 3 + 3);
          const cellEl = document.createElement('span');
          const hasNote = /\d/.test(text);
          cellEl.className = 'tab-cell' + (hasNote ? ' has-note' : '');
          cellEl.textContent = text;
          if (hasNote) {
            cellEl.dataset.string = String(lineIndex + 1);
            cellEl.dataset.measure = String(m);
            cellEl.dataset.slot = String(c);
            state.tabCells.set((lineIndex + 1) + ':' + m + ':' + c, cellEl);
          }
          lineEl.appendChild(cellEl);
        }
        const barEl = document.createElement('span');
        barEl.className = 'tab-bar';
        barEl.textContent = '|';
        lineEl.appendChild(barEl);
      }
      const tail = measureParts[measureParts.length - 1];
      if (tail) lineEl.appendChild(document.createTextNode(tail));
      host.appendChild(lineEl);
    });
    state.tabGrid = { slotSeconds: slotSeconds, slotsPerMeasure: slotsPerMeasure, measureCount: measureCount };
  }

  function renderFretboard(tab) {
    const host = els.fretboard;
    if (!host) return;
    host.textContent = '';
    state.fretCells = new Map();
    const tuningKey = (tab && tab.tuning) || 'standard';
    const names = TUNING_NAMES[tuningKey] || TUNING_NAMES.standard;
    const header = document.createElement('div');
    header.className = 'fb-row fb-head';
    const corner = document.createElement('span');
    corner.className = 'fb-label';
    corner.textContent = '弦\\品';
    header.appendChild(corner);
    for (let fret = 0; fret <= 24; fret += 1) {
      const num = document.createElement('span');
      num.className = 'fb-num';
      num.textContent = String(fret);
      header.appendChild(num);
    }
    host.appendChild(header);
    const used = new Map();
    if (tab && Array.isArray(tab.positions)) {
      tab.positions.forEach(function (position) {
        if (!position) return;
        const stringNumber = Number(position.string);
        const fret = Number(position.fret);
        if (stringNumber < 1 || stringNumber > 6 || fret < 0 || fret > 24) return;
        used.set(stringNumber + ':' + fret, fret);
      });
    }
    for (let stringNumber = 1; stringNumber <= 6; stringNumber += 1) {
      const row = document.createElement('div');
      row.className = 'fb-row';
      const label = document.createElement('span');
      label.className = 'fb-label';
      label.textContent = names[stringNumber - 1] || '—';
      row.appendChild(label);
      for (let fret = 0; fret <= 24; fret += 1) {
        const cell = document.createElement('span');
        const markers = [3, 5, 7, 9, 12, 15, 17, 19, 21, 24];
        cell.className = 'fb-cell' + (fret === 0 ? ' fb-open' : '') +
          (markers.indexOf(fret) >= 0 ? ' fb-marker' : '');
        cell.dataset.string = String(stringNumber);
        cell.dataset.fret = String(fret);
        const key = stringNumber + ':' + fret;
        if (used.has(key)) {
          cell.classList.add('is-used');
          cell.textContent = String(fret);
        }
        row.appendChild(cell);
        state.fretCells.set(key, cell);
      }
      host.appendChild(row);
    }
    if (els.fretboardBadge) els.fretboardBadge.textContent = tab ? '0–24 品' : '标准调弦 · 0–24 品';
    if (els.fretboard) els.fretboard.setAttribute('aria-label', '吉他指板位置图（6 弦 × 0–24 品，' + (TUNING_LABELS[tuningKey] || '标准调弦') + '）');
  }

  /* --------------------------------------------------------------- 播放同步 */

  function findActivePosition(t) {
    if (!state.result || !state.result.tab || !Array.isArray(state.result.tab.positions)) return -1;
    const positions = state.result.tab.positions;
    if (!positions.length) return -1;
    let low = 0;
    let high = positions.length - 1;
    let best = -1;
    while (low <= high) {
      const mid = (low + high) >> 1;
      if (Number(positions[mid].start) <= t + 1e-9) {
        best = mid;
        low = mid + 1;
      } else {
        high = mid - 1;
      }
    }
    if (best < 0) return -1;
    const position = positions[best];
    if (t > Number(position.start) + Number(position.duration) + 1e-9) return -1;
    return best;
  }

  function tabCellForPosition(position) {
    if (!state.tabGrid || !state.result || !state.result.tab) return null;
    const grid = state.tabGrid;
    const measureCount = grid.measureCount || (state.result.tab.measures || []).length || 1;
    let column = Math.floor(Number(position.start) / grid.slotSeconds + 0.5);
    if (!Number.isFinite(column) || column < 0) column = 0;
    const measure = Math.min(Math.floor(column / grid.slotsPerMeasure), measureCount - 1);
    const slot = Math.min(column % grid.slotsPerMeasure, grid.slotsPerMeasure - 1);
    return state.tabCells.get(position.string + ':' + measure + ':' + slot) || null;
  }

  function clearActiveClasses() {
    state.activeEls.forEach(function (element) {
      if (element) element.classList.remove('is-active');
    });
    state.activeEls = [];
  }

  function setActiveIndex(index) {
    if (index === state.activeIndex) return;
    state.activeIndex = index;
    clearActiveClasses();
    if (index < 0 || !state.result) return;
    const positions = state.result.tab && state.result.tab.positions;
    const position = positions && positions[index];
    if (!position) return;
    const rowEntry = state.noteRows.find(function (entry) {
      return Number(entry.note.start) === Number(position.start) && entry.note.midi === position.midi;
    }) || state.noteRows.find(function (entry) {
      return Math.abs(Number(entry.note.start) - Number(position.start)) < 0.001;
    });
    if (rowEntry) {
      rowEntry.el.classList.add('is-active');
      state.activeEls.push(rowEntry.el);
    }
    const fretKey = position.string + ':' + position.fret;
    const fretCell = state.fretCells.get(fretKey);
    if (fretCell) {
      fretCell.classList.add('is-active');
      state.activeEls.push(fretCell);
    }
    const tabCell = tabCellForPosition(position);
    if (tabCell) {
      tabCell.classList.add('is-active');
      state.activeEls.push(tabCell);
      scrollTabCellIntoView(tabCell);
    }
  }

  function scrollTabCellIntoView(cell) {
    const scroll = els.tabScroll;
    if (!scroll || !cell) return;
    const cellRect = cell.getBoundingClientRect();
    const scrollRect = scroll.getBoundingClientRect();
    if (cellRect.left < scrollRect.left + 10) {
      scroll.scrollLeft -= (scrollRect.left + 10 - cellRect.left);
    } else if (cellRect.right > scrollRect.right - 10) {
      scroll.scrollLeft += (cellRect.right - scrollRect.right + 10);
    }
  }

  /* --------------------------------------------- 和弦 / 效果器 / 卡片折叠 */

  function renderChords(chords) {
    const data = chords && typeof chords === 'object' ? chords : null;
    if (els.chordTimeline) els.chordTimeline.textContent = '';
    if (els.chordGrid) els.chordGrid.textContent = '';
    if (!data || data.available !== true || !Array.isArray(data.segments) || data.segments.length === 0) {
      if (els.chordBadge) els.chordBadge.textContent = '未检测';
      if (els.chordKeyLine) els.chordKeyLine.textContent = '未检测到和弦：当前音频更像单声部旋律，和弦解读不适用。';
      if (els.chordEmpty) {
        els.chordEmpty.hidden = false;
        els.chordEmpty.textContent = '未检测到可解释的和弦（单声部旋律常见）。';
      }
      return;
    }
    if (els.chordEmpty) els.chordEmpty.hidden = true;
    const key = data.key || {};
    const keyName = key.name || '—';
    if (els.chordBadge) els.chordBadge.textContent = data.segments.length + ' 段';
    if (els.chordKeyLine) {
      const confidence = Number(key.confidence);
      const chordConfidence = Number(data.confidence);
      els.chordKeyLine.textContent = '';
      const appendText = function (text) {
        els.chordKeyLine.appendChild(document.createTextNode(text));
      };
      const appendKeep = function (text) {
        const span = document.createElement('span');
        span.className = 'keep-word';
        span.textContent = text;
        els.chordKeyLine.appendChild(span);
      };
      appendText('调性：' + keyName + ' · 置信 ' +
        (Number.isFinite(confidence) ? Math.round(confidence * 100) + '%' : '—') + ' · ');
      appendKeep('和弦置信');
      appendText(' ' + (Number.isFinite(chordConfidence) ? Math.round(chordConfidence * 100) + '%' : '—') +
        ' · 进行：' + (Array.isArray(data.progression) ? data.progression.join(' → ') : '—'));
    }
    data.segments.forEach(function (segment) {
      const chip = document.createElement('span');
      chip.className = 'chord-chip';
      chip.setAttribute('role', 'listitem');
      const name = document.createElement('strong');
      name.textContent = segment.name || 'N.C.';
      const when = document.createElement('span');
      const start = Number(segment.start);
      const end = Number(segment.end);
      when.textContent = (Number.isFinite(start) ? start.toFixed(1) : '—') + '–' +
        (Number.isFinite(end) ? end.toFixed(1) : '—') + ' s';
      chip.appendChild(name);
      chip.appendChild(when);
      if (els.chordTimeline) els.chordTimeline.appendChild(chip);
    });
    (Array.isArray(data.palette) ? data.palette : []).forEach(function (entry) {
      if (!entry || !Array.isArray(entry.frets)) return;
      const card = document.createElement('div');
      card.className = 'chord-card';
      card.appendChild(buildChordDiagram(entry));
      const caption = document.createElement('p');
      caption.className = 'chord-caption';
      caption.textContent = entry.name || '—';
      card.appendChild(caption);
      if (els.chordGrid) els.chordGrid.appendChild(card);
    });
    if (els.chordGrid && els.chordGrid.children.length === 0 && els.chordEmpty) {
      els.chordEmpty.hidden = false;
      els.chordEmpty.textContent = '未找到可展示的常用和弦按法。';
    }
  }

  function buildChordDiagram(chord) {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', '0 0 120 150');
    svg.setAttribute('class', 'chord-svg');
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', (chord.name || '和弦') + ' 指法图');
    const stringsX = [16, 34, 52, 70, 88, 106];
    const top = 34;
    const gap = 18;
    const base = Math.max(1, Math.min(20, Number(chord.base_fret) || 1));
    stringsX.forEach(function (x) {
      const line = document.createElementNS(svgNS, 'line');
      line.setAttribute('x1', String(x));
      line.setAttribute('y1', String(top));
      line.setAttribute('x2', String(x));
      line.setAttribute('y2', String(top + gap * 5));
      line.setAttribute('class', 'chord-string-line');
      svg.appendChild(line);
    });
    for (let fret = 0; fret <= 5; fret += 1) {
      const line = document.createElementNS(svgNS, 'line');
      line.setAttribute('x1', '16');
      line.setAttribute('y1', String(top + gap * fret));
      line.setAttribute('x2', '106');
      line.setAttribute('y2', String(top + gap * fret));
      line.setAttribute('class', fret === 0 && base === 1 ? 'chord-nut' : 'chord-fret-line');
      svg.appendChild(line);
    }
    if (base > 1) {
      const label = document.createElementNS(svgNS, 'text');
      label.setAttribute('x', '2');
      label.setAttribute('y', String(top + 14));
      label.setAttribute('class', 'chord-base-label');
      label.textContent = base + ' 品';
      svg.appendChild(label);
    }
    (Array.isArray(chord.frets) ? chord.frets : []).forEach(function (fret, index) {
      const x = stringsX[index];
      if (x == null) return;
      if (fret === -1) {
        const mark = document.createElementNS(svgNS, 'text');
        mark.setAttribute('x', String(x));
        mark.setAttribute('y', String(top - 8));
        mark.setAttribute('text-anchor', 'middle');
        mark.setAttribute('class', 'chord-mute');
        mark.textContent = '×';
        svg.appendChild(mark);
        return;
      }
      if (fret === 0) {
        const mark = document.createElementNS(svgNS, 'circle');
        mark.setAttribute('cx', String(x));
        mark.setAttribute('cy', String(top - 12));
        mark.setAttribute('r', '4.5');
        mark.setAttribute('class', 'chord-open');
        svg.appendChild(mark);
        return;
      }
      const relative = fret - base + 1;
      if (relative < 1 || relative > 5) return;
      const dot = document.createElementNS(svgNS, 'circle');
      dot.setAttribute('cx', String(x));
      dot.setAttribute('cy', String(top + gap * (relative - 0.5)));
      dot.setAttribute('r', '6');
      dot.setAttribute('class', 'chord-dot');
      svg.appendChild(dot);
    });
    return svg;
  }

  function renderEffectDetails(param) {
    const details = Array.isArray(param.details) ? param.details : [];
    if (!details.length) return null;
    const wrap = document.createElement('div');
    wrap.className = 'effect-details';
    details.forEach(function (detail) {
      if (!detail || detail.label == null || detail.value == null) return;
      const item = document.createElement('span');
      item.className = 'effect-detail';
      const label = document.createElement('span');
      label.className = 'effect-detail-label';
      label.textContent = String(detail.label) + ' ';
      const value = document.createElement('span');
      value.className = 'effect-detail-value';
      value.textContent = String(detail.value);
      item.appendChild(label);
      item.appendChild(value);
      wrap.appendChild(item);
    });
    return wrap.childNodes.length ? wrap : null;
  }

  function renderEffectChain(chain) {
    if (!els.effectsChain) return;
    els.effectsChain.textContent = '';
    const items = (Array.isArray(chain) ? chain : []).filter(function (item) {
      return item && item.key;
    });
    if (!items.length) {
      els.effectsChain.hidden = true;
      return;
    }
    els.effectsChain.hidden = false;
    const label = document.createElement('p');
    label.className = 'effects-subhead';
    label.textContent = '建议效果链（按信号流顺序；灰显 = 当前信号中未启用）';
    els.effectsChain.appendChild(label);
    const row = document.createElement('div');
    row.className = 'effect-chain-row';
    items.forEach(function (item, index) {
      const chip = document.createElement('span');
      chip.className = 'effect-chain-item' + (item.enabled ? ' is-active' : ' is-idle');
      chip.dataset.key = item.key;
      const order = document.createElement('span');
      order.className = 'effect-chain-order';
      order.textContent = String(index + 1);
      const name = document.createElement('strong');
      name.textContent = item.label || EFFECT_PARAM_LABELS[item.key] || item.key;
      const setting = document.createElement('span');
      setting.className = 'effect-chain-setting';
      setting.textContent = item.setting || '';
      chip.appendChild(order);
      chip.appendChild(name);
      chip.appendChild(setting);
      if (item.setting) chip.title = String(item.setting);
      row.appendChild(chip);
    });
    els.effectsChain.appendChild(row);
  }

  function renderEffectWarnings(warnings) {
    if (!els.effectsWarnings) return;
    els.effectsWarnings.textContent = '';
    const list = (Array.isArray(warnings) ? warnings : []).filter(Boolean);
    if (!list.length) {
      els.effectsWarnings.hidden = true;
      return;
    }
    els.effectsWarnings.hidden = false;
    list.forEach(function (warning) {
      const line = document.createElement('p');
      line.className = 'effects-warning';
      line.textContent = String(warning);
      els.effectsWarnings.appendChild(line);
    });
  }

  function renderEffects(effects) {
    const data = effects && typeof effects === 'object' ? effects : null;
    if (els.effectsList) els.effectsList.textContent = '';
    renderEffectWarnings(data ? data.warnings : []);
    if (!data || data.available !== true) {
      renderEffectChain([]);
      if (els.effectsBadge) els.effectsBadge.textContent = '不可用';
      if (els.effectsSummary) {
        els.effectsSummary.textContent = data && data.summary
          ? data.summary
          : '音频过短或过轻，无法进行效果器分析。';
      }
      if (els.effectsEmpty) {
        els.effectsEmpty.hidden = false;
        els.effectsEmpty.textContent = '暂无可用的效果器分析结果。';
      }
      if (els.btnExportEffectsPdf) els.btnExportEffectsPdf.disabled = true;
      return;
    }
    if (els.effectsEmpty) els.effectsEmpty.hidden = true;
    if (els.effectsBadge) {
      const confidence = data.confidence;
      let badge = '启发式分析';
      if (typeof confidence === 'number' && Number.isFinite(confidence)) {
        badge = Math.round(confidence * 100) + '% 置信';
      } else if (typeof confidence === 'string' && confidence.trim()) {
        badge = confidence.trim();
      }
      els.effectsBadge.textContent = badge;
      els.effectsBadge.title = '置信度为启发式等级，不是统计概率';
    }
    if (els.effectsSummary) els.effectsSummary.textContent = data.summary || '启发式分析，仅供参考。';
    renderEffectChain(data.chain);
    (Array.isArray(data.parameters) ? data.parameters : []).forEach(function (param) {
      if (!param) return;
      const row = document.createElement('div');
      row.className = 'effect-row';
      row.dataset.key = param.key || '';
      const head = document.createElement('div');
      head.className = 'effect-head';
      const name = document.createElement('span');
      name.className = 'effect-name';
      name.textContent = EFFECT_PARAM_LABELS[param.key] || param.label || param.key || '—';
      const value = document.createElement('span');
      value.className = 'effect-value';
      value.textContent = param.value_text || '—';
      head.appendChild(name);
      head.appendChild(value);
      row.appendChild(head);
      const meter = document.createElement('div');
      meter.className = 'effect-meter';
      const bar = document.createElement('span');
      bar.className = 'effect-bar';
      const percent = param.percent;
      if (percent == null || !Number.isFinite(Number(percent))) {
        bar.style.width = '0%';
        meter.classList.add('is-unknown');
      } else {
        bar.style.width = clamp(Number(percent), 0, 100).toFixed(0) + '%';
      }
      meter.appendChild(bar);
      row.appendChild(meter);
      if (param.level) {
        const level = document.createElement('span');
        level.className = 'effect-level';
        level.textContent = effectLevelText(param.level);
        row.appendChild(level);
      }
      const details = renderEffectDetails(param);
      if (details) row.appendChild(details);
      if (els.effectsList) els.effectsList.appendChild(row);
    });
  }

  function collapsedMap() {
    try {
      const parsed = JSON.parse(window.localStorage.getItem(COLLAPSE_STORAGE_KEY) || '{}');
      return parsed && typeof parsed === 'object' ? parsed : {};
    } catch (error) {
      return {};
    }
  }

  function saveCollapsedMap(map) {
    try {
      window.localStorage.setItem(COLLAPSE_STORAGE_KEY, JSON.stringify(map));
    } catch (error) {
      // 隐私模式下 localStorage 可能不可用，折叠仍在本页内生效。
    }
  }

  function setCardCollapsed(card, collapsed) {
    if (!card) return;
    card.classList.toggle('is-collapsed', collapsed);
    const button = card.querySelector('.card-toggle');
    if (button) {
      button.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      button.textContent = collapsed ? '展开' : '折叠';
    }
    if (!collapsed && card.id === 'card-waveform') drawWaveform();
  }

  function syncGlobalCollapseButton() {
    const cards = Array.prototype.slice.call(document.querySelectorAll('section.card[data-collapsible="true"]'));
    if (!cards.length) return;
    const collapsedCount = cards.filter(function (card) {
      return card.classList.contains('is-collapsed');
    }).length;
    const allCollapsed = collapsedCount === cards.length;
    if (els.btnCollapseCards) {
      els.btnCollapseCards.textContent = allCollapsed ? '全部展开' : '全部折叠';
      els.btnCollapseCards.setAttribute('aria-pressed', allCollapsed ? 'true' : 'false');
    }
  }

  function toggleAllCards() {
    const cards = Array.prototype.slice.call(document.querySelectorAll('section.card[data-collapsible="true"]'));
    if (!cards.length) return;
    const collapse = !cards.every(function (card) { return card.classList.contains('is-collapsed'); });
    const map = collapsedMap();
    cards.forEach(function (card) {
      setCardCollapsed(card, collapse);
      map[card.id] = collapse;
    });
    saveCollapsedMap(map);
    syncGlobalCollapseButton();
  }

  function initCollapsibleCards() {
    const map = collapsedMap();
    const cards = Array.prototype.slice.call(document.querySelectorAll('section.card[data-collapsible="true"]'));
    cards.forEach(function (card) {
      const head = card.querySelector('.card-head');
      if (!head) return;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'card-toggle';
      const title = card.querySelector('h2');
      button.setAttribute('aria-label', '折叠或展开「' + (title ? title.textContent.trim() : card.id) + '」');
      button.setAttribute('aria-expanded', 'true');
      button.textContent = '折叠';
      head.appendChild(button);
      button.addEventListener('click', function () {
        const collapsed = !card.classList.contains('is-collapsed');
        setCardCollapsed(card, collapsed);
        const latest = collapsedMap();
        latest[card.id] = collapsed;
        saveCollapsedMap(latest);
        syncGlobalCollapseButton();
      });
      setCardCollapsed(card, map[card.id] === true);
    });
    if (els.btnCollapseCards) {
      els.btnCollapseCards.addEventListener('click', toggleAllCards);
    }
    syncGlobalCollapseButton();
  }

  function updateSyncOnce() {
    const audio = els.audio;
    if (!audio) return -1;
    const duration = state.duration || (Number.isFinite(audio.duration) ? audio.duration : 0);
    const current = Number(audio.currentTime) || 0;
    if (duration > 0) {
      const ratio = clamp(current / duration, 0, 1);
      if (els.seek) {
        els.seek.max = String(duration);
        els.seek.value = String(current);
        els.seek.style.backgroundSize = (ratio * 100).toFixed(2) + '% 100%';
      }
      if (els.playhead) {
        els.playhead.hidden = false;
        els.playhead.style.left = (ratio * 100).toFixed(3) + '%';
      }
      if (els.timeNow) els.timeNow.textContent = formatTime(current);
      if (els.timeTotal) els.timeTotal.textContent = formatTime(duration);
    }
    const index = findActivePosition(current);
    setActiveIndex(index);
    return index;
  }

  function stopFrame() {
    if (state.rafId) {
      window.cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
  }

  function startFrame() {
    stopFrame();
    const tick = function () {
      updateSyncOnce();
      if (!els.audio.paused) state.rafId = window.requestAnimationFrame(tick);
    };
    state.rafId = window.requestAnimationFrame(tick);
  }

  function updatePlayButton() {
    const playing = !els.audio.paused;
    if (els.playIcon) els.playIcon.textContent = playing ? '❚❚' : '▶';
    if (els.btnPlay) els.btnPlay.setAttribute('aria-label', playing ? '暂停' : '播放');
  }

  function togglePlay() {
    if (!state.fileUrl) {
      showError('请先选择音频并完成分析，然后再播放。');
      return;
    }
    if (!requireCurrentModeResult('请先选择音频并完成分析，然后再播放。')) {
      return;
    }
    if (els.audio.paused) {
      const maybe = els.audio.play();
      if (maybe && typeof maybe.catch === 'function') {
        maybe.catch(function (error) {
          showError('无法播放音频：' + ((error && error.message) || '浏览器拒绝播放') + '（请点击播放按钮重试）。');
        });
      }
    } else {
      els.audio.pause();
    }
  }

  function seekTo(seconds) {
    const duration = state.duration || els.audio.duration || 0;
    const target = clamp(Number(seconds) || 0, 0, duration || 0);
    try {
      if (els.audio.readyState >= 1) els.audio.currentTime = target;
    } catch (error) {
      /* 元数据尚未加载时忽略 */
    }
    updateSyncOnce();
    return target;
  }

  /* ---------------------------------------------------------------- 导出/复制 */

  function buildExportText(result) {
    if (!result) return '';
    const meta = result.meta || {};
    const tab = result.tab || {};
    const tempoSource = meta.tempo_source === 'user' ? '手动' : '自动';
    const lines = [
      '# GuitarTab Studio 导出',
      '文件名: ' + (meta.filename || 'unknown'),
      '时长: ' + Number(meta.duration || 0).toFixed(2) + ' s',
      '采样率: ' + (meta.sr != null ? meta.sr : 22050) + ' Hz',
      '速度: ' + Number(meta.tempo_bpm || 0).toFixed(1) + ' BPM（' + tempoSource + '）',
      '演奏模式: ' + (MODE_LABELS[parseMode(meta.instrument)] || meta.instrument_label || '—'),
      '调弦: ' + (meta.tuning_label || TUNING_LABELS[meta.tuning] || meta.tuning || '—'),
      '变调夹: ' + String(Number(meta.capo) || 0) + ' 品',
      '量化: ' + (QUANTIZE_LABELS[meta.quantize] || String(meta.quantize)),
      '音符数: ' + String(meta.note_count != null ? meta.note_count : (result.notes || []).length),
      '导出时间: ' + formatIsoLocal(new Date()),
      '',
    ];
    (tab.ascii || []).forEach(function (line) { lines.push(String(line)); });
    return lines.join('\r\n') + '\r\n';
  }

  function exportBaseName() {
    const meta = (state.result && state.result.meta) || {};
    // TXT 与 JSON 统一使用「去扩展名 stem」：与 SPEC §6.7 的 TXT 命名一致，
    // 多扩展名只去掉最后一个；t10 将在文档中注明该 JSON 语义（t14 F9）。
    return baseName(meta.filename || (state.file && state.file.name) || 'tab');
  }

  function downloadFile(filename, text, mime) {
    if (OFFLINE_MODE && window.GTSAndroid && typeof window.GTSAndroid.saveText === 'function') {
      try {
        window.GTSAndroid.saveText(filename, text);
      } catch (error) {
        showError('保存到手机失败：' + ((error && error.message) || '未知错误'));
        return null;
      }
      state.downloads.push({ filename: filename, text: text, mime: mime });
      return { filename: filename, text: text, offlineSaved: true };
    }
    const blob = new Blob([text], { type: mime + ';charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.rel = 'noopener';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
    state.downloads.push({ filename: filename, text: text, mime: mime });
    return { filename: filename, text: text };
  }

  function exportTxt() {
    if (!requireCurrentModeResult('还没有可导出的结果，请先分析音频。')) return null;
    const stamp = formatDateStamp(new Date());
    const filename = exportBaseName() + '_' + stamp + '.txt';
    const text = buildExportText(state.result);
    const saved = downloadFile(filename, text, 'text/plain');
    if (saved && !saved.offlineSaved) showToast('已导出 ' + filename);
    return saved;
  }

  function exportJson() {
    if (!requireCurrentModeResult('还没有可导出的结果，请先分析音频。')) return null;
    const stamp = formatDateStamp(new Date());
    const filename = exportBaseName() + '_' + stamp + '.json';
    const text = JSON.stringify(state.result, null, 2);
    const saved = downloadFile(filename, text, 'application/json');
    if (saved && !saved.offlineSaved) showToast('已导出 ' + filename);
    return saved;
  }

  function base64ToBlob(base64, mime) {
    const binary = window.atob(String(base64 || ''));
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
    return new Blob([bytes], { type: mime });
  }

  function blobToBase64(blob) {
    return new Promise(function (resolve, reject) {
      const reader = new FileReader();
      reader.onload = function () {
        const result = String(reader.result || '');
        const comma = result.indexOf(',');
        resolve(comma >= 0 ? result.slice(comma + 1) : result);
      };
      reader.onerror = function () { reject(reader.error || new Error('读取 PDF 数据失败')); };
      reader.readAsDataURL(blob);
    });
  }

  function savePdfDownload(filename, blob, mime, base64) {
    const entry = { filename: filename, mime: mime, bytes: blob ? blob.size : 0, binary: true, pdf: true };
    if (OFFLINE_MODE && window.GTSAndroid && typeof window.GTSAndroid.saveBase64 === 'function') {
      return Promise.resolve(base64 != null ? base64 : blobToBase64(blob)).then(function (b64) {
        window.GTSAndroid.saveBase64(filename, b64, mime);
        entry.offlineSaved = true;
        state.downloads.push(entry);
        return { filename: filename, bytes: entry.bytes, mime: mime, offlineSaved: true };
      });
    }
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = url;
    anchor.download = filename;
    anchor.rel = 'noopener';
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 5000);
    state.downloads.push(entry);
    return Promise.resolve({ filename: filename, bytes: entry.bytes, mime: mime });
  }

  function pdfErrorMessage(status, text) {
    let payload = null;
    try { payload = text ? JSON.parse(text) : null; } catch (error) { payload = null; }
    const detail = payload && payload.error && payload.error.message;
    return detail || ('PDF 导出失败（HTTP ' + status + '）。');
  }

  function exportPdf(kind) {
    const exportKind = kind === 'effects' ? 'effects' : 'tab';
    if (!requireCurrentModeResult(exportKind === 'effects' ? '还没有可导出的效果器分析结果，请先分析音频。' : '还没有可导出的结果，请先分析音频。')) {
      return Promise.resolve(null);
    }
    if (exportKind === 'effects') {
      const effects = state.result && state.result.analysis && state.result.analysis.effects;
      if (!effects || effects.available !== true) {
        const reason = (effects && effects.summary) || '当前没有可用的效果器分析结果，无法导出 PDF。';
        showError(reason);
        return Promise.resolve(null);
      }
    }
    const stamp = formatDateStamp(new Date());
    const filename = exportBaseName() + '_' + stamp + (exportKind === 'effects' ? '_effects' : '_tab') + '.pdf';
    const fail = function (message) {
      showError((exportKind === 'effects' ? '导出效果器分析 PDF 失败：' : '导出 PDF 失败：') + message);
      return null;
    };
    if (OFFLINE_MODE) {
      return loadOfflineEngine().then(function (engine) {
        if (!engine || typeof engine.exportPdf !== 'function') throw new Error('离线引擎不支持 PDF 导出');
        return engine.exportPdf(exportKind, state.result, filename);
      }).then(function (payload) {
        const blob = base64ToBlob(payload && payload.base64, 'application/pdf');
        return savePdfDownload((payload && payload.filename) || filename, blob, 'application/pdf', payload && payload.base64);
      }).then(function (saved) {
        if (saved && !saved.offlineSaved) showToast('已导出 ' + saved.filename);
        return saved;
      }).catch(function (error) {
        return fail((error && error.message) || '未知错误');
      });
    }
    return fetch(API_EXPORT_PDF, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind: exportKind, result: state.result, filename: filename }),
      cache: 'no-store',
    }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (text) {
          throw new Error(pdfErrorMessage(response.status, text));
        });
      }
      return response.blob().then(function (blob) {
        return savePdfDownload(filename, blob, 'application/pdf', null);
      });
    }).then(function (saved) {
      if (saved) showToast('已导出 ' + saved.filename);
      return saved;
    }).catch(function (error) {
      return fail((error && error.message) || '未知错误');
    });
  }

  function exportTabPdf() {
    return exportPdf('tab');
  }

  function exportEffectsPdf() {
    return exportPdf('effects');
  }

  function copyTabText() {
    if (!requireCurrentModeResult('还没有可复制的 TAB，请先分析音频。')) {
      return Promise.resolve(false);
    }
    if (!state.result.tab || !state.result.tab.ascii) {
      showError('还没有可复制的 TAB，请先分析音频。');
      return Promise.resolve(false);
    }
    const text = state.result.tab.ascii.join('\r\n');
    const fallback = function () {
      const area = document.createElement('textarea');
      area.value = text;
      area.setAttribute('readonly', '');
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      let ok = false;
      try { ok = document.execCommand('copy'); } catch (error) { ok = false; }
      area.remove();
      if (ok) showToast('已复制六线 TAB 到剪贴板。');
      else showError('复制失败：浏览器不允许访问剪贴板，请手动选择 TAB 文本。');
      return ok;
    };
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text).then(function () {
        showToast('已复制六线 TAB 到剪贴板。');
        return true;
      }).catch(fallback);
    }
    return Promise.resolve(fallback());
  }

  /* ------------------------------------------------------------------ 文件流 */

  /* ---------------------------------------------------- 样本历史（IndexedDB） */

  function openSampleDb() {
    if (!('indexedDB' in window)) return Promise.resolve(null);
    if (sampleDbPromise) return sampleDbPromise;
    sampleDbPromise = new Promise(function (resolve) {
      let request;
      try {
        request = window.indexedDB.open(SAMPLE_DB_NAME, SAMPLE_DB_VERSION);
      } catch (error) {
        resolve(null);
        return;
      }
      request.onupgradeneeded = function () {
        const db = request.result;
        if (!db.objectStoreNames.contains(SAMPLE_STORE_NAME)) {
          db.createObjectStore(SAMPLE_STORE_NAME, { keyPath: 'id' });
        }
      };
      request.onsuccess = function () { resolve(request.result); };
      request.onerror = function () { resolve(null); };
      request.onblocked = function () { resolve(null); };
    });
    return sampleDbPromise;
  }

  function historyIdFor(file) {
    return String(file.name) + '|' + String(file.size);
  }

  function readAllSamples(db) {
    return new Promise(function (resolve) {
      try {
        const request = db.transaction(SAMPLE_STORE_NAME, 'readonly').objectStore(SAMPLE_STORE_NAME).getAll();
        request.onsuccess = function () { resolve(Array.isArray(request.result) ? request.result : []); };
        request.onerror = function () { resolve([]); };
      } catch (error) {
        resolve([]);
      }
    });
  }

  function writeSampleStore(db, action) {
    return new Promise(function (resolve) {
      try {
        const tx = db.transaction(SAMPLE_STORE_NAME, 'readwrite');
        action(tx.objectStore(SAMPLE_STORE_NAME));
        tx.oncomplete = function () { resolve(true); };
        tx.onerror = function () { resolve(false); };
        tx.onabort = function () { resolve(false); };
      } catch (error) {
        resolve(false);
      }
    });
  }

  function sortSamples(items) {
    return (items || []).filter(function (item) {
      return item && item.id && item.blob;
    }).sort(function (a, b) {
      return (Number(b.savedAt) || 0) - (Number(a.savedAt) || 0);
    });
  }

  function listSampleHistory() {
    return openSampleDb().then(function (db) {
      if (!db) return [];
      return readAllSamples(db).then(sortSamples);
    }).catch(function () { return []; });
  }

  function saveSampleHistory(file) {
    return openSampleDb().then(function (db) {
      if (!db) return false;
      const entry = {
        id: historyIdFor(file),
        name: file.name,
        size: file.size,
        type: file.type || 'audio/wav',
        savedAt: Date.now(),
        blob: file,
      };
      return writeSampleStore(db, function (store) { store.put(entry); }).then(function (ok) {
        if (!ok) return false;
        return readAllSamples(db).then(function (items) {
          const stale = sortSamples(items).slice(SAMPLE_HISTORY_LIMIT);
          if (!stale.length) return true;
          return writeSampleStore(db, function (store) {
            stale.forEach(function (item) { store.delete(item.id); });
          });
        });
      });
    }).catch(function () { return false; });
  }

  function deleteSampleHistory(id) {
    return openSampleDb().then(function (db) {
      if (!db) return false;
      return writeSampleStore(db, function (store) { store.delete(id); });
    }).catch(function () { return false; });
  }

  function getSampleHistory(id) {
    return openSampleDb().then(function (db) {
      if (!db) return null;
      return new Promise(function (resolve) {
        try {
          const request = db.transaction(SAMPLE_STORE_NAME, 'readonly').objectStore(SAMPLE_STORE_NAME).get(id);
          request.onsuccess = function () { resolve(request.result || null); };
          request.onerror = function () { resolve(null); };
        } catch (error) {
          resolve(null);
        }
      });
    }).catch(function () { return null; });
  }

  function renderSampleHistory(entries) {
    state.history = entries || [];
    if (els.sampleHistoryBadge) els.sampleHistoryBadge.textContent = state.history.length + '/' + SAMPLE_HISTORY_LIMIT;
    if (!els.sampleHistoryList) return;
    els.sampleHistoryList.textContent = '';
    if (els.sampleHistoryEmpty) els.sampleHistoryEmpty.hidden = state.history.length > 0;
    state.history.forEach(function (entry) {
      const item = document.createElement('li');
      item.className = 'sample-history-item';
      const load = document.createElement('button');
      load.type = 'button';
      load.className = 'sample-history-load';
      load.setAttribute('data-history-id', entry.id);
      load.setAttribute('aria-label', '载入历史样本 ' + entry.name);
      const name = document.createElement('span');
      name.className = 'sample-history-name';
      name.textContent = entry.name;
      const meta = document.createElement('span');
      meta.className = 'sample-history-meta';
      meta.textContent = formatBytes(entry.size);
      load.appendChild(name);
      load.appendChild(meta);
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'sample-history-delete';
      remove.setAttribute('data-history-id', entry.id);
      remove.setAttribute('aria-label', '删除历史样本 ' + entry.name);
      remove.title = '从历史记录中删除';
      remove.textContent = '×';
      item.appendChild(load);
      item.appendChild(remove);
      els.sampleHistoryList.appendChild(item);
    });
  }

  function refreshSampleHistory() {
    return listSampleHistory().then(function (entries) {
      renderSampleHistory(entries);
      return entries;
    });
  }

  function applyStorageAvailability() {
    if ('indexedDB' in window) return;
    if (els.sampleHistoryEmpty) {
      els.sampleHistoryEmpty.textContent = '当前浏览器不支持 IndexedDB，样本历史不可用；仍可直接上传音频分析。';
      els.sampleHistoryEmpty.hidden = false;
    }
    if (els.sampleHistoryBadge) els.sampleHistoryBadge.textContent = '不可用';
  }

  function loadHistorySample(id) {
    if (state.busy) {
      setStatus('正在分析中，请稍候再载入历史样本…');
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    return getSampleHistory(id).then(function (entry) {
      if (!entry || !entry.blob) {
        showError('历史样本已不存在，可能已被浏览器清理。');
        return refreshSampleHistory();
      }
      const file = new File([entry.blob], entry.name || 'history.wav', { type: entry.type || 'audio/wav' });
      return handleFile(file, { skipHistory: true });
    });
  }

  function removeHistorySample(id) {
    return deleteSampleHistory(id).then(function (ok) {
      return refreshSampleHistory().then(function () {
        if (ok) showToast('已从历史记录删除');
        return ok;
      });
    });
  }

  function handleFile(file, options) {
    const opts = options || {};
    if (!file) return Promise.resolve({ ok: false, message: 'empty' });
    if (state.busy) {
      setStatus('正在分析中，请稍候再选择新文件…');
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    const validation = validateFile(file);
    if (!validation.ok) {
      // 失败上传不得让上一次成功结果继续"冒充"当前状态（t14 F2）：清空六张
      // 统计卡、波形、TAB/指板与播放/导出按钮，并回到空态引导。
      state.file = null;
      state.peaks = null;
      state.duration = 0;
      resetResults();
      drawWaveform();
      if (els.fileRow) els.fileRow.hidden = true;
      if (els.btnTranscribe) els.btnTranscribe.disabled = true;
      showError(validation.message);
      setStatus(validation.message);
      return Promise.resolve({ ok: false, message: validation.message });
    }
    hideError();
    state.file = file;
    state.peaks = null;
    state.duration = 0;
    if (!opts.skipHistory) {
      saveSampleHistory(file).then(function (saved) {
        if (saved) refreshSampleHistory();
      });
    }
    resetResults();
    drawWaveform();
    if (els.fileRow) els.fileRow.hidden = false;
    if (els.fileName) {
      els.fileName.textContent = file.name;
      els.fileName.title = file.name;
    }
    if (els.fileDetail) els.fileDetail.textContent = formatBytes(file.size) + ' · 正在读取…';
    if (els.btnTranscribe) els.btnTranscribe.disabled = false;
    setStatus('正在读取音频…');
    return loadAudioMetadata(file).then(function (duration) {
      state.duration = duration;
      if (els.fileDetail) {
        els.fileDetail.textContent = formatBytes(file.size) + (duration > 0 ? ' · ' + formatTime(duration) : '');
      }
      if (els.timeTotal) els.timeTotal.textContent = formatTime(duration);
      if (els.waveBadge) els.waveBadge.textContent = duration > 0 ? formatTime(duration) : '—';
      if (els.playhead) els.playhead.hidden = !duration;
      decodeWaveform(file);
      return requestTranscribe({ reason: 'load' });
    });
  }

  function loadDemo() {
    if (state.busy) {
      setStatus('正在分析中，请稍候再载入示例…');
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    if (state.recordSession) {
      setStatus('正在录音，请先停止录音后再载入示例…');
      return Promise.resolve({ ok: false, message: 'recording' });
    }
    setStatus('正在载入示例音频…');
    const instrument = parseMode(state.mode) || (els.instrument ? els.instrument.value : 'electric');
    const demoUrls = DEMO_URLS_BY_INSTRUMENT[instrument] || DEMO_URLS;
    const demoName = instrument === 'acoustic' ? 'demo_acoustic.wav' : 'demo_riff.wav';
    let index = 0;
    function attempt() {
      const url = demoUrls[index];
      return fetch(url, { cache: 'no-store' }).then(function (response) {
        if (!response.ok) {
          index += 1;
          if (index < demoUrls.length) return attempt();
          const tried = demoUrls.join(' 与 ');
          const message = '示例音频不可用（已尝试 ' + tried + '，最后返回 ' + response.status +
            '）。可运行 guitar-tab\\py.cmd -m backend.benchmark --demo 生成 assets/demo_riff.wav 后重试，或直接选择本地音频。';
          showError(message);
          setStatus('示例音频缺失');
          return { ok: false, message: message };
        }
        return response.blob().then(function (blob) {
          const file = new File([blob], demoName, { type: blob.type || 'audio/wav' });
          return handleFile(file, { skipHistory: true });
        });
      });
    }
    return attempt().catch(function (error) {
      const message = '无法载入示例音频：' + ((error && error.message) || '网络错误');
      showError(message);
      setStatus('示例音频加载失败');
      return { ok: false, message: message };
    });
  }

  /* ------------------------------------------------------------------ 录音 */

  const RECORD_MIME_CANDIDATES = [
    'audio/webm;codecs=opus',
    'audio/webm',
    'audio/mp4;codecs=mp4a.40.2',
    'audio/mp4',
    'audio/ogg;codecs=opus',
  ];
  const RECORD_MAX_SECONDS = 300;

  function recordSupportError() {
    if (window.isSecureContext === false) {
      return '当前页面不是安全上下文（HTTPS 或 localhost），浏览器禁止使用麦克风：请用手机系统录音机录好后上传，或在本机用 localhost 打开页面录音。';
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
      return '当前浏览器不支持麦克风录音：请改用系统录音机录好后上传。';
    }
    if (typeof window.MediaRecorder !== 'function') {
      return '当前浏览器不支持 MediaRecorder 录音：请改用系统录音机录好后上传。';
    }
    return '';
  }

  function pickRecordMime() {
    if (typeof window.MediaRecorder.isTypeSupported !== 'function') return '';
    for (let index = 0; index < RECORD_MIME_CANDIDATES.length; index += 1) {
      if (window.MediaRecorder.isTypeSupported(RECORD_MIME_CANDIDATES[index])) {
        return RECORD_MIME_CANDIDATES[index];
      }
    }
    return '';
  }

  function recordExtension(mime) {
    return /mp4|m4a|aac/i.test(String(mime || '')) ? 'm4a' : 'webm';
  }

  function setRecordStatus(message) {
    if (!els.recordStatus) return;
    if (!message) {
      els.recordStatus.textContent = '';
      els.recordStatus.hidden = true;
      return;
    }
    els.recordStatus.textContent = message;
    els.recordStatus.hidden = false;
  }

  function setRecordingUi(active) {
    if (!els.btnRecord) return;
    els.btnRecord.textContent = active ? '■ 停止录音' : '● 录音';
    els.btnRecord.setAttribute('aria-pressed', active ? 'true' : 'false');
    els.btnRecord.classList.toggle('is-recording', active);
  }

  function stopRecordTracks(session) {
    if (!session || !session.stream) return;
    try {
      session.stream.getTracks().forEach(function (track) { track.stop(); });
    } catch (error) {
      /* 忽略：轨道可能已停止 */
    }
  }

  function finishRecording() {
    const session = state.recordSession;
    state.recordSession = null;
    setRecordingUi(false);
    if (state.recordTimer) {
      clearInterval(state.recordTimer);
      state.recordTimer = 0;
    }
    stopRecordTracks(session);
    setRecordStatus('');
    if (!session) return Promise.resolve({ ok: false, message: 'no-recording' });
    const type = session.mime || (session.chunks.length ? session.chunks[0].type : '') || 'audio/webm';
    const blob = new Blob(session.chunks, { type: type });
    if (!blob.size) {
      const message = '录音为空：没有采集到音频数据，请检查麦克风后重试。';
      showError(message);
      setStatus('录音失败');
      return Promise.resolve({ ok: false, message: message });
    }
    const seconds = Math.max(0, (Date.now() - session.startedAt) / 1000);
    const file = new File([blob], '录音_' + formatDateStamp(new Date()) + '.' + recordExtension(type), { type: blob.type });
    setRecordStatus('录音完成（' + formatTime(seconds) + '），正在分析…');
    return handleFile(file).then(function (result) {
      setRecordStatus('');
      return result;
    }).catch(function (error) {
      setRecordStatus('');
      throw error;
    });
  }

  function stopRecording() {
    const session = state.recordSession;
    if (!session) return Promise.resolve({ ok: false, message: 'not-recording' });
    if (session.recorder && session.recorder.state !== 'inactive') {
      try {
        session.recorder.stop();
      } catch (error) {
        finishRecording();
      }
      return Promise.resolve({ ok: true });
    }
    return finishRecording();
  }

  function handleRecordError(error) {
    const name = error && error.name;
    let message = '无法开始录音：' + ((error && error.message) || '未知错误');
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      message = '麦克风权限被拒绝：请在浏览器地址栏的权限设置中允许本站使用麦克风后重试。';
    } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      message = '未找到可用麦克风：请连接麦克风，或改用手机系统录音后上传。';
    } else if (name === 'NotReadableError' || name === 'TrackStartError') {
      message = '麦克风被占用或不可读：请关闭其他占用麦克风的程序后重试。';
    } else if (name === 'OverconstrainedError') {
      message = '麦克风不支持所需音频参数：请改用系统录音后上传。';
    }
    const session = state.recordSession;
    state.recordSession = null;
    if (state.recordTimer) {
      clearInterval(state.recordTimer);
      state.recordTimer = 0;
    }
    stopRecordTracks(session);
    setRecordingUi(false);
    setRecordStatus('');
    showError(message);
    setStatus('录音失败');
  }

  function requestMicrophone() {
    const media = navigator.mediaDevices;
    const preferred = {
      audio: { channelCount: 1, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
    };
    return media.getUserMedia(preferred).catch(function (error) {
      const name = error && error.name;
      // 约束过严或设备不支持时退回最简 {audio:true}，避免部分手机/WebView 直接无法录音。
      if (name === 'OverconstrainedError' || name === 'NotSupportedError' || name === 'TypeError') {
        return media.getUserMedia({ audio: true });
      }
      throw error;
    });
  }

  function createMediaRecorder(stream, mime) {
    if (mime) {
      try {
        return new MediaRecorder(stream, { mimeType: mime });
      } catch (error) {
        // 某些 WebView 声明支持该 MIME，但构造器会拒绝：退回浏览器默认编码。
      }
    }
    return new MediaRecorder(stream);
  }

  function startRecording() {
    if (state.recordSession) {
      stopRecording();
      return;
    }
    if (state.busy) {
      setStatus('正在分析中，请稍候再录音…');
      return;
    }
    const unsupported = recordSupportError();
    if (unsupported) {
      setRecordStatus(unsupported);
      showError(unsupported);
      setStatus('无法录音');
      return;
    }
    setStatus('正在请求麦克风权限…');
    setRecordStatus('正在请求麦克风权限…');
    requestMicrophone().then(function (stream) {
      const mime = pickRecordMime();
      let recorder = null;
      try {
        recorder = createMediaRecorder(stream, mime);
      } catch (error) {
        stopRecordTracks({ stream: stream });
        handleRecordError(error);
        return;
      }
      const session = {
        recorder: recorder,
        stream: stream,
        chunks: [],
        startedAt: Date.now(),
        mime: recorder.mimeType || mime || '',
      };
      state.recordSession = session;
      recorder.addEventListener('dataavailable', function (event) {
        if (event.data && event.data.size) session.chunks.push(event.data);
      });
      recorder.addEventListener('stop', function () { finishRecording(); });
      recorder.addEventListener('error', function (event) { handleRecordError(event.error || event); });
      recorder.start(250);
      setRecordingUi(true);
      setStatus('录音中…再次点击「停止录音」结束并自动分析');
      state.recordTimer = window.setInterval(function () {
        const seconds = (Date.now() - session.startedAt) / 1000;
        if (seconds >= RECORD_MAX_SECONDS) {
          setRecordStatus('已达到 5 分钟上限，正在停止并分析…');
          stopRecording();
          return;
        }
        setRecordStatus('录音中 ' + formatTime(seconds) + ' · 再次点击停止（最长 5 分钟）');
        if (els.btnRecord) els.btnRecord.textContent = '■ 停止 ' + formatTime(seconds);
      }, 250);
    }).catch(handleRecordError);
  }

  /* --------------------------------------------------------------- 健康检查 */

  function refreshHealth() {
    if (OFFLINE_MODE) {
      const applyOffline = function (runtime) {
        const pyodide = runtime && runtime.pyodide ? runtime.pyodide : '0.28.2';
        const python = runtime && runtime.python ? runtime.python : '';
        const numpy = runtime && runtime.numpy ? runtime.numpy : '2.2.5';
        const sampleRate = runtime && runtime.sr ? runtime.sr : 22050;
        state.health = {
          ok: true,
          offline: true,
          version: VERSION,
          sample_rate: sampleRate,
          python: python,
          pyodide: pyodide,
          numpy: numpy,
          engine: { name: 'numpy（离线）' },
        };
        if (els.healthDot) els.healthDot.className = 'health-dot is-ok';
        if (els.healthText) {
          els.healthText.textContent = runtime
            ? '离线引擎已就绪 · 本机运行'
            : '离线引擎 · 本机运行 · 无需电脑';
        }
        if (els.health) {
          els.health.title = 'Pyodide ' + pyodide + (python ? ' · Python ' + python : '') +
            ' · numpy ' + numpy + ' · ' + sampleRate + ' Hz · 全部计算在本机完成';
        }
        renderEnvironment();
        return state.health;
      };
      const offlineEngine = window.GTSOffline;
      if (offlineEngine && typeof offlineEngine.runtime === 'function') {
        return offlineEngine.runtime().then(applyOffline).catch(function () {
          return applyOffline(null);
        });
      }
      return Promise.resolve(applyOffline(null));
    }
    if (document.hidden) return Promise.resolve(state.health);
    let timer = 0;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    const fetchOptions = { cache: 'no-store' };
    if (controller) {
      fetchOptions.signal = controller.signal;
      timer = window.setTimeout(function () { controller.abort(); }, 4000);
    }
    return fetch(API_HEALTH, fetchOptions).then(function (response) {
      clearTimeout(timer);
      return response.json().then(function (data) {
        if (!response.ok || !data || data.ok !== true) throw new Error('HTTP ' + response.status);
        state.health = data;
        if (els.healthDot) els.healthDot.className = 'health-dot is-ok';
        if (els.healthText) {
          const engine = data.engine && data.engine.name ? data.engine.name : 'numpy';
          els.healthText.textContent = '后端已连接 · ' + (data.ffmpeg_ok ? 'ffmpeg ' + (data.ffmpeg || '') : 'ffmpeg 不可用') +
            ' · 引擎 ' + engine;
        }
        if (els.health) {
          els.health.title = 'Python ' + (data.python || '—') + ' · numpy ' + (data.numpy || '—') +
            ' · 采样率 ' + (data.sample_rate || '—') + ' Hz' +
            (data.platform && data.platform.system ? ' · ' + data.platform.system : '');
        }
        return data;
      });
    }).catch(function () {
      clearTimeout(timer);
      state.health = null;
      if (els.healthDot) els.healthDot.className = 'health-dot is-bad';
      if (els.healthText) {
        els.healthText.textContent = '后端未连接（请运行 guitar-tab\\start.cmd，macOS/Linux 用 start.sh）';
      }
      return null;
    });
  }

  /* ------------------------------------------------------------------ 事件 */

  function bindEvents() {
    if (els.fileInput) {
      els.fileInput.addEventListener('change', function () {
        const files = els.fileInput.files;
        const file = files && files[0];
        els.fileInput.value = '';
        if (file) handleFile(file);
      });
    }
    if (els.dropZone) {
      els.dropZone.addEventListener('click', function (event) {
        // file-input 自身（或其后代）触发的 click 会冒泡到这里；若再次转发会
        // 让文件选择框被打开两次（键盘 Space/Enter 场景，t14 F1 回归）。
        if (els.fileInput && (event.target === els.fileInput || els.fileInput.contains(event.target))) {
          return;
        }
        if (els.fileInput) els.fileInput.click();
      });
      els.dropZone.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          if (els.fileInput) els.fileInput.click();
          // 拖放区的空格只打开文件选择，不再冒泡到全局播放快捷键（t14 F1）。
          event.stopPropagation();
        }
      });
      els.dropZone.addEventListener('dragenter', function (event) {
        event.preventDefault();
        els.dropZone.classList.add('is-over');
      });
      els.dropZone.addEventListener('dragover', function (event) {
        event.preventDefault();
        els.dropZone.classList.add('is-over');
      });
      els.dropZone.addEventListener('dragleave', function () {
        els.dropZone.classList.remove('is-over');
      });
      els.dropZone.addEventListener('drop', function (event) {
        event.preventDefault();
        els.dropZone.classList.remove('is-over');
        const files = event.dataTransfer && event.dataTransfer.files;
        const file = files && files[0];
        if (file) handleFile(file);
      });
    }
    document.addEventListener('dragover', function (event) { event.preventDefault(); });
    document.addEventListener('drop', function (event) { event.preventDefault(); });
    if (els.btnSample) els.btnSample.addEventListener('click', function () { loadDemo(); });
    if (els.btnModeElectric) els.btnModeElectric.addEventListener('click', function () { setMode('electric'); });
    if (els.btnModeAcoustic) els.btnModeAcoustic.addEventListener('click', function () { setMode('acoustic'); });
    if (els.sampleHistoryList) {
      els.sampleHistoryList.addEventListener('click', function (event) {
        const target = event.target && event.target.closest ? event.target.closest('button[data-history-id]') : null;
        if (!target) return;
        const id = target.getAttribute('data-history-id');
        if (target.classList.contains('sample-history-delete')) removeHistorySample(id);
        else loadHistorySample(id);
      });
    }
    if (els.btnRecord) els.btnRecord.addEventListener('click', function () { startRecording(); });
    if (els.btnTranscribe) els.btnTranscribe.addEventListener('click', function () {
      requestTranscribe({ reason: 'button' });
    });
    if (els.btnJumpResults) {
      els.btnJumpResults.addEventListener('click', function () {
        const target = els.results || els.tabScroll;
        if (target && typeof target.scrollIntoView === 'function') {
          target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    }
    ['instrument', 'tuning', 'capo', 'quantize'].forEach(function (id) {
      if (els[id]) els[id].addEventListener('change', function () {
        if (id === 'instrument') {
          setMode(els.instrument.value, { syncInstrument: false, reanalyze: false, persist: true });
        }
        if (id === 'instrument' && state.file) {
          requestTranscribe({ reason: 'mode' });
          return;
        }
        scheduleReanalyze(340);
      });
    });
    if (els.bpm) {
      els.bpm.addEventListener('input', function () { scheduleReanalyze(500); });
      els.bpm.addEventListener('change', function () { scheduleReanalyze(340); });
    }
    if (els.btnPlay) els.btnPlay.addEventListener('click', togglePlay);
    if (els.seek) {
      els.seek.addEventListener('input', function () { seekTo(Number(els.seek.value)); });
    }
    if (els.waveWrap) {
      els.waveWrap.addEventListener('click', function (event) {
        if (!state.duration) return;
        const rect = els.waveform.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
        seekTo(ratio * state.duration);
      });
    }
    if (els.audio) {
      els.audio.addEventListener('play', function () {
        if (els.playState) els.playState.textContent = '播放中';
        updatePlayButton();
        startFrame();
      });
      els.audio.addEventListener('pause', function () {
        if (els.playState) els.playState.textContent = els.audio.ended ? '已结束' : '已暂停';
        updatePlayButton();
        stopFrame();
        updateSyncOnce();
      });
      els.audio.addEventListener('ended', function () {
        if (els.playState) els.playState.textContent = '已结束';
        updatePlayButton();
        stopFrame();
        updateSyncOnce();
      });
      els.audio.addEventListener('timeupdate', function () {
        if (els.audio.paused) updateSyncOnce();
      });
    }
    if (els.btnCopy) els.btnCopy.addEventListener('click', function () { copyTabText(); });
    if (els.btnExportTxt) els.btnExportTxt.addEventListener('click', exportTxt);
    if (els.btnExportJson) els.btnExportJson.addEventListener('click', exportJson);
    if (els.btnExportPdf) els.btnExportPdf.addEventListener('click', function () { exportTabPdf(); });
    if (els.btnExportEffectsPdf) els.btnExportEffectsPdf.addEventListener('click', function () { exportEffectsPdf(); });
    if (els.btnErrorClose) els.btnErrorClose.addEventListener('click', hideError);
    window.addEventListener('resize', debounce(drawWaveform, 150));
    window.addEventListener('resize', updateJumpResultsButton);
    window.addEventListener('scroll', updateJumpResultsButton, { passive: true });
    window.addEventListener('online', function () {
      renderEnvironment();
      refreshHealth();
    });
    window.addEventListener('offline', function () {
      renderEnvironment();
    });
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) return;
      renderEnvironment();
      refreshHealth();
    });
    document.addEventListener('keydown', function (event) {
      if (event.code !== 'Space' && event.key !== ' ' && event.key !== 'Spacebar') return;
      if (event.defaultPrevented) return;
      if (!state.result || !state.fileUrl) return;
      // 焦点在按钮/链接/输入框/拖放区时把空格留给控件本身（t14 F1）。
      if (isInteractiveTarget(event.target)) return;
      event.preventDefault();
      togglePlay();
    });
  }

  function fillCapoOptions() {
    if (!els.capo) return;
    els.capo.textContent = '';
    for (let capo = 0; capo <= CAPO_MAX; capo += 1) {
      const option = document.createElement('option');
      option.value = String(capo);
      option.textContent = capo === 0 ? '0 品（无）' : String(capo) + ' 品';
      els.capo.appendChild(option);
    }
    els.capo.value = '0';
  }

  /* ------------------------------------------------------------ 测试辅助 API */

  function snapshot() {
    const parsed = readParams();
    return {
      version: VERSION,
      ready: !!state.result,
      busy: state.busy,
      file: state.file ? { name: state.file.name, size: state.file.size } : null,
      duration: state.duration,
      status: els.status ? els.status.textContent : '',
      error: state.lastError,
      params: parsed.ok ? parsed.params : null,
      health: state.health,
      result: state.result,
      activeIndex: state.activeIndex,
      playing: els.audio ? !els.audio.paused : false,
      noteRows: state.noteRows.length,
      tabCells: state.tabCells.size,
      environment: state.environment,
      mode: state.mode,
      downloads: state.downloads.map(function (item) {
        return {
          filename: item.filename,
          mime: item.mime || '',
          length: typeof item.text === 'string' ? item.text.length : (item.bytes || 0),
        };
      }),
    };
  }

  function exposeTestApi() {
    window.GTS = {
      version: VERSION,
      offlineMode: OFFLINE_MODE,
      state: state,
      loadFile: function (file) { return handleFile(file); },
      loadDemo: function () { return loadDemo(); },
      transcribe: function () { return requestTranscribe({ reason: 'gts' }); },
      setParams: function (params) {
        const input = params || {};
        if (input.mode != null) {
          setMode(String(input.mode), { syncInstrument: true, reanalyze: false, persist: true });
        } else if (input.instrument != null && els.instrument) {
          els.instrument.value = String(input.instrument);
          setMode(String(input.instrument), { syncInstrument: false, reanalyze: false, persist: true });
        }
        if (input.tuning != null && els.tuning) els.tuning.value = String(input.tuning);
        if (input.capo != null && els.capo) els.capo.value = String(input.capo);
        if (input.quantize != null && els.quantize) els.quantize.value = String(input.quantize);
        if (els.bpm) {
          if (input.bpm === null || input.bpm === '') els.bpm.value = '';
          else if (input.bpm != null) els.bpm.value = String(input.bpm);
        }
        return readParams();
      },
      seekTo: seekTo,
      play: function () {
        if (!state.result || !state.fileUrl) return Promise.resolve(false);
        return els.audio.play().then(function () { return true; }).catch(function () { return false; });
      },
      pause: function () { if (els.audio) els.audio.pause(); },
      isPlaying: function () { return els.audio ? !els.audio.paused : false; },
      activeIndex: function () { return state.activeIndex; },
      updateSync: function () { return updateSyncOnce(); },
      snapshot: snapshot,
      exportTexts: function () {
        return {
          txt: buildExportText(state.result),
          json: state.result ? JSON.stringify(state.result, null, 2) : '',
        };
      },
      triggerExport: function (format) {
        if (format === 'json') return exportJson();
        if (format === 'pdf' || format === 'tab-pdf') return exportTabPdf();
        if (format === 'effects-pdf') return exportEffectsPdf();
        return exportTxt();
      },
      mode: function () { return state.mode; },
      setMode: function (mode) { return setMode(mode, { syncInstrument: true, reanalyze: false, persist: true }); },
      exportPdf: exportPdf,
      exportTabPdf: exportTabPdf,
      exportEffectsPdf: exportEffectsPdf,
      downloads: function () { return state.downloads.slice(); },
      clearDownloads: function () { state.downloads = []; },
      copy: copyTabText,
      hideError: hideError,
      refreshHealth: refreshHealth,
      environment: function () { return state.environment || detectEnvironment(); },
      renderEnvironment: renderEnvironment,
      history: function () {
        return state.history.map(function (item) {
          return { id: item.id, name: item.name, size: item.size, savedAt: item.savedAt };
        });
      },
      refreshHistory: refreshSampleHistory,
      loadHistorySample: loadHistorySample,
      removeHistorySample: removeHistorySample,
    };
  }

  /* ------------------------------------------------------------------ 启动 */

  function init() {
    els = {
      app: $('app'),
      health: $('health'),
      healthDot: $('health-dot'),
      healthText: $('health-text'),
      errorBar: $('error-bar'),
      errorText: $('error-text'),
      btnErrorClose: $('btn-error-close'),
      dropZone: $('drop-zone'),
      fileInput: $('file-input'),
      fileRow: $('file-row'),
      fileName: $('file-name'),
      fileDetail: $('file-detail'),
      btnSample: $('btn-sample'),
      btnRecord: $('btn-record'),
      recordStatus: $('record-status'),
      envLine: $('env-line'),
      sampleHistory: $('sample-history'),
      sampleHistoryBadge: $('sample-history-badge'),
      sampleHistoryList: $('sample-history-list'),
      sampleHistoryEmpty: $('sample-history-empty'),
      btnTranscribe: $('btn-transcribe'),
      uploadHint: $('upload-hint'),
      instrument: $('instrument'),
      tuning: $('tuning'),
      capo: $('capo'),
      quantize: $('quantize'),
      bpm: $('bpm'),
      progress: $('progress'),
      status: $('status'),
      elapsed: $('elapsed'),
      loading: $('loading'),
      loadingText: $('loading-text'),
      metaLine: $('meta-line'),
      btnPlay: $('btn-play'),
      playIcon: $('play-icon'),
      playState: $('play-state'),
      seek: $('seek'),
      timeNow: $('time-now'),
      timeTotal: $('time-total'),
      audio: $('audio'),
      noteList: $('note-list'),
      noteEmpty: $('note-empty'),
      noteCountBadge: $('note-count-badge'),
      statNotes: $('stat-notes'),
      statMeasures: $('stat-measures'),
      statDuration: $('stat-duration'),
      statBpm: $('stat-bpm'),
      statTuning: $('stat-tuning'),
      statCapo: $('stat-capo'),
      statInstrument: $('stat-instrument'),
      engineBadge: $('engine-badge'),
      engineNote: $('engine-note'),
      warningList: $('warning-list'),
      waveWrap: $('wave-wrap'),
      waveform: $('waveform'),
      playhead: $('playhead'),
      waveEmpty: $('wave-empty'),
      waveBadge: $('wave-badge'),
      results: $('results'),
      btnCopy: $('btn-copy'),
      btnExportTxt: $('btn-export-txt'),
      btnExportJson: $('btn-export-json'),
      btnExportPdf: $('btn-export-pdf'),
      btnExportEffectsPdf: $('btn-export-effects-pdf'),
      modeBar: $('mode-bar'),
      modeHint: $('mode-hint'),
      modeCurrent: $('mode-current'),
      modeCapabilities: $('mode-capabilities'),
      brandSub: $('brand-sub'),
      paramHint: $('param-hint'),
      chordsTitle: $('chords-title'),
      effectsTitle: $('effects-title'),
      btnModeElectric: $('btn-mode-electric'),
      btnModeAcoustic: $('btn-mode-acoustic'),
      cardUpload: $('card-upload'),
      cardPlayback: $('card-playback'),
      cardParams: $('card-params'),
      cardNotes: $('card-notes'),
      cardChords: $('card-chords'),
      cardEffects: $('card-effects'),
      cardWaveform: $('card-waveform'),
      tabAscii: $('tab-ascii'),
      tabScroll: $('tab-scroll'),
      emptyResult: $('empty-result'),
      emptyState: $('empty-state'),
      sampleTab: $('sample-tab'),
      fretboard: $('fretboard'),
      fretboardBadge: $('fretboard-badge'),
      paramBadge: $('param-badge'),
      formatBadge: $('format-badge'),
      btnJumpResults: $('btn-jump-results'),
      btnCollapseCards: $('btn-collapse-cards'),
      chordBadge: $('chord-badge'),
      chordKeyLine: $('chord-key-line'),
      chordTimeline: $('chord-timeline'),
      chordGrid: $('chord-grid'),
      chordEmpty: $('chord-empty'),
      effectsBadge: $('effects-badge'),
      effectsSummary: $('effects-summary'),
      effectsChain: $('effects-chain'),
      effectsList: $('effects-list'),
      effectsWarnings: $('effects-warnings'),
      effectsEmpty: $('effects-empty'),
      toast: $('toast'),
    };
    fillCapoOptions();
    setMode(initialMode(), { syncInstrument: true, reanalyze: false, persist: false });
    persistMode(state.mode);
    if (state.modeWarning) {
      showError(state.modeWarning);
      setStatus(state.modeWarning);
    }
    bindEvents();
    initCollapsibleCards();
    refreshSampleHistory();
    renderEnvironment();
    applyStorageAvailability();
    renderFretboard(null);
    drawWaveform();
    refreshHealth();
    if (OFFLINE_MODE) {
      loadOfflineEngine().then(function (engine) {
        refreshHealth();
        if (engine && typeof engine.preload === 'function') {
          return engine.preload().then(function () { refreshHealth(); });
        }
        return null;
      }).catch(function (error) {
        const message = '离线引擎加载失败：' + ((error && error.message) || '未知错误');
        if (els.healthDot) els.healthDot.className = 'health-dot is-bad';
        if (els.healthText) els.healthText.textContent = '离线引擎未就绪';
        if (els.health) els.health.title = message;
        if (els.uploadHint) els.uploadHint.textContent = '离线引擎未加载：' + message;
      });
    } else {
      window.setInterval(refreshHealth, 15000);
    }
    if (isDebugMode()) exposeTestApi();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
