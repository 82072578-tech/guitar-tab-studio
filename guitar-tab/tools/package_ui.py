#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""将 GuitarTab Studio 的 Web 前端 UI 单独打包为独立可预览/可集成的 zip 包。

特点：
- 仅使用 Python 标准库，无硬编码用户路径；
- 不修改原仓库中 guitar-tab/frontend/ 或 guitar-tab/dist/SHA256SUMS.txt；
- 在包内生成零依赖适配层 ui-adapter.js，支持：
  1. 双击 index.html（file://）直接离线预览（自动模拟 API 与合成示例音频）；
  2. 通过静态服务器加 ?mock=1 / ?preview=1 强制预览；
  3. 通过 ?api=<origin> 或 window.GTS_API_BASE 接入真实后端，或移除 ui-adapter.js 做原生集成。

用法：
    python guitar-tab/tools/package_ui.py
    python guitar-tab/tools/package_ui.py --out path/to/ui.zip --extract-dir path/to/dir
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
ASSETS_DIR = ROOT / "assets"
DEFAULT_OUT = ROOT / "dist" / "GuitarTabStudio-ui-standalone.zip"
ARCHIVE_PREFIX = "GuitarTabStudio-ui"

ICON_FILES = (
    "apple-touch-icon.png",
    "guitar.ico",
    "icon-192.png",
    "icon-512.png",
    "icon-512-maskable.png",
)

STATIC_ASSET_REPLACEMENTS = (
    ("/static/manifest.webmanifest", "./manifest.webmanifest"),
    ("/static/apple-touch-icon.png", "./apple-touch-icon.png"),
    ("/static/icon-192.png", "./icon-192.png"),
    ("/static/styles.css", "./styles.css"),
    ("/static/app.js", "./app.js"),
)


UI_ADAPTER_JS = r"""/* GuitarTab Studio 独立 UI 适配层（零依赖、不侵入 app.js）。
 *
 * 运行模式优先级：
 *   1. 查询参数 ?mock=0                → 强制关闭模拟模式（直连真实后端）；
 *   2. 查询参数 ?mock=1 或 ?preview=1  → 强制开启独立 UI 预览模式；
 *   3. 当前协议为 file: 且未设置 apiBase → 自动开启独立 UI 预览模式；
 *   4. 其余情况                        → 直连真实后端（支持 ?api=<origin> 或 window.GTS_API_BASE）。
 *
 * 本文件仅通过包装 window.fetch 拦截 /api/*、/assets/*、/static/* 请求，
 * 保持原始 app.js 与 styles.css 零修改。
 */
'use strict';

(function () {
  if (typeof window === 'undefined' || typeof window.fetch !== 'function') {
    return;
  }

  var origFetch = window.fetch.bind(window);
  var startedAt = Date.now();

  var TUNINGS = {
    standard: {
      label: '标准调弦',
      names: ['e', 'B', 'G', 'D', 'A', 'E'],
      midi: [64, 59, 55, 50, 45, 40],
    },
    drop_d: {
      label: 'Drop D',
      names: ['e', 'B', 'G', 'D', 'A', 'D'],
      midi: [64, 59, 55, 50, 45, 38],
    },
    eb_standard: {
      label: '降半音（Eb）',
      names: ['Eb', 'Bb', 'Gb', 'Db', 'Ab', 'Eb'],
      midi: [63, 58, 54, 49, 44, 39],
    },
    d_standard: {
      label: 'D 标准调弦',
      names: ['D', 'A', 'F', 'C', 'G', 'D'],
      midi: [62, 57, 53, 48, 43, 38],
    },
    dadgad: {
      label: 'DADGAD',
      names: ['D', 'A', 'G', 'D', 'A', 'D'],
      midi: [62, 57, 55, 50, 45, 38],
    },
    open_d: {
      label: 'Open D',
      names: ['D', 'A', 'F#', 'D', 'A', 'D'],
      midi: [62, 57, 54, 50, 45, 38],
    },
    open_g: {
      label: 'Open G',
      names: ['D', 'B', 'G', 'D', 'G', 'D'],
      midi: [62, 59, 55, 50, 43, 38],
    },
  };

  var INSTRUMENT_LABELS = {
    electric: '电吉他',
    acoustic: '木吉他（原声）',
  };

  var VALID_QUANTIZE = [0, 4, 8, 16, 32];
  var MAX_FRET = 24;
  var CAPO_MAX = 12;
  var BPM_MIN = 30;
  var BPM_MAX = 300;
  var SR = 22050;
  var PREVIEW_WARNING = '当前为纯前端 UI 独立预览模式（模拟分析数据）；接入后端服务可启用真实音频转写。';

  var DEMO_NOTES = {
    electric: [
      { start: 0.0, duration: 0.45, midi: 64, velocity: 96, confidence: 0.96 },
      { start: 0.5, duration: 0.40, midi: 59, velocity: 88, confidence: 0.93 },
      { start: 1.0, duration: 0.45, midi: 55, velocity: 92, confidence: 0.91 },
      { start: 1.5, duration: 0.40, midi: 60, velocity: 90, confidence: 0.89 },
      { start: 2.0, duration: 0.45, midi: 62, velocity: 94, confidence: 0.92 },
      { start: 2.5, duration: 0.40, midi: 67, velocity: 97, confidence: 0.95 },
      { start: 3.0, duration: 0.45, midi: 64, velocity: 95, confidence: 0.97 },
      { start: 3.5, duration: 0.40, midi: 57, velocity: 87, confidence: 0.88 },
    ],
    acoustic: [
      { start: 0.0, duration: 0.45, midi: 55, velocity: 90, confidence: 0.95 },
      { start: 0.5, duration: 0.40, midi: 59, velocity: 86, confidence: 0.93 },
      { start: 1.0, duration: 0.45, midi: 62, velocity: 91, confidence: 0.94 },
      { start: 1.5, duration: 0.40, midi: 67, velocity: 94, confidence: 0.96 },
      { start: 2.0, duration: 0.45, midi: 52, velocity: 88, confidence: 0.92 },
      { start: 2.5, duration: 0.40, midi: 59, velocity: 87, confidence: 0.93 },
      { start: 3.0, duration: 0.45, midi: 64, velocity: 93, confidence: 0.95 },
      { start: 3.5, duration: 0.40, midi: 67, velocity: 95, confidence: 0.96 },
    ],
  };

  function getParams() {
    try {
      return new URLSearchParams(window.location.search || '');
    } catch (error) {
      return new URLSearchParams();
    }
  }

  function stripTrailingSlash(url) {
    return String(url || '').trim().replace(/\/+$/, '');
  }

  var query = getParams();
  var apiBase = stripTrailingSlash(query.get('api') || window.GTS_API_BASE || '');
  var mockParam = query.get('mock');
  var previewParam = query.get('preview');
  var isFileProtocol = String((window.location && window.location.protocol) || '') === 'file:';

  var mockEnabled;
  if (mockParam === '0') {
    mockEnabled = false;
  } else if (mockParam === '1' || previewParam === '1') {
    mockEnabled = true;
  } else if (isFileProtocol && !apiBase) {
    mockEnabled = true;
  } else {
    mockEnabled = false;
  }

  window.GTS_UI_ADAPTER = {
    mode: mockEnabled ? 'preview' : 'backend',
    apiBase: apiBase,
    mockEnabled: mockEnabled,
  };

  function splitRequestPath(input) {
    var raw = typeof input === 'string'
      ? input
      : (input && typeof input.url === 'string' ? input.url : String(input || ''));
    if (!raw) return null;
    if (raw.charAt(0) === '/' && raw.charAt(1) !== '/') {
      var qIdx = raw.indexOf('?');
      var hIdx = raw.indexOf('#');
      var endIdx = raw.length;
      if (qIdx >= 0 && qIdx < endIdx) endIdx = qIdx;
      if (hIdx >= 0 && hIdx < endIdx) endIdx = hIdx;
      var search = '';
      if (qIdx >= 0) {
        search = hIdx > qIdx ? raw.slice(qIdx, hIdx) : raw.slice(qIdx);
      }
      return {
        raw: raw,
        pathname: raw.slice(0, endIdx),
        search: search,
      };
    }
    try {
      var parsed = new URL(raw, window.location && window.location.href ? window.location.href : 'http://localhost/');
      var locOrigin = window.location && window.location.origin;
      if (locOrigin && locOrigin !== 'null' && parsed.origin !== locOrigin) {
        return null;
      }
      if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
        return null;
      }
      return {
        raw: raw,
        pathname: parsed.pathname,
        search: parsed.search,
      };
    } catch (error) {
      return null;
    }
  }

  function jsonResponse(payload, status) {
    var body = JSON.stringify(payload);
    if (typeof Response === 'function') {
      return new Response(body, {
        status: status || 200,
        headers: { 'Content-Type': 'application/json; charset=utf-8' },
      });
    }
    return {
      ok: (status || 200) >= 200 && (status || 200) < 300,
      status: status || 200,
      headers: {
        get: function (name) {
          return String(name || '').toLowerCase() === 'content-type'
            ? 'application/json; charset=utf-8'
            : null;
        },
      },
      text: function () { return Promise.resolve(body); },
      json: function () { return Promise.resolve(payload); },
    };
  }

  function errorResponse(status, code, message, field) {
    var err = { code: code, message: message };
    if (field) err.field = field;
    return jsonResponse({ ok: false, error: err }, status);
  }

  function makeAbortError() {
    if (typeof DOMException === 'function') {
      return new DOMException('Aborted', 'AbortError');
    }
    var err = new Error('Aborted');
    err.name = 'AbortError';
    return err;
  }

  function delay(ms, signal) {
    return new Promise(function (resolve, reject) {
      if (signal && signal.aborted) {
        reject(makeAbortError());
        return;
      }
      var timer = setTimeout(function () {
        if (signal && typeof signal.removeEventListener === 'function') {
          signal.removeEventListener('abort', onAbort);
        }
        resolve();
      }, ms);
      function onAbort() {
        clearTimeout(timer);
        reject(makeAbortError());
      }
      if (signal && typeof signal.addEventListener === 'function') {
        signal.addEventListener('abort', onAbort, { once: true });
      }
    });
  }

  function writeAscii(view, offset, text) {
    for (var i = 0; i < text.length; i += 1) {
      view.setUint8(offset + i, text.charCodeAt(i));
    }
  }

  function synthesizeDemoWavBytes(instrument) {
    var notes = DEMO_NOTES[instrument] || DEMO_NOTES.electric;
    var totalSeconds = 4.0;
    var numSamples = Math.floor(SR * totalSeconds);
    var samples = new Float32Array(numSamples);

    for (var n = 0; n < notes.length; n += 1) {
      var note = notes[n];
      var freq = 440.0 * Math.pow(2.0, (note.midi - 69) / 12.0);
      var startIdx = Math.max(0, Math.floor(note.start * SR));
      var noteSamples = Math.max(1, Math.floor(note.duration * SR));
      var amp = 0.25 + 0.55 * (note.velocity / 127.0);
      var harmonics = instrument === 'acoustic'
        ? [1.0, 0.42, 0.22, 0.12, 0.06]
        : [1.0, 0.55, 0.35, 0.24, 0.18, 0.12];

      for (var i = 0; i < noteSamples; i += 1) {
        var idx = startIdx + i;
        if (idx >= numSamples) break;
        var t = i / SR;
        var attack = Math.min(1.0, t / 0.006);
        var decay = Math.exp(-(instrument === 'acoustic' ? 4.2 : 3.0) * t / note.duration);
        var release = 1.0;
        var remain = (noteSamples - 1 - i) / SR;
        if (remain < 0.02) {
          release = 0.5 * (1.0 - Math.cos(Math.PI * Math.max(0.0, remain) / 0.02));
        }
        var value = 0.0;
        for (var h = 0; h < harmonics.length; h += 1) {
          value += harmonics[h] * Math.sin(2.0 * Math.PI * freq * (h + 1) * t);
        }
        value = value * 0.48 * amp * attack * decay * release;
        if (instrument === 'electric') {
          value = Math.tanh(value * 1.8) * 0.85;
        }
        samples[idx] += value;
      }
    }

    var peak = 0.0;
    for (var s = 0; s < numSamples; s += 1) {
      var a = Math.abs(samples[s]);
      if (a > peak) peak = a;
    }
    var scale = peak > 0.9 ? (0.9 / peak) : 1.0;

    var dataBytes = numSamples * 2;
    var buffer = new ArrayBuffer(44 + dataBytes);
    var view = new DataView(buffer);
    writeAscii(view, 0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    writeAscii(view, 8, 'WAVE');
    writeAscii(view, 12, 'fmt ');
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, SR, true);
    view.setUint32(28, SR * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeAscii(view, 36, 'data');
    view.setUint32(40, dataBytes, true);

    var offset = 44;
    for (var k = 0; k < numSamples; k += 1) {
      var clamped = Math.max(-1.0, Math.min(1.0, samples[k] * scale));
      var int16 = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
      view.setInt16(offset, int16, true);
      offset += 2;
    }
    return new Uint8Array(buffer);
  }

  function buildDemoWavResponse(fileName) {
    var instrument = fileName.indexOf('acoustic') >= 0 ? 'acoustic' : 'electric';
    var bytes = synthesizeDemoWavBytes(instrument);
    if (typeof Blob === 'function' && typeof Response === 'function') {
      var blob = new Blob([bytes], { type: 'audio/wav' });
      return new Response(blob, {
        status: 200,
        headers: { 'Content-Type': 'audio/wav' },
      });
    }
    return new Response(bytes.buffer, {
      status: 200,
      headers: { 'Content-Type': 'audio/wav' },
    });
  }

  function buildHealthPayload() {
    var tuningList = Object.keys(TUNINGS).map(function (key) {
      return { key: key, label: TUNINGS[key].label };
    });
    return {
      ok: true,
      status: 'ok',
      version: '1.2.0-ui',
      python: 'UI预览',
      numpy: 'mock',
      ffmpeg: '预览模式',
      ffmpeg_ok: true,
      ffprobe: '预览模式',
      import_policy: 'direct-audio-only',
      supported_exts: ['wav', 'mp3', 'flac', 'm4a', 'ogg', 'webm'],
      sample_rate: SR,
      tunings: tuningList,
      engine: { name: 'ui-preview', available: ['ui-preview'] },
      uptime_s: Number(((Date.now() - startedAt) / 1000).toFixed(1)),
    };
  }

  function formatFretCell(fret) {
    var text = String(fret);
    while (text.length < 3) {
      text += '-';
    }
    return text.slice(0, 3);
  }

  function buildEmptyGrid(slotsPerMeasure) {
    var grid = [];
    for (var s = 0; s < 6; s += 1) {
      var row = [];
      for (var c = 0; c < slotsPerMeasure; c += 1) {
        row.push('---');
      }
      grid.push(row);
    }
    return grid;
  }

  function assignMockPositions(notes, tuningDef, capo) {
    var positions = [];
    var omitted = 0;
    for (var i = 0; i < notes.length; i += 1) {
      var note = notes[i];
      var best = null;
      for (var stringNum = 1; stringNum <= 6; stringNum += 1) {
        var fret = note.midi - tuningDef.midi[stringNum - 1] - capo;
        if (fret >= 0 && fret <= MAX_FRET) {
          if (!best || fret < best.fret || (fret === best.fret && stringNum < best.string)) {
            best = { string: stringNum, fret: fret };
          }
        }
      }
      if (!best) {
        omitted += 1;
        continue;
      }
      positions.push({
        string: best.string,
        fret: best.fret,
        midi: note.midi,
        start: note.start,
        duration: note.duration,
        confidence: note.confidence,
      });
    }
    return { positions: positions, omitted: omitted };
  }

  function buildMockTab(positions, tuningKey, tuningDef, capo, quantize, bpm) {
    var gridQ = (quantize === 4 || quantize === 8 || quantize === 16 || quantize === 32) ? quantize : 16;
    var slotDuration = (60.0 / bpm) * 4.0 / gridQ;
    var slotsPerMeasure = Math.max(1, Math.round(gridQ * 4 / 4));
    var measureDuration = (60.0 / bpm) * 4.0;

    var maxEnd = 0.0;
    var maxCol = 0;
    for (var i = 0; i < positions.length; i += 1) {
      var pos = positions[i];
      var end = pos.start + pos.duration;
      if (end > maxEnd) maxEnd = end;
      var col = Math.max(0, Math.floor(pos.start / slotDuration + 0.5));
      if (col > maxCol) maxCol = col;
    }

    var nMeasures = Math.max(1, Math.ceil((maxEnd - 1e-9) / measureDuration));
    if (positions.length > 0) {
      nMeasures = Math.max(nMeasures, Math.floor(maxCol / slotsPerMeasure) + 1);
    }

    var grids = [];
    var measureNotes = [];
    for (var m = 0; m < nMeasures; m += 1) {
      grids.push(buildEmptyGrid(slotsPerMeasure));
      measureNotes.push([]);
    }

    var cellBest = {};
    for (var p = 0; p < positions.length; p += 1) {
      var item = positions[p];
      var mByTime = Math.floor(item.start / measureDuration);
      if (mByTime >= 0 && mByTime < nMeasures) {
        measureNotes[mByTime].push(item);
      }
      var globalCol = Math.max(0, Math.floor(item.start / slotDuration + 0.5));
      var mIdx = Math.floor(globalCol / slotsPerMeasure);
      var cIdx = globalCol % slotsPerMeasure;
      var sIdx = item.string - 1;
      var key = sIdx + ':' + mIdx + ':' + cIdx;
      var prevConf = cellBest[key];
      if (prevConf == null || item.confidence > prevConf) {
        cellBest[key] = item.confidence;
        grids[mIdx][sIdx][cIdx] = formatFretCell(item.fret);
      }
    }

    var measures = [];
    var fullRows = [];
    for (var line = 0; line < 6; line += 1) {
      fullRows.push([]);
    }

    for (var mi = 0; mi < nMeasures; mi += 1) {
      var mAscii = [];
      for (var si = 0; si < 6; si += 1) {
        var cells = grids[mi][si].join('');
        mAscii.push(tuningDef.names[si] + '|' + cells + '|');
        fullRows[si].push(cells);
      }
      measures.push({
        index: mi + 1,
        start: Number((mi * measureDuration).toFixed(4)),
        end: Number(((mi + 1) * measureDuration).toFixed(4)),
        bpm: bpm,
        notes: measureNotes[mi],
        ascii: mAscii,
      });
    }

    var ascii = [];
    for (var rowIdx = 0; rowIdx < 6; rowIdx += 1) {
      ascii.push(tuningDef.names[rowIdx] + '|' + fullRows[rowIdx].join('|') + '|');
    }

    return {
      positions: positions,
      measures: measures,
      ascii: ascii,
      bpm: bpm,
      quantize: quantize,
      tuning: tuningKey,
      tuning_label: tuningDef.label,
      capo: capo,
    };
  }

  function buildMockChords(instrument, tuningKey, capo) {
    if (instrument === 'acoustic') {
      return {
        available: true,
        method: 'ui-preview',
        key: { name: 'G 大调', tonic: 'G', mode: 'major', confidence: 0.72 },
        segments: [
          { start: 0.0, end: 1.0, name: 'G', root: 'G', quality: 'major', confidence: 0.76 },
          { start: 1.0, end: 2.0, name: 'G', root: 'G', quality: 'major', confidence: 0.71 },
          { start: 2.0, end: 3.0, name: 'Em', root: 'E', quality: 'minor', confidence: 0.74 },
          { start: 3.0, end: 4.0, name: 'Em', root: 'E', quality: 'minor', confidence: 0.69 },
        ],
        progression: ['G', 'Em', 'C', 'D'],
        palette: [
          { name: 'G', root: 'G', quality: 'major', quality_label: '大三和弦', frets: [3, 2, 0, 0, 0, 3], base_fret: 1, capo: capo, tuning: tuningKey },
          { name: 'Em', root: 'E', quality: 'minor', quality_label: '小三和弦', frets: [0, 2, 2, 0, 0, 0], base_fret: 1, capo: capo, tuning: tuningKey },
          { name: 'C', root: 'C', quality: 'major', quality_label: '大三和弦', frets: [-1, 3, 2, 0, 1, 0], base_fret: 1, capo: capo, tuning: tuningKey },
          { name: 'D', root: 'D', quality: 'major', quality_label: '大三和弦', frets: [-1, -1, 0, 2, 3, 2], base_fret: 1, capo: capo, tuning: tuningKey },
        ],
        confidence: 0.72,
        warnings: ['UI 预览模式使用模拟和弦数据进行界面展示。'],
      };
    }

    return {
      available: true,
      method: 'ui-preview',
      key: { name: 'G 大调', tonic: 'G', mode: 'major', confidence: 0.64 },
      segments: [
        { start: 0.0, end: 1.0, name: 'Em', root: 'E', quality: 'minor', confidence: 0.68 },
        { start: 1.0, end: 2.0, name: 'C', root: 'C', quality: 'major', confidence: 0.62 },
        { start: 2.0, end: 3.0, name: 'G', root: 'G', quality: 'major', confidence: 0.66 },
        { start: 3.0, end: 4.0, name: 'Am', root: 'A', quality: 'minor', confidence: 0.60 },
      ],
      progression: ['Em', 'C', 'G', 'Am'],
      palette: [
        { name: 'Em', root: 'E', quality: 'minor', quality_label: '小三和弦', frets: [0, 2, 2, 0, 0, 0], base_fret: 1, capo: capo, tuning: tuningKey },
        { name: 'C', root: 'C', quality: 'major', quality_label: '大三和弦', frets: [-1, 3, 2, 0, 1, 0], base_fret: 1, capo: capo, tuning: tuningKey },
        { name: 'G', root: 'G', quality: 'major', quality_label: '大三和弦', frets: [3, 2, 0, 0, 0, 3], base_fret: 1, capo: capo, tuning: tuningKey },
        { name: 'Am', root: 'A', quality: 'minor', quality_label: '小三和弦', frets: [-1, 0, 2, 2, 1, 0], base_fret: 1, capo: capo, tuning: tuningKey },
      ],
      confidence: 0.64,
      warnings: ['UI 预览模式使用模拟和弦数据进行界面展示。'],
    };
  }

  function buildMockEffects(instrument) {
    if (instrument === 'acoustic') {
      return {
        available: true,
        confidence: '预览模拟',
        summary: '木吉他原声模式（预览模拟）：动态自然、音色温暖均衡；建议仅保留轻度房间混响作为音色参考。',
        parameters: [
          {
            key: 'drive',
            label: '失真 / 过载',
            percent: 6,
            level: '偏干净',
            value_text: '强度约 6/100（偏干净）',
            details: [
              { label: '波峰因数', value: '15.2 dB' },
              { label: '削波比例', value: '0.00%' },
            ],
          },
          {
            key: 'tone',
            label: '音色（高中低频）',
            percent: 52,
            level: '温暖均衡',
            value_text: '亮度约 52/100（温暖均衡）',
            details: [
              { label: '频谱质心', value: '1480 Hz' },
              { label: '高频占比', value: '24%' },
            ],
          },
          {
            key: 'reverb',
            label: '混响',
            percent: 18,
            level: '轻微房间感',
            value_text: '湿度约 18/100（轻微房间感）',
            details: [
              { label: '尾音衰减', value: '0.32 s' },
            ],
          },
          {
            key: 'delay',
            label: '延迟 / 回声',
            percent: 0,
            level: '未检出',
            value_text: '未检出明显重复回声',
            details: [
              { label: '自相关峰', value: '0.11' },
            ],
          },
          {
            key: 'compression',
            label: '压缩',
            percent: 22,
            level: '动态充足',
            value_text: '强度约 22/100（动态充足）',
            details: [
              { label: '动态范围', value: '18.4 dB' },
            ],
          },
          {
            key: 'noise_gate',
            label: '噪声门',
            percent: 12,
            level: '底噪较低',
            value_text: '参考阈值 ≈ -62.0 dBFS',
            details: [
              { label: '底噪 p2', value: '-66.5 dBFS' },
            ],
          },
        ],
        chain: [
          { key: 'noise_gate', label: '噪声门', enabled: false, setting: '底噪较低，可关闭' },
          { key: 'compression', label: '压缩', enabled: false, setting: '保留拨弦动态' },
          { key: 'drive', label: '失真', enabled: false, setting: '原声直录无需过载' },
          { key: 'tone', label: '音色/EQ', enabled: true, setting: '轻削 250 Hz 浑浊段' },
          { key: 'delay', label: '延迟', enabled: false, setting: '未检出明显延迟' },
          { key: 'reverb', label: '混响', enabled: true, setting: 'Room 15–20%' },
        ],
        features: { crest_db: 15.2, clip_ratio: 0.0, noise_floor_db: -66.5 },
        warnings: [
          '原声模式：效果器分析为启发式参考。',
          PREVIEW_WARNING,
        ],
      };
    }

    return {
      available: true,
      confidence: '预览模拟',
      summary: '电吉他模式（预览模拟）：失真约 38%（轻度过载）；音色偏亮；轻微压缩与房间混响。启发式分析，仅供参考。',
      parameters: [
        {
          key: 'drive',
          label: '失真 / 过载',
          percent: 38,
          level: '轻度过载',
          value_text: '强度约 38/100（轻度过载）',
          details: [
            { label: '波峰因数', value: '10.6 dB' },
            { label: '削波比例', value: '0.82%' },
          ],
        },
        {
          key: 'tone',
          label: '音色（高中低频）',
          percent: 64,
          level: '偏亮',
          value_text: '亮度约 64/100（偏亮）',
          details: [
            { label: '频谱质心', value: '2140 Hz' },
            { label: '高频占比', value: '36%' },
          ],
        },
        {
          key: 'reverb',
          label: '混响',
          percent: 28,
          level: '适中',
          value_text: '湿度约 28/100（适中）',
          details: [
            { label: '尾音衰减', value: '0.58 s' },
          ],
        },
        {
          key: 'delay',
          label: '延迟 / 回声',
          percent: 24,
          level: '轻度短延迟',
          value_text: '约 24/100（250 ms 参考）',
          details: [
            { label: '估计时间', value: '250 ms' },
            { label: '反馈参考', value: '22%' },
          ],
        },
        {
          key: 'compression',
          label: '压缩',
          percent: 45,
          level: '轻中度',
          value_text: '强度约 45/100（轻中度）',
          details: [
            { label: '动态范围', value: '12.1 dB' },
          ],
        },
        {
          key: 'noise_gate',
          label: '噪声门',
          percent: 30,
          level: '建议轻开',
          value_text: '参考阈值 ≈ -52.0 dBFS',
          details: [
            { label: '底噪 p2', value: '-56.8 dBFS' },
          ],
        },
      ],
      chain: [
        { key: 'noise_gate', label: '噪声门', enabled: true, setting: '阈值参考 ≈ -52 dBFS' },
        { key: 'compression', label: '压缩', enabled: true, setting: '轻压缩（Ratio 3:1）' },
        { key: 'drive', label: '过载/失真', enabled: true, setting: 'Drive 35–40%' },
        { key: 'tone', label: '音色/EQ', enabled: true, setting: '中高频适度提亮' },
        { key: 'delay', label: '延迟', enabled: true, setting: '250 ms / Mix 20%' },
        { key: 'reverb', label: '混响', enabled: true, setting: 'Plate / Room 28%' },
      ],
      features: { crest_db: 10.6, clip_ratio: 0.0082, noise_floor_db: -56.8 },
      warnings: [
        '启发式分析，仅供参考，非真实硬件效果链还原。',
        PREVIEW_WARNING,
      ],
    };
  }

  function formatAnnotatedCell(fret, trSymbol, singleType) {
    var fStr = String(fret);
    if (trSymbol) {
      return fStr.length === 1 ? (trSymbol + fStr + '-') : (trSymbol + fStr.slice(0, 2));
    }
    if (singleType) {
      var sym = singleType === 'palm_mute' ? '.' : (singleType === 'bend' ? 'b' : '~');
      return fStr.length === 1 ? (fStr + sym + '-') : (fStr.slice(0, 2) + sym);
    }
    return formatFretCell(fret);
  }

  function buildMockTechniques(instrument, tab, tuningDef, capo) {
    var positions = (tab && Array.isArray(tab.positions)) ? tab.positions : [];
    var fingerLabels = { 0: '空弦', 1: '食指', 2: '中指', 3: '无名指', 4: '小指' };
    var counts = { hammer_on: 0, pull_off: 0, slide_up: 0, slide_down: 0, bend: 0, vibrato: 0, palm_mute: 0 };
    if (!positions.length) {
      return {
        available: false,
        method: 'ui-preview',
        summary: '暂无可弹音符。',
        counts: counts,
        position_summary: { primary_hand_pos: null, primary_span: [], shift_count: 0, refined_count: 0, open_count: 0, min_fret: 0, max_fret: 0 },
        events: [],
        transitions: [],
        annotated_ascii: tab && Array.isArray(tab.ascii) ? tab.ascii.slice() : [],
        warnings: [],
      };
    }

    var events = positions.map(function (pos, i) {
      var fret = Number(pos.fret) || 0;
      var anchor = fret > 0 ? Math.max(1, Math.min(21, fret)) : 1;
      return {
        index: i,
        start: pos.start,
        duration: pos.duration,
        midi: pos.midi,
        string: pos.string,
        fret: fret,
        base_string: pos.string,
        base_fret: fret,
        refined: false,
        finger: fret === 0 ? 0 : Math.min(4, Math.max(1, fret)),
        finger_label: fingerLabels[fret === 0 ? 0 : Math.min(4, Math.max(1, fret))],
        hand_pos: anchor,
        hand_span: [anchor, Math.min(24, anchor + 3)],
        shift: false,
        confidence: pos.confidence,
        techniques: [],
      };
    });

    var transitions = [];
    function alignPair(fromIdx, toIdx, type, label, symbol, reason) {
      if (fromIdx < 0 || toIdx >= events.length) return;
      var e1 = events[fromIdx];
      var e2 = events[toIdx];
      var best = null;
      for (var s = 1; s <= 6; s += 1) {
        var openMidi = tuningDef.midi[s - 1] + capo;
        var f1 = e1.midi - openMidi;
        var f2 = e2.midi - openMidi;
        if (f1 < 0 || f1 > MAX_FRET || f2 < 0 || f2 > MAX_FRET || f1 === f2) continue;
        if ((type === 'hammer_on' || type === 'pull_off') && Math.abs(f2 - f1) > 5) continue;
        if (type === 'hammer_on' && f2 <= f1) continue;
        if (type === 'pull_off' && f2 >= f1) continue;
        if (!best || (f1 + f2) < (best.f1 + best.f2)) {
          best = { string: s, f1: f1, f2: f2 };
        }
      }
      if (!best) return;
      e1.refined = e1.refined || (e1.string !== best.string || e1.fret !== best.f1);
      e2.refined = e2.refined || (e2.string !== best.string || e2.fret !== best.f2);
      e1.string = best.string;
      e1.fret = best.f1;
      e2.string = best.string;
      e2.fret = best.f2;
      if (type === 'slide_up' || type === 'slide_down') {
        var fng = e1.fret === 0 ? 1 : Math.min(4, Math.max(1, e1.finger || 1));
        e1.finger = e1.fret === 0 ? 0 : fng;
        e1.finger_label = fingerLabels[e1.finger];
        e2.finger = fng;
        e2.finger_label = fingerLabels[fng];
        e2.shift = true;
      } else if (type === 'hammer_on') {
        e1.finger = e1.fret === 0 ? 0 : 1;
        e1.finger_label = fingerLabels[e1.finger];
        e2.finger = Math.min(4, Math.max(e1.finger + 1, 2));
        e2.finger_label = fingerLabels[e2.finger];
      } else if (type === 'pull_off') {
        e1.finger = e1.fret === 0 ? 0 : Math.max(2, Math.min(4, e1.finger || 2));
        e1.finger_label = fingerLabels[e1.finger];
        e2.finger = e2.fret === 0 ? 0 : Math.max(1, e1.finger - 1);
        e2.finger_label = fingerLabels[e2.finger];
      }
      var tr = {
        from_index: fromIdx,
        to_index: toIdx,
        type: type,
        label: label,
        symbol: symbol,
        confidence: 0.78,
        reason: reason,
        semitones: Math.abs(e2.midi - e1.midi),
        same_string: true,
        string: best.string,
        from_fret: best.f1,
        to_fret: best.f2,
        refined: Boolean(e1.refined || e2.refined),
      };
      transitions.push(tr);
      counts[type] += 1;
      e2.techniques.unshift({ type: type, label: label, symbol: symbol, confidence: 0.78, reason: reason, from_index: fromIdx });
    }

    if (instrument === 'acoustic') {
      alignPair(0, 1, 'hammer_on', '击弦', 'h', '同弦连奏（预览模拟）');
      alignPair(6, 7, 'hammer_on', '击弦', 'h', '同弦连奏（预览模拟）');
      alignPair(2, 3, 'hammer_on', '击弦', 'h', '轻起音击弦（预览模拟）');
      alignPair(3, 2, 'pull_off', '勾弦', 'p', '同弦勾弦（预览模拟）');
    } else {
      alignPair(3, 4, 'slide_up', '上滑音', '/', '过渡窗内连续上滑约 2.0 半音（预览模拟）');
      alignPair(4, 5, 'hammer_on', '击弦', 'h', '同弦连奏（预览模拟）');
      if (events[6] && events[6].fret > 0) {
        events[6].techniques.push({ type: 'vibrato', label: '揉弦', symbol: '~', confidence: 0.74, reason: '音高周期波动约 5.6 Hz（预览模拟）', vibrato_hz: 5.6 });
        counts.vibrato += 1;
      }
    }

    // 统一计算左手把位框
    var anchorFret = 1;
    for (var fi = 0; fi < events.length; fi += 1) {
      if (events[fi].fret >= 1) {
        anchorFret = Math.max(1, Math.min(21, events[fi].fret));
        break;
      }
    }
    var shiftCount = 0;
    var anchorCounts = {};
    events.forEach(function (ev) {
      if (ev.fret >= 1) {
        if (ev.fret < anchorFret || ev.fret > anchorFret + 3) {
          anchorFret = Math.max(1, Math.min(21, ev.fret));
          ev.shift = true;
          shiftCount += 1;
        }
        ev.hand_pos = anchorFret;
        ev.hand_span = [anchorFret, Math.min(24, anchorFret + 3)];
        anchorCounts[anchorFret] = (anchorCounts[anchorFret] || 0) + 1;
      } else {
        ev.hand_pos = anchorFret;
        ev.hand_span = [anchorFret, Math.min(24, anchorFret + 3)];
      }
    });

    // 构造与 tab.ascii 逐列对齐的 3 字符标注 TAB
    var gridQ = (tab.quantize === 4 || tab.quantize === 8 || tab.quantize === 16 || tab.quantize === 32) ? tab.quantize : 16;
    var slotDuration = (60.0 / tab.bpm) * 4.0 / gridQ;
    var slotsPerMeasure = Math.max(1, Math.round(gridQ * 4 / 4));
    var measureCount = Math.max(1, (tab.measures || []).length);
    var trByTo = {};
    transitions.forEach(function (t) { trByTo[t.to_index] = t; });
    var grids = [];
    for (var gm = 0; gm < measureCount; gm += 1) grids.push(buildEmptyGrid(slotsPerMeasure));
    events.forEach(function (ev) {
      var col = Math.max(0, Math.floor(ev.start / slotDuration + 0.5));
      var mi = Math.min(Math.floor(col / slotsPerMeasure), measureCount - 1);
      var ci = Math.min(col % slotsPerMeasure, slotsPerMeasure - 1);
      var tr = trByTo[ev.index];
      var singleType = null;
      if (!tr) {
        for (var ti = 0; ti < ev.techniques.length; ti += 1) {
          var tp = ev.techniques[ti].type;
          if (tp === 'bend' || tp === 'vibrato' || tp === 'palm_mute') { singleType = tp; break; }
        }
      }
      grids[mi][ev.string - 1][ci] = formatAnnotatedCell(ev.fret, tr ? tr.symbol : null, singleType);
    });
    var annotated = [];
    for (var sIdx = 0; sIdx < 6; sIdx += 1) {
      var segs = [];
      for (var mIdx = 0; mIdx < measureCount; mIdx += 1) segs.push(grids[mIdx][sIdx].join(''));
      annotated.push(tuningDef.names[sIdx] + '|' + segs.join('|') + '|');
    }

    var primaryPos = anchorFret;
    var bestCnt = -1;
    Object.keys(anchorCounts).forEach(function (k) {
      if (anchorCounts[k] > bestCnt) { bestCnt = anchorCounts[k]; primaryPos = Number(k); }
    });
    var allFrets = events.map(function (ev) { return ev.fret; });
    return {
      available: true,
      method: 'ui-preview',
      summary: '主把位 ' + primaryPos + '–' + Math.min(24, primaryPos + 3) + ' 品（换把 ' + shiftCount + ' 次）；已标注预览技巧。',
      counts: counts,
      position_summary: {
        primary_hand_pos: primaryPos,
        primary_span: [primaryPos, Math.min(24, primaryPos + 3)],
        shift_count: shiftCount,
        refined_count: events.filter(function (ev) { return ev.refined; }).length,
        open_count: events.filter(function (ev) { return ev.fret === 0; }).length,
        min_fret: Math.min.apply(null, allFrets),
        max_fret: Math.max.apply(null, allFrets),
      },
      events: events,
      transitions: transitions,
      annotated_ascii: annotated,
      warnings: ['UI 预览模式使用模拟指法与技巧数据。'],
    };
  }

  function handleMockTranscribe(search, init) {
    var reqParams = new URLSearchParams(search || '');
    var rawName = String(reqParams.get('filename') || '').trim();
    if (!rawName) {
      return Promise.resolve(errorResponse(400, 'MISSING_FILENAME', '缺少文件名参数 filename', 'filename'));
    }
    var fileName = rawName.split(/[\\/]/).pop() || 'preview.wav';

    var instrument = reqParams.has('instrument') ? reqParams.get('instrument') : 'electric';
    if (instrument !== 'electric' && instrument !== 'acoustic') {
      return Promise.resolve(errorResponse(400, 'INVALID_PARAM', '乐器取值必须为 electric/acoustic', 'instrument'));
    }

    var tuningKey = reqParams.has('tuning') ? reqParams.get('tuning') : 'standard';
    if (!Object.prototype.hasOwnProperty.call(TUNINGS, tuningKey)) {
      return Promise.resolve(errorResponse(400, 'INVALID_PARAM', '不支持的调弦方案', 'tuning'));
    }
    var tuningDef = TUNINGS[tuningKey];

    var capo = 0;
    if (reqParams.has('capo') && reqParams.get('capo') !== '') {
      var capoNum = Number(reqParams.get('capo'));
      if (!Number.isInteger(capoNum) || capoNum < 0 || capoNum > CAPO_MAX) {
        return Promise.resolve(errorResponse(400, 'INVALID_PARAM', '变调夹必须在 0–12 品之间', 'capo'));
      }
      capo = capoNum;
    }

    var quantize = 16;
    if (reqParams.has('quantize') && reqParams.get('quantize') !== '') {
      var qNum = Number(reqParams.get('quantize'));
      if (!Number.isInteger(qNum) || VALID_QUANTIZE.indexOf(qNum) < 0) {
        return Promise.resolve(errorResponse(400, 'INVALID_PARAM', '量化取值必须为 0/4/8/16/32', 'quantize'));
      }
      quantize = qNum;
    }

    var bpm = 120.0;
    var tempoSource = 'auto';
    if (reqParams.has('bpm') && reqParams.get('bpm') !== '') {
      var bpmNum = Number(reqParams.get('bpm'));
      if (!Number.isFinite(bpmNum) || bpmNum < BPM_MIN || bpmNum > BPM_MAX) {
        return Promise.resolve(errorResponse(400, 'INVALID_PARAM', '速度必须在 30–300 BPM 之间', 'bpm'));
      }
      bpm = Number(bpmNum.toFixed(1));
      tempoSource = 'user';
    }

    var startMs = Date.now();
    return delay(160, init && init.signal).then(function () {
      var baseNotes = DEMO_NOTES[instrument] || DEMO_NOTES.electric;
      var notes = baseNotes.map(function (item) {
        return {
          start: item.start,
          duration: item.duration,
          midi: item.midi,
          velocity: item.velocity,
          confidence: item.confidence,
        };
      });
      var mapped = assignMockPositions(notes, tuningDef, capo);
      var tab = buildMockTab(mapped.positions, tuningKey, tuningDef, capo, quantize, bpm);
      var warnings = [PREVIEW_WARNING];
      if (mapped.omitted > 0) {
        warnings.push('有 ' + mapped.omitted + ' 个音超出所选调弦的可弹音域，已从 TAB 省略。');
      }
      var payload = {
        ok: true,
        meta: {
          filename: fileName,
          duration: 4.0,
          sr: SR,
          samples: SR * 4,
          tempo_bpm: bpm,
          tempo_source: tempoSource,
          instrument: instrument,
          instrument_label: INSTRUMENT_LABELS[instrument],
          tuning: tuningKey,
          tuning_label: tuningDef.label,
          capo: capo,
          quantize: quantize,
          note_count: notes.length,
          onset_count: notes.length,
          warnings: warnings,
          elapsed_ms: Math.max(1, Date.now() - startMs),
          engine: {
            name: 'ui-preview',
            version: '1.0.0-ui',
            fallback_reason: '独立 UI 预览模式：以下为模拟转写结果',
          },
        },
        notes: notes,
        tab: tab,
        analysis: {
          chords: buildMockChords(instrument, tuningKey, capo),
          effects: buildMockEffects(instrument),
          techniques: buildMockTechniques(instrument, tab, tuningDef, capo),
        },
      };
      return jsonResponse(payload, 200);
    });
  }

  function mapAssetFile(pathname) {
    if (pathname === '/assets/demo_riff.wav' || pathname === '/static/demo.wav') {
      return 'demo_riff.wav';
    }
    if (pathname === '/assets/demo_acoustic.wav' || pathname === '/static/demo_acoustic.wav') {
      return 'demo_acoustic.wav';
    }
    return null;
  }

  function adaptedFetch(input, init) {
    var target = splitRequestPath(input);
    if (!target) {
      return origFetch(input, init);
    }

    var pathname = target.pathname;
    var search = target.search;

    if (!mockEnabled) {
      if (apiBase) {
        if (pathname.indexOf('/api/') === 0 || pathname.indexOf('/assets/') === 0) {
          return origFetch(apiBase + pathname + search, init);
        }
        if (pathname.indexOf('/static/') === 0) {
          return origFetch('./' + pathname.slice('/static/'.length) + search, init);
        }
        return origFetch(input, init);
      }
      if (pathname.indexOf('/assets/') === 0) {
        return origFetch('./assets/' + pathname.slice('/assets/'.length) + search, init);
      }
      if (pathname.indexOf('/static/') === 0) {
        return origFetch('./' + pathname.slice('/static/'.length) + search, init);
      }
      return origFetch(input, init);
    }

    if (pathname === '/api/health') {
      return Promise.resolve(jsonResponse(buildHealthPayload(), 200));
    }

    if (pathname === '/api/transcribe') {
      return handleMockTranscribe(search, init);
    }

    if (pathname === '/api/audio/info') {
      return Promise.resolve(
        errorResponse(
          400,
          'PREVIEW_ONLY',
          '纯前端 UI 预览模式不解析音频元数据；请通过 ?api=http://127.0.0.1:8765 接入后端。'
        )
      );
    }

    if (pathname === '/api/import/url') {
      return Promise.resolve(
        errorResponse(
          400,
          'PREVIEW_ONLY',
          '纯前端 UI 预览模式不支持从链接导入音频；请接入后端服务或使用桌面 / 安卓版。'
        )
      );
    }

    if (pathname === '/api/export/pdf') {
      return Promise.resolve(
        errorResponse(
          400,
          'PREVIEW_ONLY',
          '纯前端 UI 预览模式暂不支持 PDF 生成；TXT / JSON 导出可直接下载，或通过 ?api=http://127.0.0.1:8765 接入后端。'
        )
      );
    }

    var demoFile = mapAssetFile(pathname);
    if (demoFile) {
      if (isFileProtocol) {
        return Promise.resolve(buildDemoWavResponse(demoFile));
      }
      return origFetch('./assets/' + demoFile, { cache: 'no-store' })
        .then(function (resp) {
          if (resp && resp.ok) return resp;
          return buildDemoWavResponse(demoFile);
        })
        .catch(function () {
          return buildDemoWavResponse(demoFile);
        });
    }

    if (pathname.indexOf('/assets/') === 0) {
      return origFetch('./assets/' + pathname.slice('/assets/'.length) + search, init);
    }
    if (pathname.indexOf('/static/') === 0) {
      return origFetch('./' + pathname.slice('/static/'.length) + search, init);
    }

    return origFetch(input, init);
  }

  window.fetch = adaptedFetch;
})();
"""


README_MD = r"""# GuitarTab Studio · 独立 UI 前端包

本压缩包提取了 **GuitarTab Studio** 的完整 Web 前端界面（原生 HTML/CSS/JS，零构建、零第三方依赖），同时附带零侵入适配层 `ui-adapter.js`，既可直接双击离线预览交互效果，也可无缝接入后端服务。

> 说明：`app.js` 与 `styles.css` 与主仓库 `guitar-tab/frontend/` 保持**逐字节一致**；仅对包内 `index.html` 与 `manifest.webmanifest` 将 `/static/` 改为相对路径 `./`，并引入 `ui-adapter.js`。

---

## 包内文件清单

| 文件 / 目录 | 说明 |
| --- | --- |
| `index.html` | 页面主入口（已改写为相对路径并加载 `ui-adapter.js`） |
| `styles.css` | 完整样式（电吉他冷蓝 / 木吉他暖绿双模式、响应式移动布局） |
| `app.js` | 原始前端交互逻辑（波形、指板、六线 TAB、高亮联动、样本历史、导出） |
| `ui-adapter.js` | 独立适配层（拦截 `fetch`，支持离线预览模拟与后端地址转发） |
| `manifest.webmanifest` | PWA 应用清单（已改为相对路径） |
| `apple-touch-icon.png` / `guitar.ico` / `icon-*.png` | 应用图标 |
| `assets/demo_riff.wav` | 电吉他示例音频 |
| `assets/demo_acoustic.wav` | 木吉他示例音频 |
| `README.md` | 本说明文档 |

---

## 三种使用方式

### 1. 直接双击离线预览（最简单）
解压后直接双击打开 `index.html`（`file://` 协议）。
- `ui-adapter.js` 会自动进入**独立 UI 预览模式**；
- 点击「载入示例」可实时合成并播放示例音频，绘制波形并体验音符 / TAB / 指板联动高亮；
- 支持切换电吉他 / 木吉他模式、7 套调弦、变调夹（0–12 品）、量化、BPM、卡片折叠、TXT / JSON 导出；
- 模拟模式下结果带明确提示，**PDF 生成**需接入后端服务。

### 2. 通过本地静态服务器预览
在解压目录运行任意静态服务器，例如：
```bash
python -m http.server 8080
```
打开：
- 强制模拟预览：`http://127.0.0.1:8080/?mock=1`（或 `?preview=1`）
- 调试模式（同时挂载 `window.GTS`）：`http://127.0.0.1:8080/?mock=1&debug=1`

### 3. 接入真实后端 / 嵌入自有项目
- **跨源指定后端**：打开 `index.html?api=http://127.0.0.1:8765`（或在 `ui-adapter.js` 加载前设置 `window.GTS_API_BASE = 'http://127.0.0.1:8765'`），注意后端需允许对应跨域策略（CORS）。
- **同源部署**：将本目录部署在后端同源下并加 `?mock=0`（或在部署时保留 `/static/`、`/assets/`、`/api/` 路由并移除 `<script src="./ui-adapter.js" defer></script>`，直接复用原版 `guitar-tab/frontend/`）。

---

## 后端接口契约摘要

| 接口 | 方法 | 请求 | 响应要点 |
| --- | --- | --- | --- |
| `/api/health` | `GET` | 无 | `{ ok, status, version, python, numpy, ffmpeg, ffmpeg_ok, ffprobe, import_policy, supported_exts, sample_rate, tunings, engine, uptime_s }` |
| `/api/transcribe` | `POST` | Query: `filename`（必填）、`instrument`（`electric`/`acoustic`）、`tuning`、`capo`（`0..12`）、`quantize`（`0/4/8/16/32`）、`bpm`（`30..300`）；Body: 原始音频字节（≤64 MB） | `{ ok: true, meta, notes, tab, analysis: { chords, effects } }`；注意 `meta.instrument` 必须与请求一致 |
| `/api/audio/info` | `POST` | Query: `filename`；Body: 原始音频字节（≤64 MB） | `{ ok: true, format, duration, sample_rate, channels, codec, source, warnings? }`，仅探测音频元数据 |
| `/api/import/url` | `POST` | JSON: `{ "url": "..." }`（≤64 KB）；仅允许公网 http/https 音频直链，拒绝平台分享页、本机/局域网/保留地址与 HTML/JSON/XML 响应，不使用登录态/Cookie/yt-dlp | 返回音频二进制，响应头带 `X-GuitarTab-Filename`、`X-GuitarTab-Import-Policy: direct-audio-only`；错误为 JSON `{ ok:false, error:{ code, message } }` |
| `/api/export/pdf` | `POST` | JSON: `{ kind: "tab" \| "effects", filename, result }`（≤16 MB） | `application/pdf` 二进制流 |

---

## 注意事项

- 预览模式下分析结果为前端模拟数据，仅用于界面展示与交互评审，不会对真实上传音频做声学转写；
- `file://` 模式下浏览器可能限制麦克风录音与 IndexedDB，完整录音与历史能力建议在 `http://localhost` 或 `https://` 下使用；
- 完整规格契约与算法细节请参见主仓库 `guitar-tab/SPEC.md`。
"""


def rewrite_index_html(src_html: str) -> str:
    """将 index.html 中的 /static/ 改为相对路径，并插入 ui-adapter.js。"""
    text = src_html
    for old, new in STATIC_ASSET_REPLACEMENTS:
        if old not in text:
            raise ValueError(f"index.html 中未找到预期引用: {old}")
        text = text.replace(old, new)

    if "/static/" in text:
        raise ValueError("index.html 仍残留 /static/ 引用")

    target_tag = '<script src="./app.js" defer></script>'
    adapter_tag = '<script src="./ui-adapter.js" defer></script>'
    if target_tag not in text:
        raise ValueError(f"index.html 中未找到预期脚本标签: {target_tag}")
    newline = "\r\n" if "\r\n" in text else "\n"
    text = text.replace(target_tag, f"{adapter_tag}{newline}{target_tag}", 1)
    return text


def rewrite_manifest(src_manifest: str) -> str:
    """将 manifest.webmanifest 中的绝对路径改写为相对路径。"""
    text = src_manifest.replace('"/static/', '"./')
    text = re.sub(r'"start_url"\s*:\s*"/"', '"start_url": "./"', text)
    text = re.sub(r'"scope"\s*:\s*"/"', '"scope": "./"', text)
    if "/static/" in text:
        raise ValueError("manifest.webmanifest 仍残留 /static/ 引用")
    return text


def collect_entries() -> list[tuple[str, bytes]]:
    """收集打包条目，返回 [(zip_relative_path, content_bytes), ...]。"""
    entries: list[tuple[str, bytes]] = []

    def add_file(arc_rel: str, path: Path) -> None:
        if not path.is_file():
            raise FileNotFoundError(f"缺少必需文件: {path}")
        entries.append((f"{ARCHIVE_PREFIX}/{arc_rel}", path.read_bytes()))

    # 1. styles.css 与 app.js 原样拷贝（零修改）
    add_file("styles.css", FRONTEND_DIR / "styles.css")
    add_file("app.js", FRONTEND_DIR / "app.js")

    # 2. 图标原样拷贝
    for icon_name in ICON_FILES:
        add_file(icon_name, FRONTEND_DIR / icon_name)

    # 3. 示例音频拷贝至 assets/
    riff_path = ASSETS_DIR / "demo_riff.wav"
    if not riff_path.is_file():
        riff_path = FRONTEND_DIR / "demo.wav"
    add_file("assets/demo_riff.wav", riff_path)

    acoustic_path = ASSETS_DIR / "demo_acoustic.wav"
    if acoustic_path.is_file():
        add_file("assets/demo_acoustic.wav", acoustic_path)

    # 4. index.html 与 manifest.webmanifest（内存中相对路径改写，不改动源文件）
    raw_index = (FRONTEND_DIR / "index.html").read_text(encoding="utf-8")
    rewritten_index = rewrite_index_html(raw_index)
    entries.append((f"{ARCHIVE_PREFIX}/index.html", rewritten_index.encode("utf-8")))

    raw_manifest = (FRONTEND_DIR / "manifest.webmanifest").read_text(encoding="utf-8")
    rewritten_manifest = rewrite_manifest(raw_manifest)
    entries.append((f"{ARCHIVE_PREFIX}/manifest.webmanifest", rewritten_manifest.encode("utf-8")))

    # 5. ui-adapter.js 与 README.md
    entries.append((f"{ARCHIVE_PREFIX}/ui-adapter.js", UI_ADAPTER_JS.lstrip("\r\n").encode("utf-8")))
    entries.append((f"{ARCHIVE_PREFIX}/README.md", README_MD.lstrip("\r\n").encode("utf-8")))

    # 统一按路径排序，保证产物可复现
    entries.sort(key=lambda item: item[0])
    return entries


def build_zip(out_path: Path, entries: list[tuple[str, bytes]]) -> str:
    """写出 zip 文件并返回 SHA-256 十六进制摘要。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for arc_name, data in entries:
            if "\\" in arc_name:
                raise ValueError(f"压缩包路径不得包含反斜杠: {arc_name}")
            info = zipfile.ZipInfo(filename=arc_name, date_time=(2026, 12, 28, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return hashlib.sha256(out_path.read_bytes()).hexdigest()


def extract_entries(extract_dir: Path, entries: list[tuple[str, bytes]]) -> None:
    """可选：将同样的文件列表输出到解压目录。"""
    target_root = extract_dir / ARCHIVE_PREFIX
    if target_root.exists():
        shutil.rmtree(target_root)
    for arc_name, data in entries:
        dest = extract_dir / Path(*arc_name.split("/"))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="单独打包 GuitarTab Studio Web 前端 UI")
    parser.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"输出 zip 路径（默认: {DEFAULT_OUT}）",
    )
    parser.add_argument(
        "--extract-dir",
        type=Path,
        default=None,
        help="可选：同时将 UI 包解压输出到指定目录",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out_path = args.out.resolve()
    entries = collect_entries()
    digest = build_zip(out_path, entries)
    if args.extract_dir is not None:
        extract_entries(args.extract_dir.resolve(), entries)
    size = out_path.stat().st_size
    print(f"已生成独立 UI 包: {out_path}")
    print(f"文件数量: {len(entries)}")
    print(f"字节大小: {size:,} bytes")
    print(f"SHA-256 : {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
