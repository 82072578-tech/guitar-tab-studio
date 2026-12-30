# GuitarTab Studio 规格说明书（SPEC）

| 项目 | 内容 |
|---|---|
| 文档版本 | **v1.3.5**（2026-12-21，桌面界面稳定性与单实例、安卓 `singleTask` 与 APK 2.8；§15 含 v1.2.1–v1.3.5） |
| 状态 | **冻结（Frozen）** —— 下游实现与验收的唯一契约来源 |
| 负责人 | architect（需求与架构负责人） |
| 适用范围 | 本地运行的「音频 → 电吉他单声部 TAB」工具，浏览器中文界面 |
| 变更流程 | 任何签名 / JSON 键 / 阈值变更必须先改本文件并通知 captain；实现代码与测试不得自行偏离 |

> 本文件是团队唯一契约。凡与本文冲突的实现、测试或文档，一律以本文为准。v1.2 相对 v1.1 的变化见 §15 变更记录。

---

## 1. 目标与非目标

### 1.1 产品目标（v1 必达）

1. **输入**：本地音乐音频文件（`.wav` / `.mp3` / `.flac` / `.m4a` / `.ogg`），单文件 ≤ 64 MB、时长 ≤ 10 分钟。
2. **服务端**：Python 3.12 + numpy（+ 可选 scipy / soundfile / librosa）完成：解码 → 起音检测（onset）→ 单音旋律提取（YIN 音高追踪 + 音符切分）→ 吉他指法动态规划 → 六线 ASCII TAB 渲染。
3. **浏览器端**：展示波形、音符列表、六线 ASCII TAB、指板位置图；支持乐器（电吉他 / 木吉他原声）、**木吉他/电吉他模式切换**（木吉他重参数与和弦解读，电吉他重效果器参数）、调弦（7 种）、变调夹（0–12 品）、量化（关/4/8/16/32 分音符）、BPM（30–300，或自动）；播放高亮（波形 / 音符 / 指板 / TAB 列联动）；导出 TXT、JSON、**六线 TAB 谱 PDF** 与 **效果器分析 PDF**。
4. **本地一键启动**：`guitar-tab\start.cmd` 或 `guitar-tab\py.cmd run.py`，自动打开浏览器；服务只监听 `127.0.0.1`。
5. **中文界面**：所有面向用户的文案（按钮、提示、错误、导出头）均为简体中文。
6. **运行期离线**：启动后不访问任何外部网络/ CDN；前端零构建（原生 HTML/CSS/JS）。

### 1.2 明确非目标（v1 不做，避免范围蔓延）

- 复音分离 / 和弦识别 / 多轨分轨；混合音乐只做“主导旋律最佳努力”，并在 `meta.warnings` 中说明。
- MusicXML / GP 文件导入导出（只做 TXT、JSON 与 PDF 排版导出）。
- 移动端原生 App、云部署、账号体系、数据库。
- 模型训练或在线下载模型（basic-pitch 仅作为**可选**本地增强引擎，缺失自动回退，见 §10.2）。
- 自动制谱排版（多声部、时值符号、休止符标记）——ASCII TAB 用等宽网格表达。

---

## 2. 术语与数据模型（冻结）

### 2.1 音符 `note`（JSON 对象，键名与类型冻结）

```json
{"start": 0.0, "duration": 0.45, "midi": 64, "velocity": 96, "confidence": 0.96}
```

| 键 | 类型 | 约束 | 含义 |
|---|---|---|---|
| `start` | float | ≥ 0，秒，绝对时间 | 音符起始（相对音频开头） |
| `duration` | float | ≥ 0.06（见 §5.3），秒 | 音符时长 |
| `midi` | int | 28–84（受 `FMIN/FMAX` 限制） | MIDI 音高（A4=69=440 Hz） |
| `velocity` | int | 1–127 | 力度（由 RMS 映射） |
| `confidence` | float | 0.0–1.0 | 置信度（YIN 非周期度反推） |

- 音符列表按 `start` **严格升序**，且 **不重叠**（`notes[i].start + notes[i].duration <= notes[i+1].start + 1e-9`）。
- 只允许新增以 `x_` 开头的扩展键；客户端必须忽略未知键。不得重命名/删除上述 5 个键。

### 2.2 指法位置 `position`（JSON 对象）

```json
{"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.45, "confidence": 0.96}
```

| 键 | 类型 | 约束 | 含义 |
|---|---|---|---|
| `string` | int | 1–6 | 弦号：**1 = 高音 e 弦**，6 = 低音 E 弦 |
| `fret` | int | 0–24 | 品位；0 = 空弦 |
| `midi` | int | — | 与音符一致 |
| `start` / `duration` / `confidence` | — | — | 与 §2.1 同义 |

- 不可弹奏的音（超出所选调弦 + 变调夹的音域）**不进入** `positions`，计入 `meta.warnings`。
- 位置列表与 `tab.positions` 中顺序按 `start` 升序；同一时刻只允许单音（v1 单声部）。
- 键集合固定为上述 6 个；实现**不输出** `end`（时长由 `start + duration` 计算）。`tab.positions` 与 `measures[].notes` 均为该 6 键对象；显式传入含额外键的 `positions` 时按 §7.3 第 8 条规范化（未知键丢弃）。

### 2.3 弦品位公式（全项目唯一口径）

```text
open_midi[tuning][string]         # 弦 1..6 的空弦音高（§8.1）
midi = open_midi[tuning][string] + capo + fret
fret = midi - open_midi[tuning][string] - capo      # 反解，要求 0 <= fret <= 24
```

### 2.4 调弦字典 `tuning`（冻结）

```python
TUNINGS = {
  "standard":    {"label": "标准调弦",     "names": ("e", "B", "G", "D", "A", "E"),  "midi": (64, 59, 55, 50, 45, 40)},
  "drop_d":      {"label": "Drop D",      "names": ("e", "B", "G", "D", "A", "D"),  "midi": (64, 59, 55, 50, 45, 38)},
  "eb_standard": {"label": "降半音（Eb）", "names": ("Eb", "Bb", "Gb", "Db", "Ab", "Eb"), "midi": (63, 58, 54, 49, 44, 39)},
  "d_standard":  {"label": "D 标准调弦",   "names": ("D", "A", "F", "C", "G", "D"),  "midi": (62, 57, 53, 48, 43, 38)},
  "dadgad":      {"label": "DADGAD",      "names": ("D", "A", "G", "D", "A", "D"),  "midi": (62, 57, 55, 50, 45, 38)},
  "open_d":      {"label": "Open D",      "names": ("D", "A", "F#", "D", "A", "D"), "midi": (62, 57, 54, 50, 45, 38)},
  "open_g":      {"label": "Open G",      "names": ("D", "B", "G", "D", "G", "D"),  "midi": (62, 59, 55, 50, 43, 38)},
}
```

> v1.2.4 在保持现有 4 套调弦不变的前提下新增 `dadgad` / `open_d` / `open_g`（names 为 1 弦→6 弦，midi 同序）。

### 2.5 时间与网格

- 所有时间单位均为**秒**（float），保留原始浮点精度；JSON 中不做强制小数位截断（示例中 2–3 位仅为可读）。
- 量化网格：`grid_q` ∈ {4, 8, 16, 32}（4=四分、8=八分、16=十六分、32=三十二分）；`quantize=0` 表示“不吸附”，但 ASCII 渲染仍使用十六分音符网格（`grid_q=16`）。
- 槽时长：`slot = (60 / bpm) * 4 / grid_q`；吸附规则：`slot_index = floor(start / slot + 0.5)`（四舍五入，避免银行家舍入）。
- 小节：`measure_duration = (60 / bpm) * beats_per_measure`（v1 默认 `beats_per_measure = 4`，即 4/4 拍；接口允许 1–16，前端固定 4/4）。

---

## 3. 目录结构、入口与依赖政策

### 3.1 目录结构（必须一致；空目录可先保留占位）

```text
guitar-tab/
├── SPEC.md                 # 本文件（契约）
├── README.md               # 使用说明（t10 集成任务负责）
├── py.cmd                  # 统一 Python 入口（已冻结，见 §3.2）
├── setup_deps.cmd          # 可选依赖安装（项目内 .venv）
├── requirements.txt        # 锁定版本依赖清单
├── run.py                  # 服务启动器（CLI，见 §5.6）
├── start.cmd               # 一键启动（双击即用）
├── backend/
│   ├── __init__.py
│   ├── audio_io.py
│   ├── onset.py
│   ├── pitch.py
│   ├── tab.py
│   ├── transcribe.py
│   ├── app.py
│   ├── benchmark.py
│   └── engine_basic_pitch.py   # 可选增强引擎（§12，存在才启用）
├── frontend/
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   └── demo.wav            # 旧 /static 示例回退（与 assets/demo_riff.wav 字节一致，t10）
├── tests/
│   ├── __init__.py
│   ├── test_audio_io.py
│   ├── test_onset.py
│   ├── test_pitch.py
│   ├── test_tab.py
│   ├── test_transcribe.py
│   ├── test_benchmark.py
│   ├── test_api.py
│   ├── test_ui_static.py   # 前端静态契约（15 条，t7）
│   ├── test_frontend_contract.py  # 前端行为契约 + 交付完整性回归（t10）
│   ├── test_desktop_ui.py  # 桌面版纯函数/截图契约（§17.4）
│   └── test_portability.py # Windows 移植性：无用户目录硬编码、解释器/ffmpeg/SDK 自动发现（§19）
├── assets/
│   └── demo_riff.wav       # 8 s 演示 riff（benchmark --demo 生成，canonical）
├── docs/ENV.md             # 环境勘察记录（t1/t2 产出）
├── artifacts/              # benchmark / demo / 验收产物（gitignore）
└── .venv/                  # 可选虚拟环境（setup_deps.cmd 创建；gitignore）
```

### 3.2 `guitar-tab\py.cmd`（v1.2.5 起可移植，行为冻结）

- 设置 `PYTHONPATH=<guitar-tab>`（保持已有 PYTHONPATH 追加在后）与 `PYTHONUTF8=1`，不依赖调用者 cwd（`%~dp0`）。
- 解释器发现顺序（逐项校验能 `import numpy`，支持环境变量覆盖）：
  1. `GUITARTAB_PYTHON` / `GT_PYTHON`（`.exe` 路径）；
  2. 项目 `.venv\Scripts\python.exe`；
  3. `py.exe -3` / `python.exe`（PATH；**必须显式写 `.exe`**，否则本目录的 `py.cmd` 会因当前目录优先而递归调用自身）；
  4. DSH 运行时 `%USERPROFILE%\.dsh\dsh-runtimes\*\dependencies\python`（存在才用）。
- 全部参数原样透传；返回子进程退出码；找不到解释器或 numpy 缺失时打印中文提示并以 `9009` 退出。
- `GUITARTAB_VERBOSE=1` 时打印最终解释器路径。
- 约束：脚本中不得出现写死的用户目录；不得依赖 PATH 上 `py` 的具体 Python 版本（本机为 3.15，见 `docs/ENV.md`）。

### 3.3 `setup_deps.cmd` 与 `requirements.txt`

- `setup_deps.cmd`：自动发现 Python 3（与 §3.2 同序，但不优先 `.venv`），缺失时提示安装；若 `.venv` 不存在则用该解释器创建 `guitar-tab\.venv`（`--system-site-packages`，可复用已有 numpy）；numpy 缺失时 `pip install -r requirements.txt`；`PIP_NO_INDEX=1` 做一次离线一致性自检；最后通过 `backend.audio_io.ffmpeg_path()` 探测 ffmpeg 并打印路径或安装建议（winget/choco/scoop/`GUITARTAB_FFMPEG`）。
- 支持环境变量 `GT_PIP_INDEX` 指定镜像（默认 PyPI）。
- **返回码语义**：`0` = 解释器就绪（可选依赖可能因网络缺失，主流程仍可运行）；非 `0` 仅当虚拟环境创建失败。
- 可选依赖安装失败必须打印中文警告并继续，**不得阻塞**产品运行。
- `requirements.txt` 锁定：`numpy==2.3.5`、`scipy==1.18.1`、`soundfile==0.14.0`、`librosa==0.10.2.post1`（本机网络受限未完成全部安装，策略见 §10 与 `docs/ENV.md` 附录）。

### 3.4 一键启动

```text
guitar-tab\start.cmd            # 等价于 py.cmd run.py，默认打开浏览器
guitar-tab\start-mobile.cmd     # py.cmd run.py --lan（打印局域网手机地址）
guitar-tab\start-desktop.cmd    # pythonw desktop.py（桌面版，无控制台）
guitar-tab\py.cmd run.py        # 手动启动，Ctrl+C 停止
guitar-tab\py.cmd run.py --no-browser --port 8770
```

`start.cmd` 内容冻结为：

```bat
@echo off
chcp 65001 >nul
cd /d "%~dp0"
call py.cmd run.py
```

---

## 4. 模块接口契约（签名逐字冻结）

> 规则：以下签名、常量名、返回键**不得新增/重命名/删除**；允许新增以 `_` 开头的私有函数或以 `x_` 开头的扩展键。所有模块必须可 `import` 且不产生副作用（不启动服务、不写文件）。公共函数对非法输入抛 `ValueError`（参数类）或 `AudioDecodeError`（解码类）。

### 4.1 `backend/audio_io.py`

```python
SR: int = 22050
SUPPORTED_EXTS: tuple[str, ...] = (".wav", ".mp3", ".flac", ".m4a", ".ogg")
MAX_DURATION_S: float = 600.0

class AudioDecodeError(Exception): ...

def ffmpeg_path() -> str | None
def decode_to_wav(src_path: str, dst_dir: str, sample_rate: int = SR) -> str
def load_audio(path: str, sample_rate: int = SR) -> tuple[np.ndarray, int]
def probe_duration(path: str) -> float
```

- `ffmpeg_path()`：依次检查 `C:\Users\82072\AppData\Local\Python\bin\ffmpeg.exe`、PATH 上的 `ffmpeg`、环境变量 `FFMPEG`；返回绝对路径，找不到返回 `None`。
- `decode_to_wav(src, dst_dir, sr)`：调用 ffmpeg 输出 **16-bit PCM、单声道、`sr` Hz** 的 WAV（`-y -i <src> -ar <sr> -ac 1 -sample_fmt s16 <dst>`），返回解码后 WAV 的绝对路径；失败抛 `AudioDecodeError`（消息含 ffmpeg stderr 尾部 ≤ 400 字符）。
- `load_audio(path, sr)`：成功返回 `(samples, sr)`；`samples` 为 `np.float64`、一维、已归一化到 `[-1.0, 1.0]`（int16 除以 32768.0）。`.wav` 优先标准库 `wave` 读取；其他格式先 `decode_to_wav` 到临时目录再读。允许在 `soundfile` 可用时走快速路径，但 `ImportError` 时必须回退且行为一致。空/过短音频（< 0.05 s）抛 `AudioDecodeError`。
- `probe_duration(path)`：WAV 用文件头计算；其他格式经 ffmpeg 解码到临时 WAV 后计算；失败抛 `AudioDecodeError`。

### 4.2 `backend/onset.py`

```python
FRAME: int = 2048
HOP: int = 256
SMOOTH: int = 3
DELTA: float = 0.8
MIN_GAP: float = 0.03

def onset_strength(samples: np.ndarray, sr: int = SR, frame: int = FRAME, hop: int = HOP) -> tuple[np.ndarray, np.ndarray]
def detect_onsets(samples: np.ndarray, sr: int = SR, frame: int = FRAME, hop: int = HOP,
                  delta: float = DELTA, min_gap: float = MIN_GAP) -> dict[str, np.ndarray]
def estimate_tempo(times, strengths=None, min_bpm: float = 40.0, max_bpm: float = 240.0,
                   default_bpm: float = 120.0) -> float
```

- `onset_strength` → `(times, strength)`：帧中心时间（秒，float64）与谱通量强度（归一化到 `[0,1]`，峰值为 1.0）。
- `detect_onsets` → `{"times": float64 array, "strengths": float64 array}`，两数组等长、`times` 严格升序、`strengths ∈ [0,1]`、`strengths` 最大值为 1.0（无起音时两数组长度均为 0）。峰选择规则见 §5.1。
- `estimate_tempo`：返回 BPM（float，四舍五入 1 位小数），范围 `[min_bpm, max_bpm]`；起音数 < 2 时返回 `default_bpm`。`strengths` 缺省时等权。

### 4.3 `backend/pitch.py`

```python
FRAME: int = 2048
HOP: int = 256
FMIN: float = 65.0
FMAX: float = 1400.0
YIN_THRESHOLD: float = 0.15
MIN_NOTE_DURATION: float = 0.06
MAX_MIDI: int = 84

def track_pitch(samples: np.ndarray, sr: int = SR, frame: int = FRAME, hop: int = HOP,
                fmin: float = FMIN, fmax: float = FMAX,
                threshold: float = YIN_THRESHOLD) -> dict[str, np.ndarray]
def extract_notes(samples: np.ndarray, sr: int = SR, frame: int = FRAME, hop: int = HOP,
                  fmin: float = FMIN, fmax: float = FMAX, threshold: float = YIN_THRESHOLD,
                  min_note_duration: float = MIN_NOTE_DURATION,
                  max_midi: int = MAX_MIDI) -> list[dict]
```

- `track_pitch` → 键固定为 `times`、`freqs`、`confidence`、`rms`（均为 float64，等长）：
  `freqs[i] == 0.0` 表示该帧无可靠音高；`confidence ∈ [0,1]`；`rms ∈ [0,1]`（按 32768 归一）。
- `extract_notes` → §2.1 的 note 列表（升序、不重叠）。切分规则冻结见 §5.2。
- 允许 `librosa` 可用时仅作辅助校验，但输出必须与 numpy 主路径语义一致；不得因缺少可选依赖改变行为。

### 4.4 `backend/tab.py`

```python
TUNINGS: dict[str, dict]                     # 见 §2.4（键与内容冻结）
MAX_FRET: int = 24
CAPO_MAX: int = 12
DEFAULT_QUANTIZE: int = 16
QUANTIZE_CHOICES: tuple[int, ...] = (0, 4, 8, 16, 32)
BPM_MIN: float = 30.0
BPM_MAX: float = 300.0
DEFAULT_BPM: float = 120.0

def string_midi(tuning: str, string: int, fret: int, capo: int = 0) -> int
def fit_string(midi: int, tuning: str = "standard", capo: int = 0, max_fret: int = MAX_FRET) -> int | None
def assign_positions(notes: list[dict], tuning: str = "standard", capo: int = 0,
                     max_fret: int = MAX_FRET) -> list[dict]
def to_tab(notes: list[dict], positions: list[dict] | None = None, tuning: str = "standard",
           capo: int = 0, quantize: int = DEFAULT_QUANTIZE, bpm: float = DEFAULT_BPM,
           beats_per_measure: int = 4) -> dict
```

- `string_midi`：`open_midi + capo + fret`；非法 `string/tuning/capo/fret` 抛 `ValueError`。
- `fit_string`：返回可弹该音的最优弦号（1–6）：优先 **fret 最小**，并列取 **弦号小**；不可弹返回 `None`。
- `assign_positions(notes, tuning, capo)`：对可弹音符做动态规划，返回位置列表（§2.2）。成本函数与裁决规则冻结见 §7.2。不可弹音符被跳过（调用方负责 warning）。
- `to_tab(...)`：返回键固定为：

```text
{"positions": [...], "measures": [...], "ascii": [6 行], "bpm": float,
 "quantize": int, "tuning": str, "tuning_label": str, "capo": int}
```

  `measures[i] = {"index": 1 起, "start": float, "end": float, "bpm": float,
  "notes": [position...], "ascii": [6 行]}`，`ascii` 恰为 6 行（弦 1 → 弦 6，弦 1 在前）。
  量化/小节/字符规则见 §7.3。非法 `tuning/capo/quantize/bpm/beats_per_measure` 抛 `ValueError`。

### 4.5 `backend/transcribe.py`

```python
def transcribe_file(src_path: str, tuning: str = "standard", capo: int = 0,
                    quantize: int = 16, bpm: float | None = None,
                    engine: str = "auto") -> dict
```

- 返回 `{"meta": {...}, "notes": [...], "tab": {...}}`（不含 `ok`；HTTP 层再加 `ok`，见 §7.5）。
- `meta` 键固定为（v1.2.4 起 17 键）：`filename, duration, sr, samples, tempo_bpm, tempo_source, instrument, instrument_label, tuning, tuning_label, capo, quantize, note_count, onset_count, warnings, elapsed_ms, engine`。
  - `instrument` ∈ `{"electric","acoustic"}`，默认 `electric`；`instrument_label` 为中文展示名（`电吉他` / `木吉他（原声）`）。
  - `tempo_source` ∈ `{"auto", "user"}`；`engine = {"name": "numpy"|"basic_pitch", "version": str, "fallback_reason": str|null}`。
  - `warnings`：中文短句列表（如“有 2 个音超出所选调弦的可弹音域，已从 TAB 省略”），无警告为 `[]`。
- 流程：`load_audio` → **底噪抑制**（§25，干净音频跳过）→ `detect_onsets` → 音符提取（引擎选择，§10.2）→ 节奏（`estimate_tempo` 或用户 `bpm`）→ `assign_positions` → `to_tab`。效果器分析仍用抑制前的原始样本。
- 校验顺序：`instrument ∈ INSTRUMENTS`（缺省 electric）→ `tuning ∈ TUNINGS` → `1 <= capo <= 12`？**注意**：`capo=0` 有效，因此 `0 <= capo <= CAPO_MAX`；`quantize ∈ QUANTIZE_CHOICES`；`bpm` 为 `None` 或 `30 <= bpm <= 300`；`engine ∈ {"auto","numpy","basic_pitch"}`。非法抛 `ValueError`（HTTP 400）。
- `meta.elapsed_ms` 为本次转写耗时（int 毫秒），仅此字段允许非确定性。

### 4.6 `backend/app.py`

```python
MAX_BODY_BYTES: int = 64 * 1024 * 1024

def create_server(host: str = "127.0.0.1", port: int = 8765) -> http.server.ThreadingHTTPServer
```

- 返回已 `bind` 的 `ThreadingHTTPServer`（`daemon_threads = True`），调用方执行 `serve_forever()`。
- HTTP 行为见 §6。静态资源从 `guitar-tab/frontend/` 提供；演示音频从 `guitar-tab/assets/` 提供（`GET /assets/<file>`，t10）；两处均**禁止路径穿越**（解析后必须仍在对应目录内）。
- 临时文件：每次转写使用独立临时目录，请求结束后（含异常）必须删除；不得残留 `guitartab-*` 目录。
- 不打印访问日志之外的信息；异常不得让服务崩溃（单请求 500 后继续服务）。

### 4.7 `backend/benchmark.py`

```python
SR: int = 22050

def synthesize_guitar_note(midi: int, duration: float, sr: int = SR,
                           velocity: float = 0.8, seed: int = 0) -> np.ndarray
def render_sequence(notes: list[dict], sr: int = SR, duration: float | None = None,
                    noise_snr_db: float | None = None, seed: int = 0) -> np.ndarray
def make_benchmark(out_dir: str, seconds: float = 30.0, clips: int = 3, seed: int = 7,
                   noisy_snr: float | None = None, demo: bool = False) -> dict
def score(truth_notes: list[dict], predicted_notes: list[dict], onset_tol: float = 0.05,
          duration_ratio: tuple[float, float] = (0.5, 2.0)) -> dict
def main(argv: list[str] | None = None) -> int
```

- 合成模型见 §9.1；`render_sequence` 返回 float64 波形（峰值 ≤ 0.95），`duration=None` 时取 `max(start+duration)+0.5s`。
- `make_benchmark` 生成 `clips` 个音频、对应 truth JSON 与 `manifest.json`，返回 manifest 字典（见 §9.3）；`demo=True` 时额外生成 8 秒 `assets/demo_riff.wav`。
- `score` 返回键：`{"precision", "recall", "f1", "pitch_accuracy", "matched", "count_truth", "count_pred", "onset_tolerance", "duration_ratio"}`，匹配算法见 §9.2。
- `main(argv)` CLI 参数：`--out DIR`（默认 `guitar-tab/artifacts/bench`）、`--seed INT`（默认 7）、`--seconds FLOAT`（默认 30）、`--clips INT`（默认 3）、`--noisy-snr FLOAT`（默认 None；给定值如 10 时生成加噪集）、`--demo`（生成 8s 演示 riff）、`--json`（**布尔开关**：stdout 输出机器可读 JSON 报告；不接收路径，`report.json` 始终写入 `<out>/report.json`，需要保存 stdout 时用 shell 重定向，t10 F14）。`main` 正常完成返回 0；生成或转写异常返回 1。

### 4.8 `run.py`（启动器，t6 交付）

```text
python run.py [--host 127.0.0.1] [--port 8765] [--no-browser] [--no-fallback]
```

- 默认 `127.0.0.1:8765`；端口被占用时依次尝试 `8770`、`8772`，再 `+1` 递增最多 10 次；`--no-fallback` 关闭回退；显式 `--port` 仍允许回退（除非 `--no-fallback`）。
- 启动后打印中文横幅（含实际 URL）；默认调用 `webbrowser.open(url)`（`--no-browser` 关闭）。
- `KeyboardInterrupt` 时打印“服务已停止”并返回 0；无法绑定任何端口时打印中文错误并返回 1。

### 4.9 前端（native，无构建）

- 文件：`frontend/index.html`、`frontend/styles.css`、`frontend/app.js`；**不得**引用任何外部 URL（CDN/字体/图标）。
- 必须存在的 DOM id（验收脚本据此检查）：`#app`、`#file-input`、`#drop-zone`、`#btn-sample`、`#btn-transcribe`、`#status`、`#progress`、`#waveform`、`#note-list`、`#tab-ascii`、`#fretboard`、`#tuning`、`#capo`、`#quantize`、`#bpm`、`#btn-play`、`#btn-export-txt`、`#btn-export-json`。
- 交互契约：选择/拖放文件 → 校验扩展名（中文错误提示）→ `POST /api/transcribe` → 渲染波形/音符/TAB/指板；修改调弦/变调夹/量化/BPM 后重新请求并刷新；**播放使用 `HTMLAudioElement`（`<audio>` 元素）**，由 `currentTime` 驱动当前音符、TAB 列与指板位置高亮；`AudioContext` 仅用于解码上传音频以绘制波形（不负责播放，t10 F11）；导出 TXT/JSON 用 Blob 下载。
- 演示音频：优先 `GET /assets/demo_riff.wav`（SPEC §8.2 生成），失败回退 `GET /static/demo.wav`；两者都缺失时中文错误条给出 `guitar-tab\py.cmd -m backend.benchmark --demo` 修复命令（t10 F4/F10）。
- 空状态、加载中、错误态均需中文文案；错误展示服务端 `error.message`。
- 导出模板与 JSON 结构见 §6.7。

---

## 5. DSP 参数与算法（冻结）

### 5.1 起音检测（onset.py）

常量为 §4.2 所列值。算法：Hann 窗帧（2048）→ FFT → 幅度谱 → 相邻帧正向差求和（谱通量）→ 3 点滑动平均 → 除以最大值归一化；自适应阈值 `thr = median(strength) + delta * std(strength)`；局部极大且 `strength > thr` 的帧为候选；按强度从高到低做 `MIN_GAP`（0.03 s）非极大抑制，保留强者；输出按时间升序，`strengths` 再按最大值归一化到 1.0。`delta` 越小越敏感（验收用默认 0.8，允许测试传参）。

### 5.2 音高追踪与音符切分（pitch.py）

- YIN：帧长 2048、hop 256；差分函数 `d(τ)=Σ(x[j]-x[j+τ])²`，累积均值归一化差分 `d'(τ)=d(τ)/((1/τ)Σ_{k=1..τ}d(k))`；在 `τ ∈ [sr/FMAX, sr/FMIN]` 内取首个 `d'(τ) < threshold` 的 τ（否则取 `d'` 最小处）；`freq = sr/τ`；`confidence = clamp(1 - d'(τ), 0, 1)`；`rms = sqrt(mean(frame²))`（已按 32768 归一）；无声帧 `freq=0, confidence=0`。
- 切分（`extract_notes`）：
  1. 有效帧 = `freqs>0` 且 `confidence ≥ 0.5` 且 `midi ≤ max_midi`，`midi = round(69 + 12*log2(freq/440))`。
  2. 连续有效帧为一段；段内 `midi` 取众数（并列取靠近段中点者）；段 `start=times[首帧]`，`duration=帧数*hop/sr`。
  3. 相邻两段若 `midi` 相同且间隙 `< 0.04 s`，合并为一段（跨度覆盖间隙）。
  4. 丢弃 `duration < min_note_duration (0.06)` 的段。
  5. `velocity = clamp(round(1 + 126 * min(1.0, rms_seg / 0.25)), 1, 127)`；`confidence = mean(段内置信度)`。
  6. 输出前再次保证升序、不重叠（浮点误差用 1e-9 容差）。

### 5.3 其余常量

| 常量 | 值 | 所在模块 | 说明 |
|---|---|---|---|
| `SR` | 22050 | audio_io / benchmark | 全流程采样率 |
| `FRAME` | 2048 | onset / pitch | 分析帧长 |
| `HOP` | 256 | onset / pitch | 帧移（≈11.6 ms） |
| `FMIN` / `FMAX` | 65 / 1400 Hz | pitch | 允许音高范围（C2–F6） |
| `YIN_THRESHOLD` | 0.15 | pitch | 越低越严格 |
| `MIN_NOTE_DURATION` | 0.06 s | pitch | 最短音符 |
| `DELTA` / `MIN_GAP` | 0.8 / 0.03 s | onset | 峰选择与最小间隔 |
| `MAX_FRET` / `CAPO_MAX` | 24 / 12 | tab | 品位与变调夹上限 |
| `MAX_BODY_BYTES` | 64 MB | app | 上传体积上限 |
| `DEFAULT_QUANTIZE` | 16 | tab | 十六分音符 |
| `BPM_MIN` / `BPM_MAX` / `DEFAULT_BPM` | 30 / 300 / 120 | tab | 速度范围与默认值 |

---

## 6. HTTP 与 JSON 契约

### 6.1 通用

- 只监听 `127.0.0.1`；HTTP/1.1；响应 `Content-Type` 带 `charset=utf-8`；JSON 用 `ensure_ascii=False`。
- API 响应统一 `Cache-Control: no-store`；静态资源可 `Cache-Control: max-age=3600`。
- 请求体为**原始二进制音频**（非 multipart）。前端用 `fetch(url, {method:"POST", body: file})`。
- 所有 JSON 顶层成功为 `{"ok": true, ...}`，失败为 `{"ok": false, "error": {...}}`。

### 6.2 路由表

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 返回 `frontend/index.html`（text/html; charset=utf-8） |
| GET | `/static/<file>` | 返回 `frontend/<file>`；仅允许一层文件名（`[A-Za-z0-9._-]+`），不存在 404 |
| GET | `/assets/<file>` | 返回 `assets/<file>`（演示音频 `demo_riff.wav`；同样仅一层文件名、解析后须在 `assets/` 内，否则 404） |
| GET | `/api/health` | 健康检查 JSON |
| POST | `/api/transcribe` | 音频转写（核心接口） |
| POST | `/api/export/pdf` | 把转写结果排成 PDF（TAB 谱或效果器分析，见 §6.7 与 §22.2） |
| 其他 | `/api/*` | 404/405 JSON（见 §6.5） |

### 6.3 `GET /api/health`（200）

```json
{
  "ok": true, "status": "ok", "version": "1.0.0",
  "python": "3.12.14", "numpy": "2.3.5", "ffmpeg": "9.0.2", "ffmpeg_ok": true,
  "sample_rate": 22050,
  "tunings": [{"key": "standard", "label": "标准调弦"}, {"key": "drop_d", "label": "Drop D"},
              {"key": "eb_standard", "label": "降半音（Eb）"}, {"key": "d_standard", "label": "D 标准调弦"},
              {"key": "dadgad", "label": "DADGAD"}, {"key": "open_d", "label": "Open D"},
              {"key": "open_g", "label": "Open G"}],
  "engine": {"name": "numpy", "available": ["numpy"]},
  "uptime_s": 12.3
}
```

`ffmpeg` 为版本字符串或 `null`；`ffmpeg_ok=false` 时仍返回 200（仅 WAV 可用）。

### 6.4 `POST /api/transcribe`

**Query 参数**

| 参数 | 必填 | 类型 | 默认 | 约束 |
|---|---|---|---|---|
| `filename` | 是 | string | — | 非空；用于结果展示与扩展名校验；取 basename |
| `instrument` | 否 | enum | `electric` | `electric/acoustic`；空字符串视为非法 |
| `tuning` | 否 | enum | `standard` | `standard/drop_d/eb_standard/d_standard/dadgad/open_d/open_g` |
| `capo` | 否 | int | `0` | `0..12` |
| `quantize` | 否 | int | `16` | `0/4/8/16/32` |
| `bpm` | 否 | float | 自动 | `30..300`；缺省由起音估计 |
| `engine` | 否 | enum | `auto` | `auto/numpy/basic_pitch`（§12） |

**请求体**：原始音频字节，长度 `1..67108864`；`Content-Type` 若为 `text/*` 或 `application/json` 或 `multipart/form-data` → 415（用 raw body 上传）。

**响应 200**：`{"ok": true, "meta": {...}, "notes": [...], "tab": {...}}`，结构逐字段如 §2 / §4.5 / §4.4；完整示例见 §7.6。

**限制与清理**：体积 > 64 MB → 413；解码失败/音频过短 → 400 `INVALID_AUDIO`；服务器端临时目录必须在响应前删除（错误路径也要删除）。

### 6.5 错误响应（JSON）

```json
{"ok": false, "error": {"code": "INVALID_PARAM", "message": "变调夹必须在 0–12 品之间", "field": "capo"}}
```

| HTTP | code | 触发条件 | message 示例（中文） |
|---|---|---|---|
| 400 | `MISSING_FILENAME` | 缺少/空 `filename` | 缺少文件名参数 filename |
| 400 | `INVALID_PARAM` | instrument/tuning/capo/quantize/bpm/engine 非法 | 量化取值必须为 0/4/8/16/32 |
| 400 | `EMPTY_BODY` | 请求体为空 | 上传内容为空 |
| 400 | `INVALID_AUDIO` | 解码失败、格式不支持、音频过短 | 无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg |
| 404 | `NOT_FOUND` | 未知 `/api/*` | 接口不存在 |
| 405 | `METHOD_NOT_ALLOWED` | 方法不允许（如 POST /api/health） | 请求方法不允许 |
| 413 | `PAYLOAD_TOO_LARGE` | 体积 > 64 MB | 文件过大：上限 64 MB |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Content-Type 不支持（§6.4） | 请以原始二进制方式上传音频文件 |
| 500 | `FFMPEG_MISSING` | 非 WAV 且找不到 ffmpeg | 未找到 ffmpeg，无法解码该音频格式 |
| 500 | `INTERNAL` | 未捕获异常 | 服务器内部错误 |

- `error.field` 可选，仅在参数类错误时出现。
- 未捕获异常必须记录到 stderr（含 traceback），响应体不得泄露路径细节。

### 6.6 响应示例（2 小节、8 音符，标准调弦，capo=0，quantize=16，BPM=120）

```json
{
  "ok": true,
  "meta": {
    "filename": "demo_riff.wav",
    "duration": 4.0,
    "sr": 22050,
    "samples": 88200,
    "tempo_bpm": 120.0,
    "tempo_source": "auto",
    "instrument": "electric",
    "instrument_label": "电吉他",
    "tuning": "standard",
    "tuning_label": "标准调弦",
    "capo": 0,
    "quantize": 16,
    "note_count": 8,
    "onset_count": 8,
    "warnings": [],
    "elapsed_ms": 312,
    "engine": {"name": "numpy", "version": "1.0.0", "fallback_reason": "未安装 basic-pitch，已回退 numpy 主路径"}
  },
  "notes": [
    {"start": 0.0, "duration": 0.45, "midi": 64, "velocity": 96, "confidence": 0.96},
    {"start": 0.5, "duration": 0.4, "midi": 59, "velocity": 88, "confidence": 0.93},
    {"start": 1.0, "duration": 0.45, "midi": 55, "velocity": 92, "confidence": 0.91},
    {"start": 1.5, "duration": 0.4, "midi": 60, "velocity": 90, "confidence": 0.89},
    {"start": 2.0, "duration": 0.45, "midi": 62, "velocity": 94, "confidence": 0.92},
    {"start": 2.5, "duration": 0.4, "midi": 67, "velocity": 97, "confidence": 0.95},
    {"start": 3.0, "duration": 0.45, "midi": 64, "velocity": 95, "confidence": 0.97},
    {"start": 3.5, "duration": 0.4, "midi": 57, "velocity": 87, "confidence": 0.88}
  ],
  "tab": {
    "positions": [
      {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.45, "confidence": 0.96},
      {"string": 2, "fret": 0, "midi": 59, "start": 0.5, "duration": 0.4, "confidence": 0.93},
      {"string": 3, "fret": 0, "midi": 55, "start": 1.0, "duration": 0.45, "confidence": 0.91},
      {"string": 2, "fret": 1, "midi": 60, "start": 1.5, "duration": 0.4, "confidence": 0.89},
      {"string": 2, "fret": 3, "midi": 62, "start": 2.0, "duration": 0.45, "confidence": 0.92},
      {"string": 1, "fret": 3, "midi": 67, "start": 2.5, "duration": 0.4, "confidence": 0.95},
      {"string": 1, "fret": 0, "midi": 64, "start": 3.0, "duration": 0.45, "confidence": 0.97},
      {"string": 3, "fret": 2, "midi": 57, "start": 3.5, "duration": 0.4, "confidence": 0.88}
    ],
    "measures": [
      {"index": 1, "start": 0.0, "end": 2.0, "bpm": 120.0,
       "notes": [
         {"string": 1, "fret": 0, "midi": 64, "start": 0.0, "duration": 0.45, "confidence": 0.96},
         {"string": 2, "fret": 0, "midi": 59, "start": 0.5, "duration": 0.4, "confidence": 0.93},
         {"string": 3, "fret": 0, "midi": 55, "start": 1.0, "duration": 0.45, "confidence": 0.91},
         {"string": 2, "fret": 1, "midi": 60, "start": 1.5, "duration": 0.4, "confidence": 0.89}
       ],
       "ascii": ["e|0-----------------------------------------------|",
                 "B|------------0-----------------------1-----------|",
                 "G|------------------------0-----------------------|",
                 "D|------------------------------------------------|",
                 "A|------------------------------------------------|",
                 "E|------------------------------------------------|"]},
      {"index": 2, "start": 2.0, "end": 4.0, "bpm": 120.0,
       "notes": [
         {"string": 2, "fret": 3, "midi": 62, "start": 2.0, "duration": 0.45, "confidence": 0.92},
         {"string": 1, "fret": 3, "midi": 67, "start": 2.5, "duration": 0.4, "confidence": 0.95},
         {"string": 1, "fret": 0, "midi": 64, "start": 3.0, "duration": 0.45, "confidence": 0.97},
         {"string": 3, "fret": 2, "midi": 57, "start": 3.5, "duration": 0.4, "confidence": 0.88}
       ],
       "ascii": ["e|------------3-----------0-----------------------|",
                 "B|3-----------------------------------------------|",
                 "G|------------------------------------2-----------|",
                 "D|------------------------------------------------|",
                 "A|------------------------------------------------|",
                 "E|------------------------------------------------|"]}
    ],
    "ascii": [
      "e|0-----------------------------------------------|------------3-----------0-----------------------|",
      "B|------------0-----------------------1-----------|3-----------------------------------------------|",
      "G|------------------------0-----------------------|------------------------------------2-----------|",
      "D|------------------------------------------------|------------------------------------------------|",
      "A|------------------------------------------------|------------------------------------------------|",
      "E|------------------------------------------------|------------------------------------------------|"
    ],
    "bpm": 120.0, "quantize": 16, "tuning": "standard", "tuning_label": "标准调弦", "capo": 0
  }
}
```

> 说明：本示例即 `tests/test_tab.py` 与 `tests/test_api.py` 的黄金样例；整曲 6 行 ASCII 长度均为 100 字符（每小节 51 字符：1 个弦名 + 1 个 `|` + 48 个格 + 1 个 `|`）。
>
> `engine.fallback_reason` 语义（t10 F13）：`engine=auto` 且 basic-pitch 不可用时为中文原因字符串（本示例即此情况，如“未安装 basic-pitch，已回退 numpy 主路径”）；`engine=numpy`（显式主路径）或 basic-pitch 成功时为 `null`。详见 §10.2。

### 6.7 导出契约

- **TXT**（文件名为 `<原文件名去扩展名>_<yyyymmdd-HHMMSS>.txt`，UTF-8 无 BOM，`\r\n` 换行）：

```text
# GuitarTab Studio 导出
文件名: demo_riff.wav
时长: 4.00 s
采样率: 22050 Hz
速度: 120.0 BPM（自动）
调弦: 标准调弦
变调夹: 0 品
量化: 1/16
音符数: 8
导出时间: 2026-12-11T14:00:00

e|0-----------------------------------------------|------------3-----------0-----------------------|
B|------------0-----------------------1-----------|3-----------------------------------------------|
G|------------------------0-----------------------|------------------------------------2-----------|
D|------------------------------------------------|------------------------------------------------|
A|------------------------------------------------|------------------------------------------------|
E|------------------------------------------------|------------------------------------------------|
```

- **JSON**：导出内容 = `POST /api/transcribe` 的完整成功响应（含 `ok: true`、`meta`、`notes`、`tab`），文件名 `<原文件名去扩展名>_<yyyymmdd-HHMMSS>.json`（与 TXT 使用同一 stem，多扩展名只去掉最后一段），`application/json;charset=utf-8`（t14 F9 / t10）。

- **PDF（v1.3.0 新增）**：`POST /api/export/pdf`，请求 `Content-Type: application/json`，`Content-Length` 上限 16 MB（超过 413 `PAYLOAD_TOO_LARGE`，缺少/非 JSON 415 `UNSUPPORTED_MEDIA_TYPE`，空体 400 `EMPTY_BODY`）。请求体为 JSON 对象：

  ```json
  {"kind": "tab", "filename": "demo_riff.wav", "result": {"ok": true, "meta": {}, "notes": [], "tab": {}, "analysis": {}}}
  ```

  `kind` 必填，`tab`（六线 TAB 谱，含曲目信息、和弦解读、TAB 小节与提示）或 `effects`（效果器分析，含曲目信息、分析摘要、建议效果链、6 项参数、特征与提示）；`result` 必填，为 `POST /api/transcribe` 成功响应（可含 `ok`）；`filename` 可选，用于导出头与默认文件名，自动取 basename、去控制字符、补 `.pdf`。成功响应 200，`Content-Type: application/pdf`、`Cache-Control: no-store`、`Content-Disposition: attachment; filename="<ASCII 回退>"; filename*=UTF-8''<URL 编码名>`。PDF 由纯标准库生成（`backend/pdf_export.py`），内嵌 Noto Sans SC 字体子集（`backend/pdf_font.py`），A4 纵向，可中文检索/复制。非法字段返回 400 `INVALID_PARAM`（`field` 为 `kind`/`result`/`filename`/`body`）。

---

## 7. 吉他指法与 TAB 渲染规则（冻结）

### 7.1 调弦与变调夹

- 调弦表见 §2.4；变调夹把**所有**空弦音整体升高 `capo` 个半音，`fret = midi - open - capo`。
- 可弹判定：`0 <= fret <= MAX_FRET`。
- `capo` 范围 `0..12`；数值上界由 `CAPO_MAX` 常量决定。

### 7.2 指法动态规划（`assign_positions`）

> **实现一致性（v1.2）**：本节与 `backend/tab.py` 的实际实现逐项对齐。成本 = v1.1 的三项基础项 + 开弦偏好 + 同音同位偏好；实现**只**包含本节列出的项，新增任何项必须先修订本节并升级版本。

**输入与候选**

- 音符先按 `(start, 输入顺序)` 稳定升序；逐音校验并复制 `midi/start/duration/confidence`（`start/duration/confidence` 缺省 0 / 0 / 1.0）。
- 每个音符的候选集 `C_i = [(s, f) | s = 1..6, f = midi_i - open_midi[s] - capo, 0 <= f <= max_fret]`（`max_fret` 默认 24），按 `(f, s)` 升序（确定性）。
- 候选为空（超出所选调弦 + 变调夹音域）的音跳过，其余音符保持相对顺序；若无可弹音符，返回 `[]`。

**单音成本（每个候选，含首音）**

```text
add_i(s, f) = 0.01 * f
              - 0.6 * [f == 0]                    # 开弦偏好 OPEN_STRING_BONUS = 0.6
              - 1.0 * [preferred(i) == (s, f)]    # 同音同位偏好 REPEAT_POSITION_BONUS = 1.0
```

- `0.01 * f`：品位惩罚（`HIGH_FRET_COST = 0.01`），偏向低把位。
- `f == 0` 减 0.6：开弦偏好（`OPEN_STRING_BONUS = 0.6`）。黄金样例（§7.4）第 7 音 E4 选择 `(1,0)` 依赖本项：若同时去掉开弦偏好与同音同位偏好（即仅保留 v1.1 的三项基础成本），该音会落到 `(2,5)`；只保留开弦偏好时 `(1,0)` 仍胜出。
- `preferred(i) == (s, f)` 减 1.0：同音同位偏好（`REPEAT_POSITION_BONUS = 1.0`），仅对同一音高**第 2 次及以后**出现、且候选等于该音高首次出现的位置生效（见下方迭代）。

**转移成本**（第 `i-1` 音的 `(s', f')` → 第 `i` 音的 `(s, f)`）

```text
1.0 * |f - f'| + 0.5 * [s != s']      # FRET_CHANGE_COST = 1.0, STRING_CHANGE_COST = 0.5
```

**动态规划与平局裁决**

```text
dp[0][j] = add_0(C_0[j])
dp[i][j] = add_i(C_i[j]) + min_k { dp[i-1][k] + 1.0*|f_j - f_k| + 0.5*[s_j != s_k] }
```

- 前驱 `k` 的平局键：`(dp[i-1][k] + 转移成本, f_k, s_k, k)` 逐项取最小，即**总成本 → 前驱品位（小）→ 前驱弦号（小）→ 前驱候选下标（早）**。
- 末音路径选择：在 `C_{n-1}` 上取 `(dp[n-1][j], f_j, s_j, j)` 逐项最小者，再沿 `prev` 回溯。
- 输出路径即每个音符选中的 `(s, f)`；位置对象键集合固定 6 键（见 §2.2，不含 `end`）。

**同音同位偏好迭代（`DP_REFINE_PASSES = 4`）**

1. 第 1 轮 `preferred` 为空（无同音同位优惠），得到参考路径 `P`。
2. 从第 2 轮起：对 `P` 中每个音高记录其**首次出现**的位置；同音高第 2 次及以后出现时，若候选等于该首次位置，则 `add` 减 1.0。
3. 重算路径 `P'`：若 `P' == P` 立即返回；否则令 `P = P'`，最多执行 4 轮，返回最后一轮路径。该机制使重复音高倾向沿用首次把位，避免「同音异位」来回跳（对应 `tests/test_tab.py::test_repeat_pitch_no_alternate_position`）。

**性质与边界**

- 黄金样例（§7.4）指法 `(1,0)(2,0)(3,0)(2,1)(2,3)(1,3)(1,0)(3,2)` 由上述成本函数复现（`tests/test_tab.py::test_golden_positions` 逐字段断言）。
- 除上述项外，实现**没有**节奏/时长权重，也没有 `0.04*max(0, f-12)`、`0.06*f`、`0.02*把位` 等其它惩罚项；若将来加入，必须同步更新本节与常量并升级 SPEC 版本。
- 时间复杂度 `O(n * C^2)`，`C <= 6`，n ≤ 数千；结果除浮点求和顺序外无随机性。

### 7.3 ASCII 渲染（`to_tab`）

1. `grid_q = quantize if quantize in (4,8,16,32) else 16`；`slot = (60/bpm)*4/grid_q`；`slots_per_measure = int(round(grid_q * beats_per_measure / 4))`，若小于 1 则取 1（防御；`beats_per_measure` 允许 1–16，默认 4，前端 v1 固定 4/4）。
2. 吸附列：`col = floor(start/slot + 0.5)`，`col < 0` 时钳制为 0；同 `col` 同弦多音取 `confidence` 高者（并列取更早位置）；同 `col` 不同弦允许同时显示（v1 单声部时不会发生）。
3. 小节数：先按真实结束时间计算 `n_measures = max(1, ceil((max(start+duration) - 1e-9) / measure_duration))`；再保证量化列不越界：`n_measures = max(n_measures, floor(max(col) / slots_per_measure) + 1)`。`n_measures > 10000` 抛 `ValueError`（「时间范围过大，无法渲染 TAB」）；`start` 过大导致吸附列非有限时同样抛 `ValueError`。
4. 每格固定 **3 字符**：品位左对齐、右侧补 `-`；如 `0--`、`5--`、`12-`；空格位为 `---`。品位 0 用 `0`（不用 `O`）。
5. 行格式：`<弦名>|` + 各小节格串（小节间以 `|` 分隔）+ 末尾 `|`；弦顺序固定 1..6（高音 e 在前）；整曲行与 `measures[].ascii` 行必须逐字符一致（整曲行 = 各小节格串用 `|` 连接）。
6. `quantize=0`：不吸附位置（仍按真实 start 计算 `start/duration` 与 measure 归属），但 ASCII 网格固定 `grid_q=16`，吸附仍用于**渲染列**（即视觉上按 1/16 对齐）；`tab.quantize` 保持 `0`。
7. 调弦名长度不同不补齐：`line = label + "|" + cells + "|"`；客户端用等宽字体呈现。
8. **显式传入 `positions` 时**（跳过 `assign_positions`）：逐项校验 `string`/`fret`/`midi`，且必须满足 `midi == open_midi[string] + capo + fret`，否则抛 `ValueError`（HTTP 400）；实现按键重建位置对象（未知键丢弃），按 `(start, 原顺序)` 稳定排序后参与渲染；返回的 `tab.positions` 即规范化后的列表。

### 7.4 示例（与 §6.6 一致）

标准调弦、capo 0、BPM 120、quantize 16、4/4，音符：`E4(64)@0.0`、`B3(59)@0.5`、`G3(55)@1.0`、`C4(60)@1.5`、`D4(62)@2.0`、`G4(67)@2.5`、`E4(64)@3.0`、`A3(57)@3.5`，对应指法 `(1,0)(2,0)(3,0)(2,1)(2,3)(1,3)(1,0)(3,2)`，整曲 ASCII 见 §6.6。该示例同时是 `tests/test_tab.py` 的黄金用例（逐字符断言）。

### 7.5 边界规则

- 无音符：`ascii` 6 行均为 `弦名|` + 空小节（全 `---`）+ `|`；`measures` 至少 1 个；HTTP 仍 200。
- 全部音符不可弹：`positions=[]`，`warnings` 含“所有音符超出可弹音域…”。
- 负 `capo`、`capo>12`、非法 `tuning`、非法 `quantize`、`bpm` 越界 → `ValueError`（HTTP 400）。
- `beats_per_measure` 不在 1–16（含非整数）→ `ValueError`（HTTP 400）。
- 时间范围过大（`n_measures > 10000`，或吸附列非有限）→ `ValueError`（HTTP 400）。

---

## 8. benchmark 协议与验收阈值

### 8.1 合成吉他音（`synthesize_guitar_note`）

- 基频 `f = 440 * 2^((midi-69)/12)`；6 个谐波，幅度比 `[1.0, 0.5, 0.33, 0.25, 0.2, 0.16]`，加 ±5 音分内随机微失谐（由 `seed` 决定）。
- 包络：5 ms 线性起振 + 指数衰减 `exp(-3*t/duration)` + 末尾 20 ms 余弦淡出；力度缩放 `0.3 + 0.7*velocity`；叠加 3 ms 噪声拨弦瞬态（幅度 0.04，`np.random.default_rng(seed)`）。
- 输出 float64 一维、峰值归一到 ≤0.95；`midi` 范围 40–84。

### 8.2 数据生成（`make_benchmark`）

- 每个 clip 时长 `seconds`（默认 30 s），采样率 22050，16-bit WAV。
- 旋律生成（确定性，seed 派生）：C 大调五声音阶（C D E G A）在 MIDI 52–76 内游走，音符时值 0.18–0.35 s，起始间隔 0.2–0.45 s，含 10% 休止；力度 70–110。
- 输出：`clip_01.wav`、`clip_01.json`（truth note 列表）、`manifest.json`（见 §8.4）；`noisy_snr=10` 时额外生成 `clip_01_snr10.wav`（真值相同）。
- `--demo`：生成 8 s 演示 riff 到 `assets/demo_riff.wav`（供 UI 示例与 E2E）。

### 8.3 评分（`score`）

匹配规则（冻结，保证可复现）：按预测音符 `start` 升序，依次在未匹配的 truth 音符中找 `|Δstart| ≤ onset_tol (0.05 s)` 且 `duration 比值 ∈ [0.5, 2.0]` 的最近候选（`|Δstart|` 最小，并列取 `|Δmidi|` 最小）；匹配成功则 `matched += 1`，若 `midi` 相等则 `pitch_correct += 1`。指标：

```text
precision      = matched / max(1, count_pred)
recall         = matched / max(1, count_truth)
f1             = 2PR / (P + R)，P=R=0 时为 0
pitch_accuracy = pitch_correct / max(1, matched)
```

聚合使用**微平均**（跨 clip 累加分子分母），避免短 clip 权重过大。

### 8.4 CLI 与报告

```text
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/bench --seed 7 --json
guitar-tab\py.cmd -m backend.benchmark --demo
guitar-tab\py.cmd -m backend.benchmark --noisy-snr 10 --seconds 30 --clips 3
```

`--json` 输出结构（stdout 同时写入 `<out>/report.json`）：

```json
{
  "ok": true,
  "thresholds": {"clean_f1": 0.9, "clean_pitch": 0.95, "noisy_f1": 0.75, "speed_30s": 15.0},
  "aggregate": {"precision": 0.0, "recall": 0.0, "f1": 0.0, "pitch_accuracy": 0.0,
                 "matched": 0, "count_truth": 0, "count_pred": 0},
  "clips": [{"name": "clip_01", "audio": "…", "truth": "…", "metrics": {}}],
  "elapsed_ms": 0
}
```

### 8.5 验收阈值（门禁）

| 指标 | 数据集 | 阈值 | 测量方式 |
|---|---|---|---|
| 音符 F1 | clean 合成集（3 clip × 30 s） | **≥ 0.90** | `benchmark.score` 微平均 |
| 音高准确率 | clean 合成集 | **≥ 0.95** | 同上 |
| 音符 F1 | SNR 10 dB 噪声集 | **≥ 0.75** | 同上 |
| 端到端速度 | 30 s clean clip | **< 15 s** | `meta.elapsed_ms`（不含浏览器） |
| 解码正确性 | wav/mp3/flac/m4a/ogg 各 1 个 | 采样率 22050、时长误差 ≤ 0.05 s | `test_audio_io.py` |

> 阈值针对 **numpy 主路径**。启用可选增强引擎（basic-pitch）时阈值不变（不得回退）。

---

## 9. 测试与验收契约

### 9.1 测试文件（必须存在，unittest）

| 文件 | 覆盖 |
|---|---|
| `tests/test_audio_io.py` | 5 种格式解码（ffmpeg 生成）、归一化范围、空文件报错、`probe_duration` 误差 |
| `tests/test_onset.py` | 440 Hz 单音序列起音时间误差 ≤ 30 ms；静音返回空；短促音符检出 |
| `tests/test_pitch.py` | 单音 C4/E4/G4 检出 MIDI 正确、时长误差 ≤ 60 ms；无音符音频返回 `[]`；不重叠 |
| `tests/test_tab.py` | §7.4 黄金 ASCII 逐字符断言、调弦/变调夹/量化/BPM、非法参数报错、DP 确定性 |
| `tests/test_transcribe.py` | `transcribe_file` 端到端（合成 wav）、meta 键完整、30 s 速度 < 15 s |
| `tests/test_benchmark.py` | 合成确定性、score 已知用例（P/R/F1 手算）、`--json` 报告键 |
| `tests/test_api.py` | health、404/405、415、413（用 `Content-Length` 伪造超大请求）、400（参数/空体）、成功响应 schema、临时目录清理 |
| `tests/test_ui_static.py` | 前端静态契约（15 条，t7）：必需 DOM id、无 `http(s)://` 外链、无 `cdn`、导出模板关键字段 |
| `tests/test_frontend_contract.py` | 前端行为契约 + 交付完整性（t10）：README/演示资产/`/assets` 路由、F1 空格防误触、F2 失败清空、F3 文件名边界、F12 `?debug=1` 门控、导出命名与 SPEC 示例一致 |
| `tests/test_desktop_ui.py` | 桌面版（§17）：纯函数、DPI 缩放常量、截图/示例路径、`--instrument` 帮助文本；不创建 Tk 根窗口 |
| `tests/test_portability.py` | Windows 移植性（§19）：脚本无 `C:\Users\...` 硬编码、py.exe/pyw.exe 防自递归、ffmpeg 环境变量/目录/项目 tools 发现、APK 构建脚本参数化与 manifest 版本 |

- 测试不得访问网络；音频 fixture 用 `backend.benchmark.synthesize_guitar_note` 在 `tempfile.TemporaryDirectory()` 内现场生成。
- 测试必须可并行运行（不写固定路径；`artifacts/` 可用但需唯一子目录）。

### 9.2 测试命令（cwd = 仓库根目录）

```text
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_tab.py"
guitar-tab\py.cmd -m unittest tests.test_tab.TabTest.test_golden_ascii
```

- `py.cmd` 已设置 `PYTHONPATH=guitar-tab`，因此 `tests` 与 `backend` 均可导入；**不得**依赖 `cd guitar-tab`。
- 断言失败信息用中文注释说明（便于验收报告阅读）。

### 9.3 HTTP / 浏览器 E2E 清单（verifier 执行）

1. 启动：`guitar-tab\start.cmd`（或 `py.cmd run.py --no-browser`），文档 `GET /api/health` 返回 200 且 `ok=true`。
2. 页面：`GET /` 标题含 `GuitarTab Studio`，界面文案为中文，无外部网络请求（离线可开）。
3. 上传 `guitar-tab/assets/demo_riff.wav`（或生成的 benchmark clip）：显示波形、音符数 > 0、TAB 6 行、指板图。
4. 参数联动：调弦切 `drop_d`、变调夹 2、量化 8、BPM 100 后重新请求，`meta` 与 TAB 同步更新。
5. 播放：点击播放后当前音符、TAB 列、指板位置同步高亮（≥ 3 个时间点验证）。
6. 导出：TXT 内容含 §6.7 头部与 6 行 ASCII；JSON 可解析且 `ok/meta/notes/tab` 键齐全。
7. 错误态：上传 `.txt` 文件 → 中文错误提示；超大文件（> 64 MB）→ 中文“文件过大”提示。
8. 清理：`%TEMP%\guitartab-*` 在请求完成后不存在。

---

## 10. 可选依赖与可选增强引擎（basic-pitch）

### 10.1 依赖政策（v1.1 修订，v1.2.5 补充可移植发现）

- **硬依赖**：`numpy`（内置运行时已带 2.3.5）。
- **可选增强**：`scipy`、`soundfile`、`librosa`（`requirements.txt` 锁定）。缺失时所有公共接口必须自动回退到 numpy + 标准库实现，行为与阈值不变。
- **外部依赖**：ffmpeg（解码非 WAV），不在 pip 依赖内。发现顺序：`GUITARTAB_FFMPEG`（可执行文件/目录）→ `FFMPEG` → 项目 `tools/ffmpeg` → PATH → `%LOCALAPPDATA%\Python\bin` → WinGet Links/包目录 → Program Files / chocolatey / scoop → `C:\ffmpeg\bin`；不得写死用户目录。
- 运行期零网络；`setup_deps.cmd` 仅在首次安装时需要网络。
- 本机实测：`guitar-tab\.venv` 已按 `--system-site-packages` 创建（复用内置 numpy）；PyPI 下载在时间盒内因网络超时未完成（详见 `docs/ENV.md` 附录）。因此**不得**让任何测试或验收依赖 scipy/librosa 已安装。

### 10.2 可选增强引擎接口（仅当引入时生效）

```python
# backend/engine_basic_pitch.py（可选文件；不存在即表示不可用）
NAME: str = "basic_pitch"
def available() -> bool                       # 尝试 import basic_pitch，成功且模型可加载返回 True
def transcribe(samples: np.ndarray, sr: int, min_note_duration: float = 0.06) -> list[dict]
```

- `transcribe_file(..., engine=...)` 选择：`numpy` 强制主路径；`basic_pitch` 且不可用 → 抛 `ValueError`（HTTP 400）；`auto` → 可用则用增强引擎，否则用 numpy 并在 `meta.engine.fallback_reason` 写明中文原因（如“未安装 basic-pitch，已回退 numpy 主路径”）。
- `fallback_reason` 取值（t10 F13）：`engine=numpy`（显式主路径）或 `engine=basic_pitch` 成功时固定 `null`；`engine=auto` 且 basic-pitch 不可用时为中文原因字符串。§6.6 示例展示后者。
- 增强引擎只替换**音符提取**步骤；起音、节奏、指法与 TAB 仍走 §5/§7。
- 无论引擎为何，输出必须满足 §2.1 全部约束；验收阈值以 numpy 主路径为准。
- v1 状态：basic-pitch 未能在本机时间盒内完成安装验证（TensorFlow 体积/网络），因此 **v1 默认不交付该引擎**，仅保留接口与自动回退契约，列为 future work（§15）。是否新增实现任务由 captain 决定。

---

## 11. 后续任务映射（9 个工作流）

| # | 任务（团队任务 id / 负责人） | 本 SPEC 章节 | 交付物 | 验收阈值 / 门禁 |
|---|---|---|---|---|
| 1 | t3 音频解码、起音检测与评测基线（audio-engineer） | §4.1 §4.2 §5.1 §5.3 §8.1 §8.2 | `backend/audio_io.py`、`backend/onset.py`、`backend/benchmark.py`（合成/渲染/评分骨架）、`tests/test_audio_io.py`、`tests/test_onset.py`、`tests/test_benchmark.py` | 5 格式解码通过；起音误差 ≤ 30 ms；合成确定性 |
| 2 | t4 指法 DP 与六线 TAB 引擎（tab-engineer） | §2.2 §2.4 §4.4 §7 | `backend/tab.py`、TXT 渲染约定（§6.7）、`tests/test_tab.py` | §7.4 黄金 ASCII 逐字符一致；非法参数报错 |
| 3 | t5 YIN 音高追踪与音符切分（pitch-engineer） | §4.3 §5.2 | `backend/pitch.py`、`tests/test_pitch.py` | 音高准确率 ≥ 95%（clean）；最短音时长误差 ≤ 60 ms |
| 4 | t6 转写编排 + HTTP API + 一键启动（web-engineer） | §4.5 §4.6 §4.8 §6 | `backend/transcribe.py`、`backend/app.py`、`run.py`、`start.cmd`、`tests/test_transcribe.py`、`tests/test_api.py` | 30 s < 15 s；400/413/415/500 全映射；临时目录清理 |
| 5 | t7 中文单页界面（web-engineer） | §4.9 §6.7 | `frontend/index.html`、`styles.css`、`app.js`、`tests/test_frontend_contract.py` | E2E 清单 §9.3 第 2–7 项 |
| 6 | t8 独立端到端验收与指标报告（verifier） | §8.4 §8.5 §9.3 | 验收报告（clean F1≥0.90、pitch≥0.95、noisy F1≥0.75、速度<15 s、E2E 截图） | 全部阈值 + E2E 通过 |
| 7 | t9 代码与体验评审（reviewer） | §1 §7 §9.3 | 评审意见（verdict） | 无阻塞问题或修复后通过 |
| 8 | t10 集成收尾（architect） | 全篇 | `README.md`、`assets/demo_riff.wav`、最终回归记录 | 全测试 + benchmark + E2E 通过 |
| 9 | 可选：增强引擎 basic-pitch（待 captain 决定，或 t11） | §10.2 | `backend/engine_basic_pitch.py` + 依赖安装记录 | 不可用则该工作流取消；numpy 主路径阈值不变 |

---

## 12. 非功能约束与不变量

1. **离线**：运行时零外网请求（前端无 CDN、无字体外链；后端只监听回环地址）。
2. **确定性**：相同输入 + 相同参数下，除 `meta.elapsed_ms` 外响应逐字段一致（含 benchmark 合成与 TAB）。
3. **安全**：静态资源禁止路径穿越；上传仅写临时目录；错误响应不泄露本机绝对路径；文件名取 basename。
4. **鲁棒**：单请求失败不得终止服务；空音频、异常格式、超长音频返回结构化中文错误。
5. **性能**：30 s clean 音频端到端 < 15 s（内置 Python + numpy，开发机基准见 `docs/ENV.md`）。
6. **可观测**：服务启动横幅与请求日志（方法/路径/状态码/耗时）打印到 stdout；错误记录 stderr。
7. **编码**：所有文本文件 UTF-8；`py.cmd` 批处理文件使用 CRLF 与 ASCII 提示（避免 cmd 代码页乱码），中文提示由 `setup_deps.cmd`（`chcp 65001`）或 Python 输出。

---

## 13. 已知风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| 混合音乐（鼓/贝斯/人声）导致起音过密、音高误判 | 结果质量下降 | v1 定位单声部 riff；`warnings` 提示；建议用户用独奏/清音吉他段 |
| 极低音（< 65 Hz）或极高音（> 1400 Hz）漏检 | 音符缺失 | 采样率 22050 下限；提示用户音域；调弦/变调夹可调 |
| 快速扫弦（< 30 ms 间隔）合并 | 节拍丢失 | `MIN_GAP=0.03`；benchmark 用 ≥ 0.18 s 时值 |
| ffmpeg 缺失时仅 WAV 可用 | 非 WAV 解码失败 | `FFMPEG_MISSING` 中文提示；ENV 记录 ffmpeg 路径 |
| 网络受限导致可选依赖装不上 | 无 scipy/librosa | 自动回退 numpy 实现；setup_deps 警告不阻塞 |
| 浏览器 Web Audio 自动播放限制 | 播放需用户手势 | 播放按钮（用户手势）调用 `HTMLAudioElement.play()`；`AudioContext` 仅用于解码波形，不用于播放（t10 F11） |
| 演示资产缺失（`assets/demo_riff.wav` 被删） | 示例按钮不可用 | 页面回退 `/static/demo.wav`；错误条给出 `--demo` 重生命令；README §7 记录 |
| 大文件（64 MB）内存占用 | 峰值内存高 | 流式读取到临时文件 + 长度上限；10 分钟时长上限 |

---

## 14. 验收定义（Definition of Done）

v1 完成需同时满足：

1. `guitar-tab\py.cmd -c "import backend, tests; print('skeleton-ok')"` → `skeleton-ok`。
2. `guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` 全绿（≥ 9 个测试文件）。
3. `guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/bench --seed 7 --json` 达到 §8.5 全部阈值。
4. §9.3 浏览器 E2E 全部通过（含截图证据）。
5. `README.md` 提供中文安装/启动/使用/限制说明，且 `start.cmd` 双击可用。
6. 无运行时外网请求；`artifacts/` 与 `.venv/` 已被 `.gitignore` 忽略。
7. `assets/demo_riff.wav` 存在且 `GET /assets/demo_riff.wav` 返回 200；`tests/test_frontend_contract.py` 在全量 discover 中可见并通过。

---

## 15. 变更记录与决策

| 版本 | 日期 | 变更 | 原因 |
|---|---|---|---|
| v1.0 | 2026-12-11 | 初版：零 pip 依赖（numpy + ffmpeg）、模块签名、HTTP 契约、DSP 参数、TAB 规则、benchmark 阈值 | t2 基线 |
| **v1.1** | 2026-12-11 | ①「零 pip 依赖」修订为「numpy 硬依赖 + scipy/soundfile/librosa 可选增强，缺失自动回退」；② 新增 `setup_deps.cmd` / `requirements.txt` / `guitar-tab\.venv`（`--system-site-packages`，`py.cmd` 优先 `.venv`）；③ 新增 `§10 可选增强引擎（basic-pitch）` 接口与回退策略；④ `.gitignore` 增加 `.venv/`；⑤ 明确 `meta.engine` 字段 | 用户/ captain 新政策：允许按需安装成熟依赖，优先质量；本机网络受限，安装验证并入 t2 前置勘察 |
| **v1.2** | 2026-12-11 | ① 重写 §7.2 与 `backend/tab.py` 实际 DP 逐项一致：单音成本 `0.01*f - 0.6*[f==0] - 1.0*[preferred]`、转移 `1.0*|Δf| + 0.5*[Δs≠0]`、前驱/末音平局裁决键、同音同位偏好最多 4 轮迭代；② §7.3 补充量化尾部扩小节、吸附列负值钳制、显式 `positions` 校验/排序、超长保护；③ §2.2 明确位置键固定 6 个（无 `end`）；④ §2.5/§7.5 明确 `beats_per_measure` 允许 1–16（前端默认 4/4）；⑤ §6.6/§7.4 黄金 ASCII 与指法逐字符不变 | t4 已交付 `backend/tab.py` + 71 用例全绿；v1.1 §7.2 仅三项基础成本无法复现黄金第 7 音 `(1,0)`（缺开弦偏好与同音同位偏好；二者任一存在即可，全缺时落到 `(2,5)`）。按「文档向已测试实现对齐」修订，不改代码/测试；实现中未包含的节奏权重、`0.04/0.06/0.02` 等项不予虚构记录 |
| **v1.2.1** | 2026-12-11 | t12：keep-alive 每请求复位 `_body_consumed`/`_headers_sent`；错误响应先写出再有界 drain 请求体，修复“损坏上传后浏览器 fetch 不 resolve” | t7 E2E 遗留缺陷 |
| **v1.2.2** | 2026-12-11 | t14：F1 空格防误触、F2 失败清空、F3 文件名边界（`_basename`/`_clean_filename`）、F5/F6/F7/F15 可访问性与对比度、F8 未知方法 JSON 405、F9 导出统一 stem | t9 评审 15 条 |
| **v1.2.3** | 2026-12-11 | t10：F4 交付 README + `tests/test_frontend_contract.py` + `assets/demo_riff.wav`；F10 新增 `GET /assets/<file>` 与 demo 回退；F11 播放 API 文档（HTMLAudioElement 播放 / AudioContext 仅解码波形）；F12 `window.GTS` 仅 `?debug=1`；F13 §6.6 `fallback_reason` 示例 + §10.2 补注；F14 `--json` 布尔开关文档；§3.1/§4.6/§9.1/§14 同步 | t9 评审 + t8 验收文档一致性 |
| **v1.2.4** | 2026-12-13 | ① 新增可选乐器模式 electric/acoustic（§18），全链路 `instrument` 参数、meta 17 键（新增 `instrument`/`instrument_label`）；② 木吉他 effects 标注为纯音色参考并写 warning，和弦/TAB/DSP 复用；③ 调弦新增 dadgad/open_d/open_g（共 7 套），health/tuning 参数同步；④ 前端/桌面/安卓离线三端接入，新增 acoustic demo 与测试，全量 278 项通过 | 用户要求“也可解析木吉他”，并遵循三端同步与旧版删除规则 |
| **v1.2.5** | 2026-12-13 | 可移植性增量（§19）：`py.cmd`/`setup_deps.cmd` 自动发现 Python 3 并按 `.exe` 探测（防本目录 `py.cmd` 自递归）；`start-desktop.cmd` 发现 pythonw；`audio_io` 统一 ffmpeg 发现；桌面字体回退；`build_apk.ps1` 支持 `GT_ANDROID_BUILD`/`ANDROID_SDK_ROOT`/`JAVA_HOME` 与版本覆盖、读取 manifest、生成 SHA256SUMS；`make_icons.py` 用仓库图标；新增 `tests/test_portability.py`，全量 288 项通过；APK 2.3/versionCode 5 | 用户要求“检查 Windows 环境移植性，并优化”；去用户目录硬编码、换机可用 |
| **v1.2.6** | 2026-12-15 | 样本历史增量（§20）：最近成功选择的 5 个音频自动保存在本机（Web/安卓 IndexedDB `gts-samples`；桌面复制到本机历史目录），可重新载入/删除；同名同大小去重；示例与历史载入不重复保存；新增桌面 `SampleHistoryTest` 5 项，全量 293 项通过；安卓重建 APK 2.4/versionCode 6 | 用户要求“选择音乐样本时，可保存5个，并加入历史记录和删除功能” |
| **v1.2.7** | 2026-12-19 | 环境适配与效果器细化（§21）：新增 POSIX 启动脚本 `py.sh`/`setup_deps.sh`/`start*.sh`；Web「环境」行、录音约束降级与存储降级、在线/离线刷新；桌面跨平台试听与平台提示；effects 新增 `parameters[].details` 与 `chain`（6 项顺序固定），health 新增 `platform`；前端/桌面显示置信度、依据、建议效果链与 warnings；全量 298 项通过；安卓重建 APK 2.5/versionCode 7（9,575,575 字节，SHA-256 `f7af32af...`）；旧 2.4 APK 删除 | 用户要求“优化环境适配，细化效果器显示与解析”，并遵循三端同步与旧版清理规则 |
| **v1.3.0** | 2026-12-19 | 模式切换与 PDF 导出（§22）：三端新增木吉他/电吉他模式切换（木吉他重参数与和弦解读，电吉他重效果器参数）；新增 `backend/pdf_export.py` 与内嵌字体 `backend/pdf_font.py`、`POST /api/export/pdf`；Web/安卓/桌面导出六线 TAB 谱 PDF 与效果器参数表 PDF；Android 桥接 `saveBase64` 与新版本 2.6；全量 315 项通过；APK 2.6 10,980,657 字节，SHA-256 `2a7e68d5...`，versionCode 8，旧 2.5 删除（详见 §22.3） | 用户要求“增加切换模式功能……六线TAB谱导出为PDF格式……效果器参数增加导出参数表功能，格式也为PDF格式” |
| **v1.3.1** | 2026-12-19 | 效果器分析改名与优化（§23）：界面/导出将「效果器估计」改为「效果器分析」；摘要按模式可读；延迟拒绝高强度重复乐句；切换模式或重新分析先清空旧效果器结果；失败提示中文。JSON 键集合不变 | 用户要求“效果器估计也改成效果器分析并且优化效果器分析功能” |
| **v1.3.2** | 2026-12-19 | 整体优化（§24）：合入模式切换与效果器分析；分析中禁用导出；失败时仅保留与当前模式/参数一致的旧结果；效果器分析卡片与 PDF 补状态列；木吉他模式效果器配色跟随暖绿主题 | 用户要求“当前的模式切换和效果器分析完成之后，整体做优化” |
| **v1.3.3** | 2026-12-20 | 底噪抑制与桌面播放联动（§25）：导入/录音后按需抑制工频哼声与宽带底噪；桌面试听联动波形/音符/TAB/指板；桌面拖放导入与 JSON 导出 | 用户要求优化网页与桌面实际功能 |
| **v1.3.4** | 2026-12-21 | 同步上游 `6904e83`（v1.3.1–v1.3.3）到开发/发布/安装三处；修复 Windows 桌面拖放 WndProc 64 位 ctypes 签名（黑屏/崩溃）；离线 `BACKEND_FILES` 与 `stage_www.ps1` 补 `denoise.py`；重建安卓 APK 2.7/versionCode 9（10,997,116 字节，SHA-256 `c32b63ae...`，34 个 www 条目），删除旧 2.6 APK 并重装桌面版；全量 349 项测试通过（详见 §26） | 用户要求“检查更新，若未更新，则更新”，并明确“可删除旧版，再安装新版” |
| **v1.3.5** | 2026-12-21 | 桌面界面稳定性与单实例（§27）：`desktop.py` 增加单实例锁（Windows 互斥体/POSIX 文件锁）+ 聚焦已有窗口、线程安全 UI 回调队列、分析/波形过期结果丢弃、Windows 原生强制重绘与 3.5 秒空闲重绘 watchdog、窗口映射/恢复/焦点/配置事件重绘；安卓 `MainActivity` 增加 `launchMode=singleTask` 与 `onNewIntent`；全量 355 项通过；APK 2.8/versionCode 10（10,997,116 字节，SHA-256 `55538f34...`，34 个 www 条目，`launchMode=2`），旧 2.7 APK 删除（详见 §27） | 用户要求“优化界面稳定性（出现部分黑屏），并检查为何可以双开，并优化” |
| **v1.3.6** | 2026-12-28 | 语音 / 麦克风录音输入审查修复与三端升级（§28）：Web 端改用 Web Audio PCM 16-bit WAV 优先（`MediaRecorder` 兜底），修复 `recordExtension`、`recordPending` 竞态、录音时文件导入/模式切换冲突、麦克风断开/离开页面清理、`setBusy` 禁用策略与实时音量电平条/取消/低音量提醒；`offline.js` 支持 `WAVE_FORMAT_EXTENSIBLE`（`0xFFFE`）、`0xFFFFFFFF` 流式 chunk 裁剪、`AudioContext.resume()` 与纯 JS 线性重采样回退；后端补齐 `.webm` MIME 与过短/过长 `AudioDecodeError` 中文细分；新增纯标准库跨平台桌面录音 `backend/mic_record.py` 并接入 `desktop.py`；安卓新增原生 `NativeAudioRecorder`（直出 WAV）、补 `MODIFY_AUDIO_SETTINGS` 权限与 `onPermissionRequestCanceled`，升至 APK 2.9/versionCode 11（11,009,404 字节，SHA-256 `18f67c5b...`），旧 2.8 APK 删除；全量 370 项通过（详见 §28） | 用户要求“检查语音输入功能，并修复更新” |
| 待定 | — | basic-pitch 是否作为增强引擎实现 | 本机时间盒内 TensorFlow 安装未完成，待 captain 决定是否新增任务 |

**关键决策记录**

1. **TAB 用等宽字符网格（3 字符/格）而非排版谱**：实现简单、可精确断言、TXT 导出可读；与“ASCII TAB”目标一致。
2. **`tab.positions` 与 `notes` 分离**：同一调弦/变调夹下可复用音符结果，仅需重算指法（性能与参数联动）。
3. **`assign_positions` 用逐音候选 DP**：单声部、候选 ≤ 6，O(n·C²) 足够且确定性可测；成本权重（换品 1.0 / 换弦 0.5 / 品位 0.01）偏“少移动、低把位”；v1.2 起增加开弦偏好 0.6 与同音同位偏好 1.0（最多 4 轮迭代），黄金样例第 7 音 `(1,0)` 依赖开弦偏好。
4. **benchmark 用合成吉他音 + 已知真值**：可离线、可复现、无需外部数据集；Karplus-Strong 简化版谐波叠加即可覆盖 YIN/onset 的主要失效模式。
5. **`--system-site-packages` 虚拟环境**：网络不稳定时仍能立即获得 numpy；可选依赖后装即用，且 `py.cmd` 有 numpy 探测回退。
6. **演示音频双路径（t10）**：canonical 放 `assets/demo_riff.wav`（SPEC §8.2 生成，`GET /assets/<file>`），保留 `frontend/demo.wav` 作为旧 `/static/demo.wav` 回退；页面按序尝试，避免“示例按钮不可用”成为验收阻塞。

---

## 16. 本地增量：分析扩展与可折叠界面（v1.2.3-analysis，向后兼容）

> 本章为 v1.2.3 之后追加的本地扩展（单人实现，未改动 §4.5 既有字段、§6 HTTP 契约语义、DSP 参数与 §8.5 阈值）。
> 成功响应新增顶层 `analysis` 键；原有 `ok` / `meta` / `notes` / `tab` 不变。

### 16.1 顶层 `analysis`

`transcribe_file(...)` 成功返回：`{"ok": true, "meta": {...17 键，见 §4.5...}, "notes": [...], "tab": {...}, "analysis": {"chords": {...}, "effects": {...}}}`。

- `analysis` 与其它字段同为确定性结果（同一输入 + 参数下逐字段一致；`meta.elapsed_ms` 除外），计算发生在 `tab` 之后、`elapsed_ms` 计时区间内。
- JSON 导出（§6.7）包含 `analysis`；TXT 导出不变（仅 TAB 文本与中文头部）。
- 不可用/静音音频返回 `chords.available=false`、`effects.available=false`，以 `warnings` 说明；HTTP 仍为 200。

### 16.2 `analysis.chords`（启发式，标注“实验性”）

**实现**：`backend/chords.py`；2048 点 FFT、hop 1024、A4=440 Hz，chroma（55–2200 Hz）→ 12 平均模板（major/minor/7/m7/5）→ 8 分音符（可跟 BPM）分段平滑 → Krumhansl 调性（major/minor）→ 进行去重，`palette` 最多 8 个不同和弦。

键集合固定：`available`(bool)、`method`("chroma-template-v1")、`key`({name, tonic, mode, confidence})、`segments`(list[{start,end,name,root,quality,confidence}])、`progression`(list[str])、`palette`(list[{name,root,root_pc,quality,quality_label,frets,base_fret,capo,tuning}])、`confidence`(float 0–1)、`warnings`(list[str])。

- `segments` 覆盖时间轴，最后一段 `end = duration`；过短（< 0.08 s）或低能段记为 `"N.C."`（`root=None`、`quality="none"`），`root` 为音级整数（0=C…11=B），`name` 为和弦名（如 `"Em"`、`"E5"`）。
- `palette` 为进行中出现过的不同和弦（最多 8 个），`frets` 顺序 6 弦→1 弦（`-1` = 闷音、`0` = 空弦、其余为绝对品位）；变调夹按“相对品位”绘制并写入 `capo`；`tuning` 记录指型所用调弦名。
- 限制：适合三和弦/七和弦原位与转位；强失真、加音、快速转调可能误判；不做拍号/小节级对齐。

### 16.3 `analysis.effects`（启发式，非设备建模）

**实现**：`backend/effects.py`；单声道包络（hop 256）+ PSD（2048 点）+ 自相关 + 动态范围统计。

键集合固定：`available`、`summary`(str)、`parameters`(list，固定 6 项，顺序 `drive,tone,reverb,delay,compression,noise_gate`)、`features`、`warnings`、`confidence`（中文等级字符串，如 `"低-中（启发式）"`，不是数值）。
每个参数项：`{key,label,percent(0–100 整数或 null),level(str),value_text(str)}`；`tone` 与 `noise_gate` 的 `percent` 为 `null`（只给文字与特征值）。
`features` 键固定：`peak`、`rms`、`crest_db`、`clip_ratio`、`eq_percent`、`eq_ratios`、`reverb_ratio`、`reverb_decay_s`、`delay_s`、`delay_corr`、`delay_ambiguous`、`dynamic_range_db`、`compression_score`、`noise_floor_dbfs`。

**v1.2.7 向后兼容新增（只增不改）**：

- 每个 `parameters[]` 新增 `details`（list[{label, value}]，0–3 项，`value` 为带单位的字符串）：逐项估计依据，例如 `波峰因数 6.0 dB`、`削波样本 2.1%`、`低频 38% / 中频 45% / 高频 17%`、`延迟 350 ms · 相关度 0.62`、`动态范围 14.2 dB`、`底噪 -52.3 dBFS`。不可用/静音时仍为 `[]`。
- 顶层新增 `chain`（list[{key,label,enabled,setting}]，按信号流顺序固定 6 项：`noise_gate → compression → drive → tone → delay → reverb`）；`enabled` 为布尔，表示该效果在当前信号中是否疑似启用；`setting` 为该参数的文字设定摘要。不可用/静音时为 `[]`。
- 原有键集合、`percent`/`level`/`value_text` 取值与 `features` 公式不变；`confidence` 说明与 `warnings` 文案更具体（如“输入可能过载削波”“延迟与节拍重合，无法区分”），测试仅断言键与取值范围，不断言具体文案。

- `drive`：波峰因数 + 削波样本比例；`tone`：低频(<200 Hz)/中频(200–2000 Hz)/高频(>2000 Hz)能量百分比；`reverb`：尾部能量比（稀疏信号用峰值尾比，密集信号用分位数回退）；`delay`：包络自相关 80–1200 ms（与节拍重合时标注不可区分；反馈 ≥ 0.95 视为重复乐句，不报延迟）；`compression`：p90/p10 动态范围；`noise_gate`：包络 p2 底噪（下限 -96 dBFS，显示“近似静音”）。
- **不输出调制（合唱/镶边）**：单声道下与 120 BPM 节奏谐波无法可靠区分（实测颤音仅 38.7% 检出、干净拨弦 100% 误报），故 v1 明确不提供。
- 限制：启发式分析，不是真实效果器参数；`summary` 按电吉他/木吉他模式给出可读摘要，界面标注“启发式分析”。过短/静音返回中文原因；木吉他不可用时不得用原声参考文案覆盖失败原因。

### 16.4 前端可折叠卡片

- 所有 `section.card` 增加 `data-collapsible="true"` 与稳定 `id`；卡片头右侧注入「折叠/展开」按钮（`aria-expanded`、`aria-controls`），顶部工具栏提供「全部折叠/全部展开」（`aria-pressed`）。
- 折叠视觉：`.card.is-collapsed > :not(.card-head) { display: none; }`；折叠状态写入 `localStorage` 键 `gts-collapsed-cards`（`{cardId: boolean}`），刷新后恢复；展开波形卡时重绘 canvas。
- 新增两张卡片：`card-chords`（调性行、进行 chips、按法图 SVG、空态）与 `card-effects`（参数行 + 百分比条 + 说明、空态），位于 TAB 卡与指板卡之间。
- 折叠操作不改变分析结果、不重新请求、不中断播放。

### 16.5 测试与验收

- 新增 `tests/test_chords.py`（11 项：调性/进行/按法图合法性/静音空态/效果器参数排序与范围/失真单调/音色占比 100/延迟合成回声/确定性）；`tests/test_ui_static.py` 增加折叠/分析面板契约 1 项。
- `analysis` 结构由 `tests/test_transcribe.py` / `tests/test_api.py` 的 schema 断言覆盖：顶层键集合为 `{"ok","meta","notes","tab","analysis"}`，`analysis` 键集合为 `{"chords","effects"}`。
- 全量：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` → **253 项通过**。

### 16.6 非目标

- 不做和弦级节奏/拍号识别、不做 MusicXML/Guitar Pro 输出、不做真实效果器建模或音频渲染、不引入 ML 模型（保持离线、确定性与低依赖）。

---

## 17. 本地增量：桌面版 UI（Tkinter，独立于浏览器）

> 本章为 v1.2.3-analysis 之后追加的本地扩展（单人实现）；复用 §4 后端与 §16 `analysis`，不新增 HTTP 接口、不改 DSP/阈值。

### 17.1 定位与启动

- `desktop.py` 是原生 Tkinter 单窗口应用：不启动 HTTP 服务、不依赖浏览器；直接调用 `backend.transcribe.transcribe_file`，与网页版共享同一分析结果。
- 启动：`guitar-tab\start-desktop.cmd`（`pythonw`，无控制台）或 `guitar-tab\py.cmd desktop.py [音频路径]`。
- 解释器策略与 `py.cmd` 一致（优先项目 `.venv`，回退随 DSH 的 bundled Python）；运行期依赖 `tkinter`（标准库）、`numpy`、Windows `winsound`；`Pillow` 仅截图验收模式使用。
- **DPI 感知与缩放**：进程启动即 `SetProcessDpiAwareness(2)`（失败回退 `SetProcessDPIAware()`）；按
  `max(GetDpiForSystem(), winfo_fpixels('1i')) / 96` 得缩放因子 `S`，窗口几何、控件像素选项、样式 padding/rowheight/
  thickness、Canvas 坐标常量统一乘 `S`，Tk `scaling` 设为 `96*S/72`（字体随 DPI 放大）。150% 缩放时设计基准
  1240×740 → 1860×1110 物理像素；可用环境变量 `GUITARTAB_UI_SCALE` 覆盖（1.0–3.0，验收/对比用）。

### 17.2 布局与交互契约

- 顶栏：试听 / 打开音频 / 载入示例 / 开始分析；状态栏显示状态与耗时。
- 左栏：音频信息、参数（调弦/变调夹/量化/BPM）、摘要（音符/小节/时长/速度/调弦/变调夹/引擎/耗时）、波形。参数区含电吉他 / 木吉他模式卡片。
- 右栏：六线 TAB（只读 `Text` + 横竖滚动条，含导出 TXT/复制）、音符表、分析标签页（和弦解读 / 效果器分析 / 指板位置）。效果器分析在桌面宽度下为两列卡片，含建议效果链芯片。
- 视觉：实色底、1px 边框、收紧间距；电吉他 `#4eb6e8`、木吉他 `#6fbf8d`。中文说明按不可拆词换行。
- **音符常态折叠**：默认只渲染前 `PREVIEW_NOTES = 5` 行；标题显示 `音符 · N`；「展开全部」仅增加 `Treeview` 行数，`height=5` 固定，出现内部滚动条。**展开/收起不改变窗口或卡片高度**（`toggle_notes` 只重填行）。
- 参数修改需点「开始分析」重新分析（不做网页版的自动重算）；分析在后台线程执行，完成后经 `root.after` 回主线程刷新。
- 试听：先把当前波形写成临时 WAV，再交给系统播放器；支持暂停、点击波形定位，播放时联动波形指针、音符、TAB 列与指板。退出时清理临时文件。
- 导入：打开文件对话框之外，窗口接受拖放音频（wav / mp3 / flac / m4a / ogg / webm）。
- 导出：TXT、JSON（与网页相同的完整结果，含 `ok`）、六线 TAB PDF、效果器分析 PDF。
- 快捷键：`Ctrl+O` 打开、`Ctrl+Enter` 分析、`F5` 载入示例、空格暂停/继续试听（输入框内不拦截）。

### 17.3 截图验收模式

```bat
guitar-tab\py.cmd desktop.py assets\demo_riff.wav --screenshot artifacts\desktop\desktop-main.png --expand-notes --tab chords
```

- `--screenshot PATH`：分析完成后截取窗口并退出；`--expand-notes` 先展开音符；`--tab chords|effects|fretboard` 选择标签页。
- 启动即启用 DPI 感知（所有模式）；截图前将窗口置顶并短暂等待重绘，用 Win32 `PrintWindow(..., PW_RENDERFULLCONTENT)`
  直接抓窗口客户区，避免桌面歌词等置顶浮层入镜；失败时回退 `ImageGrab`（按物理/逻辑比例换算 bbox）。
- 150% 缩放下窗口为 1860×1110 物理像素，截图与屏幕像素 1:1（不再出现右侧裁切）。
- 正式截图保存在 `artifacts/desktop/`（`desktop-main.png`、`desktop-notes-expanded.png`、`desktop-effects.png`、`desktop-fretboard.png`）。

### 17.4 测试

- 新增 `tests/test_desktop_ui.py`（20 项）：纯函数 `midi_to_name` / `format_duration` / `format_file_size` / `parse_bpm` / `parse_capo` / `note_rows` / `chord_view` / `effect_rows` / `fretboard_points`、demo 路径解析、`--screenshot/--expand-notes/--tab` 参数解析、`_detect_ui_scale` 环境变量覆盖、模块导入不创建 Tk root。
- 全量：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` → 258 + 20 = **278 项通过**。
- GUI 行为（窗口尺寸、DPI 缩放、按钮布局、音符折叠高度不变）通过截图验收模式人工核对。

### 17.5 非目标

- 不做桌面端音频录制、多轨编辑、播放指针与 TAB/指板联动、JSON 导出、系统级安装器/自动更新；窗口内不做多语言切换。

## 18. 本地增量：乐器模式（木吉他）与调弦扩展（v1.2.4，向后兼容）

> 本章在 v1.2.3 基础上追加（单人实现）。缺省 `instrument=electric` 时，除新增 2 个 meta 键外，输出与 v1.2.3 一致；不新增 HTTP 路由、不改 DSP 参数与 §8.5 阈值。

### 18.1 乐器契约

- `INSTRUMENTS = {"electric": "电吉他", "acoustic": "木吉他（原声）"}`，默认 `electric`。
- 全链路签名统一新增 `instrument: str = "electric"`：`backend/pipeline.py::transcribe_samples(..., instrument=...)`、`backend/transcribe.py::transcribe_file(..., instrument=...)`、`backend/offline_entry.py::transcribe_f32(..., instrument=...)`、`backend/app.py` 的 HTTP query。
- `meta` 固定键由 15 个扩为 17 个（§4.5）：新增 `instrument` 与 `instrument_label`；其余字段语义不变。
- 校验：`instrument` 必须精确等于 `electric`/`acoustic`；缺省（HTTP 未传）→ `electric`；空字符串或未知值 → `ValueError`，HTTP 400 `INVALID_PARAM`（`field=instrument`，message「乐器取值必须为 electric/acoustic」）。
- 行为差异仅限展示与效果器语义：
  - 电吉他：保留既有 `analysis.effects` 启发式分析。
  - 木吉他：`analysis.effects.available=true` 时，`summary` 以「木吉他原声模式：未做箱头/效果器建模，以下参数仅作音色参考。」开头，并附失真/音色/压缩/延迟/混响的可读摘要；`meta.warnings` 追加「原声模式：效果器分析为启发式参考」。过短或静音时保留中文失败原因，不用原声参考文案覆盖。和弦检测、指法 DP、TAB 渲染、DSP/阈值完全复用。
- 调弦新增 `dadgad` / `open_d` / `open_g`（§2.4），`GET /api/health` 的 `tunings` 同步为 7 项；`/api/transcribe?tuning=` 接受 7 个 key。

### 18.2 前端 / 桌面 / 安卓

- Web/移动：参数卡最前新增 `#instrument`（电吉他 / 木吉他（原声）），调弦下拉 7 项；「载入示例」按乐器选择 `/assets/demo_riff.wav` 或 `/assets/demo_acoustic.wav`；请求 query 带 `instrument`；提示文案说明木吉他为原声模式。
- 桌面：`desktop.py` 参数卡加入「乐器」下拉并写入摘要/导出头；`--instrument {electric,acoustic}`；示例音频按乐器回退；截图见 `artifacts/desktop/desktop-acoustic.png`。
- 安卓离线：Web 层同一契约（`offline.js` 的 `gts_instrument` → `transcribe_f32(..., instrument=...)`）；APK 内含 `assets/www/assets/demo_acoustic.wav`。

### 18.3 测试与验收

- 全量 **278 项**通过（新增：transcribe acoustic 端到端、非法 instrument 用例、API acoustic/health 调弦、tab 7 调弦、桌面乐器项/`--instrument`、UI 静态 instrument 控件）。
- `guitar-tab/assets/demo_acoustic.wav` 为 8.0 s / 22050 Hz / mono / 16-bit，C–Am–F–G 扫弦示例（44 个检测音符，4 个和弦段）。
- 截图：`artifacts/acoustic/web-acoustic-1280.png`、`artifacts/desktop/desktop-acoustic.png`。

### 18.4 非目标

- 不做木吉他拾音器/箱体/打板/泛音建模；不做复音和弦识别；效果器参数仍为启发式参考，不构建设备级参数。

## 19. 本地增量：Windows 环境可移植性（v1.2.5，向后兼容）

> 本章在 v1.2.4 基础上追加。接口字段、DSP 参数、TAB 规则与 §8.5 阈值完全不变；仅改变“如何找到运行环境与构建工具”。

### 19.1 契约

- **禁止写死用户目录**：`py.cmd`、`setup_deps.cmd`、`start-desktop.cmd`、`start.cmd`、`start-mobile.cmd`、`backend/audio_io.py`、`desktop.py`、`android/build_apk.ps1`、`android/tools/make_icons.py` 均不得出现 `C:\Users\<name>` 形式路径（环境变量与 `%USERPROFILE%` 通配除外）。
- **Python 解释器发现**（§3.2）：`GUITARTAB_PYTHON`/`GT_PYTHON` → `.venv` → `py.exe -3` → `python.exe` → DSH 运行时；每项必须 `import numpy`；失败时中文提示 + 退出码 `9009`（`setup_deps.cmd` 为 `1`）。
- **防自递归**：项目根存在 `py.cmd`，cmd 在当前目录优先于 PATH；因此脚本内部探测必须写 `py.exe`/`python.exe`/`pyw.exe`/`pythonw.exe`，不得写裸 `py`/`python`。`tests/test_portability.py` 对此做静态断言。
- **pythonw 发现**（桌面版）：`GUITARTAB_PYTHONW`/`GT_PYTHONW` → `.venv\Scripts\pythonw.exe` → `pyw.exe -3` → `pythonw.exe` → DSH pythonw；都缺失时回落 `py.cmd desktop.py`（可见控制台）。
- **ffmpeg 发现**：`GUITARTAB_FFMPEG`（文件或目录；目录取 `ffmpeg.exe`）→ `FFMPEG`（旧变量）→ 项目 `tools/ffmpeg` → PATH → `%LOCALAPPDATA%\Python\bin` → WinGet Links/`Gyan.FFmpeg*` 包目录 → `%ProgramFiles%` → chocolatey → scoop shims → `C:\ffmpeg\bin`。`audio_io.ffmpeg_path()` 返回首个存在候选，失败返回 `None`。
- **桌面字体回退**：按系统已安装字体列表选（Microsoft YaHei UI → YaHei → Segoe UI → Noto Sans CJK SC → PingFang SC → Arial），全缺时用 TkDefaultFont；等宽字体类似（Consolas → Cascadia Mono → DejaVu Sans Mono → Courier New → monospace）。
- **Android 构建参数化**：`build_apk.ps1` 支持 `GT_ANDROID_BUILD`（构建根，默认 `%LOCALAPPDATA%\AndroidBuild`）、`ANDROID_SDK_ROOT`/`ANDROID_HOME`、`JAVA_HOME`；在构建根下自动选最新 `build-tools` 与 `platforms`；默认从 `AndroidManifest.xml` 读取 `versionCode`/`versionName`（可被 `GT_ANDROID_VERSION_NAME`/`GT_ANDROID_VERSION_CODE` 覆盖）；输出文件名由版本推导；构建后写 `dist/SHA256SUMS.txt` 并清理 `android/assets/www`。图标脚本默认使用仓库 `guitar.ico`，可 `GUITARTAB_ICON` 覆盖。
- **POSIX 启动（v1.2.7）**：`py.sh`（`GUITARTAB_PYTHON`/`GT_PYTHON` → `.venv/bin/python` → `python3` → `python`，均需 `import numpy`；退出码 9009）、`setup_deps.sh`、`start.sh`、`start-mobile.sh`、`start-desktop.sh`（`GUITARTAB_PYTHONW`/`GT_PYTHONW` → `.venv/bin/python` → `python3`/`python`，缺失回落 `py.sh`）与 Windows `.cmd` 行为对应；不得写死用户目录。
- **文档**：README/`android/README.md` 必须列出上述环境变量与换机步骤，不得再指导用户修改脚本里的本机路径。

### 19.2 测试与验收

- `tests/test_portability.py` 10 项：脚本 token、无用户目录硬编码、`py -3`/`pyw -3` 不存在、ffmpeg 环境变量（文件/目录/旧 `FFMPEG`/项目 tools）、`build_apk.ps1` 参数化 token、manifest/图标脚本可移植。
- 全量命令不变（§9.2）：当前 **288 项**通过（新增 10 项移植性测试）。
- 人工冒烟：
  - 在项目根运行 `setup_deps.cmd` → 3 秒内输出 `Base Python: py.exe -3`、`Python env ok`、ffmpeg 路径、`Dependency setup finished.`；
  - `py.cmd -c "import numpy"` 从任意 cwd 可用；
  - `start-desktop.cmd` 启动桌面版；
  - `build_apk.ps1` 无参数构建出 `dist/GuitarTabStudio-android-2.3-offline.apk`（versionCode 5 / versionName 2.3）。
- 已验收 APK：9,567,383 字节，SHA-256 `2c7683c61f904d074c8739bf0275773a87dac96e5d80394e01b488d454fb4474`；42 个 zip 条目（31 个 `assets/www/*`、6 个 pyodide 文件、13 个 backend 文件、无测试页）、无 `\` 分隔符；apksigner v2/v3 验证通过。

### 19.3 非目标

- 不做 Linux/macOS 启动脚本（v1.2.5 时后端已跨平台但只优化 Windows；v1.2.7 已补齐 `py.sh`/`setup_deps.sh`/`start*.sh`）。
- 不自动安装 Python/ffmpeg/JDK/Android SDK（仅发现与提示）；不改变管理员权限要求。
- 不改变应用功能、HTTP 接口、DSP 参数与验收阈值。

---

## 20. 本地增量：样本历史（v1.2.6，向后兼容）

> 本章在 v1.2.5 基础上追加。不影响转写接口字段、DSP 参数与 §8.5 阈值；新增纯前端/桌面端本地保存行为。

### 20.1 契约

- 用户成功选择并开始分析的音频样本自动记入本机历史，最多保留最近 **5** 个；示例音频（`/assets/demo_riff.wav` 等）与从历史重新载入的样本不再重复写入；同一「文件名 + 字节数」视为同一条，更新时间并保留最新副本；超限删除最旧条目及其存储数据。
- Web 与安卓离线版：IndexedDB 数据库 `gts-samples`（version 1，store `samples`，keyPath `id`，条目 `{id,name,size,type,savedAt,blob}`），刷新/重开页面保持；仅保存在浏览器本机，不发起网络请求。
- 桌面版：复制到本机历史目录（`%LOCALAPPDATA%\GuitarTabStudio\history`，可用 `GUITARTAB_HOME` 覆盖），`index.json` 仅保存 `{id,name,size,type,savedAt}`，文件名为 `<uuid12><ext>`；超限/删除时清理副本；缺失文件在读取时自动剔除。
- UI：Web 在「1 · 选择音频」卡片内显示「样本历史 n/5」列表（载入 / 删除按钮，删除后 toast「已从历史记录删除」）；桌面在音频卡提供「历史 n/5」下拉框与「载入」「删除」按钮；安卓端复用 Web UI。历史区在无样本时显示空态提示。
- 不改变 HTTP 接口；不出现在 `meta` 中。

### 20.2 测试与验收

- `tests/test_desktop_ui.py` 新增 `SampleHistoryTest` 5 项（保留最新 5 个与清理旧文件、同名同大小去重、删除、缺失文件剔除、缺失源文件报错）；桌面测试合计 27 项。
- `tests/test_ui_static.py` 校验历史区必需 id（`sample-history-badge`/`list`/`empty`）、IndexedDB token 与 CSS token；`tests/test_frontend_contract.py` 保持通过。
- 全量 **293 项**通过；Chromium E2E 验证：添加后 1/5 → 5/5 淘汰最旧、刷新后保留、点击载入重新分析 31 notes、删除后 4/5 且刷新保持。
- 截图：`artifacts/mobile/web-history-1280.png`、`artifacts/mobile/mobile-390-top.png`、`artifacts/desktop/desktop-main.png`（含历史行）。
- 安卓重建：`dist/GuitarTabStudio-android-2.4-offline.apk`（9,571,479 字节，SHA-256 `004e23808b288a2efac14d802b849f33973728f49b85d5c95ed5fa8a9dd59834`，versionCode 6 / versionName 2.4），旧 2.3 APK 删除。

### 20.3 非目标

- 不做云端同步/多设备共享；不保存超过 5 个；不改变音频大小上限（64 MB）与音频格式支持范围。

---

## 21. 本地增量：环境适配与效果器细化（v1.2.7，向后兼容）

> 本章在 v1.2.6 基础上追加。不删除或重命名既有接口字段；只新增 `analysis.effects.parameters[].details` 与 `analysis.effects.chain`，并扩展界面显示与环境适配。

### 21.1 效果器解析与显示

- 后端（`backend/effects.py`）为 6 个参数各输出最多 3 条 `details` 依据；按信号流顺序输出 `chain`（噪声门 → 压缩 → 失真/过载 → 音色 → 延迟 → 混响），`enabled` 阈值：`noise_gate` = 底噪等级非“底噪低”；`compression` = 压缩百分比 ≥30；`drive` = 失真百分比 ≥25；`tone` = 音色等级非“均衡”；`delay` = 检测到延迟候选；`reverb` = 混响百分比 ≥20。`setting` 为该参数的文字设定摘要。
- `warnings` 覆盖：启发式局限说明、延迟与节拍重合不可区分、输入可能过载削波、音频不足 1 秒、混响偏高但无稳定衰减、底噪低于 -96 dBFS 显示下限、木吉他原声参考模式。
- Web/安卓前端和桌面端统一显示：`confidence`（置信度）、6 项参数的等级/数值/依据、`chain` 建议效果链（● 启用 / ○ 未启用，灰显 = 当前信号中未启用）与 `warnings` 提示；旧版后端结果（无 `details`/`chain`）仍能渲染而不报错。

### 21.2 环境适配

- **Web/安卓前端**：新增顶栏下方「环境」行（`#env-line`），显示运行方式（在线后端/离线 Pyodide 引擎）、Python/numpy（离线显示内置版本，在线取 `/api/health` 的 `python`/`numpy`）、页面来源（`127.0.0.1` 本机 / 局域网 / 离线包）与安全上下文、录音能力（支持/不可用及原因，如“非安全上下文：请用 localhost 或 HTTPS”）。在线/离线事件与 `visibilitychange` 触发环境刷新。
- **录音**：`getUserMedia` 在约束不被支持（`OverconstrainedError`）时自动降级为默认单声道约束重试；不支持 `MediaRecorder`/无麦克风/权限拒绝时给出明确的中文提示并保持文件上传可用。
- **存储与降级**：IndexedDB 不可用（无痕/禁用）时样本历史静默降级不报错；离线网络错误给出离线模式提示。
- **桌面端**：底部提示显示操作系统、Python 版本与 numpy/ffmpeg 状态；试听在 Windows 用 `winsound`，macOS 用 `afplay`，Linux 依次尝试 `paplay`/`aplay`/`ffplay`；相关命令缺失时给出中文错误并建议网页版。
- **启动脚本**：新增 `py.sh`、`setup_deps.sh`、`start.sh`、`start-mobile.sh`、`start-desktop.sh`（POSIX），与既有 `.cmd` 对应；缺少 Python/numpy 时中文提示并退出 9009。
- **/api/health 新增 `platform` 字段**（对象 `{system, release, machine}`，来自 `platform.system()/release()/machine()`，如 `{"system":"Windows","release":"11","machine":"AMD64"}`）；其余键集合不变。`tests/test_api.py` 的 health 契约同步断言该键；SPEC 此处记录变更（v1.2.7）。

### 21.3 测试与验收

- `tests/test_chords.py` 新增：`details` 键与非空、`chain` 固定 6 项顺序与 `enabled` 类型、不可用结果 `details`/`chain` 为空、`warnings` 可读；
- `tests/test_api.py` 新增：effects 响应包含 `details`/`chain`（schema）、health 含 `platform`；
- `tests/test_desktop_ui.py` 新增：`effect_details_line`、`effect_chain_text`、`effect_warnings_text` 与旧结果兼容（共 29 项）；
- `tests/test_portability.py` 新增：POSIX 脚本 token 与无硬编码用户目录（共 11 项）；`tests/test_ui_static.py` 增加环境行/效果器细化 DOM 与 CSS 契约（共 18 项）。
- 全量 **298 项**通过；安卓重建 `dist/GuitarTabStudio-android-2.5-offline.apk`（9,575,575 字节，SHA-256 `f7af32af...`，versionCode 7 / versionName 2.5），旧 2.4 APK 删除。截图见 `artifacts/mobile/` 与 `artifacts/desktop/`。

### 21.4 非目标

- 不做真实效果器建模/音频渲染，不输出调制（合唱/镶边）估计；不在 Web 端实现服务端能力替代；不提供 HTTPS 证书/云部署（局域网 http 下录音仍受浏览器安全策略限制，只做提示与降级）。

## 22. 本地增量：木吉他/电吉他模式切换与 PDF 导出（v1.3.0，向后兼容）

> 本章在 v1.2.7 基础上追加。不删除或重命名既有接口字段；新增 `POST /api/export/pdf` 与三端模式切换。接口请求/响应结构与 §6.2/§6.7 同步。

### 22.1 模式切换

- **模式语义**：`electric`（电吉他模式）与 `acoustic`（木吉他模式）两种界面模式，与既有 `instrument` 参数（电吉他/木吉他原声）保持一致。切换模式时同步 `instrument` 下拉并触发重新分析；保留 `tuning`/`capo`/`quantize`/`bpm` 等参数。模式写入 `sessionStorage` 与 `localStorage`（键均为 `gts-play-mode`，无存储时静默降级），同一会话优先读 `sessionStorage`；也支持 URL `?mode=electric|acoustic`；首次进入默认 `electric`。非法模式用中文提示，不静默当成另一种模式。
- **切换后结果**：模式一旦改变，立即丢弃与当前模式不一致的分析/TAB/和弦/效果器分析结果，并禁用导出；新结果返回前不得继续展示或导出另一种模式的旧结果。分析结果 `meta.instrument` 必须与当前模式一致，否则丢弃并提示重新分析。导出（含 PDF）只接受当前模式的结果。
- **木吉他模式**：界面改为暖绿/木色强调。参数与和弦解读优先——右侧结果区把 `#card-chords` 排到 `#card-effects` 之前，`#card-params` 与 `#card-chords` 加 `is-mode-focus` 高亮；效果器分析卡加 `is-mode-secondary`，标题为「效果器分析 · 音色参考」，但仍完整显示。`#mode-hint` 说明先看调弦、变调夹、和弦进行和指法。`#mode-capabilities` 列出当前可做：调整原声调弦与变调夹、查看和弦与指板、效果器分析仅作音色参考。
- **电吉他模式**：界面改为冷蓝强调。效果器分析优先——`#card-effects` 排到 `#card-chords` 之前并加 `is-mode-focus` 高亮，标题为「效果器分析 · 本模式重点」；和弦解读加 `is-mode-secondary` 但仍可查看。`#mode-hint` 说明先看失真、音色、延迟和建议效果链。`#mode-capabilities` 列出当前可做：查看效果器分析、导出效果器分析 PDF、查看 TAB 与指板。
- **Web/安卓端**：模式条提供两块模式卡片（`#btn-mode-electric` / `#btn-mode-acoustic`），写出各自风格与侧重点；`#mode-current` 显示「当前：电吉他模式」或「当前：木吉他模式」。显式 `aria-pressed`、`is-active` 与 `data-mode` 标记；页面 `html[data-mode]` 切换整页强调色。卡片通过 `is-mode-focus` / `is-mode-secondary` 调整视觉优先级，不改后端算法，也不隐藏 TAB / 和弦 / 效果器分析结果。
- **桌面端**：参数区提供两块模式按钮（`mode_buttons`），文案区分「效果器优先 / 和弦优先」；`set_mode()` 同步 `instrument_var`、当前模式、可做事项与标签页标题（木吉他默认「和弦解读 · 重点」，电吉他默认「效果器分析 · 重点」）；`MODE_HINTS` 与 Web 端语义一致。
- **安卓离线版**：复用同一前端页面与模式逻辑，WebView 本地资源加载，离线可用。

### 22.2 PDF 导出

- **生成器**：`backend/pdf_export.py`，纯标准库（不依赖 reportlab/fpdf/weasyprint）。公开接口：`build_pdf(kind, result) -> bytes`（`kind` 仅 `tab`/`effects`）、`default_pdf_filename(kind, result) -> str`、`export_pdf_b64(kind, result, filename=None) -> dict`（失败抛 `PdfExportError`）。A4 纵向，左右 46pt、上下 42pt 边距；页脚 `GuitarTab Studio · <标题> · 第 N 页 / 共 M 页`。
- **字体**：`backend/pdf_font.py` 内嵌 Noto Sans SC 子集（SIL OFL 1.1，GB2312 一级字库，TrueType），运行期按需解析 cmap/hmtx 并嵌入 PDF `/FontFile2` + `/ToUnicode` CMap；不完整字体回退 `?`。PDF 文件约 1.3 MB，支持中文显示、检索与复制。
- **TAB 谱内容**：抬头 `GUITARTAB STUDIO / 导出时间 / 六线 TAB 谱 / 文件名 / 模式横幅`；模式横幅与曲目信息必须写明「当前模式：木吉他」或「当前模式：电吉他」；曲目信息（源文件、模式、乐器、调弦、变调夹、量化、速度、时长、音符数、小节数、引擎、导出时间）；木吉他模式先「和弦解读」再 TAB（含调性/进行/逐段表格/注意），电吉他模式 TAB 优先；六线 TAB 每小节重绘 6 条线，品位数字置于对应弦上，小节超宽自动换页，页眉续页「六线 TAB（续）」；末尾分析提示（含未落位音符说明与引擎/效果器参考提示）。
- **效果器分析内容**：抬头 `效果器分析`；曲目信息与模式提示必须写明当前是木吉他还是电吉他；分析摘要（置信度/一句话摘要）；建议效果链表（序号/效果器/状态/参数说明，未启用项灰显）；效果器分析表（效果器/参数值/分项依据/状态）；音频特征明细；提示列表（warnings）。
- **三端接入**：Web/安卓端导出按钮 `#btn-export-pdf`（"导出 PDF"）与 `#btn-export-effects-pdf`（"导出效果器分析 PDF"），在线走 `POST /api/export/pdf`，离线走 `window.GTSOffline.exportPdf()`（动态加载 `pdf_export.py`/`pdf_font.py`）；下载用 Blob；安卓 `LocalBridge.saveBase64(filename, base64, mime)` 保存到「下载/GuitarTab」；桌面端按钮「导出 PDF」/「导出效果器分析 PDF」，`asksaveasfilename` 选择路径并写文件。
- **文件名**：默认 `<原文件名去扩展名>_<yyyymmdd-HHMMSS>_tab.pdf` 或 `_effects.pdf`（生成时间戳由服务端/本地当前时间决定）；自定义 `filename` 取 basename 并自动补 `.pdf`。

### 22.3 测试与验收

- `tests/test_pdf.py`（9 项）：真实转写结果生成两类 PDF、PDF 结构（`/FontFile2`、`/ToUnicode`、`/CIDFontType2`、A4）、最小结果、文件名、非法参数。
- `tests/test_api.py`（新增 5 项）：`POST /api/export/pdf` 两类成功、自定义文件名与 Content-Disposition、400/415/413。
- `tests/test_ui_static.py`：模式与 PDF 控件 DOM/CSS 契约；`tests/test_desktop_ui.py`：模式/PDF 方法与常量契约；`tests/test_frontend_contract.py`：模式/PDF/离线桥接/安卓版本契约。
- 全量 **317 项**测试通过（含 `tests/test_pdf.py` 10 项、PDF API 5 项、桌面/前端/静态契约）；安卓重建 `dist/GuitarTabStudio-android-2.6-offline.apk`（10,980,657 字节，SHA-256 `2a7e68d55c14c3f24d3fb5bab40d380289fc4290490bc5dbc5a304cd4b0ff1f2`，versionCode 8 / versionName 2.6，含 `pdf_export.py`/`pdf_font.py`，33 个 www 条目），旧 2.5 APK 删除；离线 Chromium 实测 `?offline=1` 下 TAB/效果器两类 PDF 均可导出（约 1.11 s）。截图见 `artifacts/desktop/`、`artifacts/mobile/`、`artifacts/acoustic/`、`artifacts/analysis/`、`artifacts/android/`。

### 22.4 非目标

- 不做付费 PDF 库/外部字体下载（字体随仓库分发）；不做加密/签名 PDF/可编辑表单；不做 MusicXML/GP 排版；模式切换不改变后端 DSP 与 tab/effects 算法，仅影响界面优先级与导出排版顺序。

## 23. 本地增量：效果器分析改名与稳定性（v1.3.1，向后兼容）

> 本章在 v1.3.0 基础上追加。不删除或重命名既有 JSON 键；`kind="effects"` 与文件名 `_effects.pdf` 保持不变。

### 23.1 文案

- 网页卡片标题、桌面标签页、PDF 抬头、导出按钮与说明文档中，原「效果器估计 / 效果器参数表」面向用户的名称改为「效果器分析」。
- 界面徽章由「启发式估计」改为「启发式分析」。历史变更记录中的旧称保留。

### 23.2 分析

- `analyze_effects(..., instrument=)`：电吉他摘要以「电吉他模式：」开头并包含失真、音色、压缩、延迟、混响；木吉他可用结果保留「木吉他原声模式」并附同一组可读参数。
- 过短、静音、采样率无效或内部失败返回中文 `summary`；木吉他模式不得覆盖不可用摘要。
- 非有限样本先清洗再分析。延迟取自相关局部峰值；反馈 ≥ 0.95 视为重复乐句，不报检出。
- 音频不足 1 秒时 `confidence` 为「低（启发式）」，否则仍为「低-中（启发式）」。
- `drive.level` 与界面标签使用中文「偏干净 / 轻度过载 / 明显失真 / 重度失真」，不再输出 `clean/edge/crunch/heavy`。

### 23.3 界面状态

- 网页：重新分析或切换模式时立即清空效果器卡片（列表、建议链、提示），失败时在卡片与错误条显示中文原因。
- 桌面：开始分析时清空效果器标签页；失败时写入中文失败摘要。
- 安卓离线复用同一网页与 `effects.py`。

### 23.4 非目标

- 不做真实效果器建模；不改 TAB/和弦算法；不在本次重建 APK（需 Android SDK）。

## 24. 本地增量：整体优化（v1.3.2，向后兼容）

> 本章在 v1.3.1 与模式切换优化之上追加。不删除或重命名既有 JSON 键。

### 24.1 结果一致性

- 重新分析期间禁用复制与 TXT/JSON/PDF 导出，结果区标记为过期；新结果必须匹配当前模式后才重新启用。
- 分析失败时：若已有结果仍匹配当前模式与参数，恢复该结果；否则清空，避免展示另一种模式或旧参数的 TAB/效果器分析。
- 效果器分析不可用时禁用「导出效果器分析 PDF」，并给出中文原因。

### 24.2 可读性与导出

- 效果器分析卡片优先使用中文参数名；延迟/噪声门 `value_text` 缩短，避免窄卡片折行难读。
- PDF 效果器分析表增加「状态」列，等级保持中文。
- 木吉他模式的效果器进度条、建议链高亮与和弦圆点跟随暖绿强调色。
- 桌面默认窗口加高，效果器分析六项参数可滚动查看，避免被裁切。

### 24.3 非目标

- 不改 DSP/TAB/和弦算法；不重建安卓 APK。

## 25. 本地增量：底噪抑制与桌面播放联动（v1.3.3，向后兼容）

> 本章在 v1.3.2 之上追加。不删除或重命名既有 JSON 键；`meta` 仍为 17 键。

### 25.1 底噪抑制

- 新增 `backend/denoise.py` 的 `reduce_noise_floor(samples, sr)`。
- `transcribe_samples` 在起音 / 音高 / 和弦之前调用；网页上传、网页录音、桌面导入与 Pyodide 离线共用这一入口。
- 仅在检出工频哼声（50/60 Hz）或宽带底噪时处理；干净示例与合成旋律保持原样。
- 处理后若实际改写了样本，向 `meta.warnings` 追加「已做底噪抑制后再转写。」
- `analysis.effects` 仍分析原始样本，保留底噪与噪声门参考。

### 25.2 桌面播放与导入

- 桌面试听与网页一样，用播放时钟驱动波形指针、当前音符、TAB 列和指板高亮。
- 点击波形或音符可定位；暂停后保留当前位置。
- 桌面窗口接受拖放导入；并补齐「导出 JSON」。

### 25.3 非目标

- 不做多轨降噪或机器学习分离；v1.3.3 当时未重建安卓 APK（v1.3.4 补建 2.7，见 §26）。

## 26. 本地增量：同步上游与安卓 2.7 补建（v1.3.4，向后兼容）

> 本章在 v1.3.3 基础上追加。不改动上游 v1.3.1–v1.3.3 的接口、JSON 键与算法，只做跨端同步、Windows 修复与打包补齐。

### 26.1 同步与修复

- 同步 origin/main `6904e83`（PR #3–#9，v1.3.1 效果器分析改名与优化、v1.3.2 整体优化、v1.3.3 底噪抑制与桌面播放联动/拖放/JSON 导出、转写精度与和弦解读改进）到开发版、发布副本与安装版。
- Windows 桌面修复：`_enable_windows_file_drop` 为 `CallWindowProcW`（`argtypes=[c_void_p, HWND, UINT, WPARAM, LPARAM]`，`restype=c_ssize_t`）、`DragQueryFileW`、`DragFinish`、`DragAcceptFiles`、`Get/SetWindowLongPtrW`（及 32 位 `Get/SetWindowLongW`）声明 ctypes 签名，并以 `ctypes.cast(new_proc, ctypes.c_void_p)` 传函数指针；修复 64 位 Windows 每个窗口消息转发时 `OverflowError: int too long to convert` 导致的崩溃/黑屏。
- 安卓离线补包：`frontend/offline.js` 的 `BACKEND_FILES` 与 `android/stage_www.ps1` 的 `$backendFiles` 均新增 `denoise.py`，否则 `backend/pipeline.py` 顶层导入失败。APK 版本升至 2.7/versionCode 9，MainActivity 标题 2.7，`LocalBridge.appInfo()` 为 `GuitarTabStudio/2.7 offline`；网页页脚 SPEC v1.3.4。
- 按用户“可删除旧版，再安装新版”的明确许可，删除旧 2.6 APK 与 `.idsig`，清理旧版残留后重装桌面版。

### 26.2 测试与验收

- 新增 1 项桌面回归 `test_windows_file_drop_declares_native_signatures`（`tests/test_desktop_ui.py`）；`test_frontend_contract.py` 断言 `denoise.py` 同时存在于离线脚本与 stage_www.ps1、安卓 2.7 契约；`test_ui_static.py` 断言 SPEC v1.3.4；全量 **349 项**测试通过（Windows 11、Python 3.12.14、numpy 2.3.5；`Ran 349 tests in 34.804s, OK`）。
- 安卓 `dist/GuitarTabStudio-android-2.7-offline.apk`：**10,997,116 字节**，SHA-256 `c32b63ae945667b7456cde87d097aee77bba0d3094f52e82d1f99d0c54d6f3a5`，versionCode 9/versionName 2.7，debug v2/v3 验证通过，APK 共 45 条目 / www 34 条目（含 `denoise.py`、`pdf_export.py`、`pdf_font.py`、`demo_riff.wav`、`demo_acoustic.wav`、Pyodide），无 `__pycache__`/测试页；`SHA256SUMS.txt` 同步；旧 2.6 APK 删除。
- 离线 Chromium（staged `android/assets/www` + `?offline=1&debug=1`）：Pyodide 0.28.2 / Python 3.13.2 / numpy 2.2.5 就绪，`demo_riff.wav` 转写 31 音符、4 小节，`GTSOffline.exportPdf('tab')` 1,367,119 字节 / 457 ms、`exportPdf('effects')` 1,370,871 字节 / 197 ms。
- 文档：README、android/README、本 SPEC 与发布根 README 同步 2.7/349 项；截图见 `artifacts/`（2026-12-21 重新生成，界面与 2.7 一致）。

### 26.3 非目标

- 不改写上游 v1.3.1–v1.3.3 的算法与 JSON 契约；无 Android 真机/模拟器安装测试；既有 PDF 契约保持不变。

---

## 27. 本地增量：桌面界面稳定性与单实例（v1.3.5，向后兼容）

> 本章在 v1.3.4 基础上追加。不改动 HTTP/JSON/PDF/DSP 契约与现有算法，仅增强桌面端与安卓壳的窗口生命周期可靠性。

### 27.1 桌面版（`guitar-tab/desktop.py`）

- **单实例**：Windows 使用命名互斥体 `Local\GuitarTabStudioDesktop`（`CreateMutexW`，`ERROR_ALREADY_EXISTS=183` 判定重复启动），POSIX 使用 `fcntl.flock` 锁定临时目录下的 `guitartab_studio_desktop.lock`。重复启动时不再创建第二个 Tk 窗口，而是调用 `ShowWindow(SW_RESTORE)` + `BringWindowToTop` + `SetForegroundWindow`（兜底 `SwitchToThisWindow`）聚焦已有窗口，并输出“GuitarTab Studio 已在运行”。新增 `--allow-multiple`（仅调试用）与 `--screenshot`（不参与锁）。若运行中的实例异常退出导致互斥体/锁文件被系统释放，下一次启动会自动重新获取。启动器 `start-desktop.cmd` 仍用 `pythonw` 后台启动，无需改动。
- **线程安全 UI**：`UiCallbackQueue` 将波形解码、分析 worker 的结果通过 `queue.Queue` 交给主线程 40 ms 轮询处理；worker 不再直接调用 `root.after`。`_waveform_seq` 与分析序号共同丢弃过期结果；单个 UI 回调异常不会中断队列。
- **重绘稳定性**：Windows 下通过 `ctypes` 调用 `RedrawWindow(hwnd, None, None, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN | RDW_UPDATENOW)`（同时覆盖 wrapper 与 client 窗口）强制重绘所有子控件；在根窗口 `<Map>/<Visibility>/<FocusIn>/<Expose>` 与 `<Configure>` 事件后防抖调度，并以 3.5 秒周期 watchdog 兜底（最小化期间跳过）。模式切换、结果渲染、效果器刷新、清空结果后也会调度重绘。此机制针对 Tk 8.6.12 在 Windows 11 上偶发子控件未收到 `WM_PAINT` 导致的局部黑块/文字残缺。
- 兼容：非 Windows 下 `_force_windows_repaint` 为空操作；`--screenshot` 仍可在无交互环境下使用。

### 27.2 安卓离线版（`guitar-tab/android`）

- `AndroidManifest.xml`：`MainActivity` 增加 `android:launchMode="singleTask"`，重复点击图标回到已有任务；`MainActivity.java` 覆写 `onNewIntent` 并将 intent 设为 `Intent.ACTION_MAIN` 后回到当前 WebView；关于对话框标题更新为 2.8 并说明“同一时间仅运行一个离线实例”。
- 版本：versionCode 10 / versionName 2.8；`LocalBridge.appInfo()` 为 `GuitarTabStudio/2.8 offline`；`frontend/index.html` 页脚 SPEC v1.3.5。
- APK：`dist/GuitarTabStudio-android-2.8-offline.apk`，10,997,116 字节，SHA-256 `3fe866edbc9be6209cda67a2b22ae2edebb56a4e153add6adf6294b0cdd28234`，debug v2/v3，APK 共 45 条目 / www 34 条目（含 `denoise.py`、`pdf_export.py`、`pdf_font.py`），`aapt2` 验证 `launchMode=2`（singleTask）；`SHA256SUMS.txt` 同步；旧 `2.7` APK 与 `.idsig` 删除。

### 27.3 测试与验收

- `tests/test_desktop_ui.py` 新增 `SingleInstanceAndStabilityTest` 6 项（`--allow-multiple`、互斥体阻塞与释放、队列顺序与异常恢复、跨线程投递、源码契约、Windows 原生重绘签名），桌面测试共 46 项。
- `tests/test_frontend_contract.py` 更新 `versionName="2.8"`、`versionCode="10"`、`launchMode="singleTask"`、`GuitarTabStudio/2.8 offline`；`tests/test_ui_static.py` 断言 SPEC v1.3.5。全量 **355 项**测试通过（Windows 11、Python 3.12.14、numpy 2.3.5）。
- 运行验证：150% DPI 截图（1872×1140）与自动分析结果完整；watchdog 周期内无崩溃；连续两次启动桌面版，第二个进程立即退出并把焦点交给已有窗口（进程数保持 1 个有效实例）；安卓离线静态运行 `?offline=1` 验证 31 音符与 TAB/效果器 PDF 导出（沿用 2.7 同一流程）。
- 截图：`artifacts/` 下桌面 5 张与网页/移动/离线截图按当前界面重新生成。

### 27.4 非目标

- 不修改上游 v1.3.1–v1.3.4 的算法、JSON 键集合、PDF 格式与 HTTP 路由；不做 Android 真机/模拟器安装测试；不做多窗口并行实例。

---

## 28. 本地增量：语音 / 麦克风录音输入修复与三端升级（v1.3.6，向后兼容）

> 本章在 v1.3.5 基础上追加。不改动转写输出 JSON 键集合与既有 HTTP 路由。

### 28.1 网页与离线解码（`frontend/index.html`、`styles.css`、`app.js`、`offline.js`）

- **主路径升级为 PCM WAV**：浏览器录音优先使用 Web Audio（`MediaStreamAudioSourceNode -> ScriptProcessorNode(4096, 1, 1) -> GainNode(0)`）采集并编码 16-bit 单声道 WAV（`encodePcmWav`），免去后端 `ffmpeg` 依赖并避免 Chromium `MediaRecorder` WebM 缺少时长头与有损 Opus 压缩；采样率 > 48 kHz 时按整数倍降采样，体积上限 60 MB，失败或不支持时自动回退 `MediaRecorder`。
- **缺陷修复**：`recordExtension` 按真实 MIME 映射 `wav`/`webm`/`m4a`/`ogg`/`mp3`/`flac`；`MediaRecorder` 在 `stop` 时读取实时 `recorder.mimeType` 并兼容 `start(250)` 回退 `start()`；新增 `recordPending` 锁防止双击权限弹窗泄漏轨道；`setBusy` 期间禁用录音按钮；录音/请求权限期间拦截文件上传、拖放、示例、历史载入、分析与模式切换；开始录音时自动暂停 `<audio>`；监听音轨 `ended`（麦克风拔出保留已录部分并自动分析）与 `pagehide` 清理。
- **交互增强**：将 `#record-status` 上移至 `.upload-actions` 正下方的 `#record-panel` 内，新增实时音量电平条（`#record-meter` / `#record-meter-bar` / `#record-level`）、取消按钮（`#btn-record-cancel`）与接近静音提醒（峰值 < 0.002）。
- **离线解码加固（`offline.js`）**：`decodeWav` 支持 `WAVE_FORMAT_EXTENSIBLE`（`0xFFFE`）与 `0xFFFFFFFF` 流式 chunk 裁剪；`decodeWithWebAudio` 在 `suspended` 状态下自动 `resume()` 并给出可读中文失败提示；`OfflineAudioContext` 缺失或异常时回退纯 JS `resampleLinear`。

### 28.2 后端错误细分（`backend/app.py`）

- `_STATIC_MIME` 补齐 `".webm": "audio/webm"`。
- `_transcribe` 捕获 `AudioDecodeError` 时细分「过短（< 0.05 秒）」与「过长（> 600 秒）」中文提示，仍不泄露临时目录路径，其余损坏音频维持原通用提示。

### 28.3 桌面端麦克风录音（`backend/mic_record.py`、`desktop.py`）

- 新增纯标准库模块 `backend/mic_record.py`：Windows 端通过 `winmm.dll` + `CALLBACK_EVENT`（`_pack_ = 1` 结构体与显式 `argtypes`/`restype`，禁止 `CALLBACK_FUNCTION`）采集 16-bit 单声道 WAV，支持 22050 → 44100 → 48000 Hz 自动回退；macOS 使用 `ffmpeg -f avfoundation`；Linux 使用 `arecord` 或 `ffmpeg -f pulse`。
- `desktop.py` 顶栏新增「● 录音」按钮与隐藏式录音状态面板（实时电平条 + 取消按钮，空闲时不改变原布局）；录音完成后写入临时目录并经 `load_path(..., auto_analyze=True, remember=True)` 加入样本历史并自动分析；所有后台回调经 `_post_ui` 回到主线程。

### 28.4 安卓原生录音（`guitar-tab/android/`，APK 2.9）

- `AndroidManifest.xml` 新增 `android.permission.MODIFY_AUDIO_SETTINGS`，版本升至 `versionCode="11"` / `versionName="2.9"`。
- 新增 `NativeAudioRecorder.java`（Android `AudioRecord` 直出 16-bit 单声道 WAV，依次尝试 22050/44100/48000/16000 Hz，支持实时电平、5 分钟 / 60 MB 上限与自动清理）；`AssetServer.java` 仅只读提供当前 `/_recording/<token>.wav`；`LocalBridge.java` 暴露 `startNativeRecord` / `stopNativeRecord` / `cancelNativeRecord` / `getNativeRecordLevel` / `isNativeRecording` 并更新 `appInfo()` 为 `GuitarTabStudio/2.9 offline`。
- `MainActivity.java` 修复 `onPermissionRequest`（仅授予 `RESOURCE_AUDIO_CAPTURE`、拒绝被覆盖的旧请求并捕获 `IllegalStateException`）、实现 `onPermissionRequestCanceled`、将 `setMediaPlaybackRequiresUserGesture` 设为 `false`，并在 `onDestroy` 释放录音器与待处理回调。
- 产物（历史构建）：`dist/GuitarTabStudio-android-2.9-offline.apk`（**11,009,404 字节**，SHA-256 `18f67c5b3dbe77bcf2f9b08f7bdb6aef28af301112b9d05de679afc2b8080a22`，debug v2/v3，45 条目 / www 34 条目，`launchMode=2`）；旧 `2.8` APK 已删除；独立 UI 包同步刷新（`704,760` 字节，SHA-256 `0aa042b96da3faf61e95a6e440de1b6a7ae213327378de07794b7c442e1f0b48`）。v1.0.0 已以 Android 3.0 重新打包（versionCode 12 / versionName 3.0，含技巧识别模块），见仓库 `CHANGELOG.md`。

### 28.5 测试与验收

- 新增 `tests/test_mic_record.py`（11 项），扩充 `tests/test_api.py`（+2 项）、`tests/test_desktop_ui.py`（+1 项）、`tests/test_ui_static.py`（+1 项）并更新 `tests/test_frontend_contract.py`、`tests/test_portability.py`。
- 全量 **370 项**测试通过（Windows、Python 3.15.2、numpy 2.5.4）；`node --check` 与 `encodePcmWav` / `decodeWav` / `recordExtension` / `resampleLinear` Node 校验通过；`py_compile` 通过；`aapt2` 与 `apksigner` 静态校验通过（无真机/模拟器安装测试）。

### 28.6 非目标

- 本次「语音输入」面向吉他音频的麦克风录音输入，不包含语音转文字（ASR）或语音指令控制；不做实时流式边录边转写。

## 29. 本地增量：多来源音频导入、元数据探测与安卓 3.1（v1.1.0，向后兼容）

> 本章在 v1.3.6 / Android 3.0（产品 v1.0.0）基础上追加。不改动 `/api/transcribe` 请求/响应与既有路由；新增内容为向后兼容扩展。
> **v1.2.0 变更**：本章中的 `yt-dlp` 可选平台解析、`X-GuitarTab-Used-Ytdlp` 响应头与 `/api/health` 的 `ytdlp` 字段已由 §30 合规策略取代并移除；其余导入能力保留。

### 29.1 音频格式与元数据（`backend/audio_io.py`）

- `SUPPORTED_EXTS` 扩展为 `.wav/.mp3/.flac/.m4a/.ogg/.webm` 加 `.m4b/.oga/.opus/.aac/.wma/.aiff/.aif/.amr/.3gp/.mp4/.mkv/.mov/.mp2/.mpga/.caf`；新增 `AUDIO_MIME_BY_EXT`、`ffprobe_path()`、`mime_type_for_ext()` 与 `probe_audio(...)`。
- `probe_audio(path, filename=None)` 返回元数据字典，字段含 `filename/extension/format/size_bytes/supported/decodable/decoder/ffprobe/duration/sample_rate/channels/channel_layout/codec/codec_long/container/container_long/tags/bit_rate/warning`（`/api/audio/info` 外层再包 `ok: true`）：WAV 用标准库解析，其它格式优先用 `ffprobe`（可选），没有 ffprobe 时回退解析 `ffmpeg -i` 输出，均不可用时仍返回基础文件信息与提示；不泄露临时路径；解码仍统一转为 22050 Hz 单声道。
- 解码错误细分保留（过短/过长/损坏）；WAV 必须为 PCM，其余依赖 ffmpeg 能力。

### 29.2 直链与平台分享文本导入（`backend/media_import.py`、`backend/app.py`）

- 新增 `backend/media_import.py`（仅标准库，可选 `yt-dlp` + ffmpeg）：提取 http/https URL；检测 `GUITARTAB_YTDLP`/`YT_DLP`/项目 tools 与 PATH 中的 `yt-dlp`；直链下载上限 64 MB，校验音频扩展名/MIME，拒绝 HTML/JSON/XML 页面并给出友好提示；检测到 yt-dlp 时尝试解析平台页面并提取音频，失败时回退直链并保留中文原因。
- `POST /api/audio/info?filename=<name>`：Body 为原始音频字节（≤64 MB），调用 `probe_audio` 返回元数据；错误沿用既有 JSON 错误结构（`MISSING_FILENAME`、`UNSUPPORTED_MEDIA_TYPE`、`INVALID_AUDIO`、`PAYLOAD_TOO_LARGE` 等）。
- `POST /api/import/url`：请求 JSON `{ "url": "...", "filename"?: "..." }`（≤64 KB，仅 http/https）；成功直接返回音频二进制，响应头 `Content-Type`、`Content-Disposition`、`X-GuitarTab-Filename`（URL 编码的推荐文件名）、`X-GuitarTab-Used-Ytdlp: 0|1`；失败返回 JSON `{ ok:false, error:{ code, message } }`（如 415 `UNSUPPORTED_MEDIA_TYPE`、413 `PAYLOAD_TOO_LARGE`、400 `INVALID_PARAM`/`IMPORT_FAILED`），超过 64 MB 或非音频响应统一为 400 `IMPORT_FAILED` 中文原因。
- `GET /api/health` 增加 `ffprobe`（是否存在）、`ytdlp`（是否检测到可执行文件）与 `supported_exts`（不含点号的扩展名列表），并保留原有全部键；`__version__` 升至 `1.1.0`。
- 独立 UI 预览包 `tools/package_ui.py` 的 mock 服务同步 health 字段，对 `/api/audio/info` 与 `/api/import/url` 返回 400 `PREVIEW_ONLY` 中文提示，不执行真实的网络导入。

### 29.3 前端（`frontend/index.html`、`styles.css`、`app.js`、`offline.js`）

- 上传卡片新增 `#import-panel`：`#import-url` 输入框、`#btn-import-url` 按钮与 `#import-status`；支持回车提交；成功/失败状态本地化显示，导入中禁止并发选择音频/分析；文件选择扩展名与 `accept` 扩展（含 `audio/*`）。
- `importFromUrl(text)`：同源 `POST /api/import/url`，从响应头读取文件名/yt-dlp 标记生成 `File` 并交给统一上传/解码/分析流程；服务端错误消息自动展示。
- `probeAudioFile(file)` / `applyAudioInfo(...)`：在线调用 `/api/audio/info`，离线调用 `GTSOffline.audioInfo(file)`（WebView `decodeAudioData` 元数据）；把格式、时长、采样率、声道展示在文件详情中，探测失败不阻塞分析。
- `offline.js`：`decodeWav` 补齐声道/位深字段；新增 `decodeRaw` 缓存、`decodeWithWebAudio` 元数据与 `audioInfo(file)`，导出到 `window.GTSOffline.audioInfo`。
- 安卓 WebView 桥接：页面在离线模式检测 `window.GTSAndroid.getPendingShare()`；`MainActivity` 通过 `window.__gtsNativeShareCallback()` 通知页面；分享 JSON 为 `{ type: "file", url: "/_shared/<token>", filename }` 或 `{ type: "text", text }`；非忙碌状态下自动导入并分析。
- 应用版本 `app.js` 显示 `1.1.0`；页脚仍标注 SPEC v1.3.6。

### 29.4 安卓离线版 3.1（`guitar-tab/android/`）

- `AndroidManifest.xml`：`versionCode="13"` / `versionName="3.1"`；新增 SEND `audio/*`、`application/ogg`、`text/plain`，SEND_MULTIPLE `audio/*` 与 VIEW `content` + `audio/*` 的意图过滤；包名仍为 `com.guitartab.studio`，minSdk 24 / targetSdk 34，debug 签名与 3.0 相同（可直接覆盖升级）。
- `AssetServer.java`：在仅绑定 `127.0.0.1` 的服务上新增 `POST /api/import/url` 代理（http/https，最多 5 次重定向，连接 15 s/读取 30 s，拒绝网页/JSON/XML 响应，≤64 MB，返回 `X-GuitarTab-Filename` 与 `X-GuitarTab-Used-Ytdlp: 0`）；新增当前分享文件只读端点 `/_shared/<token>`；原有静态资源与 `/_recording/<token>.wav` 行为不变，无目录遍历与写接口。
- `MainActivity.java`：接收 SEND / SEND_MULTIPLE / VIEW；音频 `content://` 流复制到应用缓存（≤64 MB）并注册到 `AssetServer`，支持文件名/扩展名推断与友好失败提示；文本链接作为待导入事件；`onNewIntent` 与首次启动均分发，页面未就绪时缓存，`onDestroy` 清理分享缓存。
- `LocalBridge.java`：`appInfo()` 为 `GuitarTabStudio/3.1 offline`；新增 `getPendingShare()`。关于对话框同步版本与支持范围。
- 限制：离线 APK 不内置 yt-dlp，平台分享页/页面链接无法直接解析，只支持系统分享的音频文件、可直接下载的音频直链与可提取直链的文本；不向任何服务器上传音频。

### 29.5 测试、产物与验收

- 环境：Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1（Windows，PATH 含 `D:\Programs\ffmpeg`）；`tests/test_api.py` 更新 health 字段与版本断言，`tests/test_frontend_contract.py` 更新 Android 3.1/versionCode 13/appInfo 3.1 断言。
- 全量 **401 项** unittest 通过（含新增 `tests/test_media_import.py` 20 项：聊天文本 URL 提取、直链下载与文件名安全、MIME/扩展名回退、HTML/伪音频/空响应/超大文件/HTTP 错误拒绝、重复名不覆盖、`probe_audio` 元数据、`/api/health` 能力字段、`/api/audio/info` 与 `/api/import/url` 端到端接口及临时目录清理）；`node --check frontend/app.js frontend/offline.js` 通过；Android Java 源以 `javac --release 8` 对 `android.jar` 编译通过。
- 产物：`dist/GuitarTabStudio-android-3.1-offline.apk`（**11,050,442 字节**，SHA-256 `fdc006e42a5e4e9e911557be0c063a9d0398b2d372f170d16fbc97b5216e0d3f`，46 条目 / www 35 条目，`apksigner verify` v2/v3 通过，`aapt2 dump badging` 为 versionCode 13 / versionName 3.1，无测试页）；`dist/GuitarTabStudio-ui-standalone.zip`（13 个文件，**721,587 字节**，SHA-256 `936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663`）；`SHA256SUMS.txt` 含两者。
- 本环境无 Android 真机/模拟器：未做真机安装、系统「分享」链路、外网平台链接与性能实测；yt-dlp 仅按可选依赖逻辑处理，离线 APK 中不可用。

### 29.6 非目标

- 不提供 DRM/付费墙/登录态平台内容的绕过，不保证所有音乐平台分享页均可解析；不做云端下载或上传音频。
- 不改变转写、指法、技巧识别与 PDF 的算法契约。

## 30. 本地增量：合规导入、SSRF 防护与 Android 3.2（v1.2.0，向后兼容）

> 本章在 v1.3.6 / 产品 v1.1.0 / Android 3.1 基础上追加，取代 §29 中涉及 `yt-dlp` 与平台分享页解析的全部内容。

### 30.1 合规边界

- 仅支持三类输入：用户本地音频文件、系统/聊天软件分享的音频文件、无需登录即可公开下载的 http/https 音频直链（以及可提取此类直链的聊天文本）。
- 不解析音乐/视频平台分享页或短链，不调用 `yt-dlp`，不携带 Cookie、登录态、账号凭据或平台令牌，不绕过登录、验证码、反爬/风控、DRM、付费墙、地域限制或版权保护，不做云端下载或上传音频。
- 平台内容请使用平台官方导出/下载功能；用户须确认对所导入内容拥有合法使用权。

### 30.2 后端（`backend/media_import.py`、`backend/app.py`）

- `IMPORT_POLICY = "direct-audio-only"`；移除所有 `yt-dlp` 检测、调用与错误回退。`POST /api/import/url` 的成功响应带 `X-GuitarTab-Import-Policy: direct-audio-only`，不再返回 `X-GuitarTab-Used-Ytdlp`；`GET /api/health` 用 `import_policy` 字段替换原 `ytdlp` 字段；`/api/import/url` 与 `/api/audio/info`、`/api/health` 等 JSON 键保持向后兼容，`__version__` 为 `1.2.0`。
- URL 校验：仅 http/https；拒绝空白、控制字符、反斜杠混淆、URL 内嵌用户名/密码；拒绝已知音乐/视频平台分享域名及其子域（如 youtube/youtu.be、bilibili/b23.tv/bili2233.cn、网易云音乐、QQ 音乐、酷狗/酷我/咪咕、抖音/TikTok/快手、Spotify/SoundCloud/Apple Music、喜马拉雅/荔枝/蜻蜓/唱吧等）；域名解析后的**所有**地址必须为全球单播公网 IP，拒绝回环、私网、链路本地、组播、未指定、保留地址、CGNAT（100.64.0.0/10）与 IPv4 映射 IPv6；每次 HTTP 重定向前（最多 5 次）重新执行完整校验。
- 下载限制：连接/读取超时 30 秒；单文件不超过 64 MB；拒绝 `text/*` 与 HTML/JSON/XML/JavaScript MIME，并检查前 512 字节拒绝伪装成音频的网页；Content-Length 与流式计数双重限制；文件名清洗为 basename、仅保留受支持音频扩展名或由 MIME 回退；重名不覆盖，临时文件失败清理。`allow_private=True` 仅供受控测试使用，生产路径默认禁止内网访问。

### 30.3 前端与独立 UI 预览包

- `frontend/app.js` 版本 `1.2.0`；离线/在线提示文案明确「仅公网音频直链；不解析音乐/视频平台分享页，不使用登录态或 Cookie；请导入有权使用的内容」；`importFromUrl` 读取 `X-GuitarTab-Import-Policy`，不再处理 `X-GuitarTab-Used-Ytdlp`。
- `frontend/index.html` 上传卡片提示同步合规边界；页脚仍为 SPEC v1.3.6。
- `tools/package_ui.py` mock `/api/health` 版本 `1.2.0-ui`、字段 `import_policy`、`ffprobe`、`supported_exts`；mock 导入接口直接报 `PREVIEW_ONLY`；内嵌 README 的接口表更新。

### 30.4 安卓离线版 3.2（`guitar-tab/android/`）

- `AndroidManifest.xml`：versionCode 14 / versionName 3.2；保留 3.1 的 SEND/SEND_MULTIPLE/VIEW 分享过滤、minSdk 24 / targetSdk 34 与 debug 签名（与 3.1/3.0 相同，可直接覆盖升级）。
- `AssetServer.java`：`POST /api/import/url` 执行与后端同等的平台分享域名阻断与公网 IP 校验（IPv4/IPv6 字面量、DNS 解析、拒绝回环/私网/链路本地/组播/CGNAT/保留/IPv4 映射 IPv6），手动处理重定向（最多 5 次），每次重定向前重新校验 URL；仅允许 http/https，拒绝内嵌凭据、平台域名、网页/JSON/XML 响应与超 64 MB；响应头 `X-GuitarTab-Import-Policy: direct-audio-only`，错误为 JSON；保留 `/_shared/<token>`、`/_recording/<token>.wav` 与静态资源只读服务。
- `MainActivity.java` / `LocalBridge.java`：关于对话框与分享提示更新为合规文案；`appInfo()` 为 `GuitarTabStudio/3.2 offline`；分享接收只处理系统分享的音频文件/文本直链，文本中的平台分享页由前端/服务端拒绝并提示使用官方导出。
- 限制：不解析平台分享页、不使用登录态/Cookie/yt-dlp；公网音频直链需要目标站点可直接访问且无需登录。DNS 校验与连接之间仍存在理论上的 DNS 重绑定窗口，代码通过所有解析地址校验与逐次重定向校验降低该风险，不宣称绝对防护。

### 30.5 测试、产物与验收

- 全量 **409 项** unittest 通过（Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1；含平台分享页/短链拒绝、私网/回环/链路本地/CGNAT/IPv4 映射地址拒绝、凭据/反斜杠拒绝、数据库/HTML/XML/伪装网页拒绝、超大下载拒绝、`X-GuitarTab-Import-Policy` 响应头、`/api/health` 的 `import_policy` 与源码合规回归）；`node --check frontend/app.js frontend/offline.js` 通过；Android Java 源以 `javac -encoding UTF-8 --release 8` 对 `android.jar` 编译通过。
- 产物：`dist/GuitarTabStudio-android-3.2-offline.apk`（11,050,442 字节，SHA-256 `d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea`，versionCode 14 / versionName 3.2，46 条目 / www 35 条目，`apksigner verify` v2/v3 通过，`aapt2 dump badging` 为 `com.guitartab.studio`，无测试页与 `__pycache__`）；`dist/GuitarTabStudio-ui-standalone.zip`（13 个文件，721,665 字节，SHA-256 `d1a73c065a12649eb87b6db6e2c43c1ffa95a0765093080b6098c5b18a688290`）；`dist/SHA256SUMS.txt` 含两者；旧 3.1 APK 与 `.idsig` 已删除。
- 验证边界：本环境无 Android 真机；不进行音乐平台分享页解析实测（按设计不再支持），不保证第三方平台可用性；外网音频直链仅当目标为公开可下载音频且符合当地版权法规时使用。

### 30.6 非目标

- 不提供任何绕过平台封控、登录、会员、付费、DRM、版权授权或反爬机制的功能；不内置账号系统、Cookie 池、代理池或抓取平台页面的能力。
- 不修改 `/api/transcribe`、TAB/指法/技巧/PDF 的既有契约与算法。
