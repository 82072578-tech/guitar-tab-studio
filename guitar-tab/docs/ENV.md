# GuitarTab Studio 环境勘察报告（ENV）

- 勘察日期：2026-12-11
- 勘察人：architect（需求与架构负责人）
- 机器：Windows 11 家庭版 中文版 10.0.26300（Build 26300），Windows PowerShell 5.1.26100.9818
- 工作目录：`C:\Users\82072\Documents\deepseek-harness\default-workspace`
- 勘察原则：不写产品代码、不安装任何依赖、不修改 `guitar-tab/` 之外的文件（本文件是唯一新增的说明文档，另有一张浏览器截图作为证据）。
- 本文件是后续 `SPEC.md` 中 Python 解释器、ffmpeg 调用、测试入口、浏览器端音频方案、端口与编码约定的**事实依据**。

---

## 0. 结论速览

| 项目 | 结论 | 是否满足项目约束 |
| --- | --- | --- |
| Python | 运行时自带 **3.12.14**（`dsh-primary-runtime`），满足 Python 3.12 | ✅ |
| numpy | 运行时自带 **2.3.5**（scipy-openblas），系统 Python 没有 numpy | ✅ 零 pip 依赖，必须用自带解释器 |
| ffmpeg | **9.0.2**（gyan.dev essentials），路径在 `%LOCALAPPDATA%\Python\bin\ffmpeg.exe`，同时在 PATH 上 | ✅ |
| ffprobe | **不存在**（PATH 与 `Python\bin` 都没有） | ⚠️ 服务端不得调用 ffprobe，元信息一律用 `ffmpeg -i` 的 stderr 或 numpy 自行分析 |
| 音频格式 | wav/mp3/flac/ogg/m4a 的**编码+解码往返全部通过**（见 §2.3） | ✅ 覆盖需求输入格式 |
| unittest 发现 | `py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` 可行，通过 exit=0、失败 exit=1 | ✅ |
| 浏览器自动化 | headless Chrome **156.0.0.0**，Canvas/Web Audio/`<audio>` 播放均可用，中文界面渲染正常 | ✅ |
| 端口 8765/8770/8772 | 勘察前后均为**空闲** | ✅ |
| Windows 控制台中文 | 管道下默认 stdout 编码为 **gbk/cp936**，会乱码；`PYTHONUTF8=1` 可让中文正确显示 | ⚠️ 已给出 py.cmd 约定 |
| 静态服务器 Range | `python -m http.server` **不支持 Range**（Range 请求仍返回 200 全量） | ⚠️ 播放方案需绕开或自实现 206 |

---

## 1. Python 运行时

### 1.1 命令

```powershell
& 'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' -c "import sys, platform; print('exe=', sys.executable); print('version=', sys.version)"
& 'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' -c "import numpy; print('numpy=', numpy.__version__); print('numpy_path=', numpy.__file__)"
```

### 1.2 输出（实测）

```
exe= C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe
version= 3.12.14 (main, Sep  1 2026, 14:17:39) [MSC v.1944 64 bit (AMD64)]
numpy= 2.3.5
numpy_path= C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Lib\site-packages\numpy\__init__.py
BLAS: scipy-openblas
```

### 1.3 与系统 Python 对比

| 解释器 | 版本 | numpy |
| --- | --- | --- |
| 运行时自带（唯一使用） | 3.12.14 | 2.3.5 ✅ |
| `C:\Users\82072\AppData\Local\Programs\Python\Python312\python.exe`（PATH 首位） | 3.12.10 | ❌ `ModuleNotFoundError: No module named 'numpy'` |
| `py -0p` 列出的默认版本 | 3.15（`...\Python315\python.exe`） | 未测，但同样不可依赖 |
| uv 的 CPython 3.10.22 | 3.10.22 | 未测 |

### 1.4 结论

1. **所有产品代码、测试、脚本一律通过 `guitar-tab/py.cmd` 调用运行时自带解释器**，绝不裸用 `python`（系统 Python 缺 numpy，且 `py` 默认指向 3.15）。
2. 允许的第三方 import 只有 `numpy`（2.3.5）+ 标准库；不得出现 `scipy`、`soundfile`、`librosa`、`pydub`、`flask` 等，安装即违约。
3. `py.cmd` 里必须硬编码/探测该解释器路径，并在缺失时给出中文错误提示（例如“未找到内置 Python 运行时”）。

---

## 2. ffmpeg 能力与音频往返

### 2.1 定位与版本

```powershell
(Get-Command ffmpeg -All).Source
& 'C:\Users\82072\AppData\Local\Python\bin\ffmpeg.exe' -version
(Get-Command ffprobe -ErrorAction SilentlyContinue)   # 无输出
```

实测：

```
ffmpeg 路径：C:\Users\82072\AppData\Local\Python\bin\ffmpeg.exe（且在 PATH 上，可直接写 ffmpeg）
ffmpeg version 9.0.2-essentials_build-www.gyan.dev
built with gcc 16.2.0 (Rev3, Built by MSYS2 project)
libavutil 61.1.102 / libavcodec 63.1.102 / libavformat 63.1.102 / libswresample 7.1.102
ffprobe：NOT FOUND（C:\Users\82072\AppData\Local\Python\bin\ffprobe.exe 不存在，PATH 上也没有）
```

抽查编解码器（`ffmpeg -encoders` / `-decoders` 中命中）：编码 `libmp3lame`、`flac`、`libvorbis`、`aac`、`alac` 全部存在；解码 `mp3`、`flac`、`vorbis`、`aac`、`alac`、`pcm_s16le` 全部存在。

### 2.2 生成 2 秒 440Hz 测试音（含耗时）

```powershell
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "sine=frequency=440:duration=2:sample_rate=44100" -ac 1 -c:a pcm_s16le tone440.wav
```

实测：`gen_exit=0`，耗时 **157 ms**，输出 **176,478 B**（88200 帧 = 2.000 s，峰值 0.125，过零估频 **439.8 Hz**）。

### 2.3 WAV → MP3 → WAV 往返与 4 格式矩阵

命令（以 mp3 为例）：

```powershell
ffmpeg -hide_banner -loglevel error -y -i tone440.wav -c:a libmp3lame -b:a 192k tone440.mp3
ffmpeg -hide_banner -loglevel error -y -i tone440.mp3 -ac 1 -ar 44100 -c:a pcm_s16le tone440_roundtrip.wav
```

| 格式 | 编码参数 | 编码耗时 | 编码体积 | 解码耗时 | 回环 WAV 帧数 | 回环时长 | 回环峰值 | 过零估频 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| mp3 | `libmp3lame -b:a 192k` | 145 ms | 49,571 B | 115 ms | 88,200 | 2.000 s | 0.121 | 439.8 Hz |
| flac | `-c:a flac` | 124 ms | 32,514 B | 70 ms | 88,200 | 2.000 s | 0.125 | 439.8 Hz |
| ogg | `-c:a libvorbis -q:a 5` | 150 ms | 7,986 B | 82 ms | 88,200 | 2.000 s | 0.127 | 439.8 Hz |
| m4a | `-c:a aac -b:a 192k` | 181 ms | 33,982 B | 107 ms | 88,200 | 2.000 s | 0.128 | 439.8 Hz |

（mp3 元信息：`Duration: 00:00:02.00, start: 0.025057, 192 kb/s, 44100 Hz mono fltp`。解码到 WAV 容器时 ffmpeg 已正确裁剪编码器延迟，帧数精确等于 88,200。）

### 2.4 管道（stdin/stdout）行为

```powershell
ffmpeg -nostdin -hide_banner -loglevel error -i tone440.mp3 -f f32le pipe:1
```

实测（用 `ProcessStartInfo` 重定向 stdin/stdout）：

| 输出方式 | 字节数 | 样本数 | 时长 |
| --- | --- | --- | --- |
| `-f f32le pipe:1`（原生 44100） | 352,800 | 88,200 | 2.000 s |
| `-ac 1 -ar 22050 -f f32le pipe:1` | 176,400 | 44,100 | 2.000 s |
| `-f s16le pipe:1` | 176,400 | 88,200 | 2.000 s |
| `-i pipe:0` 传 mp3 字节 + `-ar 22050` 输出 | 177,504 | 44,376 | 2.012 s（重采样补零，多 276 样本） |

> 注意：本机 PowerShell 的自动变量 `$args` 会吞掉函数参数，导致 `ProcessStartInfo.Arguments` 为空、ffmpeg 只打印 usage（exit=1）。这是勘察脚本的坑，不是 ffmpeg 问题；**Python `subprocess` 不受影响**。

### 2.5 结论（写入 SPEC 的硬约束）

1. **禁止调用 ffprobe**（本机没有）。需要时长/采样率时：
   - 解码后由 numpy 用 `wave` 模块自行读取（最可靠）；或
   - 解析 `ffmpeg -i` 的 stderr 文本（脆弱，仅作兜底）。
2. **推荐解码路径**：`ffmpeg -nostdin -hide_banner -loglevel error -y -i <input> -ac 1 -ar 22050 -c:a pcm_s16le <temp.wav>`，再用标准库 `wave` 读 16bit PCM → `numpy` 归一化。理由：帧数精确、无重采样补零、异常时返回值明确（非 0 即失败）。
3. **一律加 `-nostdin`**，避免子进程继承/竞争 stdin。
4. 输入格式支持：wav/mp3/flac/ogg/m4a 已在编码侧与解码侧双向验证；m4a（AAC in MP4）解码正常。
5. 解码到临时文件后必须删除；临时目录用 `tempfile.mkdtemp()`，路径含中文时 ffmpeg 亦可用（本机路径全英文，未测中文路径，SPEC 中建议统一用短临时目录规避）。

### 2.6 性能基准（60 秒单声道 44.1k）

| 操作 | 命令/实现 | 耗时 |
| --- | --- | --- |
| 生成 60 s WAV | `ffmpeg -f lavfi -i sine=...:duration=60` | 111 ms（5,292,078 B） |
| WAV→MP3 192k | `ffmpeg -c:a libmp3lame -b:a 192k` | 329 ms |
| MP3→f32le 22050（管道） | `ffmpeg ... -f f32le pipe:1` | 131 ms |
| 用 `wave` 读 60 s WAV 为 float64 | numpy | **27 ms** |
| STFT（n_fft=2048, hop=512, Hann） | numpy `rfft`，5164 帧，谱形 (5164, 1025) | **411 ms** |

结论：纯 numpy 的 STFT 对 60 秒音频约 0.4 秒，DSP 全流程在 1–3 秒内可完成，满足本地交互式使用；SPEC 的性能阈值可按“≤3 分钟音频全流程 <10 秒”设定。

---

## 3. unittest 发现方案验证

> 说明：`guitar-tab/` 目录目前尚不存在（本次勘察只创建了 `guitar-tab/docs/`），因此按任务要求用**临时目录**搭建最小骨架验证方案，验证后已删除临时目录。

### 3.1 验证用临时骨架

```
<temp>\probe\
  guitar-tab\
    py.cmd
    backend\__init__.py
    backend\core.py            # def add(a, b): return a + b
    tests\__init__.py
    tests\test_smoke.py        # 导入 backend.core；检查 backend.__file__
    tests\test_failmode.py     # 故意失败，仅用于验证退出码
```

`py.cmd`（验证通过的稳健写法，供骨架任务采用）：

```bat
@echo off
setlocal
for %%I in ("%~dp0.") do set "GT_ROOT=%%~fI"
if defined PYTHONPATH (
  set "PYTHONPATH=%GT_ROOT%;%PYTHONPATH%"
) else (
  set "PYTHONPATH=%GT_ROOT%"
)
set "PYTHONUTF8=1"
"C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" %*
```

设计要点：
- `for %%I in ("%~dp0.") do set "GT_ROOT=%%~fI"` 把目录绝对化并**去掉尾部反斜杠**，避免 `PYTHONPATH=C:\...\guitar-tab\;` 产生空路径条目。
- `%*` 原样透传参数，因此 `py.cmd -m unittest ...`、`py.cmd -m backend.server` 都成立。
- `PYTHONUTF8=1` 修复中文日志乱码（见 §5）。
- 解释器路径若后续变化，只需改这一行；也可加 `if not exist` 的中文报错。

### 3.2 实测结果

| 用例 | 命令（cwd = workspace 根） | 结果 |
| --- | --- | --- |
| A 通过集 | `guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` | `Ran 2 tests ... OK`，**exit=0**，299 ms |
| B 详细模式 | 同上 + `-v` | `test_add (tests.test_smoke.SmokeTest.test_add) ... ok`，**exit=0**，267 ms |
| C 失败集 | 加入 `test_failmode.py` 后重跑 | `FAILED (failures=1)`，**exit=1**（可用于回归门禁） |
| D 模块执行（无 PYTHONPATH） | `python.exe -m backend.core` | `ModuleNotFoundError: No module named 'backend'`，exit=1 |
| E 模块执行（有 PYTHONPATH） | `guitar-tab\py.cmd -m backend.core` | 正常导入，exit=0 |
| F 进入目录执行 | `cd guitar-tab; py.cmd -m unittest discover -s tests -t .` | `OK`，exit=0 |
| G 无 `-t` | `discover -s guitar-tab/tests`（不带 `-t`） | 也能跑，但用例名变成 `test_smoke.SmokeTest...`（丢失 `tests.` 包前缀） |

`PYTHONPATH` 实测值：`C:\Users\82072\AppData\Local\Temp\guitar-tab-recon\probe\guitar-tab`；`sys.path[0:4]` 中同时含 `guitar-tab` 与 `probe` 根（`-t` 会插入 top-level 目录）。

### 3.3 结论

1. **规范测试命令（写死进 README/SPEC/CI）**：
   ```powershell
   guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab
   ```
   - 必须带 `-t guitar-tab`：这样测试模块以 `tests.xxx` 形式导入，`tests/__init__.py` 生效，且 `backend.*` 可导入；
   - `-t` 已会把 `guitar-tab` 插入 `sys.path`，`PYTHONPATH` 对 discover **不是必需**，但**对 `py.cmd -m backend.server` 这类模块启动方式是必需的**，因此 py.cmd 统一设置 `PYTHONPATH` 更省心；
   - 失败时 exit=1 可直接作为验收门禁。
2. `tests/__init__.py`、`backend/__init__.py` 必须存在（与团队骨架约定一致）。
3. 测试一律**从 workspace 根目录**执行，使用相对路径 `guitar-tab/...`；若在 `guitar-tab/` 内执行，则用 `-s tests -t .`。

---

## 4. 浏览器自动化与客户端音频能力

### 4.1 静态页面 + HTTP 服务验证

- 用 `python -m http.server 8765 --bind 127.0.0.1 --directory <temp>\web` 起本地静态站，`Get-NetTCPConnection -LocalPort 8765 -State Listen` 显示 `127.0.0.1:8765 Listen`，`Invoke-WebRequest` 返回 `200`。
- 用 `browser_open http://127.0.0.1:8765/` 打开后：
  - `browser_get`/`browser_eval` 读到 `title = "GuitarTab Studio 环境自检"`、`h1 = "GuitarTab Studio 环境自检页"`、`canvasOK=true`；
  - `navigator.userAgent = Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) HeadlessChrome/156.0.0.0 Safari/537.36`；
  - `navigator.language = zh-CN`，中文与 `system-ui` 字体渲染正常（无豆腐块）；
  - 截图：`browser-screenshots/guitar-tab-recon-env.png`（1280×800，27,703 B）。

### 4.2 Web Audio / 播放能力（同页实测）

| 探测项 | 结果 |
| --- | --- |
| `AudioContext` | 存在；默认 `sampleRate=48000`，无需用户手势即 `state=running` |
| `decodeAudioData(WAV)` | 成功，`duration=2.000 s`，1 声道，但被重采样到 48000 |
| `decodeAudioData(MP3)` | 成功，`duration=2.000 s`，1 声道（浏览器已裁剪 mp3 补零） |
| `new AudioContext({sampleRate: 44100})` | 支持，`ctx.sampleRate=44100`，解码 `frames=88200`、`duration=2.000 s` |
| 播放时钟推进 | `AudioContext.currentTime` 300 ms 实测推进 **0.302 s**（单调可用，适合高亮同步） |
| `<audio>` 元素 `canPlayType` | `audio/wav=maby`、`audio/mpeg=probably`、`audio/ogg=maybe`、`audio/flac=probably`、`audio/mp4; codecs="mp4a.40.2"=probably` |
| `<audio>.play()` | Promise 正常 resolve（headless 无物理声卡，但时钟推进）；400 ms 后 `currentTime=0.323`、`readyState=4`、`paused=false` |

截图证据（同一次会话）：

![环境自检页截图](../../browser-screenshots/guitar-tab-recon-env.png)

（实际文件：`browser-screenshots/guitar-tab-recon-env.png`，位于 workspace 根目录。）

### 4.3 结论

1. 浏览器自动化可用：`browser_open/navigate/eval/screenshot/click/type` 均可驱动 headless Chrome，适合做端到端 UI 验收与截图存证。
2. **客户端播放方案建议（写入 SPEC）**：
   - 用 `new AudioContext({sampleRate: 44100})` + `fetch(原始音频 URL)` + `decodeAudioData` 得到整段 `AudioBuffer`，用 `AudioBufferSourceNode` 播放并配合 `ctx.currentTime` 做高亮；这样**不依赖 HTTP Range**（本机 `python -m http.server` 不支持 Range，见 §6），也避免 `<audio>` 在无 Range 服务器上的 seek 兼容性问题；60 秒 mp3（约 5 MB）全量解码在浏览器内毫秒级，可行。
   - 若改用 `<audio>` 元素，则**必须**在服务端实现 `206 Partial Content`/`Accept-Ranges`，否则拖动进度条依赖浏览器整段缓存。
   - 注意：默认 `AudioContext` 会把 44.1k 音频重采样到 48k，时间轴一律用**秒**，不要用样本索引跨端传递。
3. 界面语言 `zh-CN`、字体渲染正常，可放心做全中文 UI（无需内嵌字体）。

---

## 5. Windows 控制台中文编码

### 5.1 实测

```powershell
cmd /c "C:\...\python.exe -c ""import sys; print(sys.stdout.encoding, sys.getfilesystemencoding(), sys.getdefaultencoding())"""
# 输出：gbk utf-8 utf-8
cmd /c chcp
# 输出：Active code page: 936
```

- 直接 `python -c "print('中文输出测试 GuitarTab Studio')"` 经管道捕获时显示为 `����������� GuitarTab Studio`（stdout 编码 gbk，PowerShell 按 UTF-8 解码 → 乱码）。
- 加上 `set PYTHONUTF8=1` 后：`sys.stdout.encoding=utf-8`，输出正常显示 `中文输出测试 GuitarTab Studio`。
- `PYTHONIOENCODING=utf-8` 同样有效。
- 显式 `open(..., encoding='utf-8')` 写文件再按 UTF-8 读回正常（`中文 UTF-8 写入测试`）。

### 5.2 结论

1. `py.cmd` **必须** `set "PYTHONUTF8=1"`；服务端所有日志/JSON/HTML 文件写入显式 `encoding="utf-8"`。
2. HTTP 响应头显式 `Content-Type: text/html; charset=utf-8`、`application/json; charset=utf-8`，不依赖系统代码页。
3. 启动脚本里中文提示建议用 `chcp 65001 >nul`（可选），并在 py.cmd 中统一 UTF-8 模式。

---

## 6. 端口与本地服务

| 端口 | 勘察前 | 勘察中（临时占用） | 勘察后 |
| --- | --- | --- | --- |
| 8765 | 空闲 | 被临时 `http.server` 占用（pid 21864） | **空闲**（进程已 kill） |
| 8770 | 空闲 | 未占用 | **空闲** |
| 8772 | 空闲 | 未占用 | **空闲** |
| 8766（勘察临时） | — | 临时 Range 测试后 kill | **空闲** |

- `Get-NetTCPConnection -LocalPort <port> -State Listen` 与 `netstat -ano | Select-String ':(8765|8770|8772)\s'` 两路结果一致。
- **Range 实测**：`curl.exe -H "Range: bytes=0-1023" http://127.0.0.1:8766/tone440.wav` 返回 `HTTP/1.0 200 OK`、`Content-Length: 176478`、无 `Accept-Ranges`、无 `Content-Range` → `python -m http.server` **不支持 Range**。
- 结论：产品服务端若用 `http.server`，需自写 handler；若要支持 `<audio>` 拖动，必须实现 `Accept-Ranges: bytes` + `206`。推荐客户端整段解码（§4.3）规避，或按 §7 建议实现 Range。
- 建议端口约定：**8765 主服务**（默认），`8770`/`8772` 作为备选/并发实例；启动时若被占用，自动顺延并用中文提示实际端口（这三个端口当前均空闲，可按默认值实现）。

---

## 7. 对 SPEC/骨架任务的直接输入

1. **解释器**：硬编码 `C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe`，封装进 `guitar-tab/py.cmd`（§3.1 模板）。**v1.1 修订（见附录 A）**：优先使用 `guitar-tab\.venv`（可选依赖安装于此），`.venv` 缺失或缺 numpy 时回退内置运行时；内置运行时仍保证主流程零 pip 依赖可运行。
2. **ffmpeg**：`shutil.which("ffmpeg")` 优先，回退 `%LOCALAPPDATA%\Python\bin\ffmpeg.exe`；**不调用 ffprobe**；调用必须带 `-nostdin`、`-loglevel error`；解码目标为 22050 Hz 单声道 16bit 临时 WAV（§2.5）。
3. **测试入口**：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab`（cwd=workspace 根）；失败退出码 1 即门禁失败；`tests/`、`backend/` 都要有 `__init__.py`（骨架任务已约定）。
4. **浏览器端**：`AudioContext({sampleRate:44100})` + 整段 `decodeAudioData` 播放/高亮；时间轴统一用秒（double）；中文 UI 无字体风险。
5. **服务端**：静态资源需自行处理 `Accept-Ranges`/`206`（若要用 `<audio>` 播放）；`http.server` 默认不具备该能力；所有响应显式 UTF-8。
6. **性能预算**：60 s 音频 STFT 约 0.41 s、解码约 0.13 s；SPEC 的性能阈值可定为“3 分钟以内音频端到端（上传→TAB）≤10 s”。
7. **端口**：8765 默认，8770/8772 备用，当前均空闲；端口冲突时顺延并提示。
8. **编码**：`PYTHONUTF8=1` + 显式 UTF-8 文件/HTTP 编码；否则 Windows 控制台（cp936）会乱码。

---

## 8. 复现命令清单（完整）

```powershell
# 1) Python / numpy
& 'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' -c "import sys; print(sys.version)"
& 'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' -c "import numpy; print(numpy.__version__)"
python --version; python -c "import numpy"            # 预期：缺 numpy
py -0p                                                # 默认 3.15，勿使用

# 2) ffmpeg 往返
ffmpeg -hide_banner -loglevel error -y -f lavfi -i "sine=frequency=440:duration=2:sample_rate=44100" -ac 1 -c:a pcm_s16le tone440.wav
ffmpeg -hide_banner -loglevel error -y -i tone440.wav -c:a libmp3lame -b:a 192k tone440.mp3
ffmpeg -hide_banner -loglevel error -y -i tone440.mp3 -ac 1 -ar 44100 -c:a pcm_s16le tone440_roundtrip.wav
ffmpeg -hide_banner -encoders | Select-String 'libmp3lame|flac|libvorbis|aac'
ffprobe -version                                      # 预期：命令不存在

# 3) unittest（临时骨架，已删除）
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab

# 4) 浏览器
python -m http.server 8765 --bind 127.0.0.1 --directory <dir>   # 后台
browser_open http://127.0.0.1:8765/
browser_screenshot browser-screenshots/guitar-tab-recon-env.png

# 5) 端口
foreach ($p in 8765,8770,8772) { Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue }
```

> 勘察期间的临时文件（`%TEMP%\guitar-tab-recon\`，含探针 WAV/MP3/HTML/py.cmd/unittest 骨架）已全部删除；仓库中仅新增 `guitar-tab/docs/ENV.md` 与截图 `browser-screenshots/guitar-tab-recon-env.png`。

---

## 附录 A：可选依赖与项目虚拟环境实测（t2 前置勘察，2026-12-11）

> 背景：captain 追加要求（时间盒约 15 分钟）——用内置 Python 在 `guitar-tab\.venv` 创建虚拟环境并尝试安装 numpy/scipy/soundfile/librosa，以及 basic-pitch；结论并入本文件，然后据此写 SPEC（v1.1 可选依赖政策）。**本附录记录实测与结论；安装未完成不阻塞产品运行。**

### A.1 结论速览

| 项目 | 结果 |
|---|---|
| 项目虚拟环境 | ✅ `guitar-tab\.venv` 已创建（`--system-site-packages`），**7.3 s / 11.4 MB**，直接复用内置 numpy 2.3.5 |
| numpy | ✅ 2.3.5（内置运行时）；`.venv` 通过 system-site-packages 可见 |
| scipy / soundfile / librosa | ❌ 时间盒内未安装成功（PyPI / 阿里云镜像大文件传输超时）；setup_deps 会警告并继续，主流程回退 numpy 实现 |
| basic-pitch | ❌ **不可行/未验证**：wheel 下载 3 分钟内无进展（TensorFlow 体系体积大），时间盒内无法安装与推理；SPEC 仅保留可选引擎接口 + 自动回退，列为 future work |
| `requirements.txt` / `setup_deps.cmd` | ✅ 已交付；离线自检（`PIP_NO_INDEX=1`）通过：numpy 满足、缺失依赖告警、退出码 0 |
| 运行时影响 | ✅ `py.cmd` 现优先 `.venv`（`sys.executable=guitar-tab\.venv\Scripts\python.exe`），numpy 2.3.5 导入正常；无网络也能跑主流程 |

### A.2 虚拟环境创建

```powershell
& 'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe' -m venv --system-site-packages 'guitar-tab\.venv'
```

输出/测量：

```text
venv_exit=0  ms=7,278
python 3.12.14
numpy 2.3.5
exe C:\...\guitar-tab\.venv\Scripts\python.exe
sys_site ['guitar-tab\.venv\Lib\site-packages',
          'C:\Users\82072\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\Lib\site-packages']
venv_size_MB=11.4
```

说明：使用 `--system-site-packages` 后 `.venv` 直接复用内置 numpy，**无需联网即可获得可运行的解释器**；scipy 等可选包后续装进 `.venv` 时优先于内置。

### A.3 pip 网络实测（全部命令、耗时、结果）

| # | 命令（cwd=workspace 根，解释器=`.venv\Scripts\python.exe`） | 退出码 | 耗时 | 结果 |
|---|---|---|---|---|
| 1 | `pip install numpy scipy soundfile librosa`（默认 PyPI） | 终止 | >6 min 无下载进展 | 失败；venv 仍 11.4 MB、无 numpy 安装；进程被杀 |
| 2 | `pip install --timeout 30 --retries 2 -i https://mirrors.aliyun.com/pypi/simple numpy scipy soundfile librosa` | 2 | **198,456 ms** | 失败：`ReadTimeoutError: HTTPSConnectionPool(host='mirrors.aliyun.com', port=443): Read timed out.`；已开始下载 numpy-2.5.5-cp312 (12.6 MB)、scipy-1.18.1-cp312 (36.7 MB) 但未完成 |
| 3 | `pip download --no-deps --dest %TEMP%\gt-venv-test\dlprobe soundfile` | 0 | **2,375 ms** | 成功：`soundfile-0.14.0-py2.py3-none-win_amd64.whl (1.0 MB)`（命中缓存） |
| 4 | `pip download --no-deps --dest %TEMP%\gt-basicpitch basic-pitch` | 终止 | >3 min 无输出 | 被杀；未取得 wheel |
| 5 | `pip index versions scipy/librosa/basic-pitch`（aliyun 镜像） | 终止 | >2 min | 被杀（大索引页传输慢） |
| 6 | `Invoke-WebRequest https://pypi.org/pypi/<pkg>/<ver>/json`（scipy 1.16.3/1.16.2/1.15.3、librosa 0.11.0） | — | 每次 **20,000 ms 超时** | 全部无响应 |
| 7 | `Invoke-WebRequest pypi.org/simple/six/`（HEAD） | 200 | 2.2 s | 可达（元数据/小请求快） |
| 8 | 镜像可达性（HEAD simple/）：tuna 710 ms / aliyun 130 ms / sjtu 330 ms | 200 | — | 均可达 |

**结论**：本机网络“元数据/小文件可达、大 wheel 传输不可靠”，pip 安装 scipy/librosa/basic-pitch 在时间盒内无法完成。因此产品**不得**把 scipy/soundfile/librosa 作为运行硬依赖；SPEC v1.1 定义自动回退策略，`setup_deps.cmd` 失败只警告不阻塞。

### A.4 basic-pitch 尝试与结论

```text
pip install basic-pitch            # 依赖 tensorflow 等大体积包（数百 MB）
pip install basic-pitch[onnx]      # 备选：onnxruntime 变体
```

- 结果：两条路线均**未能完成安装**（时间盒内 wheel 下载无进展，详见 A.3 #4）。**已获取的实体证据**：`basic_pitch-0.4.0-py2.py3-none-any.whl`（758,279 B）曾下载到 pip 临时目录 `pip-unpack-m7mlex_i/`（14:34:40，勘察后已清理），但 `basic-pitch` 运行时依赖 `tensorflow`（数百 MB）等未完成下载，**无可用推理环境、无模型文件、无推理延迟/精度数据**。
- 结论：**v1 不交付 basic-pitch 增强引擎**。SPEC §10.2 保留可选接口（`backend/engine_basic_pitch.py`，存在且可加载才启用）、`meta.engine.fallback_reason` 回退说明与 future work；numpy 主路径与验收阈值不变（clean F1 ≥ 0.90 等）。
- 若后续网络恢复，可行步骤：`pip install basic-pitch` → 用 ≤5 s 合成 wav 跑一次推理，记录 note 数/耗时/模型体积；再决定是否新增实现任务。

### A.5 setup_deps.cmd / requirements.txt 设计结果与离线自检

- `requirements.txt`：锁定 `numpy==2.3.5`、`scipy==1.18.1`（镜像实际观测到的 wheel 版本）、`soundfile==0.14.0`、`librosa==0.10.2.post1`；注释声明“可选增强、缺失回退、首次联网、`GT_PIP_INDEX` 指定镜像”。
- `setup_deps.cmd`：`chcp 65001`（中文输出已验证）；`--system-site-packages` 创建 `.venv`；`pip install --timeout 60 --retries 3`；失败中文警告并继续；打印 python/numpy/scipy/soundfile/librosa 版本；返回码 0=解释器就绪、非 0=venv 创建失败。
- 离线自检（不依赖网络）：

```cmd
set PIP_NO_INDEX=1&& guitar-tab\setup_deps.cmd
```

```text
exit=0  ms=1,737
Requirement already satisfied: numpy==2.3.5 (…bundled…\site-packages)
ERROR: Could not find a version that satisfies the requirement scipy==1.15.3
[警告] 部分可选依赖安装失败（常见原因：网络受限或镜像缺少对应版本）。
       主流程会自动回退到“仅 numpy”的内置实现，功能与验收阈值不变。
[3/3] 依赖版本清单：
python 3.12.14 / numpy 2.3.5 / scipy NOT INSTALLED / soundfile NOT INSTALLED / librosa NOT INSTALLED
ffmpeg: 已在 PATH 中
```

- `py.cmd` 自检：`guitar-tab\py.cmd -c "import sys, numpy; print(sys.executable); print(numpy.__version__)"` → 使用 `.venv\Scripts\python.exe`、`2.3.5`；`guitar-tab\py.cmd -c "import backend, tests; print('skeleton-ok')"` → `skeleton-ok`（exit 0）。
- unittest 发现方案复验（临时 `tests/test_tmp_probe.py`，验证后已删除）：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` → `Ran 1 test ... OK`，**exit 0**；测试文件命名必须匹配 `test*.py` 默认模式（`_tmp_probe_test.py` 不会被发现）。空测试目录时 Python 3.12 返回 `NO TESTS RAN` / **exit 5**，属预期语义，下游补齐测试文件后即为 0。
- `.gitignore` 已加入 `.venv/`、`artifacts/`、`__pycache__/`、`*.py[cod]`、`*.tmp`、`*.log`。

### A.6 对 SPEC 的输入（已落地 v1.1）

1. 依赖政策：numpy 硬依赖；scipy/soundfile/librosa 可选增强，缺失自动回退且阈值不变。
2. 入口政策：`py.cmd` 优先 `.venv`（含 numpy 探测回退）；`setup_deps.cmd` 幂等、失败不阻塞；`requirements.txt` 锁版本。
3. 可选引擎：basic-pitch 接口 + `auto` 回退 + `meta.engine`；v1 不交付，future work。
4. 运行期零网络不变；`start.cmd` / `run.py` / 测试均不得触发 pip 或外网。 

---

## B. v1.2.7 环境适配补充（2026-12-19）

本章记录环境适配增量的运行约定；不改变上述 Windows 勘察事实。

### B.1 启动器

- **Windows（保持）**：`py.cmd`、`setup_deps.cmd`、`start.cmd`、`start-mobile.cmd`、`start-desktop.cmd`，发现顺序见 §19.1。
- **POSIX（新增）**：
  - `py.sh`：`GUITARTAB_PYTHON` → `GT_PYTHON` → `.venv/bin/python` → `python3` → `python`；每项都要求 `import numpy`；导出 `PYTHONPATH=<guitar-tab>`、`PYTHONUTF8=1`；找不到时提示 `setup_deps.sh` 并以 **9009** 退出。`GUITARTAB_VERBOSE=1` 时在 stderr 打印解释器与 numpy 版本。
  - `setup_deps.sh`：创建 `.venv`（`--system-site-packages`），缺 numpy 时按 `requirements.txt` 安装；`PIP_NO_INDEX=1` 时跳过在线安装；导入 `backend`/`tests` 自检，并用 `backend.audio_io.ffmpeg_path()` 报告 ffmpeg（缺失只提示，WAV 仍可用）。
  - `start.sh`：`py.sh run.py`；`start-mobile.sh`：`py.sh run.py --lan`；`start-desktop.sh`：`GUITARTAB_PYTHONW` → `GT_PYTHONW` → `.venv/bin/python` → `python3` → `python`，缺失则回落 `py.sh desktop.py`。
- **ffmpeg**：POSIX 下 `audio_io.ffmpeg_path()` 已走 `GUITARTAB_FFMPEG`/`FFMPEG`/PATH 等同一套发现逻辑；提示中给出 `brew`/`apt` 安装建议。

### B.2 Web / 安卓前端环境探测

- `detectEnvironment()` 汇总：`protocol`、`hostname`、`isSecureContext`、`navigator.onLine`、`OFFLINE_MODE`、麦克风 API 与 `MediaRecorder` 支持、`indexedDB` 可用性、是否本机（`127.0.0.1`/`localhost`/`::1`）。
- `#env-line` 显示：运行方式（在线后端 / 离线引擎）、Python 与 numpy 版本（在线取 `/api/health` 的 `python`/`numpy`；离线显示 `pyodide 0.28.2 + numpy 2.2.5`）、来源类型（本机 / 局域网 / 离线包）、安全上下文与录音能力（不可用时说明原因：非安全上下文、无麦克风 API、缺 MediaRecorder）。
- 录音约束首次 `{channelCount:1, echoCancellation:false, noiseSuppression:false, autoGainControl:false}` 失败（如 `OverconstrainedError`）时改为默认约束重试；IndexedDB 不可用时历史区隐藏/空态且不影响分析；`online`/`offline`/`visibilitychange` 触发环境与健康状态刷新。
- `/api/health` 新增 `platform` 字段（对象 `{system, release, machine}`，来自 `platform.system()/release()/machine()`），其余键集合不变。

### B.3 桌面版

- 底部提示显示 `platform.system()`、Python 版本与 numpy/ffmpeg 状态。
- 试听：Windows `winsound`；macOS `afplay`；Linux 依次 `paplay`/`aplay`/`ffplay`；均不可用时弹窗提示改用网页版。
- 效果器标签页显示置信度、逐项依据、建议效果链与风险提示；旧版结果缺 `details`/`chain` 时仍正常显示。

### B.4 测试

- `tests/test_portability.py` 追加 POSIX 脚本 token 与无硬编码用户目录检查；全量回归命令不变，298 项通过。

---

## C. v1.3.0 模式切换与 PDF 导出补充（2026-12-19）

### C.1 运行环境与依赖

- PDF 生成不新增任何运行期第三方依赖：`backend/pdf_export.py` 只用 Python 标准库（`zlib`/`base64`/`hashlib`/`datetime`/`re`）；`backend/pdf_font.py` 内嵌字体（解压后 2,132,704 字节）。
- 本机验收环境：Windows 11、Python 3.12.14、numpy 2.3.5；浏览器模式与截图使用本机 Chrome（1280×800）和 Headless Chrome（390×800）。
- 维护期重建字体子集才需要 fontTools（不随项目分发）；步骤见 `docs/PDF_EXPORT.md`。

### C.2 各端 PDF 路径

- **Web（在线）**：`POST /api/export/pdf` → 服务端 `build_pdf()` 生成 → 前端 Blob 下载；请求体上限 16 MB。
- **Web（离线 Pyodide / 安卓）**：`window.GTSOffline.exportPdf(kind, result, filename)` 动态加载 `pdf_export.py` 与 `pdf_font.py`（`PDF_MODULES`），返回 `{filename, base64, bytes}`；安卓通过 `LocalBridge.saveBase64()` 写「下载/GuitarTab」。
- **桌面版**：`export_tab_pdf()` / `export_effects_pdf()` → `backend.pdf_export.build_pdf()` → `asksaveasfilename` 写文件。
- 文件头与字体：A4 纵向；PDF 标题与界面一致；PDF 中文字体为内嵌 Noto Sans SC 子集（SIL OFL 1.1，见 `THIRD_PARTY_NOTICES.md`）。

### C.3 测试

- 全量回归：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_*.py"`，315 项通过；新增 `tests/test_pdf.py` 9 项、`tests/test_api.py` PDF 导出 5 项，桌面/UI/前端契约各扩展 1 项。
- 离线实测（Chromium + `?offline=1`，Pyodide 0.28.2）：`window.GTSOffline.exportPdf` 动态加载 `pdf_export.py`/`pdf_font.py` 成功，TAB 与效果器两类 PDF 各约 1.1 秒生成，中文、TAB 弦线、表格与分页渲染正常。
