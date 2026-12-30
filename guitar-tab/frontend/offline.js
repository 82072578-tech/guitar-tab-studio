/* GuitarTab Studio 离线分析引擎（Android / Pyodide 版）。
 *
 * 仅在 `?offline=1` 时由 app.js 动态加载。全部计算在浏览器内完成：
 *   Web Audio / WAV 解析 → 单声道 22050 Hz 重采样 → Pyodide(CPython)+numpy
 *   → backend.pipeline（与桌面/HTTP 完全同一套 Python 实现）。
 *
 * 对外接口：window.GTSOffline = { preload, transcribe, exportPdf, runtime, version }
 */
'use strict';

(function () {
  var PYODIDE_DIR = '/pyodide/';
  var BACKEND_FILES = [
    '__init__.py',
    'constants.py',
    'frames.py',
    'denoise.py',
    'onset.py',
    'pitch.py',
    'tab.py',
    'techniques.py',
    'chords.py',
    'effects.py',
    'pipeline.py',
    'offline_entry.py',
  ];
  var TARGET_SR = 22050;
  var SAMPLES_PATH = '/tmp/guitar-tab-offline.f32';
  var FLOAT32_BYTES = 4;
  var PDF_MODULES = ['pdf_export.py', 'pdf_font.py'];
  var enginePromise = null;
  var pdfModulesPy = null;
  var audioContext = null;
  var readyStatus = null;

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var existing = document.querySelector('script[data-gts-src="' + src + '"]');
      if (existing) { existing.addEventListener('load', function () { resolve(); }); return; }
      var script = document.createElement('script');
      script.src = src;
      script.async = true;
      script.setAttribute('data-gts-src', src);
      script.onload = function () { resolve(); };
      script.onerror = function () { reject(new Error('无法加载 ' + src)); };
      document.head.appendChild(script);
    });
  }

  function ensureEngine() {
    if (enginePromise) return enginePromise;
    enginePromise = (async function () {
      if (typeof WebAssembly !== 'object' || typeof WebAssembly.instantiate !== 'function') {
        throw new Error('当前 Android WebView 过旧，不支持 WebAssembly，无法运行离线引擎。请更新「Android System WebView」或使用较新的手机。');
      }
      if (typeof window.loadPyodide !== 'function') {
        await loadScript(PYODIDE_DIR + 'pyodide.js');
      }
      var py = await window.loadPyodide({ indexURL: PYODIDE_DIR });
      await py.loadPackage('numpy');
      py.FS.mkdirTree('/home/pyodide/backend');
      for (var index = 0; index < BACKEND_FILES.length; index += 1) {
        var name = BACKEND_FILES[index];
        var response = await fetch('/backend/' + name, { cache: 'no-store' });
        if (!response.ok) throw new Error('缺少离线模块 /backend/' + name + '（HTTP ' + response.status + '）');
        py.FS.writeFile('/home/pyodide/backend/' + name, await response.text());
      }
      py.runPython("import sys\nif '/home/pyodide' not in sys.path: sys.path.insert(0, '/home/pyodide')");
      var status = JSON.parse(py.runPython(
        "import backend.offline_entry as oe\noe.status()"
      ));
      readyStatus = status;
      return { py: py, status: status };
    })();
    enginePromise.catch(function () { enginePromise = null; });
    return enginePromise;
  }

  /* ------------------------------------------------------------------ 解码 */

  function decodeWav(buffer) {
    var view = new DataView(buffer);
    if (buffer.byteLength < 44) throw new Error('WAV 太短');
    if (view.getUint32(0, false) !== 0x52494646 || view.getUint32(8, false) !== 0x57415645) {
      throw new Error('不是 WAV');
    }
    var offset = 12;
    var fmt = null;
    var dataOffset = -1;
    var dataSize = 0;
    while (offset + 8 <= buffer.byteLength) {
      var id = view.getUint32(offset, false);
      var size = view.getUint32(offset + 4, true);
      var body = offset + 8;
      if (id === 0x666d7420 && body + 16 <= buffer.byteLength) {
        var formatTag = view.getUint16(body, true);
        if (formatTag === 0xfffe && size >= 40 && body + 26 <= buffer.byteLength) {
          formatTag = view.getUint16(body + 24, true);
        }
        fmt = {
          format: formatTag,
          channels: view.getUint16(body + 2, true),
          sampleRate: view.getUint32(body + 4, true),
          blockAlign: view.getUint16(body + 12, true),
          bits: view.getUint16(body + 14, true),
        };
      } else if (id === 0x64617461) {
        dataOffset = body;
        var avail = Math.max(0, buffer.byteLength - body);
        dataSize = (size === 0xffffffff || size > avail) ? avail : size;
      }
      offset = body + size + (size % 2);
      if (size === 0xffffffff) break;
    }
    if (!fmt || dataOffset < 0 || fmt.blockAlign <= 0 || fmt.channels <= 0 || fmt.sampleRate <= 0 || fmt.bits <= 0) {
      throw new Error('WAV 缺少 fmt/data');
    }
    var frames = Math.floor(dataSize / fmt.blockAlign);
    if (frames <= 0) throw new Error('WAV 没有采样');
    var out = new Float32Array(frames);
    var channels = fmt.channels;
    var bits = fmt.bits;
    var format = fmt.format;
    for (var frame = 0; frame < frames; frame += 1) {
      var base = dataOffset + frame * fmt.blockAlign;
      var sum = 0;
      for (var channel = 0; channel < channels; channel += 1) {
        var at = base + channel * (bits / 8);
        if (format === 1) {
          if (bits === 8) sum += (view.getUint8(at) - 128) / 128;
          else if (bits === 16) sum += view.getInt16(at, true) / 32768;
          else if (bits === 24) {
            var raw24 = view.getUint8(at) | (view.getUint8(at + 1) << 8) | (view.getUint8(at + 2) << 16);
            if (raw24 & 0x800000) raw24 |= ~0xffffff;
            sum += raw24 / 8388608;
          } else if (bits === 32) sum += view.getInt32(at, true) / 2147483648;
          else throw new Error('不支持的 WAV 位深 ' + bits);
        } else if (format === 3 && bits === 32) {
          sum += view.getFloat32(at, true);
        } else {
          throw new Error('不支持的 WAV 编码 format=' + format + ' bits=' + bits);
        }
      }
      out[frame] = sum / channels;
    }
    return {
      sampleRate: fmt.sampleRate,
      samples: out,
      channels: channels,
      format: 'WAV',
      bits: bits,
      codec: format === 3 ? 'PCM float' : 'PCM',
    };
  }

  function getAudioContext() {
    if (audioContext) return audioContext;
    var Ctor = window.AudioContext || window.webkitAudioContext;
    if (!Ctor) throw new Error('当前 WebView 不支持 Web Audio，无法解码该格式');
    audioContext = new Ctor();
    return audioContext;
  }

  function formatFromName(name) {
    var text = String(name || '');
    var dot = text.lastIndexOf('.');
    return dot >= 0 ? text.slice(dot + 1).toUpperCase() : '音频';
  }

  async function decodeWithWebAudio(buffer, filename) {
    var context = getAudioContext();
    if (context.state === 'suspended' && typeof context.resume === 'function') {
      try {
        await context.resume();
      } catch (resumeError) {
        /* 部分浏览器允许在 suspended 状态继续解码 */
      }
    }
    var decoded;
    try {
      decoded = await context.decodeAudioData(buffer.slice(0));
    } catch (decodeError) {
      throw new Error('音频解码失败：当前浏览器无法解析该音频格式，请尝试 WAV / MP3 / FLAC / M4A / OGG / WEBM，或使用内置录音。');
    }
    var channels = decoded.numberOfChannels;
    var length = decoded.length;
    var out = new Float32Array(length);
    for (var channel = 0; channel < channels; channel += 1) {
      var data = decoded.getChannelData(channel);
      for (var i = 0; i < length; i += 1) out[i] += data[i];
    }
    if (channels > 1) {
      for (var j = 0; j < length; j += 1) out[j] /= channels;
    }
    return {
      sampleRate: decoded.sampleRate,
      samples: out,
      channels: channels,
      format: formatFromName(filename),
      bits: null,
      codec: formatFromName(filename),
    };
  }

  function resampleLinear(samples, srcSr, dstSr) {
    if (!samples || !samples.length || srcSr === dstSr) return samples;
    var ratio = srcSr / dstSr;
    var src = samples;
    if (ratio > 1.05) {
      var width = Math.max(1, Math.round(ratio));
      if (width > 1 && samples.length >= width) {
        var half = Math.floor(width / 2);
        var filtered = new Float32Array(samples.length);
        for (var f = 0; f < samples.length; f += 1) {
          var start = Math.max(0, f - half);
          var end = Math.min(samples.length, start + width);
          var sum = 0;
          for (var k = start; k < end; k += 1) sum += samples[k];
          filtered[f] = sum / (end - start);
        }
        src = filtered;
      }
    }
    var outLength = Math.max(1, Math.round(src.length / ratio));
    var out = new Float32Array(outLength);
    var last = src.length - 1;
    for (var i = 0; i < outLength; i += 1) {
      var pos = i * ratio;
      var i0 = Math.floor(pos);
      if (i0 > last) i0 = last;
      var i1 = i0 < last ? i0 + 1 : last;
      var frac = pos - Math.floor(pos);
      out[i] = src[i0] * (1 - frac) + src[i1] * frac;
    }
    return out;
  }

  async function resampleTo22050(audio, onProgress) {
    if (audio.sampleRate === TARGET_SR) return audio.samples;
    onProgress('正在重采样到 ' + TARGET_SR + ' Hz…');
    var length = Math.max(1, Math.round(audio.samples.length * TARGET_SR / audio.sampleRate));
    var OfflineCtor = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    if (!OfflineCtor) {
      return resampleLinear(audio.samples, audio.sampleRate, TARGET_SR);
    }
    try {
      var offline = new OfflineCtor(1, length, TARGET_SR);
      var sourceBuffer;
      if (typeof AudioBuffer === 'function') {
        sourceBuffer = new AudioBuffer({
          length: audio.samples.length,
          sampleRate: audio.sampleRate,
          numberOfChannels: 1,
        });
      } else {
        var tmpCtor = window.AudioContext || window.webkitAudioContext;
        var tmp = new tmpCtor({ sampleRate: audio.sampleRate });
        sourceBuffer = tmp.createBuffer(1, audio.samples.length, audio.sampleRate);
        tmp.close();
      }
      sourceBuffer.getChannelData(0).set(audio.samples);
      var source = offline.createBufferSource();
      source.buffer = sourceBuffer;
      source.connect(offline.destination);
      source.start();
      var rendered = await offline.startRendering();
      return rendered.getChannelData(0);
    } catch (offlineError) {
      return resampleLinear(audio.samples, audio.sampleRate, TARGET_SR);
    }
  }

  var rawDecodeCache = null;
  try {
    if (typeof WeakMap === 'function') rawDecodeCache = new WeakMap();
  } catch (cacheError) {
    rawDecodeCache = null;
  }

  function decodeRaw(file, onProgress) {
    var report = typeof onProgress === 'function' ? onProgress : function () {};
    if (rawDecodeCache && rawDecodeCache.has(file)) return rawDecodeCache.get(file);
    var promise = (async function () {
      report('正在读取音频文件…');
      var buffer = await file.arrayBuffer();
      var audio = null;
      try {
        audio = decodeWav(buffer);
      } catch (wavError) {
        audio = null;
      }
      if (!audio) {
        report('正在解码 ' + (file.name || '音频') + '…');
        audio = await decodeWithWebAudio(buffer, file.name);
      }
      if (!audio.samples.length) throw new Error('未能解码出音频样本');
      return audio;
    })();
    if (rawDecodeCache) {
      rawDecodeCache.set(file, promise);
      promise.catch(function () {
        if (rawDecodeCache) rawDecodeCache.delete(file);
      });
    }
    return promise;
  }

  async function decodeFile(file, onProgress) {
    var audio = await decodeRaw(file, onProgress);
    var samples = await resampleTo22050(audio, onProgress);
    if (!samples.length) throw new Error('重采样后音频为空');
    return samples;
  }

  async function audioInfo(file) {
    var audio = await decodeRaw(file);
    var duration = audio.sampleRate > 0 ? audio.samples.length / audio.sampleRate : 0;
    return {
      ok: true,
      format: audio.format || formatFromName(file.name),
      duration: duration,
      sample_rate: audio.sampleRate,
      channels: audio.channels || 1,
      bits: audio.bits || null,
      codec: audio.codec || audio.format || formatFromName(file.name),
      source: 'webview',
    };
  }

  /* --------------------------------------------------------------- Pyodide */

  async function transcribe(file, params, onProgress) {
    var report = typeof onProgress === 'function' ? onProgress : function () {};
    report('正在启动离线引擎（首次加载约 5–15 秒）…');
    var engine = await ensureEngine();
    var py = engine.py;
    var runtime = engine.status || {};
    var runtimeLabel = 'Pyodide ' + (runtime.pyodide || runtime.version || '') +
      ' / Python ' + (runtime.python || '') + ' / numpy ' + (runtime.numpy || '');
    report('离线引擎就绪（' + runtimeLabel + '）');
    var samples = await decodeFile(file, report);
    report('正在本地分析：底噪抑制 → 起音 → 音高 → 指法 → TAB → 和弦/效果器…');
    var bytes = new Uint8Array(samples.length * FLOAT32_BYTES);
    var view = new DataView(bytes.buffer);
    for (var index = 0; index < samples.length; index += 1) {
      view.setFloat32(index * FLOAT32_BYTES, samples[index], true);
    }
    py.FS.writeFile(SAMPLES_PATH, bytes);
    py.globals.set('gts_path', SAMPLES_PATH);
    py.globals.set('gts_instrument', String(params.instrument || 'electric'));
    py.globals.set('gts_tuning', String(params.tuning || 'standard'));
    py.globals.set('gts_capo', Number(params.capo) || 0);
    py.globals.set('gts_quantize', Number(params.quantize));
    py.globals.set('gts_bpm', params.bpm === null || params.bpm === undefined ? -1 : Number(params.bpm));
    py.globals.set('gts_filename', String(file.name || 'offline.wav'));
    var startedAt = (window.performance && performance.now) ? performance.now() : Date.now();
    var raw = py.runPython(
      "import backend.offline_entry as oe\n" +
      "oe.transcribe_f32(gts_path, sr=22050, instrument=gts_instrument, tuning=gts_tuning, capo=int(gts_capo), " +
      "quantize=int(gts_quantize), bpm=(None if gts_bpm < 0 else float(gts_bpm)), filename=gts_filename)"
    );
    var envelope = JSON.parse(raw);
    if (!envelope.ok) throw new Error(envelope.error || '离线分析失败');
    var result = envelope.result;
    result.meta.offline = true;
    result.meta.offline_engine = runtimeLabel;
    result.meta.offline_wall_ms = Math.round(((window.performance && performance.now) ? performance.now() : Date.now()) - startedAt);
    return result;
  }

  function preload() {
    return ensureEngine().then(function () { return true; });
  }

  /* --------------------------------------------------------------- PDF 导出 */

  async function ensurePdfModules(py) {
    if (pdfModulesPy === py) return;
    for (var index = 0; index < PDF_MODULES.length; index += 1) {
      var name = PDF_MODULES[index];
      var response = await fetch('/backend/' + name, { cache: 'no-store' });
      if (!response.ok) throw new Error('缺少离线模块 /backend/' + name + '（HTTP ' + response.status + '）');
      py.FS.writeFile('/home/pyodide/backend/' + name, await response.text());
    }
    pdfModulesPy = py;
  }

  async function exportPdf(kind, result, filename) {
    var engine = await ensureEngine();
    var py = engine.py;
    await ensurePdfModules(py);
    py.globals.set('gts_pdf_kind', String(kind || ''));
    py.globals.set('gts_pdf_result', JSON.stringify(result === undefined ? null : result));
    py.globals.set('gts_pdf_filename', String(filename || ''));
    var raw = py.runPython(
      "import backend.offline_entry as oe\n" +
      "oe.export_pdf(gts_pdf_kind, gts_pdf_result, gts_pdf_filename)"
    );
    var payload = JSON.parse(raw);
    if (!payload.ok) throw new Error(payload.error || 'PDF 生成失败');
    return { filename: payload.filename, base64: payload.base64, bytes: payload.bytes };
  }

  function runtime() {
    return Promise.resolve(readyStatus);
  }

  window.GTSOffline = {
    preload: preload,
    transcribe: transcribe,
    audioInfo: audioInfo,
    exportPdf: exportPdf,
    runtime: runtime,
    version: 'pyodide-0.28.2+numpy-2.2.5',
  };
})();
