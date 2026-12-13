# GuitarTab Studio v1 独立代码与体验评审（t9）

| 项目 | 内容 |
|---|---|
| 评审对象 | **t7 中文单页界面**（最终用户可见实现）；按合同同时审计后端 API、安全、健壮性、DSP/TAB 与测试覆盖 |
| 评审人 | reviewer（AgentTeams，独立评审，不修改产品代码） |
| 评审时间 | 2026-12-11 20:00–20:56（Asia/Shanghai） |
| 代码树状态 | t12（后端损坏上传修复）之后：`backend/app.py` 25,061 B / SHA-256 `2F03C6B0…`；前端 t7 字节未变 |
| 评审结论 | **needs_revision**（0 blocker / 0 high / 4 medium / 11 low） |
| 后续门禁 | captain 已建 **t13 最终复验**；t8 的 PASS 产出于 t12 之前、未绑定 t12 后的稳定字节，故本报告不代替最终签核。t10 修复 + t13 在稳定字节上复验通过后，才可宣称 v1 完成 |

> 本报告只写 `guitar-tab/REVIEW.md`，未修改任何产品代码。工作区 `git status` 仅显示 `?? .agent-teams/`、`?? guitar-tab/`（整个工程未跟踪，无法用 `git diff` 取证），因此额外用产品文件 SHA-256 清单前后比对（见 §1.3、附录 A）。

---

## 0. 结论摘要

**可以确认的：** 主流程可用且完成度较高。真实 8772 服务上「载入示例 → 31 音符/4 小节 → 切 Drop D + 变调夹 2 + 1/8 + BPM 100 → 重分析 → 播放/暂停/拖动高亮 → TXT/JSON 导出」全链路通过；全量 221 tests 12.19 s 全绿；30 s 合成旋律 API 约 1.0 s（t8 实测 999 ms，远低于 15 s）；benchmark clean/noisy F1=1.0000；静态路径穿越、shell 注入、临时目录清理、413 早拒、keep-alive 第二请求等安全/健壮性检查均通过；中文错误提示与 400/405/413/415/500 状态码契约基本正确。

**必须修复（medium，4 条）：**

1. **F1 空格键全局劫持交互控件**：有分析结果时，焦点在按钮/拖放区上按空格会取消按钮/拖放区原生激活并转而播放/暂停；拖放区甚至会「打开文件选择 + 播放/暂停」双动作。实测 `defaultPrevented=true`、按钮 click 0 次、音频开始播放。
2. **F2 失败上传后统计卡残留旧值**：损坏 wav 上传后空态/错误条出现，但「音符 31 / 小节 4 / 时长 8.00 s / BPM 120 / Drop D / 2 品」仍是上一次结果，UI 自相矛盾。
3. **F3 超长文件名被截断丢扩展名**：`_clean_filename` 先 `name[:120]` 再校验后缀；121/300 字符的合法 `.wav` 被 400「无法解码音频文件」拒绝，普通用户无法理解。
4. **F4 v1 交付完整性**：`README.md`、`assets/demo_riff.wav`、`tests/test_frontend_contract.py` 缺失（SPEC §9.1/§14 明确要求；t10 计划内，但当前树不能签核 v1）。

**低优先级（low，11 条）：** 隐藏 file input 无可访问名、drop-zone/seek 无 focus-visible、`--faint` 文字对比度 3.14–3.43:1、PATCH 返回 501 HTML 英文、JSON 导出文件名去扩展名与 §6.7 字面不符、示例再生成指引写到 `assets/` 但页面读 `frontend/`、播放用 `<audio>` 而非 SPEC 字面的 Web Audio API、`window.GTS` 调试接口未文档化、SPEC `fallback_reason` 示例与 §10.2 矛盾、benchmark `--json` 布尔开关与 t8 命令不一致、音符表缺 caption。详见 §7。

**未发现 blocker/high：** 没有远程代码执行、路径穿越、命令注入、越权读写、数据损坏或主流程不可用的问题。needs_revision 的原因是上述 medium 缺陷与交付缺口，不是安全阻断。

---

## 1. 验证方法与实测证据

### 1.1 复跑命令（全部可复跑）

| # | 命令 | 结果 |
|---|---|---|
| 1 | `guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v` | **Ran 221 tests in 12.191s, OK**，exit 0，wall 13.13 s；日志 `browser-screenshots/review-t9/unittest-full.log` |
| 2 | `guitar-tab\py.cmd -m backend.benchmark --out browser-screenshots/review-t9/bench --seed 2026 --seconds 30 --clips 2 --noisy-snr 10 --json` | clean/noisy 各 2 clip：**F1=1.0000、pitch=1.0000、151/151 匹配**，elapsed 3,173 ms；`bench/report.json`、`bench/stdout.json` |
| 3 | `guitar-tab\py.cmd run.py --port 8772 --no-browser` | 服务启动，`/api/health` 200；pid 见 `review-t9/server.pid`；评审后已停止（见 §1.3） |
| 4 | API 参数/错误矩阵（`%TEMP%\gts_review_api_matrix.py`，副本在 `review-t9/`） | 200/400/405/413/415 共 60+ 用例，见 §2、§3 |
| 5 | 原始 socket 探测（`gts_review_socket_probe.py`，副本在 `review-t9/`） | keep-alive、413 早拒、无 Content-Length、PATCH、shutdown 空闲连接，见 §3.2 |
| 6 | 浏览器流程（browser_*，8772） | 见 §1.2，截图 `review-t9/01…06` |

> t8 的 12×30 s 全量 benchmark（clean/noisy 均 1.0000，902/902）与 30 s API 999 ms 见 `guitar-tab/VERIFICATION.md`；本报告只独立复跑 2 clip 抽查 + demo API，未重复 12 clip。

### 1.2 浏览器流程（端口 8772，真实 HTTP，非 mock）

服务以 `run.py --port 8772 --no-browser` 启动，health 轮询通过后用 browser_* 操作：

1. 打开 `http://127.0.0.1:8772/`，空态首页：播放/导出/复制禁用，示例 TAB 可见，无外链。截图 `01-demo-result-8772.png` 为载入示例后的全页。
2. 点击「载入示例」→ `POST /api/transcribe?filename=demo_riff.wav&tuning=standard&capo=0&quantize=16&engine=auto` → 200：**31 notes / 4 measures / 8.00 s / 120.0 BPM（自动）/ numpy / 服务端 0.26–0.58 s**；六线 TAB 恰 6 行、指板 6 个数字位置、音符表 31 行。
3. 切「Drop D + 变调夹 2 + 1/8 + BPM 100」→ 自动重分析 200：`tempo_source=user`、31 notes、TAB/指板随调弦变化（Drop D 下 D 弦开放音为 `0`、同音高改到 4 弦 0 品）；服务端 0.25 s。截图 `02-params-dropd-capo2.png`。
4. 播放高亮：`seekTo(3.61)` 暂停态下 `activeIndex=13`，同时命中 **1 行音符表 `.is-active` + 1 个 `#fretboard .is-active` 指板标记 + 1 个 `.tab-cell.is-active` TAB 格**；播放中 3.41 s 亦为 `activeIndex=13`、三类高亮各 1。截图 `03b-paused-highlight-notes.png`。
5. 错误/异常：损坏 14 B `.wav` 上传 → 400 中文错误条「无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg」、空态、播放/导出禁用（截图 `04-corrupt-upload-error.png` / `06-corrupt-stale-stats.png`）；65 MB 伪 Blob 被前端本地拒绝「文件过大：上限 64 MB（当前 65.0 MB）…」且不发请求。
6. 响应式：768 宽 iframe `docScrollWidth=768=clientWidth`、单列 744 px；480 宽 `480/480`、单列 456 px；无横向溢出。桌面 1280 正常（截图 `01/02` 全页 1280）。
7. 导出：`GTS.exportTexts()` 得到 TXT **844 B / 18 行 / CRLF / 末尾 CRLF**，头部字段与 SPEC §6.7 逐字一致（文件名、时长、采样率、速度（自动/手动）、调弦中文标签、变调夹、量化、音符数、导出时间）；JSON 顶层 `ok/meta/notes/tab`，meta 15 键、notes 31、positions 31、measures 4、`tab.ascii` 6 个字符串；Blob 下载文件名带时间戳（见 F9 的扩展名说明）。

### 1.3 未改产品代码的取证

- `git status --porcelain`（workspace 根）：仅 `?? .agent-teams/`、`?? guitar-tab/`。工程整体未被 git 跟踪，**无法**用 `git diff` 证明；这是仓库初始化方式导致的限制，不是评审遗漏。
- 评审前后对 28 个产品文件（backend/*.py、frontend/*、tests/*.py、run.py、start.cmd、py.cmd、setup_deps.cmd、requirements.txt、SPEC.md、VERIFICATION.md）做 SHA-256 清单：`browser-screenshots/review-t9/product-sha256.txt`。评审结束时复算，28/28 哈希与字节数完全一致（见附录 A）。
- 评审期间唯一写入：`guitar-tab/REVIEW.md` 与 `browser-screenshots/review-t9/` 证据（截图、日志、探测脚本副本、benchmark 输出）。未编辑 backend/frontend/tests/run.py/start.cmd。
- 8772 服务、临时目录、%TEMP% 探测脚本在收尾后处理；产品 `%TEMP%\guitartab-*` 已确认无残留。

---

## 2. SPEC 逐项符合度

图例：✅ 符合；⚠️ 偏差（可用但有差距）；❌ 缺失；➖ 文档/契约问题（不是代码错误）。

### 2.1 HTTP / API 契约（SPEC §6.1–§6.6、§2）

| 检查项 | 证据（本次实测） | 结论 |
|---|---|---|
| `POST /api/transcribe` 200 顶层结构 | `ok=true`、`meta`、`notes`、`tab`；无多余顶层键 | ✅ |
| `meta` 15 键与类型 | filename/duration/sr/samples/tempo_bpm/tempo_source/tuning/tuning_label/capo/quantize/note_count/onset_count/warnings/elapsed_ms/engine；demo 实测 15 键顺序与 SPEC §4.5 一致 | ✅ |
| `notes` 5 键、升序、不重叠 | 31/31：start/duration/midi/velocity/confidence；start 严格升序且不重叠；velocity int 1–127 | ✅ |
| `tab.positions` 6 键、可演奏性 | 31 位置；`pos.midi = open[string-1] + capo + fret` 全量人工校验为真；fret 0–7、string 1–6、midi 一致 | ✅ |
| `tab.ascii` 恰 6 行 | 所有调用均 6 行字符串；行首弦名 e/B/G/D/A/E；空输入 6 行空谱 | ✅ |
| `tab.measures` 与 ASCII 同步 | 4 个 measure、每个 `ascii` 6 行；`bpm=30` 时 1 小节、`bpm=300` 时 10 小节；quantize 4/8/16/32 行长 54/102/198/390 | ✅ |
| 量化规则 | quantize=0/4/8/16/32 均 200；quantize=0 时 meta/tab 保留 0 但渲染按 16（与 SPEC「量化只影响 TAB 列，不改变 meta 量化值」一致）；非法 5 → 400 | ✅ |
| 调弦/变调夹 | standard/drop_d/eb_standard/d_standard 均 200；capo 0/12 边界 200；-1/13/abc → 400 中文 | ✅ |
| BPM | 30/100/300 均 200；0/301/abc → 400「速度 bpm 必须为 30–300 之间的数字」；留空 auto 检测 | ✅ |
| 错误码与中文提示 | 400 EMPTY_BODY/INVALID_PARAM/INVALID_AUDIO、405 METHOD_NOT_ALLOWED、413 PAYLOAD_TOO_LARGE、415 UNSUPPORTED_MEDIA_TYPE、500 INTERNAL_ERROR 全为 JSON `{ok:false,error:{code,message}}`；错误信息无服务器路径/堆栈 | ✅（PATCH 例外见 2.6） |
| `GET /api/health` | 200、11 键；python 3.12.14 / numpy 2.3.5 / ffmpeg 9.0.2 / ffmpeg_ok=true；并发 5 全 200 | ✅ |
| 静态资源 `/static/<file>` | `app.js` 200 `text/javascript; charset=utf-8`、`max-age=3600`、nosniff；`../`、`%2e%2e`、`..%5c`、目录均 404 JSON；索引 `/` 200 `text/html; charset=utf-8`、no-store | ✅ |
| 支持格式 | wav、mp3 经 API 实测 200；flac/m4a/ogg 由 ffmpeg 9.0.2 编解码勘察（t1 ENV）+ 扩展名白名单覆盖，本次未逐格式走 API 端到端 | ✅（部分实测；已列覆盖缺口） |
| 64 MB 限制 | 服务端按 `Content-Length` 在读取 body 前 413（0 ms、Connection: close）；客户端 65 MB 本地拒绝且不发请求；边界 64 MB 接受、64 MB+1 拒绝（socket 探针） | ✅ |
| 30 s 性能 | t8 实测 `elapsed_ms=999`（wall 1.106 s）；本次 demo 0.26–0.58 s；远低于 15 s | ✅ |
| 空/静音/纯噪声 | 0 B → 400；静音 1 s、噪声 1 s → 200、notes=0、warning「未检测到音符，TAB 为空谱」；1 ms/5 ms 合法 wav → 400 INVALID_AUDIO（文案即 SPEC 规定，不区分过短） | ✅ |
| 引擎 | 默认 auto；无 basic_pitch 时 engine.name=numpy、fallback_reason 中文；engine=numpy/basic_pitch 校验与 400 | ✅（文档示例冲突见 2.6） |
| 离线/中文 | 前端无 `http(s)://`/CDN/@import；页面 lang=zh-CN、所有按钮/错误/状态中文；ffmpeg 路径自动探测 | ✅ |

### 2.2 DSP 参数与阈值（SPEC §4.3–§4.5、§8）

| 模块 | 参数/契约（实测代码） | 验证 | 结论 |
|---|---|---|---|
| audio_io | SR=22050、mono、float64、16-bit 临时 WAV、ffmpeg 列表参数带 `-nostdin`、MAX_DURATION_S=600、SUPPORTED_EXTS 5 种 | 19 tests；wav/mp3 往返；损坏/空/静音 | ✅ |
| onset | FRAME=2048、HOP=256、SMOOTH=3、DELTA=0.8、MIN_GAP=0.03；90/120/160 BPM 召回 1.0、误检 0、最大时序误差 15.8 ms | 15 tests + benchmark | ✅ |
| pitch | FRAME=2048、HOP=256、FMIN=65、FMAX=1400、YIN=0.15、MIN_NOTE=0.06、SILENCE_RMS=5e-4、MIN_FRAME_CONFIDENCE=0.5、tonality<0.08 判噪、八度纠错 1.30×、能量谷 0.55、对齐 0.06 s | 23 tests；82.4–1318.5 Hz 中位误差 ≤7.7 音分、八度错误率 0；benchmark pitch=100% | ✅ |
| tab DP | MAX_FRET=24、CAPO_MAX=12、QUANTIZE 0/4/8/16/32、BPM 30–300、4/4、成本 1.0/0.5/0.01/0.6/1.0、4 passes、MAX_MEASURES=10000 | 71 tests；golden 八音逐字符；确定性重复请求 | ✅ |
| transcribe | 引擎选择 auto/numpy/basic_pitch；空结果 warning；15 键 meta；elapsed_ms 服务端计时 | 20 tests；200/400 错误注入 | ✅ |
| benchmark | clean F1≥0.90、pitch≥0.95、noisy F1≥0.75、30 s<15 s；seed 2026 本次 2 clip 全 1.0；t8 12 clip 全 1.0 | 22 tests + 本次复跑 | ✅ |

### 2.3 TAB 渲染与可演奏性（SPEC §7.2–§7.4）

| 检查项 | 证据 | 结论 |
|---|---|---|
| 四套调弦 + capo 0–12 | 四种 tuning 全 200；capo 0/12；Drop D+capo2 的 TAB/指板正确变化 | ✅ |
| 0–24 品候选与越界跳过 | 越界音跳过并给中文 warning（`tab_warnings`）；空输入 6 行空谱 | ✅ |
| DP 可演奏性 | 逐音位置 midi 公式全量校验；指法成本/重复位置偏好由 71 tests 固定 | ✅ |
| ASCII 格式 | 6 行、弦名、`|` 小节线、数字右对齐、CELL_WIDTH=3、不补齐行尾（eb_standard 行长 199 的实验符合 SPEC） | ✅ |
| 确定性 | 相同输入重复请求 notes/tab 一致（t6 确定性测试；本次 demo 两次请求 31/31 同结果） | ✅ |
| 警告 | 无音符、全部不可演奏、部分跳过三类中文 warning 存在 | ✅ |

### 2.4 前端功能与状态（SPEC §4.9、§6.7、§9.3）

| 功能 | 实测 | 结论 |
|---|---|---|
| 拖放/点击上传、扩展名校验 | 拖放区 role=button/tabindex=0；非法扩展名中文错误；65 MB 本地拒绝 | ✅（空格键问题见 F1） |
| 载入示例 | `/static/demo.wav` 352,844 B / 8.0 s / 31 音；200 + 自动分析 | ✅（再生成指引问题见 F10） |
| 调弦/变调夹/量化/BPM | 四控件可用；变更 340 ms 防抖自动重分析；旧结果保留到新结果返回 | ✅ |
| 分析状态/进度 | 4 步状态（解码/起音/音高/TAB）、服务端耗时、引擎/采样率/样本数/调弦/量化 meta 行；失败时步骤变红 | ✅ |
| 波形/播放/高亮 | 波形 peaks + 播放头；`<audio>` 播放；当前音符表行、TAB 格、指板标记三类高亮；点击/拖动波形 seek；空格播放（见 F1） | ✅（实现方式见 F11） |
| 导出 TXT/JSON、复制 | TXT 头 10 行 + 6 行 ASCII、CRLF、UTF-8；JSON 完整响应；复制成功 toast；文件名时间戳 | ✅（JSON 扩展名见 F9） |
| 错误/空态/旧结果 | 错误条 role=alert、中文；空态引导；新文件失败时旧结果被清空（但统计卡残留，F2）；参数失败保留旧结果 | ⚠️ F2 |
| 响应式 | 1280 双栏、768 单栏、480 单栏；无横向溢出；TAB 自身可横向滚动 | ✅ |
| 离线 | 无 CDN/外链/构建步骤；字体使用系统字体 | ✅ |
| 中文界面 | 所有可见文案中文（含 aria-label），数字/单位符合中文习惯 | ✅ |

### 2.5 交付物与文档（SPEC §9.1、§14）

| 交付物 | 状态 | 证据 |
|---|---|---|
| `frontend/index.html`、`styles.css`、`app.js` | ✅ 存在（11,644 / 18,470 / 54,966 B） | t7 |
| `frontend/demo.wav` | ✅ 存在（352,844 B，8.0 s） | t7 |
| `tests/test_ui_static.py` | ✅ 15 tests 全绿（静态 id/外链/导出模板/响应式） | 本次 221 tests |
| `tests/test_frontend_contract.py` | ❌ 缺失；SPEC §9.1/§14 指定该文件名，实际为 `test_ui_static.py` | F4 |
| `README.md` | ❌ 缺失；`SPEC.md:107`（目录树）与 `SPEC.md:841`（§14 DoD）要求中文安装/启动/使用/限制 | F4 |
| `assets/demo_riff.wav` | ❌ 目录为空；`benchmark --demo` 会生成到 `assets/`，但前端读取 `frontend/demo.wav` | F4/F10 |
| `start.cmd` 一键启动 | ✅ 冻结 4 行、CRLF/ASCII；双击/命令行启动、端口占用提示、Ctrl+C 释放端口（t8 + 本次 run.py 验证） | ✅ |
| 回归记录 | ✅ `VERIFICATION.md`（t8，26,763 B）与 `artifacts/verification/` 8 图 | ✅ |

### 2.6 文档/契约一致性（跨模块，供 t10）

| 问题 | 位置 | 结论 |
|---|---|---|
| §6.6 示例 `engine.fallback_reason: null` 与 §10.2「auto 回退时写中文原因」矛盾；实现按 §10.2 返回中文「未安装 basic-pitch，已回退 numpy 主路径」 | `SPEC.md:482` vs `SPEC.md:784`；`backend/transcribe.py` 引擎解析 | ➖ F13 |
| SPEC §4.7 `--json` 是布尔开关；t8 合同/命令写成 `--json <path>`，原样执行 exit 2，t8 用 stdout 重定向绕过 | `SPEC.md:329`、`691`；`backend/benchmark.py:787`；`VERIFICATION.md §4.5` | ➖ F14 |
| §6.7 TXT 明确「原文件名去扩展名」，JSON 只写「<原文件名>」，实现两者都去扩展名 | `SPEC.md:550`、`572`；`frontend/app.js:987-990`、`1017-1025` | ➖ F9（低） |
| §4.9 字面要求用 Web Audio API 播放；实现用 `<audio>` 元素（AudioContext 仅用于解波形） | `SPEC.md:345`；`frontend/index.html:131`、`app.js:934-949` | ➖ F11（低） |
| §6.2「其他 `/api/*` 返回 404/405 JSON」；`PATCH` 走 BaseHTTPRequestHandler 默认 501 HTML 英文 | `SPEC.md:403`；`backend/app.py:366-381` | ⚠️ F8（低） |

---

## 3. 安全审计

### 3.1 上传与输入

| 检查 | 结论 | 证据 |
|---|---|---|
| 上传大小限制（服务端） | ✅ 通过 | `Content-Length > 64 MB` 在读取 body 前 413；64 MB 接受、64 MB+1 拒绝；无 CL → 400；不读超大 body |
| 上传大小限制（客户端） | ✅ 通过 | 65 MB 伪 Blob 本地拒绝，不发请求；file.size 上限 64 MB |
| 类型/扩展名校验 | ✅ 通过（除 F3 长名） | 5 种扩展名白名单 + ffmpeg 解码验证；text/plain、application/json → 415；伪装 `.wav` 的文本 → 400 |
| MIME/Content-Type 校验 | ✅ 通过 | `text/*` 与 rejected 类型 415；multipart 接受（浏览器/curl 实测） |
| 文件名注入 | ✅ 通过 | `_clean_filename` 取 basename、去控制字符；`..\..\evil.wav` → `evil.wav`；`C:\Windows\win.ini.wav` → `win.ini.wav`；文件名只进 meta，不拼路径/命令 |
| 超长文件名 | ⚠️ F3 | 121/300 字符合法 wav 被截断丢后缀 → 400 |
| 空文件/缺失 filename | ✅ 通过 | 0 B → 400 EMPTY_BODY；无 filename → 400 MISSING_FILENAME |

### 3.2 命令执行与 shell 注入

| 检查 | 结论 | 证据 |
|---|---|---|
| ffmpeg 参数 | ✅ 通过 | `subprocess.run(list, shell=False)`，参数为列表；`-nostdin -hide_banner -loglevel error -y -i <temp> -ac 1 -ar 22050 -sample_fmt s16 <temp>`；用户输入不进命令 |
| ffmpeg 发现 | ✅ 通过 | 候选 `%LOCALAPPDATA%\Python\bin\ffmpeg.exe`/PATH；不存在时中文 500，不执行任意路径 |
| 文件路径 | ✅ 通过 | `tempfile.mkdtemp(prefix="guitartab-")` + 固定 `upload` + 白名单后缀；原始文件名从不参与路径 |
| 临时文件清理 | ✅ 通过 | `finally` 中 `shutil.rmtree`；解码失败/成功、413/415 早拒后 `%TEMP%` 无 `guitartab-*` 残留（本次与 t8 均验证） |
| 并发/keep-alive | ✅ 通过 | 4 并发上传全 200；同一连接 health 两次 200；t12 后损坏 wav 400 不再挂起、keep-alive 第二请求正常 |

### 3.3 静态服务与 HTTP

| 检查 | 结论 | 证据 |
|---|---|---|
| 路径穿越 | ✅ 通过 | `/static/../backend/app.py`、`%2e%2e`、`..%5c`、`/static/` 全 404 JSON；文件名正则 `[A-Za-z0-9._-]+` + `resolve()` 边界检查 |
| 目录/隐藏文件 | ✅ 通过 | 目录与不存在的静态资源 404；不列目录 |
| 绑定地址 | ✅ 通过 | 默认 `127.0.0.1`，未监听 `0.0.0.0`；本地工具定位正确 |
| 响应头 | ✅ 通过 | `Server: GuitarTabStudio/1.0.0`（无 Python 版本）、`X-Content-Type-Options: nosniff`、错误/首页 `Cache-Control: no-store` |
| 错误信息泄露 | ✅ 通过 | 客户端只收到中文友好消息与 code；无 traceback、绝对路径、ffmpeg stderr 原文 |
| 方法处理 | ⚠️ F8（低） | PUT/DELETE → 405 JSON；PATCH → 501 HTML 英文（默认 handler） |
| 断开/慢连接 | ✅ 可接受 | `BaseHTTPRequestHandler` timeout=120 s；本次未做慢速攻击压测（本地单用户工具，风险低） |
| 认证/CORS | ➖ 不适用 | 仅绑定 loopback、无跨域需求；未开放 CORS，符合离线本机定位 |

### 3.4 依赖与供应链

| 检查 | 结论 |
|---|---|
| 后端依赖 | ✅ 仅 Python 3.12 标准库 + numpy；无 pip 安装、无 scipy/librosa/TensorFlow |
| 前端依赖 | ✅ 无 npm/CDN/构建步骤；无 `http(s)://` 外链 |
| 第三方调用 | ✅ 仅本地 ffmpeg 子进程；无网络请求（除本机 API） |

---

## 4. 健壮性实测（实际行为，不只看代码）

| 输入/场景 | 实测行为 | 结论 |
|---|---|---|
| 0 B wav | 400 EMPTY_BODY「上传内容为空」；无临时目录残留 | ✅ |
| 1 ms / 5 ms 合法 wav | 400 INVALID_AUDIO「无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg」；文案与 SPEC §6.5 一致，但无法区分「过短」 | ✅（UX 观察） |
| 1 s 静音 | 200；notes=0；warning「未检测到音符，TAB 为空谱」；TAB 6 行空谱；前端空态 + 播放禁用 | ✅ |
| 1 s 纯白噪声 | 200；notes=0（pitch conf 低于 0.5）；warning 同上 | ✅ |
| 1 s 220 Hz 正弦 | 200；1 note；TAB/指板可渲染 | ✅ |
| 8 s demo | 200；31 notes；4 measures；0.26–0.58 s | ✅ |
| 损坏 wav（14 B 文本） | 400 中文；t12 后 **71–140 ms 返回**，浏览器 fetch 正常 resolve；无挂起/keep-alive 污染 | ✅（t12 修复有效） |
| 120/121/300 字符文件名 | 120 → 200（meta.filename 完整）；121/300 → 400（后缀被截断） | ⚠️ F3 |
| 中文/括号/空格文件名 | 200；meta.filename 原样「中文 音频（测试）.wav」 | ✅ |
| 路径形态文件名 | `..\..\evil.wav` → meta.filename `evil.wav`；`C:\Windows\win.ini.wav` → `win.ini.wav`；无路径穿越 | ✅ |
| 非法扩展名 `.txt` | 400 INVALID_AUDIO；前端本地也拒绝 | ✅ |
| 无 Content-Length | 400 EMPTY_BODY（不读 body） | ✅ |
| 413 + 未发送 body | 立即 413、`Connection: close`，服务端不阻塞 | ✅ |
| 4 并发上传 | 4×200，wall 596 ms（单请求 556–584 ms），无 500/临时残留 | ✅ |
| keep-alive 第二请求 | 同一连接 GET health 两次均 200（t12 后无空响应） | ✅ |
| PATCH | 501 HTML 英文（契约要求 405 JSON） | ⚠️ F8 |
| 服务器停止时的空闲连接 | `shutdown()+server_close()` 0 ms 返回，服务线程退出；无挂起 | ✅ |
| 600 s 上限 | 代码 MAX_DURATION_S=600、超限应 400；本次未构造 11 分钟文件端到端（覆盖缺口） | ➖ 未实测 |
| 浏览器播放受限/无手势 | 播放按钮触发 `audio.play()`，失败时中文错误；自动播放策略下用户点击后可播 | ✅ |
| 新文件失败后的旧状态 | 结果面板清空、播放/导出禁用；**统计卡残留旧值** | ⚠️ F2 |

---

## 5. 代码质量、确定性与测试覆盖

### 5.1 模块边界与异常传播

- **边界清晰**：`app.py`（HTTP/校验/临时文件）→ `transcribe.py`（编排/引擎）→ `audio_io.py`（解码）→ `onset.py` / `pitch.py`（DSP）→ `tab.py`（DP/ASCII）；依赖单向，无循环；DSP 模块不 import HTTP。
- **异常传播**：业务错误统一 `_RequestError` → 中文 JSON；解码失败 `AudioDecodeError` 映射 400；未捕获异常 500 且不泄漏堆栈；`finally` 清理临时目录；`_fail` 处理未读 body 的 drain 边界（t12 已修）。
- **前端异常**：fetch 失败/超时/abort 均有中文提示；`AbortController` + `requestSeq` 防旧响应覆盖；`audio.play()` rejection 捕获；`URL.revokeObjectURL` 在替换时释放。
- **魔法数字**：后端 DSP/TAB 常量集中在模块顶部（FRAME/HOP/DELTA/MIN_GAP/MAX_FRET/成本等）；前端仍有少量内联常量（防抖 340 ms、health 15 s、debounce 150 ms、时间格式），对 v1 可接受，建议后续收敛到 `CONFIG`。
- **重复逻辑**：`_clean_filename`/后缀校验、导出文件名与 Blob 下载、状态重置分散在 `resetResults`/`renderResult`/`handleFile`；F2 正是重置不完整导致，建议把「结果相关 DOM + state」收敛为一个 `clearResultView()`。
- **确定性**：TAB DP 与 ASCII 渲染确定性由 71 tests + 重复请求验证；DSP 固定 seed 基准可复现；前端渲染顺序稳定。
- **可维护性**：`app.js` 1,428 行单文件，模块内分区注释清晰，但已接近单文件维护上限；后续可拆 `api.js`/`render.js`/`player.js`（非 v1 必须）。

### 5.2 测试覆盖缺口（未覆盖/弱覆盖分支）

| 缺口 | 影响 | 建议 |
|---|---|---|
| `tests/test_frontend_contract.py` 不存在；`test_ui_static.py` 只做静态字符串/DOM id 检查 | 前端行为（空格键、统计重置、导出文件名、错误态）无自动化回归，F1/F2 因此漏网 | t10 交付合同测试；至少加 4 条：空格不劫持按钮、失败上传清统计、导出 TXT 头字段、无外链 |
| 无 JS 单元测试/浏览器 E2E 入库 | 交互回归依赖人工 | 可用现有 browser_* 做 1 条冒烟（载入示例→高亮→导出） |
| API 测试未覆盖 flac/m4a/ogg 端到端 | 仅 codec 勘察，格式回归风险 | 用 ffmpeg 生成 1 s 各格式夹具，参数化 200 |
| 未覆盖 121+ 字符文件名、0 B、1 ms、600 s 上限 | F3 类边界漏检 | 参数化边界测试 |
| 未覆盖 PATCH/TRACE、未知方法 | F8 漏检 | 断言 `/api/*` 未知方法 405 JSON |
| 未覆盖并发上传（仅并发 health） | 线程/临时目录竞争弱覆盖 | 4 并发 POST 断言 200 + 无残留 |
| 未覆盖空闲连接 shutdown、大 body 早拒 | 服务器生命周期弱覆盖 | 已手动验证，建议入测试 |
| 无自动化可访问性检查（axe/键盘流程） | F5/F6/F7/F1 类问题无门禁 | 加 Playwright + axe 或至少键盘 tab 冒烟 |
| benchmark 合同 `--json <path>` 与实现不符 | 命令原样 exit 2（t8 已绕） | 统一 SPEC/任务/README 命令（F14） |

---

## 6. 可访问性、焦点、响应式、状态完整性

### 6.1 做得好的

- `<html lang="zh-CN">`；页面有 h1/h2 层级；卡片标题可读。
- 错误条 `role="alert"`、状态 `role="status" aria-live="polite"`、toast `role="status"`；错误/分析完成会被读屏播报。
- 拖放区 `role="button" tabindex="0" aria-label`；按钮均有可见文字/aria-label；表单控件有 `<label for>` 与 aria-label。
- 音符表 `th scope="col"`；TAB `pre` 有 `aria-label`；指板 `role="img"` 有中文 aria-label。
- 1280/768/480 无横向溢出；TAB 自身可滚动；按钮/控件触控尺寸足够。
- 状态机：busy 时禁止重复上传（除参数变更会 abort 重启）；失败保留旧结果（参数错误场景）或清空（新文件场景）；播放/导出 disabled 与结果状态同步。

### 6.2 问题（详见 findings）

- **F1**：空格键在按钮/拖放区上被 document handler 劫持（a11y 严重：键盘无法用空格激活按钮；拖放区双动作）。
- **F5**：隐藏 `<input type=file>` 无 label/aria-label，且是 1 px 可聚焦 tab stop（不可见焦点）。
- **F6**：`.drop-zone` 与 `#seek` 设了 `outline: none` 且无 `:focus-visible` 替代，键盘用户看不到焦点。
- **F7**：`--faint` 文字对比度 3.14–3.43:1（<4.5:1），用于 hint/表头/统计标签/footer。
- **F15**：音符表无 `<caption>`/aria-labelledby，读屏只报「表格」无名称。
- 波形 canvas 是点击/拖动 seek，键盘不可操作；但 `#seek` 滑杆提供等价键盘路径，故不单列 finding，建议在 aria-label 中提示可用滑杆。

### 6.3 状态完整性

- 结果状态：`state.result/activeIndex/tabCells/noteRows/fretCells` 在 `resetResults`/`renderResult` 均有重置；播放结束/暂停保持最后高亮（可接受）。
- **F2** 是唯一明显不一致：空态 + 旧统计并存；原因 `resetResults` 用 kebab-case id 索引 camelCase `els` 对象。
- 请求状态：旧请求 abort、`requestSeq` 丢弃 stale；busy 期间参数变更会重发（旧结果保留），行为符合 SPEC。
- 文件状态：校验失败不清旧结果（合理）；通过校验后立即清结果并设置新文件名；音频 `src` 在新文件元数据加载时替换，旧播放停止。

---

## 7. Findings（按严重度排序）

### 7.1 Medium（4）

#### F1 — 空格键全局劫持按钮/拖放区，键盘交互被破坏

- **文件/行**：`frontend/app.js:1253-1260`（全局 handler）、`frontend/app.js:1175-1179`（drop-zone handler）
- **现状**：document 级 Space handler 只排除 `input, textarea, select, [contenteditable]`，未排除 `button/a/[role=button]`，也未检查 `event.defaultPrevented` / `document.activeElement`。只要有结果，按空格：
  - 焦点在「载入示例」：`preventDefault()` 取消按钮原生激活，转而 `togglePlay()`；实测 `defaultPrevented=true`、按钮 click 0 次、音频从暂停变播放、播放按钮 label 变「❚❚」；
  - 焦点在拖放区：drop-zone handler 先打开文件选择（实测 file input click 1 次），事件冒泡到 document 又 `togglePlay()`（双动作）。
- **影响**：键盘/读屏用户无法用空格激活按钮；拖放区一次按键触发两个动作；与页面提示「空格键播放/暂停（输入框内不拦截）」共同造成误解。鼠标用户不受影响。
- **修复建议**：全局快捷键仅在「焦点不在任何交互元素」时生效（例如 `document.activeElement === document.body` 或 target 不是 `button,a,[role=button],input,select,textarea,[contenteditable],#drop-zone`），并尊重 `event.defaultPrevented`；或改为只在 `#player` 区域注册。drop-zone 的 Space 打开文件选择后应 `stopPropagation()`。
- **验收标准**：载入结果后，焦点依次置于「载入示例 / 重新分析 / 复制 / 导出 TXT / 导出 JSON / 拖放区」按空格——按钮执行自身动作、播放状态不变；拖放区只打开文件选择、不触发播放；焦点在页面空白/播放区按空格仍切换播放。附 1 条自动化回归（静态或 Playwright）。

#### F2 — 失败上传后「分析结果」统计卡残留旧值，空态与旧数据并存

- **文件/行**：`frontend/app.js:527-528`（`resetResults` 的 stats 循环），`frontend/app.js:1385-1390`（els 映射为 camelCase `statNotes` 等），调用点 `frontend/app.js:1075`
- **现状**：`resetResults()` 用 `['stat-notes', …]` 去索引 `els[id]`，而 `els` 的键是 `statNotes/statMeasures/statDuration/statBpm/statTuning/statCapo`，整段循环是 no-op。实测：demo 后上传 14 B 损坏 wav → 400、空态出现、音符表 0 行、TAB 空、播放/导出禁用，但六张统计卡仍显示 **31 / 4 / 8.00 s / 120.0 BPM / Drop D / 2 品**（截图 `06-corrupt-stale-stats.png`）。
- **影响**：用户看到「还没有分析结果」与「31 音符」并存，误以为旧结果仍有效或新结果已部分成功；排障/信任受损。属于状态完整性缺陷。
- **修复建议**：改为显式键名（`els.statNotes` 等）或 `state` 驱动渲染；同时在 `resetResults` 中重置 `engineBadge`、`engineNote`、`warningList`、`metaLine` 与 `state.duration` 相关的 UI；把「清空结果视图」与「清空结果数据」收敛为一个函数，避免遗漏。
- **验收标准**：demo 成功后上传损坏 wav/超长文件名/非法类型，六张统计卡全部 `—`、无旧 meta、空态可见、播放/导出禁用；再成功分析后统计恢复正确；加一条自动化断言（可直接读 `#stat-notes` 等）。

#### F3 — 超长文件名先截断后校验后缀，合法音频被 400 拒绝

- **文件/行**：`backend/app.py:180-192`（`return name[:120]`）、`backend/app.py:486-489`（`suffix = Path(filename).suffix; if suffix not in SUPPORTED_EXTS: 400`）
- **现状**：`_clean_filename` 把整个文件名截到 120 字符；若原文件名 >120 且扩展名在末尾，截断后丢失 `.wav`，随后 400 INVALID_AUDIO。实测 121/300 字符 + `.wav` 的合法音频 → 400「无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg」；120 字符（116+4）→ 200 且 meta.filename 完整。
- **影响**：合法文件被拒绝，错误文案误导（用户会怀疑文件损坏）；长文件名在下载/生成音频中并不罕见。
- **修复建议**：先 `suffix = Path(name).suffix`，再截断 stem 使 `len(stem)+len(suffix) <= 120`，保留后缀；或把上限提高到合理值（如 255）并保持 `Path(name).name`。后缀校验用未截断的 basename。
- **验收标准**：121/300 字符 `.wav` 合法音频 → 200，`meta.filename` ≤120 且以 `.wav` 结尾；121 字符 `.txt` 仍 400；路径形态文件名仍被清洗；加参数化测试。

#### F4 — v1 交付完整性：README、assets/demo_riff.wav、test_frontend_contract.py 缺失（t10 计划内）

- **文件/行**：`SPEC.md:107`（README）、`SPEC.md:136`/`736`/`799`（test_frontend_contract.py）、`SPEC.md:802`（assets/demo_riff.wav）、`SPEC.md:841`（DoD README）；实测 `guitar-tab/README.md` 不存在、`assets/` 为空、`tests/` 只有 `test_ui_static.py`
- **现状**：t7 交付了 `frontend/demo.wav` 与 `test_ui_static.py`（15 tests），但 SPEC 指定的交付物名/路径未落地；`benchmark --demo` 生成 `assets/demo_riff.wav`，前端却读 `frontend/demo.wav`（见 F10），两套 demo 资产并存/缺失。
- **影响**：DoD 第 5 条「中文 README」不满足；新用户无安装/使用/限制说明；合同测试文件名不一致，CI/验收无法按 SPEC 命令定位。t10 已计划，但当前树不能签核 v1。
- **修复建议**：t10 补齐中文 README（安装、`start.cmd`、使用流程、调弦/变调夹/量化说明、限制、故障排查）；生成并提交 `assets/demo_riff.wav`（8 s/22050 Hz/31 音）或让前端 fallback 到它；新增/重命名 `tests/test_frontend_contract.py`（保留现有 15 条静态检查并补 F1/F2 行为断言）；更新 SPEC/README 中 demo 路径。
- **验收标准**：`README.md` 覆盖上述章节；`assets/demo_riff.wav` 存在且能通过专用 `/assets/demo_riff.wav` 路由或前端 fallback 成功加载（不得用 `../` 穿越静态目录）；`py.cmd -m unittest discover ... -p "test_frontend_contract.py"` 全绿；从干净 clone 双击 `start.cmd` 可用。

### 7.2 Low（11）

#### F5 — 隐藏 file input 无可访问名且是可聚焦 tab stop

- **文件/行**：`frontend/index.html:43-44`；`frontend/styles.css:52`
- **问题**：`<input id="file-input" type="file" class="visually-hidden">` 无 `<label>`/`aria-label`；`clip` 隐藏但未 `tabindex="-1"`，键盘 Tab 会停在不可见控件上（读屏可能报「文件选择」无名称）。
- **修复**：加 `aria-label="选择音频文件"`，或 `tabindex="-1"` + `aria-hidden="true"`（拖放区已提供等价入口）；保留拖放区键盘操作。
- **验收**：Tab 序不出现不可见焦点；读屏对拖放区有明确名称。

#### F6 — drop-zone 与 seek 无可见 focus-visible

- **文件/行**：`frontend/styles.css:245-261`（`.drop-zone` 253 `outline:none`，`:focus-visible` 只改边框/背景）、`frontend/styles.css:468-477`（`#seek` `outline:none`，无 focus-visible）
- **问题**：键盘用户看不到当前焦点；拖放区/进度条是主要交互控件。
- **修复**：加 `box-shadow: 0 0 0 3px rgba(45,212,191,.45)` 或 `outline: 2px solid var(--accent)`；`#seek:focus-visible` 同样处理。
- **验收**：仅键盘操作 Tab 到两控件时有清晰焦点环，鼠标点击不出现（focus-visible 语义）。

#### F7 — `--faint` 文字对比度不足 WCAG AA

- **文件/行**：`frontend/styles.css:11`（`--faint:#5c6a7c`）、`391`（`.hint`）、`530-534`（`.note-table th`）、`581`（`.stat-label`）、`779-787`（`.footer`）
- **实测**：对面板 `#151b24` 3.14:1，对页面 `#0f141c` 3.35:1，对 footer `#0c1118` 3.43:1；均低于普通文字 4.5:1。
- **修复**：把 `--faint` 提到约 `#7c8a9c`（对深底 ≥4.5:1），或仅用于装饰性文字并给信息性文字用 `--muted`（5.9:1）。
- **验收**：axe/对比度脚本对上述选择器 ≥4.5:1。

#### F8 — `PATCH /api/transcribe` 返回 501 HTML 英文，违反「其他 /api/* 404/405 JSON」

- **文件/行**：`backend/app.py:366-381`（只有 do_GET/HEAD/POST/PUT/DELETE/OPTIONS，无 do_PATCH）；契约 `SPEC.md:403`
- **实测**：`PATCH /api/transcribe` → 501 `Unsupported method ('PATCH')`，`Content-Type: text/html`。
- **修复**：加 `do_PATCH`/`do_TRACE`（可复用 `_method_not_allowed`）或在 `send_error` 对 `/api/*` 统一 JSON 405；保持 `Allow` 头。
- **验收**：PATCH/TRACE/未知方法 → 405 JSON `{ok:false,error:{code:"METHOD_NOT_ALLOWED"}}`，无 HTML。

#### F9 — JSON 导出文件名去扩展名与 SPEC §6.7 字面不符

- **文件/行**：`frontend/app.js:987-990`（`exportBaseName` 用 `baseName(meta.filename)`）、`1017-1025`；`SPEC.md:572`（`<原文件名>_<时间戳>.json`）
- **现状**：TXT 明确要求去扩展名（实现正确）；JSON 字面写「原文件名」，实现同样去扩展名，得到 `demo_riff_20261211-….json`，而非 `demo_riff.wav_…json`。
- **修复**：明确产品语义——若希望无扩展名（更合理），在 SPEC/README 注明「JSON 同 TXT 使用去扩展名 stem」；若按字面，保留原扩展名。不要留歧义。
- **验收**：文档与导出文件名一致；加导出命名测试（含无扩展名/多点文件名）。

#### F10 — demo 再生成指引写到 `assets/`，页面却读 `frontend/`

- **文件/行**：`frontend/app.js:7`（`DEMO_URL='/static/demo.wav'`）、`1098-1122`（loadDemo 错误文案让运行 `py.cmd -m backend.benchmark --demo`）；`backend/benchmark.py:32-35`、`326-329`、`401`（写 `guitar-tab/assets/demo_riff.wav`）
- **问题**：若 `frontend/demo.wav` 被删除/未随包分发，用户按提示生成的是 `assets/demo_riff.wav`，页面仍 404，指引无法自愈。
- **修复**：统一 demo 资产位置：推荐页面从 `/assets/demo_riff.wav` 读取（新增静态路由或把 assets 映射），或让 `--demo` 同时写 `frontend/demo.wav`；错误文案与实际路径一致。
- **验收**：删除 `frontend/demo.wav` 后按提示生成资产，刷新页面「载入示例」仍成功；README 记录路径。

#### F11 — 播放使用 `<audio>` 元素，非 SPEC 字面的 Web Audio API

- **文件/行**：`frontend/index.html:131`；`frontend/app.js:934-949`（`els.audio.play()/pause()`）；SPEC `SPEC.md:345`
- **现状**：AudioContext 用于 `decodeAudioData` 生成波形 peaks；播放走 `<audio>`。功能/高亮/结束事件均正常，但严格按 SPEC 文本算偏差。
- **修复**：二选一——实现 `AudioBufferSourceNode` 播放（需处理暂停位置/结束事件），或在 SPEC/README 把「Web Audio API」改为「HTMLAudioElement 播放；AudioContext 用于波形解码」，避免契约与实现不一致。
- **验收**：文档/实现一致；播放/暂停/seek/结束/高亮回归通过。

#### F12 — `window.GTS` 调试接口暴露且未文档化

- **文件/行**：`frontend/app.js:1301-1340`
- **问题**：全局暴露 `loadDemo/loadFile/transcribe/setParams/seekTo/snapshot/exportTexts/...`，方便自动化但也扩大了页面脚本可调用的攻击面；README 未说明。
- **修复**：仅在 `?debug=1` 或 `location.hostname === '127.0.0.1'` 时挂载，或在 README「调试」章节文档化；v1 本地工具风险低。
- **验收**：默认页面无 `window.GTS`（或 README 记录）；调试模式可用。

#### F13 — SPEC §6.6 示例 `fallback_reason: null` 与 §10.2 中文原因矛盾

- **文件/行**：`SPEC.md:482`（示例 null）vs `SPEC.md:784`（auto 不可用写中文原因）；实现 `backend/transcribe.py` 返回「未安装 basic-pitch，已回退 numpy 主路径」
- **问题**：文档示例会让前端/验收误判 `null` 为合法；实现遵循 §10.2，但没有文档说明。
- **修复**：t10 更新 §6.6 示例为实际中文原因（或注明示例是 `engine=numpy` 强制模式），并在 API 文档说明 `fallback_reason` 何时为 null。
- **验收**：SPEC 示例与 `engine=auto`（无 basic-pitch）实际 JSON 一致；`engine=numpy` 时可为 null/说明。

#### F14 — SPEC `--json` 布尔开关 vs t8 合同 `--json <path>` 不一致

- **文件/行**：`SPEC.md:329`/`691`；`backend/benchmark.py:787`（`action="store_true"`）；`VERIFICATION.md §4.5`（t8 记录原样 exit 2，改用重定向）
- **问题**：合同命令原样不可执行，t8 已用等价重定向完成指标；但文档/任务/README 若继续写 `--json <path>` 会再次失败。
- **修复**：统一为 `--json`（布尔，stdout + `report.json`）并在 README/t8 记录中改命令；或兼容可选路径参数（`nargs="?"`），同时保持布尔行为。
- **验收**：文档中的 benchmark 命令原样 exit 0 且生成 `report.json`；CI/验收不再需要 workaround。

#### F15 — 音符表缺少 caption/aria-labelledby

- **文件/行**：`frontend/index.html:140-145`
- **问题**：表格有 `th scope="col"`，但无 `<caption>`，读屏只报「表格」；卡片 h2「5 音符」不是表格可访问名。
- **修复**：加 `<caption class="visually-hidden">音符列表（序号、音名、开始、时长、弦/品、MIDI）</caption>` 或 `aria-labelledby` 指向 h2。
- **验收**：读屏进入表格时播报名称；axe 无 table caption 警告。

---

## 8. 修复顺序与门禁建议

1. **t10 先修 F1/F2/F3/F4**（medium；F3 在后端，F4 交付物）。
2. **F8/F9/F10/F13/F14 文档/契约对齐**（low，但影响验收可复跑性）。
3. **F5/F6/F7/F15 可访问性小修**（low，可与 t10 同批）。
4. **F11/F12 明确取舍**（low，文档即可）。
5. **t13 最终复验**：在 t10 完成后的稳定字节上复跑 221+ tests、benchmark 12 clip、8772 浏览器流程、安全探针；本报告不代替 t13。

**v1 签核建议**：F1/F2/F4 必须在 v1 前解决；F3 应修（合法输入被拒）；其余 low 可在 t13 前完成或明确记录为已知限制。

---

## 9. 证据清单

| 路径（相对 workspace） | 内容 |
|---|---|
| `guitar-tab/REVIEW.md` | 本报告 |
| `browser-screenshots/review-t9/01-demo-result-8772.png` | 8772 载入示例全页（31 音/4 小节/8.00s/120BPM） |
| `browser-screenshots/review-t9/02-params-dropd-capo2.png` | Drop D + capo2 + 1/8 + BPM100 重分析（手动速度） |
| `browser-screenshots/review-t9/03-playback-highlight.png` | 播放结束态（旧截图，仅作流程参考） |
| `browser-screenshots/review-t9/03b-paused-highlight-notes.png` | seek 3.61s 暂停态：音符行/TAB 格/指板标记三类高亮 |
| `browser-screenshots/review-t9/04-corrupt-upload-error.png` | 损坏 wav 400 错误条 + 空态 |
| `browser-screenshots/review-t9/05-stale-stats-after-error.png` | 65MB 本地拒绝后统计卡残留（旧值） |
| `browser-screenshots/review-t9/06-corrupt-stale-stats.png` | 损坏 wav 后空态 + 统计卡 31/4/8.00s/120BPM/Drop D/2（F2 证据） |
| `browser-screenshots/review-t9/unittest-full.log` | 221 tests 12.191s OK 完整日志 |
| `browser-screenshots/review-t9/bench/` | 2 clip clean/noisy benchmark、report.json/stdout.json |
| `browser-screenshots/review-t9/server.out.log` | 8772 服务请求日志（方法/路径/状态/耗时） |
| `browser-screenshots/review-t9/gts_review_probe.py` 等 | API/异常探测脚本与输出（可复跑） |
| `browser-screenshots/review-t9/product-sha256.txt` | 28 个产品文件 SHA-256/字节数清单（评审前后一致） |
| `guitar-tab/VERIFICATION.md` | t8 独立验收报告（12 clip、30s API 999ms、E2E 8 图） |

复跑命令：

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v
guitar-tab\py.cmd -m backend.benchmark --out browser-screenshots/review-t9/bench --seed 2026 --seconds 30 --clips 2 --noisy-snr 10 --json
guitar-tab\py.cmd run.py --port 8772 --no-browser
```

---

## 附录 A：关键产品文件哈希（完整 28 项见 `product-sha256.txt`）

| 文件 | 字节 | SHA-256（前 16） |
|---|---|---|
| `backend/app.py` | 25,061 | `2F03C6B04DD0D1A9…` |
| `backend/transcribe.py` | — | 清单内 |
| `frontend/index.html` | 11,644 | `39A673430B64C38D…` |
| `frontend/styles.css` | 18,470 | `2A52C430512AEFC6…` |
| `frontend/app.js` | 54,966 | `FFF53D504E4B9D79…` |
| `frontend/demo.wav` | 352,844 | `1A315BBDD24FA597…` |
| `tests/test_ui_static.py` | 10,390 | `1A062316ED972636…` |
| `SPEC.md` | 55,130 | `B23BAD0C591C6564…` |
| `VERIFICATION.md` | 26,763 | `88C18CE2C59BFA03…` |

评审结束复算：28/28 哈希与字节数不变；`git status --porcelain` 仍仅 `?? .agent-teams/`、`?? guitar-tab/`。因此本评审未改产品代码，REVIEW.md 为唯一产品目录新增文件。

---

**最终 verdict：needs_revision**（原因：F1/F2/F3/F4；无 blocker/high；t13 最终复验待 t10 完成后执行）。

---

## 10. 第 2 轮评审（t15，针对 t14 修复）

### 10.1 范围、基线与方法

- **评审对象**：t14 repair（`backend/app.py`、`frontend/app.js`、`frontend/index.html`、`frontend/styles.css`），重点复验 F1/F2/F3；同时确认 t12 keep-alive 修复与全量 221 tests 未回退。
- **边界**：按 captain 指示，F1/F2/F3 以 §7.1 验收标准为唯一阻塞判定；F4/F10–F14 属 t10 范围，不作为本轮 needs_revision 依据；缺少新增 `test_frontend_contract.py` 不作为失败理由，自动固化移交 t10。
- **方法**：① 代码检查（t14 当前字节）；② 真实 HTTP 探针（8772 服务，py.cmd 启动）；③ 浏览器 E2E（Chrome，1280×800，8772；真实上传损坏 wav/65 MB 文件、键盘事件、重载示例、导出、响应式 iframe 测量）；④ 全量 unittest 与 t12 定向回归。
- **post-t14 产品哈希（本轮复算，未改产品代码）**：
  - `backend/app.py` 27,727 B `1A23EA7A1B6E26F95EB090065A331A82CCF62500B467F43F48529229323F68BE`
  - `frontend/app.js` 56,497 B `CEEC5C41A2B18E8A15C71755248A1DC24B8AE1A1AEAF5CE94E3FEB09A63A3851`
  - `frontend/index.html` 11,831 B `0E12EB5491DFE4DBCCA21B0C723B24EA2D1F7D6338E50D6C17FBDA184D5AD4ED`
  - `frontend/styles.css` 18,851 B `90252298697643A22DA31606572DA9A48B8A1A4C4EB8254474C9A720485783BB`
  - `tests/test_api.py` 38,355 B `ED758FBC00553D63605CF085A0CE9C3352414CF2428C98ACB5924DC0D32F7C34`；`tests/test_ui_static.py` 10,390 B `1A062316ED972636429999A7413C91B00B2538611F307AF24F02F9491AA6A40F`
- **t13 说明**：t13 仍是在 t10 集成完成后的稳定字节上执行的最终复验；本轮 t15 只对 t14 修复字节负责，不替代 t13。

### 10.2 F1/F2/F3 验收对照

| Finding | 判定 | 验收证据（本轮实测） |
|---|---|---|
| F1 空格键全局劫持 | **PASS** | 见下 10.2.1；源码 `frontend/app.js:361-368, 1191-1207, 1280-1288` |
| F2 失败上传统计残留 | **PASS** | 见下 10.2.2；源码 `frontend/app.js:519-557, 1076-1096` |
| F3 超长文件名先截断后校验 | **PASS** | 见下 10.2.3；源码 `backend/app.py:186-221` |

#### 10.2.1 F1 — 空格键行为

- 源码确认：全局 handler 新增 `SPACE_GUARD_SELECTOR`（`button, a, [role="button"], input, select, textarea, [contenteditable="true"], #drop-zone`）、`isInteractiveTarget()`、`event.defaultPrevented` 检查；drop-zone keydown 打开文件选择后 `stopPropagation()`，drop-zone click 对 `fileInput` 自身事件直接 return，避免二次打开。
- 浏览器实测（demo 结果态，合成 `KeyboardEvent('keydown',{key:' ',code:'Space'})` 派发到聚焦元素）：
  - 焦点 `#btn-sample / #btn-transcribe / #btn-copy / #btn-export-txt / #btn-export-json / #btn-play`：`defaultPrevented=false`，click 计数 0（合成事件不产生原生 click，属预期），播放状态 false —— 全局播放不再抢按钮空格，按钮原生激活保留。
  - 焦点 `#drop-zone`：`defaultPrevented=true`，`#file-input` click 计数 **1**，播放状态 **false** —— 只打开文件选择，不再同时播放。
  - 焦点 `#bpm`：`defaultPrevented=false`，值未变化 —— 表单控件空格不被拦截。
  - 焦点 `body` / `#time-now`（非交互）：`defaultPrevented=true`，播放由暂停变播放 —— 页面空白/播放区空格快捷键仍可用。
- 结论：符合 §7.1 验收。备注：未能用 Playwright 真实键盘（本会话浏览器工具无 press API），采用“真实聚焦 + 合成 keydown + 源码 guard”组合；新增自动化回归仍待 t10 的 `test_frontend_contract.py`。

#### 10.2.2 F2 — 失败上传后的空态与统计

- 真实浏览器上传 14 B 损坏 `review-bad.wav`（经 `#file-input` change → `handleFile` → 真实 `POST /api/transcribe`）：服务端 400「无法解码音频文件」，耗时约 108 ms；UI 六张统计卡全部 `—`，音符表 **0** 行，TAB 文本长度 **0**，导出/复制按钮 **disabled**，`state.result=null`，空态与错误条可见；截图 `browser-screenshots/review-t15/01-f2-empty-after-invalid-upload.png` 记录了同一空态（65 MB 客户端拒绝分支），损坏 wav 分支另见 t14 的 `t14-f2-failed-upload-empty.png`。
- 本地 65 MB 文件：客户端在约 422 ms 内拒绝「文件过大：上限 64 MB」，统计卡仍全 `—`、音符表 0 行，未进入上传等待。
- 再次 `GTS.loadDemo()`：统计恢复 `31 / 4 / 8.00 s / 120.0 BPM / 标准调弦 / 0 品`，音符 31 行，TAB 6 行，导出恢复可用 —— 覆盖“失败后再次成功分析”的验收分支。
- 结论：符合 §7.1 验收；截图与 t14 的 `guitar-tab/artifacts/ui/t14-f2-failed-upload-empty.png` 一致。

#### 10.2.3 F3 — 超长文件名与路径形态

真实 HTTP（8772，合法 8 s WAV，Content-Disposition 文件名）：

| 文件名 | 状态 | meta.filename |
|---|---|---|
| 120 字符 `a…a.wav` | 200 | 120 字符，`.wav` 结尾 |
| 121 字符 `a…a.wav` | 200 | 120 字符，`.wav` 结尾（修复前 400） |
| 300 字符 `a…a.wav` | 200 | 120 字符，`.wav` 结尾 |
| 121 字符 `a…a.txt` | 400 | `INVALID_AUDIO`「无法解码音频文件…」 |
| `..\..\evil.wav` | 200 | `evil.wav`（basename 清洗，无穿越） |

证据：`browser-screenshots/review-t15/probe_http_t15.log`、脚本 `probe_http_t15.py`。源码 `_basename` 不再截断、`_clean_filename` 先取 suffix 再截断 stem，逻辑正确。

### 10.3 回归复核（t12 / 全量测试 / 前端）

- **全量测试**：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v` → `Ran 221 tests in 12.041s`，`OK`，exit 0，wall 13.012 s；日志 `browser-screenshots/review-t15/unittest-t15.log`。
- **t12 keep-alive 定向回归**：`tests.test_api.ApiTest.test_corrupt_audio_keepalive_returns_400_within_2s` 与 `test_keepalive_second_request_gets_response` 均 OK（2 tests，0.371 s，exit 0）；损坏 wav 返回 400、`Connection: close`、第二请求 200，覆盖 t12 修复。
- **前端功能回归**：`GTS.exportTexts()` TXT 1,357 字符、18 行、CRLF 结尾、6 行六线 TAB；JSON 15 个 meta 键、31 notes、31 positions、4 measures、6 行 ascii；播放/暂停/高亮正常（截图 `02-demo-result-1280.png` 显示暂停态第 2 行/第 2 个 TAB 格/指板高亮）；导出/复制按钮状态随结果正确恢复。
- **响应式**：8772 页面内嵌 768 px 与 480 px iframe 实测 `documentElement.scrollWidth == clientWidth`（768/768、480/480），无横向溢出；`#tab-scroll` 768 px 下 716/716，480 px 下 428/428；t14 可视化证据 `guitar-tab/artifacts/ui/t14-768-width.png`。
- **哈希**：测试后复算 6 个关键产品文件哈希与 10.1 完全一致，证明产品代码未被本轮修改。

### 10.4 其它 t14 修复复核（F5–F9/F15）

- F5：`frontend/index.html:43-45` file-input `tabindex="-1"` + `aria-label="选择音频文件"`；drop-zone 仍为 `role="button" tabindex="0"` 且 Name 完整。
- F6：`frontend/styles.css:257-268` drop-zone `:focus-visible` 2px outline + box-shadow；`488-492` `#seek:focus-visible`；键盘焦点可见。
- F7：`--faint:#7c8a9c`（`styles.css:11`），实测对比度 4.92:1（面板）、5.38:1（页面）、5.39:1（footer），均 ≥4.5:1。
- F8：`PATCH/TRACE/PUT/DELETE /api/transcribe` → 405 `application/json` `METHOD_NOT_ALLOWED`（探针日志），无 501 HTML。
- F9：`frontend/app.js:996-1001` 统一去扩展名 stem；TXT/JSON 命名一致，文档语义由 t10 注明。
- F15：`frontend/index.html:142` 新增 `visually-hidden` `<caption>`，表格有可访问名。

### 10.5 移交 t10（非阻塞，按 captain 边界）

1. **F4**：README、`assets/demo_riff.wav`、`tests/test_frontend_contract.py` 仍缺；新增自动化回归（F1/F2/F3）由 t10 落地，本轮不以缺文件判失败。
2. **F10–F14**：demo 路径、Web Audio 文档取舍、`window.GTS` 调试接口、SPEC `fallback_reason` 示例、benchmark `--json` 契约，均由 t10 统一对齐。
3. **F1/F2/F3 自动化**：建议 t10 在 `test_frontend_contract.py` 中加入：① 聚焦按钮/拖放区/输入框的 Space 行为；② 损坏 wav 后六张统计卡 `—` 与导出禁用；③ 121/300 字符 `.wav` 200 且 `meta.filename` 以 `.wav` 结尾。
4. **t13**：t10 完成后对稳定字节执行最终复验（全量 tests、12 clip benchmark、8772 浏览器/安全探针）。

### 10.6 第 2 轮 verdict

**pass（针对 t14 修复范围）**：F1、F2、F3 均通过 §7.1 验收；无 blocker/high；全量 221 tests 与 t12 keep-alive 无回退；产品字节未变。F4/F10–F14 及新增自动化按 captain 边界移交 t10，不改变本轮 pass。**注意：本 pass 不代替 t13 最终签核**；v1 总体验收仍需 t10 集成后的 t13。

### 10.7 第 2 轮证据与复跑命令

| 路径 | 内容 |
|---|---|
| `guitar-tab/REVIEW.md` | 本报告（第 2 轮为追加章节） |
| `browser-screenshots/review-t15/01-f2-empty-after-invalid-upload.png` | 损坏/65 MB 失败后统计卡 `—`、空态、导出禁用 |
| `browser-screenshots/review-t15/02-demo-result-1280.png` | 重载 demo 后结果态（31 音/4 小节/暂停高亮） |
| `browser-screenshots/review-t15/probe_http_t15.log` / `.py` | F3 文件名、F8 方法、keep-alive、对比度探针 |
| `browser-screenshots/review-t15/unittest-t15.log` | 221 tests 12.041 s OK |
| `guitar-tab/artifacts/ui/t14-f2-failed-upload-empty.png` | t14 提供的失败上传空态截图 |
| `guitar-tab/artifacts/ui/t14-768-width.png` | t14 提供的 768 宽布局截图 |

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v
guitar-tab\py.cmd -m unittest tests.test_api.ApiTest.test_corrupt_audio_keepalive_returns_400_within_2s tests.test_api.ApiTest.test_keepalive_second_request_gets_response -v
guitar-tab\py.cmd run.py --port 8772 --no-browser
```

浏览器复跑（8772 打开后，在 DevTools Console）：
```js
const q=s=>document.querySelector(s);
q('#drop-zone').focus();
q('#drop-zone').dispatchEvent(new KeyboardEvent('keydown',{key:' ',code:'Space',bubbles:true,cancelable:true}));
// 预期：文件选择打开一次，GTS.isPlaying()===false
// 再以 14 B 损坏 wav 经 #file-input change 上传，预期 #stat-notes 等为 "—"
```

## 11. 第三轮最终评审（t17，post-t10 稳定字节）

评审时间：2026-12-11T22:29:54+08:00。评审对象为 t10 集成后的稳定字节（本轮 reviewedTaskId=T7，最终用户可见实现；t13 仍由 captain 计划执行，本轮不替代 t13）。本轮只追加本报告与 `guitar-tab/artifacts/review-t17/**` 证据，未修改任何产品、测试或文档资产。

### 11.1 结论

**verdict：pass**。t9 的 F1/F2/F3 已修复并通过独立浏览器/HTTP 复验；t12 的损坏 wav 400 + keep-alive 无回归；t10 的 README、`assets/demo_riff.wav`、`tests/test_frontend_contract.py`（18 tests）、`/assets` 路由与 SPEC/README 对齐均落地；全量 **239 tests OK**。未发现 blocker/high；仅有 3 项低风险文档/HTTP 语义观察（§11.7），不影响本轮验收，建议后续清理。

### 11.2 冻结基线（评审前后一致）

| 文件 | SHA-256 | 字节 |
|---|---|---:|
| `backend/app.py` | `BFBD302DF153C210890E04A12604B3614759B6F6A7A03441AF9C01249E12E44D` | 28,622 |
| `frontend/app.js` | `BF01866B531E24BDAE393F6748A3767A11BED440B0592E2657025964B50D9942` | 57,309 |
| `frontend/index.html` | `0E12EB5491DFE4DBCCA21B0C723B24EA2D1F7D6338E50D6C17FBDA184D5AD4ED` | 11,831 |
| `frontend/styles.css` | `90252298697643A22DA31606572DA9A48B8A1A4C4EB8254474C9A720485783BB` | 18,851 |
| `README.md` | `51611DC5D3C27ED3DEC5042894CC29C64D6C8101B5BA8ADADDC1D74E44D92D07` | 16,239 |
| `SPEC.md` | `761452DB098C89E46EDA93B99CC8CCF3E5211FAD45519F3D1CB23848958EB41B` | 58,685 |
| `assets/demo_riff.wav` | `B226E7719C56DA017C8D1EA980A2CF1FCFAC8BFF407C0D5C933C77691D62B378` | 352,844 |
| `tests/test_frontend_contract.py` | `638124A4CFCF58F724C0DC5ED698D91FCBCD1B03665478A583039DAB0C6D28A5` | 14,358 |
| `tests/test_api.py` | `ED758FBC00553D63605CF085A0CE9C3352414CF2428C98ACB5924DC0D32F7C34` | 38,355 |

评审后复算上述 9 个产品/合同文件哈希全部一致；`REVIEW.md` 仅在本轮追加本 §11。

### 11.3 交付物与 SPEC 符合度

| 项目 | 结果 | 证据 |
|---|---|---|
| README（安装/启动/界面/参数/输出/测试/benchmark/FAQ/限制/评审矩阵） | **符合**，196 行 / 16,239 B；命令与 `py.cmd`/`run.py` 一致 | `README.md:1-196`、`tests/test_frontend_contract.py` |
| `assets/demo_riff.wav` + `/assets/demo_riff.wav` | **符合**，8.00 s、22050 Hz、mono、31 音，352,844 B；GET/HEAD 200 `audio/wav` | `probe-api-t17.log`；哈希 `B226E771…` |
| `tests/test_frontend_contract.py` | **符合**，18 tests OK（0.497 s） | `artifacts/review-t17/unittest-contract-18.log` |
| t9 F1 空格防误触 | **符合**，源码 guard + 浏览器合成键盘验证 | §11.4.1、`frontend/app.js:373,1219-1226,1299-1307` |
| t9 F2 失败清空 | **符合**，损坏/413/415 分支均清空 6 张统计卡与导出态 | §11.4.2、`f2-empty-after-error-t17.png` |
| t9 F3 文件名边界 | **符合**，121 字符 `.wav` 200/`meta.filename` 120 且保留后缀；`.txt` 400；路径清洗 | §11.4.3、`probe-api-t17.log` |
| t12 keep-alive/损坏 wav | **符合**，400 `INVALID_AUDIO`、98 ms、`Connection: close`；随后 keepalive 200/200 | §11.5、`unittest-keepalive-2.log` |
| t10 F10–F14 | **符合**：`/assets` 路由、HTMLAudioElement 文档、`?debug=1` GTS、§6.6 中文 fallback、§4.7 `--json` 布尔 | §11.6 |
| 全量回归 | **符合**，239 tests OK，12.820 s，exit 0 | `unittest-full-239.log` |

### 11.4 F1/F2/F3 独立复验（真实 8772）

#### 11.4.1 F1 — Space 不再劫持交互控件

- 源码：`SPACE_GUARD_SELECTOR = 'button, a, [role="button"], input, select, textarea, [contenteditable="true"], #drop-zone'`（`frontend/app.js:373`）；drop-zone 自身 keydown 先 `preventDefault()`/`fileInput.click()`/`stopPropagation()`（`:1219-1226`）；全局 handler 仅在 `!event.defaultPrevented && state.result && state.fileUrl && !isInteractiveTarget(event.target)` 时切换播放（`:1299-1307`）。
- 浏览器（Chromium 1280×800，`?debug=1`）：focus `#drop-zone` + 合成 Space → `defaultPrevented=true`、`fileInput.click` 次数 1、`GTS.isPlaying()===false`；focus 示例按钮 + Space → 不 preventDefault、picker 0、不播放；focus `body` + Space → 播放；focus 播放按钮 + Space → 不劫持、不切换状态。
- 结论：符合 §7.1 F1 验收；键盘用户不会因按空格误播，拖放区仍打开文件选择。

#### 11.4.2 F2 — 失败上传后空态与统计一致

- 真实浏览器载入 demo（31 notes / 4 measures / 8.00 s）后，经 `#file-input` 上传 4 B 损坏 wav：`GTS.loadFile()` 返回 `{ok:false,status:400}`，错误文案「无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg」；随后 6 张统计卡全部 `—`、`noteRows=0`、`tabCells=0`、播放/复制/导出 disabled、波形空态、`empty-state` 可见、`#error-text` 同文案。截图 `artifacts/review-t17/f2-empty-after-error-t17.png`。
- 再验证客户端 413（64 MB+1 File）与 `.txt` 415 校验分支：统计卡保持 `—`、无旧结果、错误条正确；重新 `GTS.loadDemo()` 后 31 notes/4 measures 恢复，导出按钮恢复。
- 结论：符合 §7.1 F2 验收（含失败后再次成功分析）。

#### 11.4.3 F3 — 超长文件名与路径形态

| 输入（Content-Disposition/query filename） | 状态 | `meta.filename` |
|---|---|---|
| 121 字符 `z…z.wav` + 合法 WAV | 200 | 120 字符，`.wav` 结尾（修复前 400） |
| 121 字符 `z…z.txt` + `application/octet-stream` | 400 | `INVALID_AUDIO`，中文提示 |
| `..\..\evil.wav` | 200 | `evil.wav`（basename 清洗，无穿越） |
| `/assets/..%2FSPEC.md`、`/assets/..%5CSPEC.md` | 404 | 不泄露文件 |

- 源码：`backend/app.py:190-203` `_basename` 先取 basename；`:206-225` `_clean_filename` 先取 suffix 再截断 stem（`keep=120-len(suffix)`），并兜底硬截断；本轮复验 121 字符，t15 另测 300 字符，两轮均符合。
- 结论：符合 §7.1 F3 验收；合法长文件名不再被误拒。

### 11.5 t12 / t13 / t16 与跨模块回归

- **t12 损坏 wav**：`POST /api/transcribe` 4 B 非法 WAV → 400 `INVALID_AUDIO`，`Connection: close`，总耗时 98 ms（客户端不挂起）；随后新建连接连续两次 `GET /api/health` 均 200，keep-alive 正常。定向测试 `test_corrupt_audio_keepalive_returns_400_within_2s` + `test_keepalive_second_request_gets_response` → 2 tests OK（0.450 s）。
- **全量**：`guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v` → `Ran 239 tests in 12.820s`，`OK`，exit 0，wall 13.97 s；日志 `artifacts/review-t17/unittest-full-239.log`。`tests/test_api.py` 覆盖 health、404/405、413 早拒、415、500 bounded、损坏 wav keep-alive、临时目录清理、`/assets`、`run.py` 端口占用/回退。
- **API 探针**：36/36 PASS（`artifacts/review-t17/probe-api-t17.log`），包括：health 11 键精确、`/assets` 与 `/static/demo.wav` 同哈希、HEAD/MIME、5 种路径穿越 404、meta 15 键、notes 5 键/31 条有序、`tab` 8 键/positions 31/measures 4/ascii 6、`engine=numpy` fallback_reason=null、默认 auto 中文 fallback、`engine=basic_pitch` 400、PATCH/TRACE/PUT/DELETE 405 JSON、缺 Content-Length 400、415/413、121 字符 F3。
- **t13**：captain 仍保留 t13 对 t10 后稳定字节做最终复验；本轮结论是 t17 评审 pass，不替代 t13 的独立签核记录。t16（封面/可复现证据）已由 t16 交付；本评审以当前哈希与 239 tests 为准。

### 11.6 SPEC 文档与实现一致性

- **§6.6 `meta.engine`**：默认 auto 且 basic-pitch 不可用时返回中文 `fallback_reason`（浏览器显示「未安装 basic-pitch，已回退 numpy 主路径」）；`engine=numpy` 时 `fallback_reason=null`，与 §10.2 条件一致。SPEC 示例已是中文原因，不再有 t9 的 `null` 示例矛盾。
- **§4.7 benchmark `--json`**：README §6 明确 `--json` 是布尔开关，保存用 stdout 重定向（`README.md:169-173`），并注明 `--json <path>` 会报错；与 `backend/benchmark.py` 一致，不再使用 t8 的 `--json <path>` 契约。
- **§6.7 导出**：README §5 明确 TXT/JSON 同 stem（`README.md:88-89`），与 `exportBaseName()`、`GTS.triggerExport` 实测文件名 `demo_riff_20261211-223447.{txt,json}` 一致；`tab.positions`、measures、TXT 18 行/6 行 TAB 均符合。
- **t10 资产**：`frontend/app.js:9` `DEMO_URLS` 优先 `/assets/demo_riff.wav`，失败回退 `/static/demo.wav`；两文件字节相同；`/assets` 路由只允许 `[A-Za-z0-9][A-Za-z0-9._-]*` basename，5 种穿越均 404。`?debug=1` 才暴露 `window.GTS`，无参数时 `window.GTS===undefined`。README 无外部 CDN/npm 引用，纯本地可运行。
- 结论：SPEC v1.2.3 与 README/实现当前一致；t10 已把 F4/F10–F14 全部落地。

### 11.7 低风险观察（非阻塞，不影响本轮 pass）

1. **HTTP 405 的 `Allow` 头是全局并集**：`backend/app.py:70` `_ALLOW_METHODS` 固定为 `GET, HEAD, POST, PUT, DELETE, OPTIONS, PATCH, TRACE`，`:698` 所有 405 共用。实测 `POST /assets/demo_riff.wav` 返回 405 JSON（正确），但 `Allow` 声称允许 POST/PUT 等，语义不精确。建议按路由传入 allow（assets 为 `GET, HEAD, OPTIONS`，health 为 `GET, HEAD, OPTIONS`）；验收：对应 OPTIONS/405 的 `Allow` 不含未实现方法。属协议卫生问题，不构成安全/功能阻塞。
2. **README 三处措辞/命令细节**：`README.md:85` 称「整曲行与 measures[].ascii 逐字符一致」，实际每小节行含 `e|` 前缀与末尾 `|`，需去掉前缀/末尾后按 `|` 拼接（`tests/test_tab.py:438-457` 验证的是该关系）；`README.md:179` 的 demo 命令带 `--seconds 5`，但 `--demo` 固定生成 8.00 s（`backend/benchmark.py:34,326-329`），`--seconds` 只影响同命令的 benchmark clip；`README.md:61` 仍写「点击『选择音频』」，当前 UI 文案是「拖动音频到这里 / 或点击选择文件」。建议分别改为「小节格串一致」、补注 demo 固定 8 s、同步 UI 文案。
3. **错误提示中的默认端口固定为 8765**：`frontend/app.js:510` 连接失败文案写「从 http://127.0.0.1:8765 打开页面」；当 `start.cmd` 回退到 8770/8772 时提示与实际端口不完全一致。建议用 `location.origin` 或当前端口生成提示。属 UX 小问题，不影响功能。

### 11.8 本轮复跑命令与证据

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v
guitar-tab\py.cmd -m unittest tests.test_frontend_contract -v
guitar-tab\py.cmd -m unittest tests.test_api.ApiTest.test_corrupt_audio_keepalive_returns_400_within_2s tests.test_api.ApiTest.test_keepalive_second_request_gets_response -v
guitar-tab\py.cmd run.py --port 8772 --no-browser
guitar-tab\py.cmd artifacts\review-t17\probe_api_t17.py
```

浏览器（8772，`?debug=1`，DevTools Console）：

```js
await GTS.loadDemo();                 // 31 notes / 4 measures / 8.00 s / 120.0 BPM
GTS.exportTexts();                    // TXT 18 行 + JSON meta 15 键
GTS.setParams({tuning:'drop_d',capo:2,quantize:8,bpm:100});
await GTS.transcribe();               // tempo_source=user / Drop D / capo 2
// F1: focus #drop-zone + Space -> file picker only, GTS.isPlaying()===false
// F2: GTS.loadFile(new File([new Uint8Array(4)],'corrupt.wav')) -> 400, stats all "—"
```

| 路径 | 内容 |
|---|---|
| `artifacts/review-t17/unittest-full-239.log` | 239 tests，12.820 s，OK |
| `artifacts/review-t17/unittest-contract-18.log` | 18 contract tests，0.497 s，OK |
| `artifacts/review-t17/unittest-keepalive-2.log` | t12 定向 2 tests，OK |
| `artifacts/review-t17/probe-api-t17.log` | 36/36 HTTP/API/安全探针 |
| `artifacts/review-t17/01-demo-result-8772.png` | 1280 demo 结果态 |
| `artifacts/review-t17/02-playback-highlight-t17.png` | 播放高亮（1 行 + 1 TAB 格 + 1 指板格） |
| `artifacts/review-t17/03-params-dropd-capo2-t17.png` | Drop D + capo 2 + 1/8 + BPM100 |
| `artifacts/review-t17/f2-empty-after-error-t17.png` | 失败上传后统计 `—`/空态/导出禁用 |
| `artifacts/review-t17/server-out.log` / `server-err.log` | 8772 服务日志 |

### 11.9 最终 verdict

**pass（t10 后稳定字节）**：F1/F2/F3 独立复验通过，t12 keep-alive/损坏 wav 无回退，t10 资产/README/contract tests/`/assets` 全部落地，全量 239 tests OK；无 blocker/high。§11.7 的 3 项低风险观察不影响功能与安全，建议后续清理；t13 仍由 captain 独立执行，**本 pass 不替代 t13 的最终签核**。本轮仅追加 `REVIEW.md` 与 `artifacts/review-t17/**`，未修改产品代码。
