/* GuitarTab Studio 前端逻辑：原生 JavaScript，无构建步骤、无第三方依赖、无外部请求。 */
'use strict';

(function () {
  const API_TRANSCRIBE = '/api/transcribe';
  const API_HEALTH = '/api/health';
  const API_IMPORT_URL = '/api/import/url';
  const API_AUDIO_INFO = '/api/audio/info';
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
  const ALLOWED_EXTENSIONS = [
    'wav', 'mp3', 'flac', 'm4a', 'ogg', 'webm',
    'opus', 'oga', 'aac', 'wma', 'aiff', 'aif', 'amr', '3gp', 'mp4', 'm4b', 'mkv', 'mp2', 'mpga', 'caf',
  ];
  const AUDIO_EXT_LABEL = 'wav / mp3 / flac / m4a / ogg / webm 等';
  const MIME_EXT = {
    'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/wave': 'wav',
    'audio/mpeg': 'mp3', 'audio/mp3': 'mp3',
    'audio/flac': 'flac', 'audio/x-flac': 'flac',
    'audio/mp4': 'm4a', 'audio/x-m4a': 'm4a',
    'audio/ogg': 'ogg', 'audio/opus': 'opus', 'audio/webm': 'webm', 'audio/aac': 'aac',
    'audio/x-ms-wma': 'wma', 'audio/aiff': 'aiff', 'audio/x-aiff': 'aiff',
    'audio/amr': 'amr', 'audio/3gpp': '3gp', 'audio/x-caf': 'caf',
    'video/webm': 'webm', 'video/mp4': 'mp4', 'video/quicktime': 'mov', 'video/x-matroska': 'mkv',
  };
  const EXT_MIME = {
    wav: 'audio/wav', mp3: 'audio/mpeg', flac: 'audio/flac', m4a: 'audio/mp4',
    ogg: 'audio/ogg', oga: 'audio/ogg', opus: 'audio/ogg', webm: 'audio/webm',
    aac: 'audio/aac', wma: 'audio/x-ms-wma', aiff: 'audio/aiff', aif: 'audio/aiff',
    amr: 'audio/amr', '3gp': 'audio/3gpp', mp4: 'audio/mp4', m4b: 'audio/mp4',
    mkv: 'video/x-matroska', mp2: 'audio/mpeg', mpga: 'audio/mpeg', caf: 'audio/x-caf',
  };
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
  const VERSION = '1.1.0';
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
  const SAMPLE_DB_VERSION = 2;
  const SAMPLE_STORE_NAME = 'samples';
  const SAMPLE_CACHE_MAX_BYTES = 2 * 1024 * 1024;
  const TECH_META = {
    hammer_on: { label: '击弦', symbol: 'h', family: 'legato', color: '#3dd6b5' },
    pull_off: { label: '勾弦', symbol: 'p', family: 'legato', color: '#3dd6b5' },
    slide_up: { label: '上滑音', symbol: '/', family: 'slide', color: '#ffb45c' },
    slide_down: { label: '下滑音', symbol: '\\', family: 'slide', color: '#ffb45c' },
    bend: { label: '推弦', symbol: 'b', family: 'pitch', color: '#ff8577' },
    vibrato: { label: '揉弦', symbol: '~', family: 'pitch', color: '#b993ff' },
    palm_mute: { label: '闷音', symbol: 'PM', family: 'articulation', color: '#9fb0c3' },
  };
  const TECH_FILTER_ITEMS = [
    { key: 'all', label: '全部' },
    { key: 'slide', label: '滑音' },
    { key: 'hammer_on', label: '击弦' },
    { key: 'pull_off', label: '勾弦' },
    { key: 'bend', label: '推弦' },
    { key: 'vibrato', label: '揉弦' },
    { key: 'palm_mute', label: '闷音' },
  ];
  const FINGER_LABELS = { 0: '空弦', 1: '食指', 2: '中指', 3: '无名指', 4: '小指' };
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
    selectedIndex: -1,
    hoverIndex: -1,
    techniqueFilter: 'all',
    tabViewMode: 'refined',
    loopRange: null,
    techniques: null,
    eventByIndex: new Map(),
    transitionByTo: new Map(),
    transitionByFrom: new Map(),
    positionsByFret: new Map(),
    tabCellToIndices: new Map(),
    lastFretClickKey: '',
    lastFretClickPos: 0,
    activeEls: [],
    highlightEls: [],
    filterEls: [],
    tabCells: new Map(),
    tabGrid: null,
    noteRows: [],
    fretCells: new Map(),
    downloads: [],
    paramTimer: 0,
    stepTimer: 0,
    toastTimer: 0,
    lastError: '',
    rafId: 0,
    recordSession: null,
    recordPending: false,
    recordCancelRequested: false,
    recordTimer: 0,
    history: [],
    environment: null,
    mode: 'electric',
    modeWarning: '',
    importing: false,
  };

  let els = {};
  let nativeShareTimer = 0;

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
      const micHint = hasNativeAndroidRecorder()
        ? '支持内置麦克风录音（直出 WAV）'
        : (env.recording ? '支持麦克风录音' : '可从系统录音机选择文件');
      els.uploadHint.textContent = '离线版：全部分析在本机完成，无需电脑；支持 ' + AUDIO_EXT_LABEL + '，可从其他应用分享音频，或导入音频直链；' + micHint + '。切换模式会清空旧结果并按当前模式重算。';
    } else if (window.isSecureContext === false && !env.localHost) {
      els.uploadHint.textContent = '手机访问提示：当前通过局域网 http 打开，浏览器会禁用麦克风；请用手机系统录音机录好后上传，或在本机用 localhost 打开页面录音。';
    } else {
      els.uploadHint.innerHTML = formatKeepWords(MODE_UPLOAD_HINT[state.mode] || MODE_UPLOAD_HINT.electric);
    }
  }

  function updateImportHint(env) {
    if (!els.importStatus || state.importing) return;
    const mode = (env && env.mode) || (OFFLINE_MODE ? 'offline' : 'server');
    if (mode === 'offline') {
      els.importStatus.textContent = '离线版：支持音频直链（http/https）；也可以把音频文件或链接从其他应用分享到本应用。音乐平台页面链接请在电脑端解析并导出音频后导入。';
    } else if (state.health && state.health.ytdlp) {
      els.importStatus.textContent = '支持音频直链；已检测到 yt-dlp，可解析音乐平台与聊天分享页面链接。也可以把音频文件分享到本应用。';
    } else {
      els.importStatus.textContent = '支持音频直链（http/https）；安装 yt-dlp 后可解析音乐平台与分享页面链接。也可以把音频文件分享到本应用。';
    }
    els.importStatus.classList.remove('is-error');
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
    if (!state.importing) updateImportHint(env);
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
    const hasNotes = !!(on && state.result.tab && Array.isArray(state.result.tab.positions) && state.result.tab.positions.length);
    if (els.btnTabView) els.btnTabView.disabled = !tabReady;
    if (els.btnLoopPhrase) els.btnLoopPhrase.disabled = !hasNotes;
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
    if (els.btnRecord) els.btnRecord.disabled = state.busy && !state.recordSession && !state.recordPending;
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
    if (!state.busy) scheduleNativeShareCheck(150);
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
    const duration = state.duration || state.peaks.duration || 0;
    const techEvents = state.techniques && Array.isArray(state.techniques.events) ? state.techniques.events : [];
    const focusIndex = getFocusIndex();
    const linkedSet = getLinkedIndexSet(focusIndex);

    // 循环片段背景高亮
    if (duration > 0 && state.loopRange && state.loopRange.end > state.loopRange.start) {
      const lx1 = clamp(state.loopRange.start / duration, 0, 1) * width;
      const lx2 = clamp(state.loopRange.end / duration, 0, 1) * width;
      ctx.fillStyle = acoustic ? 'rgba(111, 191, 141, 0.14)' : 'rgba(87, 201, 255, 0.13)';
      ctx.fillRect(lx1, 0, Math.max(2, lx2 - lx1), height);
      ctx.fillStyle = acoustic ? 'rgba(111, 191, 141, 0.7)' : 'rgba(87, 201, 255, 0.72)';
      ctx.fillRect(lx1, 0, 2, height);
      ctx.fillRect(Math.max(0, lx2 - 2), 0, 2, height);
    }

    const step = width / peaks.length;
    const barWidth = Math.max(1, step * 0.72);
    ctx.fillStyle = acoustic ? 'rgba(125, 206, 160, 0.86)' : 'rgba(76, 194, 255, 0.82)';
    for (let i = 0; i < peaks.length; i += 1) {
      const amplitude = Math.max(0.6, peaks[i] * (height / 2 - 14));
      ctx.fillRect(i * step, mid - amplitude, barWidth, amplitude * 2);
    }

    // 底部音符区间 + 顶部技巧标记
    if (duration > 0 && techEvents.length) {
      const filterActive = state.techniqueFilter && state.techniqueFilter !== 'all';
      techEvents.forEach(function (ev) {
        if (!ev) return;
        const x1 = clamp(Number(ev.start) / duration, 0, 1) * width;
        const x2 = clamp((Number(ev.start) + Number(ev.duration)) / duration, 0, 1) * width;
        const spanW = Math.max(2, x2 - x1);
        const isFocus = ev.index === focusIndex;
        const isLinked = linkedSet.has(ev.index);
        const isMatch = filterActive && noteMatchesFilter(ev.index, state.techniqueFilter);
        if (isFocus) {
          ctx.fillStyle = acoustic ? 'rgba(125, 206, 160, 0.24)' : 'rgba(87, 201, 255, 0.24)';
          ctx.fillRect(x1, 0, spanW, height);
          ctx.fillStyle = acoustic ? '#7dcea0' : '#57c9ff';
          ctx.fillRect(x1, height - 6, spanW, 5);
        } else if (isLinked) {
          ctx.fillStyle = 'rgba(255, 180, 92, 0.16)';
          ctx.fillRect(x1, 0, spanW, height);
          ctx.fillStyle = '#ffb45c';
          ctx.fillRect(x1, height - 5, spanW, 4);
        } else if (isMatch) {
          ctx.fillStyle = 'rgba(87, 201, 255, 0.65)';
          ctx.fillRect(x1, height - 4, spanW, 3);
        } else {
          ctx.fillStyle = filterActive ? 'rgba(255, 255, 255, 0.08)' : 'rgba(142, 240, 192, 0.28)';
          ctx.fillRect(x1, height - 3, spanW, 2);
        }
        const primaryTech = Array.isArray(ev.techniques) && ev.techniques.length ? ev.techniques[0] : null;
        if (primaryTech && TECH_META[primaryTech.type]) {
          const dimMarker = filterActive && !isMatch;
          ctx.globalAlpha = dimMarker ? 0.25 : 0.95;
          ctx.fillStyle = TECH_META[primaryTech.type].color;
          ctx.fillRect(x1 - 1, 2, Math.max(4, Math.min(10, spanW)), 4);
          ctx.globalAlpha = 1;
        }
      });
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
        message: '不支持的文件类型：仅支持 ' + AUDIO_EXT_LABEL + '常见音频文件（收到「' + (name || '未命名') + '」）。',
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
    if (status === 415) return serverMessage || '请求格式不支持：请上传 ' + AUDIO_EXT_LABEL + '常见音频文件。';
    if (status >= 500) return '服务异常（HTTP ' + status + '）：' + (serverMessage || '请查看服务端日志后重试。');
    return serverMessage || '请求失败（HTTP ' + status + '）。';
  }

  function requestTranscribe(options) {
    const opts = options || {};
    if (state.recordSession || state.recordPending) {
      setStatus('正在录音，请先停止或取消录音后再分析…');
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
        if (state.recordSession || state.recordPending) {
          const message = '正在录音，请先停止或取消录音后再按' + MODE_LABELS[next] + '分析。';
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
    state.selectedIndex = -1;
    state.hoverIndex = -1;
    state.techniqueFilter = 'all';
    state.loopRange = null;
    state.techniques = null;
    state.eventByIndex = new Map();
    state.transitionByTo = new Map();
    state.transitionByFrom = new Map();
    state.positionsByFret = new Map();
    state.tabCellToIndices = new Map();
    state.lastFretClickKey = '';
    state.lastFretClickPos = 0;
    state.activeEls = [];
    state.highlightEls = [];
    state.filterEls = [];
    state.tabCells = new Map();
    state.tabGrid = null;
    state.noteRows = [];
    state.fretCells = new Map();
    if (els.btnJumpResults) els.btnJumpResults.hidden = true;
    updateJumpResultsButton();
    if (els.emptyState) els.emptyState.hidden = false;
    if (els.emptyResult) els.emptyResult.hidden = true;
    if (els.techniqueBar) { els.techniqueBar.textContent = ''; els.techniqueBar.hidden = true; }
    if (els.fingeringInspector) { els.fingeringInspector.textContent = ''; els.fingeringInspector.hidden = true; }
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
    if (els.btnTabView) {
      els.btnTabView.disabled = true;
      els.btnTabView.classList.toggle('is-active', state.tabViewMode === 'refined');
      els.btnTabView.setAttribute('aria-pressed', state.tabViewMode === 'refined' ? 'true' : 'false');
    }
    if (els.btnLoopPhrase) {
      els.btnLoopPhrase.disabled = true;
      els.btnLoopPhrase.classList.remove('is-active');
      els.btnLoopPhrase.setAttribute('aria-pressed', 'false');
      els.btnLoopPhrase.textContent = '循环片段';
    }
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

  function renderResult(payload, wallMs, options) {
    const opts = options || {};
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
    state.selectedIndex = -1;
    state.hoverIndex = -1;
    state.techniqueFilter = 'all';
    state.loopRange = null;
    state.activeEls = [];
    state.highlightEls = [];
    state.filterEls = [];
    state.tabCells = new Map();
    state.tabCellToIndices = new Map();
    state.positionsByFret = new Map();
    state.lastFretClickKey = '';
    state.lastFretClickPos = 0;
    state.noteRows = [];
    const meta = payload.meta || {};
    const notes = Array.isArray(payload.notes) ? payload.notes : [];
    const tab = payload.tab || {};
    const positions = Array.isArray(tab.positions) ? tab.positions : [];
    const measures = Array.isArray(tab.measures) ? tab.measures : [];
    normalizeTechniques(payload);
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
    renderTechniqueBar();
    renderNotes(notes, positions);
    renderTab(tab);
    renderFretboard(tab);
    renderChords(payload.analysis && payload.analysis.chords);
    renderEffects(payload.analysis && payload.analysis.effects);
    setResultActionsEnabled(true);
    updateTabViewButton();
    updateLoopButton();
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
      const techCount = countAllTechniques(state.techniques);
      setStatus('分析完成：' + notes.length + ' 个音符，' + measures.length + ' 个小节' +
        (techCount > 0 ? '，检出 ' + techCount + ' 处吉他技巧。' : '。'));
    }
    if (!opts.skipHistoryCache && state.file) {
      updateSampleHistoryAnalysis(state.file, payload, state.params).then(function (updated) {
        if (updated) refreshSampleHistory();
      });
    }
    syncHighlight();
    updateSyncOnce();
  }

  function deriveFallbackTechniques(tab) {
    const positions = tab && Array.isArray(tab.positions) ? tab.positions : [];
    if (!positions.length) {
      return {
        available: false,
        method: 'client-fallback',
        summary: '暂无可弹音符，无法生成指法与技巧视图。',
        counts: { hammer_on: 0, pull_off: 0, slide_up: 0, slide_down: 0, bend: 0, vibrato: 0, palm_mute: 0 },
        position_summary: { primary_hand_pos: null, primary_span: [], shift_count: 0, refined_count: 0, open_count: 0, min_fret: 0, max_fret: 0 },
        events: [],
        transitions: [],
        annotated_ascii: tab && Array.isArray(tab.ascii) ? tab.ascii.slice() : [],
        warnings: [],
      };
    }
    const maxAnchor = 21;
    function clampInt(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }
    function pickAnchor(startIdx, fallback) {
      const frets = [];
      for (let j = startIdx; j < Math.min(positions.length, startIdx + 4); j += 1) {
        const f = Number(positions[j].fret) || 0;
        if (f >= 1) frets.push(f);
      }
      if (!frets.length) return clampInt(fallback, 1, maxAnchor);
      const minF = Math.min.apply(null, frets);
      if (minF <= fallback && fallback <= minF + 3) return clampInt(minF, 1, maxAnchor);
      return clampInt(Math.min(fallback, minF), 1, maxAnchor);
    }
    const firstFretted = positions.find(function (p) { return Number(p.fret) >= 1; });
    let anchor = pickAnchor(0, firstFretted ? Number(firstFretted.fret) : 1);
    let shiftCount = 0;
    const anchorCounts = {};
    const transitions = [];
    const counts = { hammer_on: 0, pull_off: 0, slide_up: 0, slide_down: 0, bend: 0, vibrato: 0, palm_mute: 0 };
    const events = [];

    for (let i = 0; i < positions.length; i += 1) {
      const p = positions[i];
      const fret = Number(p.fret) || 0;
      const str = Number(p.string) || 1;
      let shift = false;
      let finger = 0;
      const noteTechs = [];

      if (i > 0) {
        const prev = positions[i - 1];
        const gap = Number(p.start) - (Number(prev.start) + Number(prev.duration));
        const delta = Number(p.midi) - Number(prev.midi);
        if (Number(prev.string) === str && gap >= -0.02 && gap <= 0.04 && Math.abs(delta) >= 1 && Math.abs(delta) <= 2) {
          const type = delta > 0 ? 'hammer_on' : 'pull_off';
          const meta = TECH_META[type];
          const tr = {
            from_index: i - 1,
            to_index: i,
            type: type,
            label: meta.label,
            symbol: meta.symbol,
            confidence: 0.48,
            reason: '紧凑同弦连奏（客户端基础推断）',
            semitones: Math.abs(delta),
            same_string: true,
            string: str,
            from_fret: Number(prev.fret) || 0,
            to_fret: fret,
            refined: false,
          };
          transitions.push(tr);
          counts[type] += 1;
          noteTechs.push({ type: type, label: meta.label, symbol: meta.symbol, confidence: 0.48, reason: tr.reason, from_index: i - 1 });
        }
      }

      if (fret === 0) {
        finger = 0;
      } else if (fret >= anchor && fret <= anchor + 3) {
        finger = fret - anchor + 1;
      } else if (fret === anchor + 4) {
        finger = 4;
      } else {
        const nextAnchor = pickAnchor(i, fret);
        if (nextAnchor !== anchor) { anchor = nextAnchor; shift = true; shiftCount += 1; }
        finger = clampInt(fret - anchor + 1, 1, 4);
      }
      if (fret >= 1) anchorCounts[anchor] = (anchorCounts[anchor] || 0) + 1;

      events.push({
        index: i,
        start: Number(p.start) || 0,
        duration: Number(p.duration) || 0,
        midi: Number(p.midi) || 0,
        string: str,
        fret: fret,
        base_string: str,
        base_fret: fret,
        refined: false,
        finger: finger,
        finger_label: FINGER_LABELS[finger] || '—',
        hand_pos: anchor,
        hand_span: [anchor, Math.min(24, anchor + 3)],
        shift: shift,
        confidence: Number(p.confidence) || 1,
        techniques: noteTechs,
      });
    }

    let primaryPos = null;
    let bestCount = -1;
    Object.keys(anchorCounts).forEach(function (key) {
      const n = Number(key);
      if (anchorCounts[key] > bestCount || (anchorCounts[key] === bestCount && n < primaryPos)) {
        bestCount = anchorCounts[key];
        primaryPos = n;
      }
    });
    const fretsAll = events.map(function (ev) { return ev.fret; });
    return {
      available: true,
      method: 'client-fallback',
      summary: primaryPos != null ? ('主把位 ' + primaryPos + '–' + Math.min(24, primaryPos + 3) + ' 品（客户端把位细化）。') : '已完成基础指法视图。',
      counts: counts,
      position_summary: {
        primary_hand_pos: primaryPos,
        primary_span: primaryPos != null ? [primaryPos, Math.min(24, primaryPos + 3)] : [],
        shift_count: shiftCount,
        refined_count: 0,
        open_count: events.filter(function (ev) { return ev.fret === 0; }).length,
        min_fret: fretsAll.length ? Math.min.apply(null, fretsAll) : 0,
        max_fret: fretsAll.length ? Math.max.apply(null, fretsAll) : 0,
      },
      events: events,
      transitions: transitions,
      annotated_ascii: tab && Array.isArray(tab.ascii) ? tab.ascii.slice() : [],
      warnings: ['旧结果未包含服务端技巧分析，已按当前指法生成基础把位与指号。'],
    };
  }

  function normalizeTechniques(payload) {
    const tab = (payload && payload.tab) || {};
    const raw = payload && payload.analysis && payload.analysis.techniques;
    const data = (raw && raw.available === true && Array.isArray(raw.events) && raw.events.length)
      ? raw
      : deriveFallbackTechniques(tab);
    state.techniques = data;
    state.eventByIndex = new Map();
    state.transitionByTo = new Map();
    state.transitionByFrom = new Map();
    state.positionsByFret = new Map();
    (Array.isArray(data.events) ? data.events : []).forEach(function (ev) {
      if (!ev || typeof ev.index !== 'number') return;
      state.eventByIndex.set(ev.index, ev);
      const fKey = ev.string + ':' + ev.fret;
      if (!state.positionsByFret.has(fKey)) state.positionsByFret.set(fKey, []);
      state.positionsByFret.get(fKey).push(ev.index);
    });
    (Array.isArray(data.transitions) ? data.transitions : []).forEach(function (tr) {
      if (!tr) return;
      if (typeof tr.to_index === 'number') state.transitionByTo.set(tr.to_index, tr);
      if (typeof tr.from_index === 'number') state.transitionByFrom.set(tr.from_index, tr);
    });
    return data;
  }

  function countAllTechniques(techData) {
    if (!techData || !techData.counts) return 0;
    return Object.keys(techData.counts).reduce(function (sum, k) {
      return sum + (Number(techData.counts[k]) || 0);
    }, 0);
  }

  function countFilterMatches(filterKey) {
    const techData = state.techniques;
    if (!techData || !Array.isArray(techData.events)) return 0;
    if (filterKey === 'all') return techData.events.length;
    const counts = techData.counts || {};
    if (filterKey === 'slide') return (Number(counts.slide_up) || 0) + (Number(counts.slide_down) || 0);
    return Number(counts[filterKey]) || 0;
  }

  function noteMatchesFilter(index, filterKey) {
    if (!filterKey || filterKey === 'all') return true;
    const ev = state.eventByIndex.get(index);
    if (!ev) return false;
    const techs = Array.isArray(ev.techniques) ? ev.techniques : [];
    return techs.some(function (t) {
      if (!t) return false;
      if (filterKey === 'slide') return t.type === 'slide_up' || t.type === 'slide_down';
      return t.type === filterKey;
    });
  }

  function getFocusIndex() {
    if (state.hoverIndex >= 0) return state.hoverIndex;
    if (state.selectedIndex >= 0) return state.selectedIndex;
    return state.activeIndex;
  }

  function getLinkedIndexSet(index) {
    const linked = new Set();
    if (index < 0) return linked;
    const inc = state.transitionByTo.get(index);
    if (inc && typeof inc.from_index === 'number') linked.add(inc.from_index);
    const out = state.transitionByFrom.get(index);
    if (out && typeof out.to_index === 'number') linked.add(out.to_index);
    return linked;
  }

  function renderTechniqueBar() {
    const host = els.techniqueBar;
    if (!host) return;
    host.textContent = '';
    const tech = state.techniques;
    if (!tech || tech.available !== true) {
      host.hidden = true;
      return;
    }
    host.hidden = false;
    const filters = document.createElement('div');
    filters.className = 'tech-filters';
    TECH_FILTER_ITEMS.forEach(function (item) {
      const count = countFilterMatches(item.key);
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'tech-filter-btn' +
        (state.techniqueFilter === item.key ? ' is-active' : '') +
        (item.key !== 'all' && count === 0 ? ' is-zero' : '');
      btn.dataset.filter = item.key;
      btn.setAttribute('aria-pressed', state.techniqueFilter === item.key ? 'true' : 'false');
      btn.setAttribute('aria-label', '按' + item.label + '筛选音符（' + count + ' 处）');
      if (item.key !== 'all') {
        const dot = document.createElement('span');
        dot.className = 'tech-dot';
        dot.dataset.tech = item.key;
        dot.setAttribute('aria-hidden', 'true');
        btn.appendChild(dot);
      }
      const label = document.createElement('span');
      label.textContent = item.label + ' ' + count;
      btn.appendChild(label);
      btn.addEventListener('click', function () {
        setTechniqueFilter(state.techniqueFilter === item.key && item.key !== 'all' ? 'all' : item.key);
      });
      filters.appendChild(btn);
    });
    host.appendChild(filters);

    const summary = tech.position_summary || {};
    const statsParts = [];
    if (summary.primary_hand_pos != null && Array.isArray(summary.primary_span) && summary.primary_span.length === 2) {
      statsParts.push('主把位 ' + summary.primary_span[0] + '–' + summary.primary_span[1] + ' 品');
    }
    statsParts.push('换把 ' + (Number(summary.shift_count) || 0) + ' 次');
    if (Number(summary.refined_count) > 0) {
      statsParts.push('同弦优化 ' + Number(summary.refined_count) + ' 音');
    }
    const statsEl = document.createElement('span');
    statsEl.className = 'tech-stats';
    statsEl.textContent = statsParts.join(' · ');
    host.appendChild(statsEl);
  }

  function updateFingeringInspector() {
    const host = els.fingeringInspector;
    if (!host) return;
    if (!state.techniques || state.techniques.available !== true) {
      host.hidden = true;
      host.textContent = '';
      return;
    }
    host.hidden = false;
    host.textContent = '';
    const focusIndex = getFocusIndex();
    const ev = state.eventByIndex.get(focusIndex);
    if (!ev) {
      host.classList.add('is-empty');
      host.textContent = state.techniques.summary || '悬停或点击音符、TAB、指板或波形，查看指法与技巧依据。';
      return;
    }
    host.classList.remove('is-empty');
    const posEl = document.createElement('span');
    posEl.className = 'fi-pos';
    posEl.textContent = '#' + (ev.index + 1) + ' ' + midiToName(ev.midi) + ' · ' + ev.string + '弦' + ev.fret + '品';
    host.appendChild(posEl);

    const fingerEl = document.createElement('span');
    fingerEl.className = 'fi-finger';
    fingerEl.textContent = (ev.finger === 0 ? '空弦' : (ev.finger + '指（' + (ev.finger_label || FINGER_LABELS[ev.finger] || '') + '）'));
    host.appendChild(fingerEl);

    if (Array.isArray(ev.hand_span) && ev.hand_span.length === 2) {
      const handEl = document.createElement('span');
      handEl.className = 'fi-hand';
      handEl.textContent = '把位 ' + ev.hand_span[0] + '–' + ev.hand_span[1] + ' 品' + (ev.shift ? ' · 换把' : '');
      host.appendChild(handEl);
    }

    if (ev.refined) {
      const refinedEl = document.createElement('span');
      refinedEl.className = 'fi-refined';
      refinedEl.textContent = '同弦优化（原 ' + ev.base_string + '弦' + ev.base_fret + '品）';
      host.appendChild(refinedEl);
    }

    const techs = Array.isArray(ev.techniques) ? ev.techniques : [];
    const outTr = state.transitionByFrom.get(ev.index);
    if (techs.length) {
      techs.forEach(function (t) {
        if (!t) return;
        const tag = document.createElement('span');
        tag.className = 'tech-tag';
        tag.dataset.tech = t.type || '';
        tag.textContent = (t.symbol || '') + ' ' + (t.label || t.type || '');
        host.appendChild(tag);
      });
      if (techs[0] && techs[0].reason) {
        const reason = document.createElement('span');
        reason.className = 'fi-reason';
        reason.textContent = techs[0].reason;
        host.appendChild(reason);
      }
    } else if (outTr) {
      const outTag = document.createElement('span');
      outTag.className = 'tech-tag';
      outTag.dataset.tech = outTr.type || '';
      outTag.textContent = '→ ' + (outTr.symbol || '') + ' ' + (outTr.label || '');
      host.appendChild(outTag);
    } else {
      const plain = document.createElement('span');
      plain.className = 'fi-reason';
      plain.textContent = '常规按弦（点击「循环片段」可反复练本乐句）';
      host.appendChild(plain);
    }
  }

  function updateTabViewButton() {
    if (!els.btnTabView) return;
    const isRefined = state.tabViewMode === 'refined';
    els.btnTabView.classList.toggle('is-active', isRefined);
    els.btnTabView.setAttribute('aria-pressed', isRefined ? 'true' : 'false');
    els.btnTabView.textContent = isRefined ? '技巧标注' : '标准 TAB';
  }

  function updateLoopButton() {
    if (!els.btnLoopPhrase) return;
    const active = !!state.loopRange;
    els.btnLoopPhrase.classList.toggle('is-active', active);
    els.btnLoopPhrase.setAttribute('aria-pressed', active ? 'true' : 'false');
    els.btnLoopPhrase.textContent = active ? ('循环中 ' + state.loopRange.start.toFixed(1) + '–' + state.loopRange.end.toFixed(1) + 's') : '循环片段';
  }

  function eventForNote(note, fallbackIndex) {
    if (state.eventByIndex.has(fallbackIndex)) {
      const candidate = state.eventByIndex.get(fallbackIndex);
      if (candidate && Math.abs(candidate.start - Number(note.start)) < 0.02 && candidate.midi === note.midi) {
        return candidate;
      }
    }
    let best = null;
    let bestDist = Infinity;
    state.eventByIndex.forEach(function (ev) {
      const dist = Math.abs(Number(ev.start) - Number(note.start));
      if (ev.midi === note.midi && dist < bestDist) {
        bestDist = dist;
        best = ev;
      }
    });
    return bestDist <= 0.02 ? best : null;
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
      const position = positionMap.get(Number(note.start).toFixed(6) + ':' + note.midi) ||
        nearestPosition(positions, note);
      const ev = eventForNote(note, index);
      const eventIndex = ev ? ev.index : -1;
      row.dataset.noteIndex = String(eventIndex >= 0 ? eventIndex : index);
      const posForShow = ev || position;

      const idxTd = document.createElement('td');
      idxTd.textContent = String(index + 1);
      row.appendChild(idxTd);

      const pitchTd = document.createElement('td');
      pitchTd.textContent = midiToName(note.midi);
      row.appendChild(pitchTd);

      const startTd = document.createElement('td');
      startTd.textContent = Number(note.start).toFixed(2) + ' s';
      row.appendChild(startTd);

      const durTd = document.createElement('td');
      durTd.textContent = Number(note.duration).toFixed(2) + ' s';
      row.appendChild(durTd);

      const fingerTd = document.createElement('td');
      if (posForShow) {
        const spanText = document.createElement('span');
        spanText.className = 'note-fingering';
        spanText.textContent = posForShow.string + '弦' + posForShow.fret + '品' +
          (ev ? (ev.finger === 0 ? ' · 空' : ' · ' + ev.finger + '指') : '');
        fingerTd.appendChild(spanText);
        if (ev && Array.isArray(ev.techniques) && ev.techniques.length) {
          const list = document.createElement('span');
          list.className = 'note-tech-list';
          ev.techniques.forEach(function (t) {
            if (!t) return;
            const tag = document.createElement('span');
            tag.className = 'tech-tag';
            tag.dataset.tech = t.type || '';
            tag.textContent = t.symbol || t.label || '';
            tag.title = (t.label || '') + (t.reason ? '：' + t.reason : '');
            list.appendChild(tag);
          });
          fingerTd.appendChild(list);
        }
      } else {
        fingerTd.textContent = '—';
      }
      row.appendChild(fingerTd);

      const velTd = document.createElement('td');
      velTd.textContent = String(note.velocity);
      row.appendChild(velTd);

      if (eventIndex >= 0) {
        row.addEventListener('click', function () {
          selectNote(eventIndex, { seek: true });
        });
        row.addEventListener('mouseenter', function () {
          setHoverIndex(eventIndex);
        });
        row.addEventListener('mouseleave', function () {
          if (state.hoverIndex === eventIndex) setHoverIndex(-1);
        });
      }
      tbody.appendChild(row);
      state.noteRows.push({ el: row, note: note, position: position, eventIndex: eventIndex });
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
    state.tabCellToIndices = new Map();
    const useRefined = state.tabViewMode === 'refined' &&
      state.techniques &&
      Array.isArray(state.techniques.annotated_ascii) &&
      state.techniques.annotated_ascii.length === 6;
    const lines = useRefined
      ? state.techniques.annotated_ascii
      : (tab && Array.isArray(tab.ascii) ? tab.ascii : []);
    const rawQuantize = tab ? Number(tab.quantize) : 16;
    const gridQ = QUANTIZE_CHOICES.indexOf(rawQuantize) >= 0 && rawQuantize !== 0 ? rawQuantize : 16;
    const bpm = (tab && Number(tab.bpm)) || 120;
    const slotSeconds = (60 / bpm) * 4 / gridQ;
    const slotsPerMeasure = Math.max(1, Math.round(gridQ * 4 / 4));
    const measureCount = tab && Array.isArray(tab.measures) ? tab.measures.length : 0;

    // 预先把每个音符事件映射到 (弦:小节:槽) 以便四向点击联动
    const sourceList = (useRefined && state.techniques && Array.isArray(state.techniques.events))
      ? state.techniques.events
      : ((tab && Array.isArray(tab.positions)) ? tab.positions.map(function (p, i) {
          return Object.assign({ index: i }, p);
        }) : []);
    sourceList.forEach(function (item) {
      let column = Math.floor(Number(item.start) / slotSeconds + 0.5);
      if (!Number.isFinite(column) || column < 0) column = 0;
      const m = Math.min(Math.floor(column / slotsPerMeasure), Math.max(0, measureCount - 1));
      const c = Math.min(column % slotsPerMeasure, slotsPerMeasure - 1);
      const cellKey = item.string + ':' + m + ':' + c;
      if (!state.tabCellToIndices.has(cellKey)) state.tabCellToIndices.set(cellKey, []);
      state.tabCellToIndices.get(cellKey).push(item.index);
    });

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
            const cellKey = (lineIndex + 1) + ':' + m + ':' + c;
            cellEl.dataset.string = String(lineIndex + 1);
            cellEl.dataset.measure = String(m);
            cellEl.dataset.slot = String(c);
            const indices = state.tabCellToIndices.get(cellKey) || [];
            if (indices.length) {
              const primaryIdx = indices[0];
              const ev = state.eventByIndex.get(primaryIdx);
              if (ev) {
                if (ev.refined && useRefined) cellEl.classList.add('is-refined');
                const tech = Array.isArray(ev.techniques) && ev.techniques.length ? ev.techniques[0] : null;
                if (tech && tech.type) {
                  cellEl.classList.add('is-technique');
                  cellEl.dataset.technique = tech.type;
                  cellEl.title = ev.string + '弦' + ev.fret + '品 · ' + (ev.finger === 0 ? '空弦' : ev.finger + '指') + ' · ' + tech.label;
                } else {
                  cellEl.title = ev.string + '弦' + ev.fret + '品 · ' + (ev.finger === 0 ? '空弦' : ev.finger + '指');
                }
              }
              cellEl.addEventListener('click', function () {
                selectNote(primaryIdx, { seek: true });
              });
              cellEl.addEventListener('mouseenter', function () {
                setHoverIndex(primaryIdx);
              });
              cellEl.addEventListener('mouseleave', function () {
                if (state.hoverIndex === primaryIdx) setHoverIndex(-1);
              });
            }
            state.tabCells.set(cellKey, cellEl);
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
    const useRefinedEvents = state.tabViewMode === 'refined' &&
      state.techniques &&
      Array.isArray(state.techniques.events) &&
      state.techniques.events.length > 0;
    const items = useRefinedEvents
      ? state.techniques.events
      : ((tab && Array.isArray(tab.positions)) ? tab.positions : []);
    items.forEach(function (position) {
      if (!position) return;
      const stringNumber = Number(position.string);
      const fret = Number(position.fret);
      if (stringNumber < 1 || stringNumber > 6 || fret < 0 || fret > 24) return;
      const key = stringNumber + ':' + fret;
      if (!used.has(key)) {
        used.set(key, { fret: fret, finger: null, techType: '' });
      }
      const entry = used.get(key);
      if (typeof position.finger === 'number' && entry.finger == null) {
        entry.finger = position.finger;
      }
      if (!entry.techType && Array.isArray(position.techniques) && position.techniques.length) {
        entry.techType = position.techniques[0].type || '';
      }
    });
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
          const info = used.get(key);
          cell.classList.add('is-used');
          cell.textContent = String(fret);
          if (info.finger != null && fret > 0) {
            const fingerEl = document.createElement('span');
            fingerEl.className = 'fb-finger';
            fingerEl.textContent = String(info.finger);
            cell.appendChild(fingerEl);
          }
          if (info.techType) {
            const dot = document.createElement('span');
            dot.className = 'fb-tech-dot';
            dot.dataset.tech = info.techType;
            dot.setAttribute('aria-hidden', 'true');
            cell.appendChild(dot);
          }
          cell.addEventListener('click', function () {
            const candidates = state.positionsByFret.get(key) || [];
            if (!candidates.length) return;
            let pick = candidates[0];
            if (state.lastFretClickKey === key) {
              state.lastFretClickPos = (state.lastFretClickPos + 1) % candidates.length;
              pick = candidates[state.lastFretClickPos];
            } else {
              state.lastFretClickKey = key;
              state.lastFretClickPos = 0;
            }
            selectNote(pick, { seek: true });
          });
          cell.addEventListener('mouseenter', function () {
            const candidates = state.positionsByFret.get(key) || [];
            if (candidates.length) setHoverIndex(candidates[0]);
          });
          cell.addEventListener('mouseleave', function () {
            const candidates = state.positionsByFret.get(key) || [];
            if (candidates.indexOf(state.hoverIndex) >= 0) setHoverIndex(-1);
          });
        }
        row.appendChild(cell);
        state.fretCells.set(key, cell);
      }
      host.appendChild(row);
    }
    const summary = state.techniques && state.techniques.position_summary;
    if (els.fretboardBadge) {
      if (tab && summary && summary.primary_hand_pos != null && Array.isArray(summary.primary_span) && summary.primary_span.length === 2) {
        els.fretboardBadge.textContent = '主把位 ' + summary.primary_span[0] + '–' + summary.primary_span[1] + ' 品';
      } else {
        els.fretboardBadge.textContent = tab ? '0–24 品' : '标准调弦 · 0–24 品';
      }
    }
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

  function findNearestNoteAtTime(t) {
    const events = state.techniques && Array.isArray(state.techniques.events) ? state.techniques.events : [];
    if (!events.length) return -1;
    for (let i = 0; i < events.length; i += 1) {
      const ev = events[i];
      if (t >= ev.start - 0.01 && t <= ev.start + ev.duration + 0.01) return ev.index;
    }
    let best = -1;
    let bestDist = Infinity;
    for (let j = 0; j < events.length; j += 1) {
      const item = events[j];
      const center = item.start + item.duration * 0.5;
      const dist = Math.abs(t - center);
      if (dist < bestDist) {
        bestDist = dist;
        best = item.index;
      }
    }
    return bestDist <= 0.35 ? best : -1;
  }

  function tabCellForIndex(index) {
    if (!state.tabGrid || !state.result || !state.result.tab) return null;
    const grid = state.tabGrid;
    const measureCount = grid.measureCount || (state.result.tab.measures || []).length || 1;
    const useRefined = state.tabViewMode === 'refined' && state.eventByIndex.has(index);
    const position = useRefined
      ? state.eventByIndex.get(index)
      : (state.result.tab.positions && state.result.tab.positions[index]);
    if (!position) return null;
    let column = Math.floor(Number(position.start) / grid.slotSeconds + 0.5);
    if (!Number.isFinite(column) || column < 0) column = 0;
    const measure = Math.min(Math.floor(column / grid.slotsPerMeasure), measureCount - 1);
    const slot = Math.min(column % grid.slotsPerMeasure, grid.slotsPerMeasure - 1);
    return state.tabCells.get(position.string + ':' + measure + ':' + slot) || null;
  }

  function tabCellForPosition(position) {
    if (!state.tabGrid || !state.result || !state.result.tab || !position) return null;
    const grid = state.tabGrid;
    const measureCount = grid.measureCount || (state.result.tab.measures || []).length || 1;
    let column = Math.floor(Number(position.start) / grid.slotSeconds + 0.5);
    if (!Number.isFinite(column) || column < 0) column = 0;
    const measure = Math.min(Math.floor(column / grid.slotsPerMeasure), measureCount - 1);
    const slot = Math.min(column % grid.slotsPerMeasure, grid.slotsPerMeasure - 1);
    return state.tabCells.get(position.string + ':' + measure + ':' + slot) || null;
  }

  function clearActiveClasses() {
    const classes = ['is-active', 'is-hover', 'is-linked', 'is-hand-box', 'is-tech-from', 'is-tech-to', 'is-slide-path', 'is-legato-path'];
    state.activeEls.forEach(function (element) {
      if (!element) return;
      classes.forEach(function (cls) { element.classList.remove(cls); });
    });
    state.highlightEls.forEach(function (element) {
      if (!element) return;
      classes.forEach(function (cls) { element.classList.remove(cls); });
    });
    state.activeEls = [];
    state.highlightEls = [];
  }

  function applyFilterClasses() {
    state.filterEls.forEach(function (element) {
      if (!element) return;
      element.classList.remove('is-filtered-match');
      element.classList.remove('is-filtered-dim');
    });
    state.filterEls = [];
    const filter = state.techniqueFilter;
    if (!filter || filter === 'all' || !state.result) return;

    const matchedFrets = new Set();
    state.noteRows.forEach(function (entry) {
      const hit = entry.eventIndex >= 0 && noteMatchesFilter(entry.eventIndex, filter);
      entry.el.classList.add(hit ? 'is-filtered-match' : 'is-filtered-dim');
      state.filterEls.push(entry.el);
      if (hit) {
        const ev = state.eventByIndex.get(entry.eventIndex);
        if (ev) matchedFrets.add(ev.string + ':' + ev.fret);
      }
    });
    state.tabCells.forEach(function (cellEl, cellKey) {
      const indices = state.tabCellToIndices.get(cellKey) || [];
      const hit = indices.some(function (idx) { return noteMatchesFilter(idx, filter); });
      cellEl.classList.add(hit ? 'is-filtered-match' : 'is-filtered-dim');
      state.filterEls.push(cellEl);
    });
    state.fretCells.forEach(function (cellEl, fretKey) {
      if (!cellEl.classList.contains('is-used')) return;
      const hit = matchedFrets.has(fretKey);
      cellEl.classList.add(hit ? 'is-filtered-match' : 'is-filtered-dim');
      state.filterEls.push(cellEl);
    });
  }

  function syncHighlight() {
    clearActiveClasses();
    applyFilterClasses();
    if (!state.result) {
      updateFingeringInspector();
      return;
    }
    const isHoverOnly = state.hoverIndex >= 0 && state.hoverIndex !== state.selectedIndex && state.hoverIndex !== state.activeIndex;
    const focusIndex = getFocusIndex();
    if (focusIndex < 0) {
      updateFingeringInspector();
      drawWaveform();
      return;
    }
    const focusClass = isHoverOnly ? 'is-hover' : 'is-active';
    const ev = state.eventByIndex.get(focusIndex);
    const positions = state.result.tab && state.result.tab.positions;
    const pos = ev || (positions && positions[focusIndex]);
    if (!pos) {
      updateFingeringInspector();
      drawWaveform();
      return;
    }

    const rowEntry = state.noteRows.find(function (entry) {
      return entry.eventIndex === focusIndex;
    }) || state.noteRows.find(function (entry) {
      return Math.abs(Number(entry.note.start) - Number(pos.start)) < 0.001;
    });
    if (rowEntry) {
      rowEntry.el.classList.add(focusClass);
      state.activeEls.push(rowEntry.el);
      if (!isHoverOnly) scrollNoteRowIntoView(rowEntry.el);
    }

    // 指板：左手 4 品把位框
    if (ev && Array.isArray(ev.hand_span) && ev.hand_span.length === 2) {
      const spanLo = Math.max(0, Number(ev.hand_span[0]));
      const spanHi = Math.min(24, Number(ev.hand_span[1]));
      for (let s = 1; s <= 6; s += 1) {
        for (let f = spanLo; f <= spanHi; f += 1) {
          const boxCell = state.fretCells.get(s + ':' + f);
          if (boxCell) {
            boxCell.classList.add('is-hand-box');
            state.highlightEls.push(boxCell);
          }
        }
      }
    }

    // 过渡技巧路径与关联音符
    const relatedTr = state.transitionByTo.get(focusIndex) || state.transitionByFrom.get(focusIndex);
    if (relatedTr) {
      const partnerIdx = relatedTr.to_index === focusIndex ? relatedTr.from_index : relatedTr.to_index;
      const partnerRow = state.noteRows.find(function (entry) { return entry.eventIndex === partnerIdx; });
      if (partnerRow) {
        partnerRow.el.classList.add('is-linked');
        state.highlightEls.push(partnerRow.el);
      }
      const partnerTab = tabCellForIndex(partnerIdx);
      if (partnerTab) {
        partnerTab.classList.add('is-linked');
        state.highlightEls.push(partnerTab);
      }
      const isSlide = relatedTr.type === 'slide_up' || relatedTr.type === 'slide_down';
      const pathClass = isSlide ? 'is-slide-path' : 'is-legato-path';
      const fromCell = state.fretCells.get(relatedTr.string + ':' + relatedTr.from_fret);
      const toCell = state.fretCells.get(relatedTr.string + ':' + relatedTr.to_fret);
      if (fromCell) {
        fromCell.classList.add('is-tech-from');
        state.highlightEls.push(fromCell);
      }
      if (toCell) {
        toCell.classList.add('is-tech-to');
        state.highlightEls.push(toCell);
      }
      const fMin = Math.min(Number(relatedTr.from_fret), Number(relatedTr.to_fret));
      const fMax = Math.max(Number(relatedTr.from_fret), Number(relatedTr.to_fret));
      for (let midF = fMin + 1; midF < fMax; midF += 1) {
        const midCell = state.fretCells.get(relatedTr.string + ':' + midF);
        if (midCell) {
          midCell.classList.add(pathClass);
          state.highlightEls.push(midCell);
        }
      }
    }

    const fretCell = state.fretCells.get(pos.string + ':' + pos.fret);
    if (fretCell) {
      fretCell.classList.add(focusClass);
      state.activeEls.push(fretCell);
    }
    const tabCell = tabCellForIndex(focusIndex) || tabCellForPosition(pos);
    if (tabCell) {
      tabCell.classList.add(focusClass);
      state.activeEls.push(tabCell);
      if (!isHoverOnly) scrollTabCellIntoView(tabCell);
    }
    updateFingeringInspector();
    drawWaveform();
  }

  function setActiveIndex(index) {
    if (index === state.activeIndex) return;
    state.activeIndex = index;
    syncHighlight();
  }

  function selectNote(index, options) {
    const opts = options || {};
    if (!state.result) return -1;
    const ev = state.eventByIndex.get(index);
    if (!ev) {
      state.selectedIndex = -1;
      syncHighlight();
      return -1;
    }
    state.selectedIndex = index;
    if (opts.seek !== false) {
      seekTo(Number(ev.start) || 0);
    }
    syncHighlight();
    return index;
  }

  function setHoverIndex(index) {
    const next = typeof index === 'number' && state.eventByIndex.has(index) ? index : -1;
    if (next === state.hoverIndex) return;
    state.hoverIndex = next;
    syncHighlight();
  }

  function setTechniqueFilter(filter) {
    const valid = TECH_FILTER_ITEMS.some(function (item) { return item.key === filter; }) ? filter : 'all';
    state.techniqueFilter = valid;
    renderTechniqueBar();
    syncHighlight();
    return valid;
  }

  function setTabViewMode(mode) {
    const next = mode === 'standard' ? 'standard' : 'refined';
    if (state.tabViewMode === next) return next;
    state.tabViewMode = next;
    updateTabViewButton();
    if (state.result && state.result.tab) {
      renderTab(state.result.tab);
      renderFretboard(state.result.tab);
      syncHighlight();
    }
    return next;
  }

  function buildLoopRangeForIndex(index) {
    const ev = state.eventByIndex.get(index);
    if (!ev) return null;
    const duration = state.duration || 0;
    const tr = state.transitionByTo.get(index) || state.transitionByFrom.get(index);
    let start = Math.max(0, Number(ev.start) - 0.12);
    let end = Number(ev.start) + Number(ev.duration) + 0.18;
    if (tr) {
      const a = state.eventByIndex.get(tr.from_index);
      const b = state.eventByIndex.get(tr.to_index);
      if (a && b) {
        start = Math.max(0, Math.min(a.start, b.start) - 0.15);
        end = Math.max(a.start + a.duration, b.start + b.duration) + 0.25;
      }
    }
    if (duration > 0) end = Math.min(duration, end);
    if (end - start < 0.25) end = duration > 0 ? Math.min(duration, start + 0.5) : start + 0.5;
    return { start: Number(start.toFixed(3)), end: Number(end.toFixed(3)), label: '乐句循环' };
  }

  function toggleLoopPhrase() {
    if (!state.result || !state.eventByIndex.size) return null;
    if (state.loopRange) {
      state.loopRange = null;
      updateLoopButton();
      drawWaveform();
      return null;
    }
    const target = state.selectedIndex >= 0 ? state.selectedIndex : (state.activeIndex >= 0 ? state.activeIndex : 0);
    const range = buildLoopRangeForIndex(target);
    if (!range) return null;
    state.loopRange = range;
    updateLoopButton();
    seekTo(range.start);
    drawWaveform();
    showToast('已开启片段循环：' + range.start.toFixed(1) + '–' + range.end.toFixed(1) + ' s');
    return range;
  }

  function stepNote(delta) {
    if (!state.result || !state.eventByIndex.size) return -1;
    const indices = [];
    state.eventByIndex.forEach(function (ev) {
      if (noteMatchesFilter(ev.index, state.techniqueFilter)) indices.push(ev.index);
    });
    indices.sort(function (a, b) { return a - b; });
    if (!indices.length) return -1;
    const current = state.selectedIndex >= 0 ? state.selectedIndex : state.activeIndex;
    const pos = indices.indexOf(current);
    const nextPos = pos < 0
      ? (delta < 0 ? indices.length - 1 : 0)
      : (pos + delta + indices.length) % indices.length;
    return selectNote(indices[nextPos], { seek: true });
  }

  function scrollNoteRowIntoView(rowEl) {
    const scroll = rowEl && rowEl.closest ? rowEl.closest('.table-scroll') : null;
    if (!scroll || !rowEl) return;
    const rowRect = rowEl.getBoundingClientRect();
    const scrollRect = scroll.getBoundingClientRect();
    if (rowRect.top < scrollRect.top + 28) {
      scroll.scrollTop -= (scrollRect.top + 28 - rowRect.top);
    } else if (rowRect.bottom > scrollRect.bottom - 8) {
      scroll.scrollTop += (rowRect.bottom - scrollRect.bottom + 8);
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
    let current = Number(audio.currentTime) || 0;
    if (!audio.paused && state.loopRange && state.loopRange.end > state.loopRange.start + 0.05 && current >= state.loopRange.end) {
      try {
        audio.currentTime = state.loopRange.start;
        current = state.loopRange.start;
      } catch (error) {
        /* 忽略跳转失败 */
      }
    }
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
        let store;
        if (!db.objectStoreNames.contains(SAMPLE_STORE_NAME)) {
          store = db.createObjectStore(SAMPLE_STORE_NAME, { keyPath: 'id' });
        } else if (request.transaction) {
          store = request.transaction.objectStore(SAMPLE_STORE_NAME);
        }
        if (store && store.indexNames && typeof store.createIndex === 'function' && !store.indexNames.contains('savedAt')) {
          try { store.createIndex('savedAt', 'savedAt', { unique: false }); } catch (error) { /* 忽略索引异常 */ }
        }
      };
      request.onsuccess = function () { resolve(request.result); };
      request.onerror = function () { resolve(null); };
      request.onblocked = function () { resolve(null); };
    });
    return sampleDbPromise;
  }

  function currentParamsKey(paramsOverride) {
    const parsed = paramsOverride ? { ok: true, params: paramsOverride } : readParams();
    if (!parsed.ok || !parsed.params) return '';
    const p = parsed.params;
    return [
      normalizeMode(p.instrument || state.mode),
      String(p.tuning || 'standard'),
      String(Number(p.capo) || 0),
      String(Number(p.quantize) || 0),
      p.bpm === null || p.bpm === undefined ? 'auto' : String(Number(p.bpm)),
    ].join('|');
  }

  function buildHistorySummary(result) {
    const meta = (result && result.meta) || {};
    const tab = (result && result.tab) || {};
    const tech = (result && result.analysis && result.analysis.techniques) || state.techniques || {};
    const techCounts = tech.counts || {};
    const techCount = Object.keys(techCounts).reduce(function (sum, key) {
      return sum + (Number(techCounts[key]) || 0);
    }, 0);
    const posSummary = tech.position_summary || {};
    return {
      noteCount: meta.note_count != null ? Number(meta.note_count) : (Array.isArray(result && result.notes) ? result.notes.length : 0),
      measureCount: Array.isArray(tab.measures) ? tab.measures.length : 0,
      duration: Number(meta.duration) || 0,
      bpm: Number(meta.tempo_bpm) || 0,
      tuningLabel: meta.tuning_label || TUNING_LABELS[meta.tuning] || '',
      mode: parseMode(meta.instrument) || state.mode,
      primarySpan: Array.isArray(posSummary.primary_span) ? posSummary.primary_span.slice(0, 2) : [],
      shiftCount: Number(posSummary.shift_count) || 0,
      techCount: techCount,
      techCounts: techCounts,
    };
  }

  function updateSampleHistoryAnalysis(file, result, params) {
    if (!file || !result) return Promise.resolve(false);
    const id = historyIdFor(file);
    return openSampleDb().then(function (db) {
      if (!db) return false;
      return getSampleHistory(id).then(function (existing) {
        if (!existing || !existing.blob) return false;
        const summary = buildHistorySummary(result);
        const key = currentParamsKey(params);
        let serializedSize = Infinity;
        try { serializedSize = JSON.stringify(result).length; } catch (error) { serializedSize = Infinity; }
        const withCache = Object.assign({}, existing, {
          duration: summary.duration,
          mode: summary.mode,
          params: params || existing.params || null,
          summary: summary,
          cachedParamsKey: key,
          cachedResult: serializedSize <= SAMPLE_CACHE_MAX_BYTES ? result : null,
          savedAt: Date.now(),
        });
        return writeSampleStore(db, function (store) { store.put(withCache); }).then(function (ok) {
          if (ok) return true;
          // 配额受限时自动降级为仅存摘要
          const summaryOnly = Object.assign({}, withCache, { cachedResult: null });
          return writeSampleStore(db, function (store) { store.put(summaryOnly); });
        });
      });
    }).catch(function () { return false; });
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
      const metaParts = [formatBytes(entry.size)];
      if (entry.summary && typeof entry.summary === 'object') {
        if (entry.summary.duration > 0) metaParts.push(Number(entry.summary.duration).toFixed(1) + 's');
        if (entry.summary.bpm > 0) metaParts.push(Math.round(Number(entry.summary.bpm)) + ' BPM');
        if (entry.summary.mode && MODE_LABELS[entry.summary.mode]) {
          metaParts.push(entry.summary.mode === 'acoustic' ? '木吉他' : '电吉他');
        }
        if (Number(entry.summary.techCount) > 0) metaParts.push('技巧 ' + Number(entry.summary.techCount));
      }
      meta.textContent = metaParts.join(' · ');
      if (entry.cachedResult) {
        const cacheBadge = document.createElement('span');
        cacheBadge.className = 'sample-history-cache-badge';
        cacheBadge.textContent = '已缓存';
        meta.appendChild(cacheBadge);
      }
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
    if (state.recordSession || state.recordPending) {
      setStatus('正在录音，请先停止或取消录音后再载入历史样本…');
      return Promise.resolve({ ok: false, message: 'recording' });
    }
    return getSampleHistory(id).then(function (entry) {
      if (!entry || !entry.blob) {
        showError('历史样本已不存在，可能已被浏览器清理。');
        return refreshSampleHistory();
      }
      const file = new File([entry.blob], entry.name || 'history.wav', { type: entry.type || 'audio/wav' });
      const activeKey = currentParamsKey();
      const canInstantRestore = !!(
        entry.cachedResult &&
        resultMode(entry.cachedResult) === state.mode &&
        entry.cachedParamsKey &&
        activeKey &&
        entry.cachedParamsKey === activeKey &&
        resultMatchesDisplayedParams(entry.cachedResult)
      );
      if (canInstantRestore) {
        hideError();
        state.file = file;
        state.peaks = null;
        state.duration = Number(entry.duration) || 0;
        resetResults();
        drawWaveform();
        if (els.fileRow) els.fileRow.hidden = false;
        if (els.fileName) {
          els.fileName.textContent = file.name;
          els.fileName.title = file.name;
        }
        if (els.fileDetail) {
          els.fileDetail.textContent = formatBytes(file.size) + (state.duration > 0 ? ' · ' + formatTime(state.duration) : '') + ' · 缓存恢复';
        }
        if (els.btnTranscribe) els.btnTranscribe.disabled = false;
        loadAudioMetadata(file).then(function (duration) {
          if (state.file !== file) return;
          if (duration > 0) state.duration = duration;
          if (els.timeTotal) els.timeTotal.textContent = formatTime(state.duration);
          if (els.waveBadge) els.waveBadge.textContent = state.duration > 0 ? formatTime(state.duration) : '—';
          if (els.playhead) els.playhead.hidden = !state.duration;
          decodeWaveform(file);
        });
        finishSteps();
        renderResult(entry.cachedResult, 0, { skipHistoryCache: true });
        setStatus('已从本机历史缓存即时恢复（可点「重新分析」刷新）');
        return { ok: true, cached: true, result: entry.cachedResult };
      }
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

  /* -------------------------------------------------- 链接导入 / 音频信息 / 分享 */

  function setImportStatus(message, isError) {
    if (!els.importStatus) return;
    els.importStatus.textContent = String(message || '');
    els.importStatus.classList.toggle('is-error', !!isError);
  }

  function mimeFromFilename(name) {
    const text = String(name || '');
    const dot = text.lastIndexOf('.');
    const ext = dot >= 0 ? text.slice(dot + 1).toLowerCase() : '';
    return EXT_MIME[ext] || 'application/octet-stream';
  }

  function sanitizeImportedName(raw, fallbackExt) {
    let name = String(raw == null ? '' : raw)
      .replace(/[\u0000-\u001f\u007f]/g, '')
      .split(/[\\/]/).pop().trim();
    if (!name) name = 'imported-audio';
    let ext = name.lastIndexOf('.') > 0 ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
    if (!ext && fallbackExt) {
      ext = String(fallbackExt).replace(/^\./, '').toLowerCase();
      name += '.' + ext;
    }
    if (name.length > 140) {
      const suffix = ext ? '.' + ext : '';
      name = name.slice(0, 140 - suffix.length) + suffix;
    }
    return name;
  }

  function importedFileName(response, link) {
    let name = '';
    let header = response.headers.get('X-GuitarTab-Filename') || '';
    if (header) {
      try { name = decodeURIComponent(header); } catch (error) { name = header; }
    }
    if (!name) {
      const disposition = response.headers.get('Content-Disposition') || '';
      let match = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(disposition);
      if (match) {
        try { name = decodeURIComponent(match[1].trim().replace(/^"|"$/g, '')); } catch (error) { name = ''; }
      }
      if (!name) {
        match = /filename\s*=\s*"([^"]+)"|filename\s*=\s*([^;]+)/i.exec(disposition);
        if (match) name = (match[1] || match[2] || '').trim();
      }
    }
    if (!name) {
      try {
        const parsed = new URL(link, window.location.href);
        const segment = decodeURIComponent((parsed.pathname || '').split('/').pop() || '');
        if (segment) name = segment;
      } catch (error) { /* 分享文本没有单个 URL 时保持空名 */ }
    }
    let ext = name.lastIndexOf('.') > 0 ? name.slice(name.lastIndexOf('.') + 1).toLowerCase() : '';
    if (!ext) {
      const contentType = String(response.headers.get('Content-Type') || '').split(';')[0].trim().toLowerCase();
      ext = MIME_EXT[contentType] || '';
    }
    return sanitizeImportedName(name, ext || 'wav');
  }

  function importFromUrl(rawText) {
    const text = String(rawText == null
      ? (els.importUrl ? els.importUrl.value : '')
      : rawText).trim();
    if (!text) {
      const message = '请先粘贴音频链接或分享文本。';
      setImportStatus(message, true);
      return Promise.resolve({ ok: false, message: message });
    }
    if (!/https?:\/\//i.test(text)) {
      const message = '未找到 http/https 链接：请粘贴音频直链，或包含链接的音乐平台 / 聊天分享文本。';
      setImportStatus(message, true);
      showError(message);
      setStatus('链接格式不可用');
      return Promise.resolve({ ok: false, message: message });
    }
    if (state.importing) {
      setImportStatus('正在导入链接，请稍候…');
      return Promise.resolve({ ok: false, message: 'importing' });
    }
    if (state.recordSession || state.recordPending) {
      const message = '正在录音，请先停止或取消录音后再导入链接。';
      setImportStatus(message, true);
      setStatus(message);
      return Promise.resolve({ ok: false, message: 'recording' });
    }
    if (state.busy) {
      const message = '正在分析中，请先等待当前分析完成再导入链接。';
      setImportStatus(message, true);
      setStatus(message);
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    state.importing = true;
    if (els.importUrl) els.importUrl.value = text;
    if (els.btnImportUrl) els.btnImportUrl.disabled = true;
    hideError();
    setImportStatus('正在解析链接并下载音频（最大 64 MB）…');
    setStatus('正在导入链接音频…');
    return fetch(API_IMPORT_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: text }),
    }).then(function (response) {
      if (!response.ok) {
        return response.text().then(function (raw) {
          let payload = null;
          try { payload = JSON.parse(raw); } catch (error) { payload = null; }
          const detail = payload && payload.error && payload.error.message
            ? payload.error.message
            : 'HTTP ' + response.status + '（' + (raw || '').slice(0, 160) + '）';
          throw new Error(detail);
        });
      }
      const usedYtdlp = response.headers.get('X-GuitarTab-Used-Ytdlp') === '1';
      const filename = importedFileName(response, text);
      return response.blob().then(function (blob) {
        if (!blob || !blob.size) throw new Error('导入的音频为空，请换一个链接。');
        if (blob.size > MAX_FILE_BYTES) throw new Error('导入的音频超过 64 MB 上限，请先裁剪或压缩音频。');
        let type = String(blob.type || '').split(';')[0].trim().toLowerCase();
        if (!type || type === 'application/octet-stream') type = mimeFromFilename(filename);
        const file = new File([blob], filename, { type: type });
        return { ok: true, file: file, filename: filename, usedYtdlp: usedYtdlp, source: usedYtdlp ? 'yt-dlp' : '直链下载' };
      });
    }).then(function (imported) {
      state.importing = false;
      if (els.btnImportUrl) els.btnImportUrl.disabled = false;
      setImportStatus('已导入：' + imported.filename + '（' + imported.source + '）');
      return handleFile(imported.file);
    }, function (error) {
      state.importing = false;
      if (els.btnImportUrl) els.btnImportUrl.disabled = false;
      const message = '链接导入失败：' + ((error && error.message) || '网络错误');
      setImportStatus(message, true);
      showError(message);
      setStatus('链接导入失败');
      return { ok: false, message: message };
    });
  }

  function probeAudioFile(file) {
    if (OFFLINE_MODE) {
      const engine = window.GTSOffline;
      if (engine && typeof engine.audioInfo === 'function') {
        return Promise.resolve(engine.audioInfo(file)).catch(function () { return null; });
      }
      return Promise.resolve(null);
    }
    return fetch(API_AUDIO_INFO + '?filename=' + encodeURIComponent(file.name), {
      method: 'POST',
      headers: { 'Content-Type': file.type || mimeFromFilename(file.name) },
      body: file,
      cache: 'no-store',
    }).then(function (response) {
      if (!response.ok) return null;
      return response.json().then(function (data) {
        return data && data.ok === true ? data : null;
      });
    }).catch(function () { return null; });
  }

  function applyAudioInfo(file, info, fallbackDuration) {
    if (!info || state.file !== file || !els.fileDetail) return;
    const parts = [formatBytes(file.size)];
    const duration = Number(info.duration) > 0 ? Number(info.duration) : fallbackDuration;
    if (duration > 0) parts.push(formatTime(duration));
    if (info.format) parts.push(String(info.format));
    else if (info.codec) parts.push(String(info.codec));
    const rate = Number(info.sample_rate);
    if (Number.isFinite(rate) && rate > 0) parts.push(rate + ' Hz');
    const channels = Number(info.channels);
    if (Number.isFinite(channels) && channels > 0) {
      parts.push(channels === 1 ? '单声道' : (channels === 2 ? '立体声' : channels + ' 声道'));
    }
    els.fileDetail.textContent = parts.join(' · ');
    if (info.warning) els.fileDetail.title = String(info.warning);
  }

  function scheduleNativeShareCheck(delay) {
    if (!OFFLINE_MODE) return;
    window.clearTimeout(nativeShareTimer);
    nativeShareTimer = window.setTimeout(function () {
      checkNativeShare().catch(function () { /* 分享读取失败已在界面提示 */ });
    }, typeof delay === 'number' ? delay : 80);
  }

  function checkNativeShare() {
    if (!OFFLINE_MODE || !window.GTSAndroid || typeof window.GTSAndroid.getPendingShare !== 'function') {
      return Promise.resolve(false);
    }
    if (state.busy || state.importing || state.recordSession || state.recordPending) {
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    let payload = null;
    try {
      const raw = window.GTSAndroid.getPendingShare();
      if (!raw) return Promise.resolve(false);
      payload = JSON.parse(String(raw));
    } catch (error) {
      const message = '无法读取其他应用分享的内容。';
      setImportStatus(message, true);
      showError(message);
      return Promise.resolve({ ok: false, message: message });
    }
    if (!payload || typeof payload !== 'object') return Promise.resolve(false);
    if (payload.type === 'error') {
      const message = String(payload.message || '分享的内容无法识别或格式不受支持。');
      setImportStatus(message, true);
      showError(message);
      setStatus('分享内容不可用');
      return Promise.resolve({ ok: false, message: message });
    }
    if (payload.type === 'text') {
      const text = String(payload.text || '').trim();
      if (!text) return Promise.resolve(false);
      if (els.importUrl) els.importUrl.value = text;
      return importFromUrl(text);
    }
    if (payload.type === 'file' && payload.url) {
      const filename = sanitizeImportedName(payload.filename || 'shared-audio', 'wav');
      setImportStatus('正在读取其他应用分享的音频：' + filename + '…');
      setStatus('正在读取分享音频…');
      return fetch(String(payload.url), { cache: 'no-store' }).then(function (response) {
        if (!response.ok) throw new Error('HTTP ' + response.status);
        return response.blob();
      }).then(function (blob) {
        if (!blob || !blob.size) throw new Error('分享的音频为空');
        const type = blob.type && blob.type !== 'application/octet-stream' ? blob.type : mimeFromFilename(filename);
        const file = new File([blob], filename, { type: type });
        setImportStatus('已接收分享音频：' + filename);
        return handleFile(file);
      }).catch(function (error) {
        const message = '读取分享音频失败：' + ((error && error.message) || '未知错误');
        setImportStatus(message, true);
        showError(message);
        setStatus('分享音频读取失败');
        return { ok: false, message: message };
      });
    }
    return Promise.resolve(false);
  }

  function handleFile(file, options) {
    const opts = options || {};
    if (!file) return Promise.resolve({ ok: false, message: 'empty' });
    if (state.importing) {
      setStatus('正在导入链接，请稍候再选择新文件…');
      return Promise.resolve({ ok: false, message: 'importing' });
    }
    if (state.recordSession || state.recordPending) {
      setStatus('正在录音，请先停止或取消录音后再更换音频…');
      return Promise.resolve({ ok: false, message: 'recording' });
    }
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
      probeAudioFile(file).then(function (info) {
        applyAudioInfo(file, info, duration);
      });
      return requestTranscribe({ reason: 'load' });
    });
  }

  function loadDemo() {
    if (state.busy) {
      setStatus('正在分析中，请稍候再载入示例…');
      return Promise.resolve({ ok: false, message: 'busy' });
    }
    if (state.recordSession || state.recordPending) {
      setStatus('正在录音，请先停止或取消录音后再载入示例…');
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
  const RECORD_MIN_SECONDS = 0.08;
  const RECORD_MAX_PCM_BYTES = 60 * 1024 * 1024;
  const RECORD_SILENCE_PEAK = 0.002;

  function hasNativeAndroidRecorder() {
    return !!(
      OFFLINE_MODE &&
      window.GTSAndroid &&
      typeof window.GTSAndroid.startNativeRecord === 'function' &&
      typeof window.GTSAndroid.stopNativeRecord === 'function' &&
      typeof window.GTSAndroid.cancelNativeRecord === 'function'
    );
  }

  function hasWebAudioCapture() {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    return !!(AudioCtx && typeof AudioCtx === 'function');
  }

  function recordSupportError() {
    if (hasNativeAndroidRecorder()) {
      return '';
    }
    if (window.isSecureContext === false) {
      return '当前页面不是安全上下文（HTTPS 或 localhost），浏览器禁止使用麦克风：请用手机系统录音机录好后上传，或在本机用 localhost 打开页面录音。';
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') {
      return '当前浏览器不支持麦克风录音：请改用系统录音机录好后上传。';
    }
    if (!hasWebAudioCapture() && typeof window.MediaRecorder !== 'function') {
      return '当前浏览器不支持录音：请改用系统录音机录好后上传。';
    }
    return '';
  }

  function pickRecordMime() {
    if (typeof window.MediaRecorder !== 'function' || typeof window.MediaRecorder.isTypeSupported !== 'function') {
      return '';
    }
    for (let index = 0; index < RECORD_MIME_CANDIDATES.length; index += 1) {
      if (window.MediaRecorder.isTypeSupported(RECORD_MIME_CANDIDATES[index])) {
        return RECORD_MIME_CANDIDATES[index];
      }
    }
    return '';
  }

  function recordExtension(mime) {
    const text = String(mime || '').toLowerCase();
    if (/wav|wave/.test(text)) return 'wav';
    if (/webm/.test(text)) return 'webm';
    if (/mp4|m4a|aac/.test(text)) return 'm4a';
    if (/ogg/.test(text)) return 'ogg';
    if (/mpeg|mp3/.test(text)) return 'mp3';
    if (/flac/.test(text)) return 'flac';
    return 'webm';
  }

  function computeChunkLevel(samples) {
    if (!samples || !samples.length) return { peak: 0, rms: 0, level: 0 };
    let peak = 0;
    let sumSq = 0;
    for (let i = 0; i < samples.length; i += 1) {
      const value = samples[i];
      const absVal = value < 0 ? -value : value;
      if (absVal > peak) peak = absVal;
      sumSq += value * value;
    }
    const rms = Math.sqrt(sumSq / samples.length);
    const level = Math.max(peak * 0.85, Math.min(1, rms * 2.2));
    return { peak: Math.min(1, peak), rms: Math.min(1, rms), level: Math.min(1, level) };
  }

  function encodePcmWav(chunks, totalSamples, sampleRate) {
    const sr = Number(sampleRate) > 0 ? Math.round(Number(sampleRate)) : 22050;
    const list = Array.isArray(chunks) ? chunks : [];
    let count = Number(totalSamples) || 0;
    if (count <= 0) {
      for (let i = 0; i < list.length; i += 1) {
        if (list[i] && list[i].length) count += list[i].length;
      }
    }
    const decimate = sr > 48000 ? Math.max(2, Math.round(sr / 24000)) : 1;
    const outSr = Math.round(sr / decimate);
    const maxSamples = Math.floor(RECORD_MAX_PCM_BYTES / 2);
    const estimated = Math.floor(count / decimate);
    const outCount = Math.min(maxSamples, estimated);
    if (outCount <= 0) {
      return { buffer: new ArrayBuffer(0), blob: null, duration: 0, sampleRate: outSr, bytes: 0, maxPeak: 0 };
    }
    const dataBytes = outCount * 2;
    const buffer = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buffer);
    const writeAscii = function (offset, str) {
      for (let i = 0; i < str.length; i += 1) view.setUint8(offset + i, str.charCodeAt(i));
    };
    writeAscii(0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    writeAscii(8, 'WAVE');
    writeAscii(12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, outSr, true);
    view.setUint32(28, outSr * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeAscii(36, 'data');
    view.setUint32(40, dataBytes, true);

    let outIndex = 0;
    let srcIndex = 0;
    let maxPeak = 0;
    let acc = 0;
    let accCount = 0;
    for (let c = 0; c < list.length && outIndex < outCount; c += 1) {
      const chunk = list[c];
      if (!chunk || !chunk.length) continue;
      for (let j = 0; j < chunk.length && outIndex < outCount; j += 1) {
        const sample = Number(chunk[j]) || 0;
        const clamped = sample < -1 ? -1 : (sample > 1 ? 1 : sample);
        const absVal = clamped < 0 ? -clamped : clamped;
        if (absVal > maxPeak) maxPeak = absVal;
        acc += clamped;
        accCount += 1;
        srcIndex += 1;
        if (accCount >= decimate) {
          const avg = acc / accCount;
          const int16 = avg < 0 ? Math.round(avg * 32768) : Math.round(avg * 32767);
          view.setInt16(44 + outIndex * 2, Math.max(-32768, Math.min(32767, int16)), true);
          outIndex += 1;
          acc = 0;
          accCount = 0;
        }
      }
    }
    const actualDataBytes = outIndex * 2;
    if (actualDataBytes !== dataBytes) {
      view.setUint32(4, 36 + actualDataBytes, true);
      view.setUint32(40, actualDataBytes, true);
    }
    const finalBuffer = actualDataBytes === dataBytes ? buffer : buffer.slice(0, 44 + actualDataBytes);
    const blob = typeof Blob === 'function' ? new Blob([finalBuffer], { type: 'audio/wav' }) : null;
    return {
      buffer: finalBuffer,
      blob: blob,
      duration: outSr > 0 ? outIndex / outSr : 0,
      sampleRate: outSr,
      bytes: finalBuffer.byteLength,
      maxPeak: maxPeak,
    };
  }

  function updateRecordMeter(level) {
    const safe = clamp(Number(level) || 0, 0, 1);
    const pct = Math.round(safe * 100);
    if (els.recordMeterBar) {
      els.recordMeterBar.style.width = pct + '%';
      els.recordMeterBar.classList.toggle('is-hot', safe >= 0.92);
    }
    if (els.recordLevel) {
      els.recordLevel.textContent = '音量 ' + pct + '%';
    }
  }

  function syncRecordPanelVisibility() {
    if (!els.recordPanel) return;
    const statusVisible = !!(els.recordStatus && !els.recordStatus.hidden && els.recordStatus.textContent);
    const meterVisible = !!(els.recordMeter && !els.recordMeter.hidden);
    const cancelVisible = !!(els.btnRecordCancel && !els.btnRecordCancel.hidden);
    els.recordPanel.hidden = !(statusVisible || meterVisible || cancelVisible);
  }

  function setRecordStatus(message) {
    if (els.recordStatus) {
      if (!message) {
        els.recordStatus.textContent = '';
        els.recordStatus.hidden = true;
      } else {
        els.recordStatus.textContent = message;
        els.recordStatus.hidden = false;
      }
    }
    syncRecordPanelVisibility();
  }

  function setRecordingUi(active, pending) {
    const isActive = !!active;
    const isPending = !!pending && !isActive;
    if (els.btnRecord) {
      if (isActive) els.btnRecord.textContent = '■ 停止录音';
      else if (isPending) els.btnRecord.textContent = '… 请求权限';
      else els.btnRecord.textContent = '● 录音';
      els.btnRecord.setAttribute('aria-pressed', isActive ? 'true' : 'false');
      els.btnRecord.classList.toggle('is-recording', isActive);
      els.btnRecord.classList.toggle('is-pending', isPending);
    }
    if (els.btnRecordCancel) {
      els.btnRecordCancel.hidden = !(isActive || isPending);
    }
    if (els.recordMeter) {
      els.recordMeter.hidden = !isActive;
    }
    if (!isActive) {
      updateRecordMeter(0);
    }
    syncRecordPanelVisibility();
  }

  function stopRecordTracks(session) {
    if (!session || !session.stream) return;
    try {
      session.stream.getTracks().forEach(function (track) {
        if (session.onTrackEnded && typeof track.removeEventListener === 'function') {
          track.removeEventListener('ended', session.onTrackEnded);
        }
        track.stop();
      });
    } catch (error) {
      /* 忽略：轨道可能已停止 */
    }
  }

  function teardownWebAudio(session) {
    if (!session) return;
    try {
      if (session.processor) {
        session.processor.onaudioprocess = null;
        session.processor.disconnect();
      }
    } catch (error) { /* 忽略 */ }
    try { if (session.source) session.source.disconnect(); } catch (error) { /* 忽略 */ }
    try { if (session.gain) session.gain.disconnect(); } catch (error) { /* 忽略 */ }
    try {
      if (session.audioCtx && typeof session.audioCtx.close === 'function' && session.audioCtx.state !== 'closed') {
        session.audioCtx.close().catch(function () {});
      }
    } catch (error) { /* 忽略 */ }
    session.processor = null;
    session.source = null;
    session.gain = null;
    session.audioCtx = null;
  }

  function clearRecordTimer() {
    if (state.recordTimer) {
      clearInterval(state.recordTimer);
      state.recordTimer = 0;
    }
  }

  function finishRecording(options) {
    const opts = options || {};
    const session = state.recordSession;
    if (!session) {
      state.recordPending = false;
      clearRecordTimer();
      setRecordingUi(false, false);
      return Promise.resolve({ ok: false, message: 'no-recording' });
    }
    if (session.finished) return Promise.resolve({ ok: false, message: 'already-finished' });
    session.finished = true;
    state.recordSession = null;
    state.recordPending = false;
    clearRecordTimer();
    setRecordingUi(false, false);
    if (session.mode === 'webaudio') {
      teardownWebAudio(session);
    }
    stopRecordTracks(session);
    if (session.cancelled) {
      setRecordStatus('');
      return Promise.resolve({ ok: false, cancelled: true });
    }
    if (session.mode === 'native') {
      setRecordStatus('');
      return Promise.resolve({ ok: true, mode: 'native' });
    }
    let file = null;
    let seconds = Math.max(0, (Date.now() - session.startedAt) / 1000);
    let maxPeak = session.maxPeak || 0;
    if (session.mode === 'webaudio') {
      const encoded = encodePcmWav(session.chunks, session.totalSamples, session.sampleRate);
      if (!encoded.blob || !encoded.bytes || encoded.duration < RECORD_MIN_SECONDS) {
        const message = '录音为空或过短（不足 ' + RECORD_MIN_SECONDS.toFixed(2) + ' 秒），请延长录音后重试。';
        setRecordStatus('');
        showError(message);
        setStatus('录音失败');
        return Promise.resolve({ ok: false, message: message });
      }
      seconds = encoded.duration;
      maxPeak = Math.max(maxPeak, encoded.maxPeak || 0);
      file = new File([encoded.blob], '录音_' + formatDateStamp(new Date()) + '.wav', { type: 'audio/wav' });
    } else {
      const liveMime = (session.recorder && session.recorder.mimeType) || session.mime || '';
      const chunkType = (session.chunks.length && session.chunks[0].type) || '';
      const type = liveMime || chunkType || 'audio/webm';
      const blob = new Blob(session.chunks, { type: type });
      if (!blob.size || seconds < RECORD_MIN_SECONDS) {
        const message = !blob.size
          ? '录音为空：没有采集到音频数据，请检查麦克风后重试。'
          : '录音过短（不足 ' + RECORD_MIN_SECONDS.toFixed(2) + ' 秒），请延长录音后重试。';
        setRecordStatus('');
        showError(message);
        setStatus('录音失败');
        return Promise.resolve({ ok: false, message: message });
      }
      file = new File([blob], '录音_' + formatDateStamp(new Date()) + '.' + recordExtension(type), { type: blob.type || type });
    }
    const lowVolume = session.mode === 'webaudio' && maxPeak < RECORD_SILENCE_PEAK;
    const prefix = opts.interrupted ? '麦克风已断开，已保留已录部分（' : '录音完成（';
    setRecordStatus(prefix + formatTime(seconds) + '），正在分析…');
    return handleFile(file).then(function (result) {
      setRecordStatus('');
      if (lowVolume) {
        setStatus('录音完成，但音量极低（接近静音），请检查麦克风输入音量或是否静音。');
      } else if (opts.interrupted) {
        setStatus('麦克风已断开，已自动分析已录音频。');
      }
      return result;
    }).catch(function (error) {
      setRecordStatus('');
      throw error;
    });
  }

  function stopRecording() {
    const session = state.recordSession;
    if (!session) return Promise.resolve({ ok: false, message: 'not-recording' });
    if (session.mode === 'native') {
      if (session.stopping) return Promise.resolve({ ok: true });
      session.stopping = true;
      setRecordStatus('正在保存录音…');
      try {
        window.GTSAndroid.stopNativeRecord();
      } catch (error) {
        handleRecordError(error);
      }
      return Promise.resolve({ ok: true });
    }
    if (session.mode === 'mediarecorder' && session.recorder && session.recorder.state !== 'inactive') {
      try {
        session.recorder.stop();
      } catch (error) {
        return finishRecording();
      }
      return Promise.resolve({ ok: true });
    }
    return finishRecording();
  }

  function cancelRecording() {
    if (state.recordPending && !state.recordSession) {
      state.recordCancelRequested = true;
      state.recordPending = false;
      if (hasNativeAndroidRecorder()) {
        try { window.GTSAndroid.cancelNativeRecord(); } catch (error) { /* 忽略 */ }
      }
      clearRecordTimer();
      setRecordingUi(false, false);
      setRecordStatus('');
      setStatus('已取消本次录音。');
      return;
    }
    const session = state.recordSession;
    if (!session) return;
    session.cancelled = true;
    if (session.mode === 'native') {
      state.recordSession = null;
      state.recordPending = false;
      clearRecordTimer();
      setRecordingUi(false, false);
      setRecordStatus('');
      try { window.GTSAndroid.cancelNativeRecord(); } catch (error) { /* 忽略 */ }
      setStatus('已取消本次录音。');
      return;
    }
    if (session.mode === 'mediarecorder' && session.recorder && session.recorder.state !== 'inactive') {
      try {
        session.recorder.stop();
      } catch (error) {
        finishRecording();
      }
      setStatus('已取消本次录音。');
      return;
    }
    finishRecording();
    setStatus('已取消本次录音。');
  }

  function handleRecordError(error) {
    const name = error && error.name;
    let message = '无法开始录音：' + ((error && error.message) || '未知错误');
    if (name === 'NotAllowedError' || name === 'SecurityError') {
      message = OFFLINE_MODE
        ? '麦克风权限被拒绝：请在手机「设置 → 应用 → GuitarTab Studio → 权限」中允许麦克风后重试，或改用选择音频文件。'
        : '麦克风权限被拒绝：请在浏览器地址栏权限设置及系统隐私设置中允许本站使用麦克风后重试。';
    } else if (name === 'NotFoundError' || name === 'DevicesNotFoundError') {
      message = '未找到可用麦克风：请连接麦克风，或改用系统录音后上传。';
    } else if (name === 'NotReadableError' || name === 'TrackStartError') {
      message = '麦克风被占用或不可读：请关闭其他占用麦克风的程序后重试。';
    } else if (name === 'OverconstrainedError') {
      message = '麦克风不支持所需音频参数：请改用系统录音后上传。';
    }
    const session = state.recordSession;
    state.recordSession = null;
    state.recordPending = false;
    state.recordCancelRequested = false;
    clearRecordTimer();
    if (session) {
      session.finished = true;
      if (session.mode === 'webaudio') teardownWebAudio(session);
      stopRecordTracks(session);
    }
    setRecordingUi(false, false);
    setRecordStatus(message);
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

  function bindTrackEnded(session, stream) {
    if (!stream || typeof stream.getAudioTracks !== 'function') return;
    const handler = function () {
      if (state.recordSession === session && !session.finished && !session.cancelled) {
        finishRecording({ interrupted: true });
      }
    };
    session.onTrackEnded = handler;
    stream.getAudioTracks().forEach(function (track) {
      if (typeof track.addEventListener === 'function') {
        track.addEventListener('ended', handler);
      }
    });
  }

  function startRecordTimer(session) {
    clearRecordTimer();
    state.recordTimer = window.setInterval(function () {
      if (state.recordSession !== session || session.finished) {
        clearRecordTimer();
        return;
      }
      const seconds = (Date.now() - session.startedAt) / 1000;
      if (session.mode === 'native' && window.GTSAndroid && typeof window.GTSAndroid.getNativeRecordLevel === 'function') {
        try {
          session.currentLevel = Number(window.GTSAndroid.getNativeRecordLevel()) || 0;
        } catch (error) { /* 忽略 */ }
      }
      if (seconds >= RECORD_MAX_SECONDS) {
        setRecordStatus('已达到 5 分钟上限，正在停止并分析…');
        stopRecording();
        return;
      }
      updateRecordMeter(session.currentLevel || 0);
      setRecordStatus('录音中 ' + formatTime(seconds) + ' · 再次点击停止（最长 5 分钟）');
      if (els.btnRecord) els.btnRecord.textContent = '■ 停止 ' + formatTime(seconds);
    }, session.mode === 'native' ? 150 : 120);
  }

  function startNativeAndroidRecording() {
    state.recordPending = true;
    state.recordCancelRequested = false;
    setRecordingUi(false, true);
    setStatus('正在请求麦克风权限…');
    setRecordStatus('正在启动麦克风…');
    window.__gtsNativeRecordCallback = function (msg) {
      const event = msg && msg.event;
      if (event === 'started') {
        if (state.recordCancelRequested) {
          state.recordCancelRequested = false;
          state.recordPending = false;
          try { window.GTSAndroid.cancelNativeRecord(); } catch (error) { /* 忽略 */ }
          setRecordingUi(false, false);
          setRecordStatus('');
          return;
        }
        state.recordPending = false;
        const session = {
          mode: 'native',
          startedAt: Date.now(),
          sampleRate: Number(msg.sampleRate) || 22050,
          currentLevel: 0,
          finished: false,
          cancelled: false,
          stopping: false,
        };
        state.recordSession = session;
        setRecordingUi(true, false);
        setStatus('录音中…再次点击「停止」结束并自动分析，或点「取消」丢弃');
        startRecordTimer(session);
        return;
      }
      if (event === 'stopped') {
        const session = state.recordSession;
        const wasCancelled = !!(session && session.cancelled) || state.recordCancelRequested;
        state.recordSession = null;
        state.recordPending = false;
        state.recordCancelRequested = false;
        clearRecordTimer();
        setRecordingUi(false, false);
        if (wasCancelled) {
          setRecordStatus('');
          return;
        }
        const seconds = Number(msg.duration) || 0;
        const maxPeak = Number(msg.maxPeak) || 0;
        const filename = String(msg.filename || ('录音_' + formatDateStamp(new Date()) + '.wav'));
        const url = String(msg.url || '');
        if (!url) {
          handleRecordError(new Error('未获取到录音文件地址'));
          return;
        }
        setRecordStatus('录音完成（' + formatTime(seconds) + '），正在分析…');
        fetch(url, { cache: 'no-store' }).then(function (resp) {
          if (!resp.ok) throw new Error('读取录音失败（HTTP ' + resp.status + '）');
          return resp.blob();
        }).then(function (blob) {
          const file = new File([blob], filename, { type: 'audio/wav' });
          return handleFile(file);
        }).then(function () {
          setRecordStatus('');
          if (maxPeak < RECORD_SILENCE_PEAK) {
            setStatus('录音完成，但音量极低（接近静音），请检查麦克风是否静音。');
          }
        }).catch(function (error) {
          handleRecordError(error);
        });
        return;
      }
      if (event === 'cancelled') {
        state.recordSession = null;
        state.recordPending = false;
        state.recordCancelRequested = false;
        clearRecordTimer();
        setRecordingUi(false, false);
        setRecordStatus('');
        setStatus('已取消本次录音。');
        return;
      }
      if (event === 'error') {
        handleRecordError(new Error((msg && msg.message) || '原生录音失败'));
      }
    };
    try {
      window.GTSAndroid.startNativeRecord();
    } catch (error) {
      handleRecordError(error);
    }
  }

  function startMediaRecorderSession(stream) {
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
      mode: 'mediarecorder',
      recorder: recorder,
      stream: stream,
      chunks: [],
      startedAt: Date.now(),
      mime: recorder.mimeType || mime || '',
      currentLevel: 0,
      maxPeak: 0,
      finished: false,
      cancelled: false,
    };
    state.recordSession = session;
    bindTrackEnded(session, stream);
    recorder.addEventListener('dataavailable', function (event) {
      if (event.data && event.data.size) session.chunks.push(event.data);
    });
    recorder.addEventListener('stop', function () { finishRecording(); });
    recorder.addEventListener('error', function (event) { handleRecordError(event.error || event); });
    try {
      recorder.start(250);
    } catch (error) {
      try {
        recorder.start();
      } catch (fallbackError) {
        state.recordSession = null;
        stopRecordTracks(session);
        handleRecordError(fallbackError);
        return;
      }
    }
    setRecordingUi(true, false);
    setStatus('录音中…再次点击「停止」结束并自动分析，或点「取消」丢弃');
    startRecordTimer(session);
  }

  function startWebAudioSession(audioCtx, stream) {
    const source = audioCtx.createMediaStreamSource(stream);
    if (typeof audioCtx.createScriptProcessor !== 'function') {
      throw new Error('不支持 ScriptProcessorNode');
    }
    const processor = audioCtx.createScriptProcessor(4096, 1, 1);
    const gain = audioCtx.createGain();
    gain.gain.value = 0;
    const session = {
      mode: 'webaudio',
      audioCtx: audioCtx,
      source: source,
      processor: processor,
      gain: gain,
      stream: stream,
      chunks: [],
      totalSamples: 0,
      sampleRate: audioCtx.sampleRate || 44100,
      startedAt: Date.now(),
      currentLevel: 0,
      maxPeak: 0,
      finished: false,
      cancelled: false,
    };
    const maxSamples = Math.floor(RECORD_MAX_PCM_BYTES / 2);
    processor.onaudioprocess = function (event) {
      if (state.recordSession !== session || session.finished || session.cancelled) return;
      const input = event.inputBuffer.getChannelData(0);
      if (!input || !input.length) return;
      const copy = new Float32Array(input);
      const stats = computeChunkLevel(copy);
      session.currentLevel = stats.level;
      if (stats.peak > session.maxPeak) session.maxPeak = stats.peak;
      if (session.totalSamples + copy.length > maxSamples) {
        const remain = maxSamples - session.totalSamples;
        if (remain > 0) {
          session.chunks.push(copy.subarray(0, remain));
          session.totalSamples += remain;
        }
        setRecordStatus('已达到录音体积上限，正在停止并分析…');
        stopRecording();
        return;
      }
      session.chunks.push(copy);
      session.totalSamples += copy.length;
    };
    source.connect(processor);
    processor.connect(gain);
    gain.connect(audioCtx.destination);
    state.recordSession = session;
    bindTrackEnded(session, stream);
    setRecordingUi(true, false);
    setStatus('录音中…再次点击「停止」结束并自动分析，或点「取消」丢弃');
    startRecordTimer(session);
  }

  function startRecording() {
    if (state.recordSession) {
      stopRecording();
      return;
    }
    if (state.recordPending) {
      setStatus('正在等待麦克风权限授权…');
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
    if (els.audio && !els.audio.paused) {
      els.audio.pause();
    }
    if (hasNativeAndroidRecorder()) {
      startNativeAndroidRecording();
      return;
    }
    let audioCtx = null;
    if (hasWebAudioCapture()) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      try {
        audioCtx = new AudioCtx();
      } catch (error) {
        audioCtx = null;
      }
    }
    state.recordPending = true;
    state.recordCancelRequested = false;
    setRecordingUi(false, true);
    setStatus('正在请求麦克风权限…');
    setRecordStatus('正在请求麦克风权限…');
    requestMicrophone().then(function (stream) {
      if (state.recordCancelRequested) {
        state.recordCancelRequested = false;
        state.recordPending = false;
        stopRecordTracks({ stream: stream });
        if (audioCtx && typeof audioCtx.close === 'function' && audioCtx.state !== 'closed') {
          audioCtx.close().catch(function () {});
        }
        setRecordingUi(false, false);
        setRecordStatus('');
        return;
      }
      state.recordPending = false;
      if (audioCtx) {
        const resumePromise = audioCtx.state === 'suspended' && typeof audioCtx.resume === 'function'
          ? audioCtx.resume()
          : Promise.resolve();
        Promise.resolve(resumePromise).then(function () {
          if (state.recordCancelRequested) {
            state.recordCancelRequested = false;
            stopRecordTracks({ stream: stream });
            if (typeof audioCtx.close === 'function' && audioCtx.state !== 'closed') {
              audioCtx.close().catch(function () {});
            }
            setRecordingUi(false, false);
            setRecordStatus('');
            return;
          }
          try {
            startWebAudioSession(audioCtx, stream);
          } catch (error) {
            if (typeof audioCtx.close === 'function' && audioCtx.state !== 'closed') {
              audioCtx.close().catch(function () {});
            }
            if (typeof window.MediaRecorder === 'function') {
              startMediaRecorderSession(stream);
            } else {
              stopRecordTracks({ stream: stream });
              handleRecordError(error);
            }
          }
        }).catch(function () {
          if (typeof audioCtx.close === 'function' && audioCtx.state !== 'closed') {
            audioCtx.close().catch(function () {});
          }
          if (typeof window.MediaRecorder === 'function') {
            startMediaRecorderSession(stream);
          } else {
            stopRecordTracks({ stream: stream });
            handleRecordError(new Error('音频上下文无法启动'));
          }
        });
        return;
      }
      startMediaRecorderSession(stream);
    }).catch(function (error) {
      if (audioCtx && typeof audioCtx.close === 'function' && audioCtx.state !== 'closed') {
        audioCtx.close().catch(function () {});
      }
      handleRecordError(error);
    });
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
        updateImportHint({ mode: 'offline' });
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
        updateImportHint(state.environment || { mode: 'server' });
        return data;
      });
    }).catch(function () {
      clearTimeout(timer);
      state.health = null;
      if (els.healthDot) els.healthDot.className = 'health-dot is-bad';
      if (els.healthText) {
        els.healthText.textContent = '后端未连接（请运行 guitar-tab\\start.cmd，macOS/Linux 用 start.sh）';
      }
      updateImportHint(state.environment || { mode: 'server' });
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
    if (els.btnImportUrl) els.btnImportUrl.addEventListener('click', function () { importFromUrl(); });
    if (els.importUrl) {
      els.importUrl.addEventListener('keydown', function (event) {
        if (event.key === 'Enter') {
          event.preventDefault();
          importFromUrl();
        }
      });
    }
    window.addEventListener('focus', function () { scheduleNativeShareCheck(150); });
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
    if (els.btnRecordCancel) els.btnRecordCancel.addEventListener('click', function () { cancelRecording(); });
    window.addEventListener('pagehide', function () {
      if (state.recordSession || state.recordPending) cancelRecording();
    });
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
      els.waveWrap.addEventListener('mousemove', function (event) {
        if (!state.duration || !state.result) return;
        const rect = els.waveform.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
        setHoverIndex(findNearestNoteAtTime(ratio * state.duration));
      });
      els.waveWrap.addEventListener('mouseleave', function () {
        if (state.hoverIndex >= 0) setHoverIndex(-1);
      });
      els.waveWrap.addEventListener('click', function (event) {
        if (!state.duration) return;
        const rect = els.waveform.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
        const targetTime = ratio * state.duration;
        seekTo(targetTime);
        if (state.result) {
          const hit = findNearestNoteAtTime(targetTime);
          if (hit >= 0) selectNote(hit, { seek: false });
        }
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
    if (els.btnTabView) els.btnTabView.addEventListener('click', function () {
      setTabViewMode(state.tabViewMode === 'refined' ? 'standard' : 'refined');
    });
    if (els.btnLoopPhrase) els.btnLoopPhrase.addEventListener('click', function () {
      toggleLoopPhrase();
    });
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
      if (event.defaultPrevented) return;
      if (isInteractiveTarget(event.target)) return;
      if (event.key === 'Escape') {
        if (state.loopRange || state.techniqueFilter !== 'all' || state.selectedIndex >= 0 || state.hoverIndex >= 0) {
          state.loopRange = null;
          state.techniqueFilter = 'all';
          state.selectedIndex = -1;
          state.hoverIndex = -1;
          updateLoopButton();
          renderTechniqueBar();
          syncHighlight();
        }
        return;
      }
      if (!state.result || !state.fileUrl) return;
      if (event.key === 'ArrowLeft') {
        event.preventDefault();
        stepNote(-1);
        return;
      }
      if (event.key === 'ArrowRight') {
        event.preventDefault();
        stepNote(1);
        return;
      }
      if (event.code !== 'Space' && event.key !== ' ' && event.key !== 'Spacebar') return;
      // 焦点在按钮/链接/输入框/拖放区时把空格留给控件本身（t14 F1）。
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
      importing: state.importing,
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
      importUrl: function (text) { return importFromUrl(text); },
      checkNativeShare: checkNativeShare,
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
      techniques: function () { return state.techniques; },
      selectNote: selectNote,
      setTechniqueFilter: setTechniqueFilter,
      setTabViewMode: setTabViewMode,
      toggleLoopPhrase: toggleLoopPhrase,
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
      encodePcmWav: encodePcmWav,
      recordExtension: recordExtension,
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
      importPanel: $('import-panel'),
      importUrl: $('import-url'),
      btnImportUrl: $('btn-import-url'),
      importStatus: $('import-status'),
      btnRecord: $('btn-record'),
      btnRecordCancel: $('btn-record-cancel'),
      recordPanel: $('record-panel'),
      recordMeter: $('record-meter'),
      recordMeterBar: $('record-meter-bar'),
      recordLevel: $('record-level'),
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
      btnTabView: $('btn-tab-view'),
      btnLoopPhrase: $('btn-loop-phrase'),
      techniqueBar: $('technique-bar'),
      fingeringInspector: $('fingering-inspector'),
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
    window.__gtsNativeShareCallback = function () { scheduleNativeShareCheck(30); };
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
        scheduleNativeShareCheck(120);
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
    scheduleNativeShareCheck(250);
    if (isDebugMode()) exposeTestApi();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
