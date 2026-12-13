# GuitarTab Studio v1 独立验收报告

- 验收角色：verifier（独立验收，不修改产品代码）
- 验收对象：`guitar-tab/`（SPEC v1.2，t12 修复后的最终字节）
- 验收时间：2026-12-11 19:25–19:55（Asia/Shanghai）
- 验收主机：Windows 11 build 26200；Python 3.12.14；numpy 2.3.5；ffmpeg 9.0.2；Chromium HeadlessChrome 156
- 任务：t8（attempt 9710d6c4-0a8d-4f9c-b5a6-8b69f623315a）

## 0. 结论

**总体验收结论：通过（PASS）。**

7 项验收标准全部满足；没有阻塞性缺陷。报告同时记录 2 项“受限”和 3 项低优先级观察，均不改变本次验收结论：

| 级别 | 事项 | 影响 |
|---|---|---|
| 受限 | 合同中的 benchmark 命令 `--json <path>` 与 SPEC §4.7（`--json` 为布尔开关）冲突，原样执行 exit 2 | CLI 文档/合同不一致；已用等价重定向命令完成指标验收 |
| 受限 | `start.cmd` 经真实 Ctrl+C 停止后，Python 服务 0.6s 内退出且端口释放，但批处理可能留下 `Terminate batch job (Y/N)?` 提示 | 端口/服务停止验收通过；控制台交互提示属批处理特性 |
| 观察 | 上传损坏 wav 出错后，分析结果区已清空，但顶部统计卡仍保留上一次的 31 音符/4 小节/8.00s | 低优先级 UI 一致性问题；错误提示、busy 复位、后续请求均正常 |
| 观察 | demo 的 A/E 两行 ASCII TAB 没有数字（音符都在 2–4 弦） | 正常指法结果；schema 仍严格为六行，校验时未强制每行有数字 |
| 观察 | SNR=0dB 压力集（非门禁）note F1=0.5135 | 已分析为强噪声下 RMS 门限提前截断时长；10dB 验收集 F1=1.000 |

## 1. 被测版本绑定

t12 修复完成于 2026-12-11 19:20:22（web-engineer）。本报告的全量测试、API、浏览器与一键启动均基于下列 post-t12 字节：

| 文件 | 大小 | SHA-256 | 最后写入 |
|---|---:|---|---|
| `guitar-tab/backend/app.py` | 25,061 B | `2F03C6B04DD0D1A93E959CC251A752C7DAEC8E1FF3DB24D54CCF25216DF64415` | 19:15:20 |
| `guitar-tab/tests/test_api.py` | 38,355 B | `ED758FBC00553D63605CF085A0CE9C3352414CF2428C98ACB5924DC0D32F7C34` | 19:15:34 |
| `guitar-tab/run.py` | 6,218 B | `227740C58A1210B2F691DB0947696015BEDE7F85FBFEE531CA819D4825B255AE` | 15:43:43 |
| `guitar-tab/start.cmd` | 63 B | `608AE1A1FCE3B965AFAD74761C3D7457968097E9C97FE2FD6540012B36E22BD5` | 15:46:33 |
| `guitar-tab/py.cmd` | 1,620 B | `4A1C21BBD51FE28BAD70025BF511DE3B2F7FAC4D3E6D7DFDB46C77A102585BF3` | — |

`app.py`/`test_api.py` 的 SHA-256 与 captain 在 t12 完成通知中给出的值一致，确认没有在旧字节上验收。

## 2. 验收矩阵（总览）

| # | 验收项 | 结果 | 关键证据 |
|---|---|---|---|
| R1 | 全量单元测试 | **PASS** | `Ran 221 tests in 12.932s ... OK`，exit 0，wall 13.843s |
| R2 | 独立 benchmark（clean F1≥0.90、pitch≥95%、SNR10 F1≥0.75） | **PASS** | seed=2026，12 段×30s；clean/noisy 均 F1=1.0000、pitch=100%（902/902） |
| R3 | API E2E（wav/mp3/schema/ASCII 六行/错误路径/30s 性能） | **PASS** | 20/20；30s wav elapsed_ms=999（wall 1.106s）<15s |
| R4 | 浏览器 E2E（上传/控件/播放高亮/导出/错误态/1280+768） | **PASS** | 8 张截图 + DOM 断言；post-t12 全部覆盖重拍 |
| R5 | 一键启动（start.cmd/run.py、health、首页、Ctrl+C 后释放端口） | **PASS** | 3 个阶段全部 pass；启动 1.67s/1.69s/1.19s，端口 0.6s 内释放 |
| R6 | VERIFICATION.md 内容（逐项、命令、指标、截图、限制、结论） | **PASS** | 本文件；证据目录 `guitar-tab/artifacts/verification/` |
| R7 | 未修改产品代码；8770 测试服务器关闭 | **PASS** | baseline 48 文件哈希 diff 仅 t12 两文件；当前无监听、无 python 进程 |

## 3. R1 全量单元测试

命令（仓库根目录）：

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v
```

结果：

- exit code：**0**
- `Ran 221 tests in 12.932s`，`OK`
- 从进程启动到结束 wall：13.843 s
- 覆盖：`test_audio_io`、`test_onset`、`test_benchmark`、`test_tab`、`test_pitch`、`test_transcribe`、`test_api`（36 tests，t12 扩充）、`test_ui_static`
- 原始日志：`guitar-tab/artifacts/verification/unittest-final.log`

## 4. R2 独立 benchmark

### 4.1 设计

- 生成器：`backend.benchmark`（内置合成器，固定随机种子）
- 主验收集：seed=**2026**，**12 段 ×30s**，每段同时生成 clean 与 **SNR=10dB** 噪声版；22050Hz mono；实际音符数 clean=902、noisy=902（要求 ≥12 段、≥200 音符，均满足）
- 独立重复集：seed=**31415**，6 段 ×30s（clean=441、noisy=441 音符）
- 压力/失败样例集：seed=**31415**，4 段 ×30s，SNR=**0dB**（只用于失败样例分析，不计入 10dB 门禁）
- 评分：onset 容差 0.05s，duration ratio ∈ [0.5, 2.0]，音高需精确相等；阈值 clean F1≥0.90、clean pitch≥0.95、noisy F1≥0.75

主机实测总耗时：主集 21,801ms（24 条分析），重复集 11,047ms，压力集 7,137ms。

### 4.2 主验收集汇总（seed=2026）

| 子集 | note F1 | 音高准确率 | matched/truth | 门禁 | 结果 |
|---|---:|---:|---:|---|---|
| clean | **1.0000** | **100.00%** | 902/902 | F1≥0.90 & pitch≥0.95 | **PASS** |
| SNR10dB | **1.0000** | **100.00%** | 902/902 | F1≥0.75 | **PASS** |

### 4.3 主验收集逐段指标（seed=2026）

| clip | 真值音符 | 预测音符 | note F1 | 音高准确率 | 匹配数 |
|---|---:|---:|---:|---:|---:|
| clip_01 | 77 | 77 | 1.0000 | 100.00% | 77 |
| clip_01_noisy | 77 | 77 | 1.0000 | 100.00% | 77 |
| clip_02 | 74 | 74 | 1.0000 | 100.00% | 74 |
| clip_02_noisy | 74 | 74 | 1.0000 | 100.00% | 74 |
| clip_03 | 72 | 72 | 1.0000 | 100.00% | 72 |
| clip_03_noisy | 72 | 72 | 1.0000 | 100.00% | 72 |
| clip_04 | 80 | 80 | 1.0000 | 100.00% | 80 |
| clip_04_noisy | 80 | 80 | 1.0000 | 100.00% | 80 |
| clip_05 | 73 | 73 | 1.0000 | 100.00% | 73 |
| clip_05_noisy | 73 | 73 | 1.0000 | 100.00% | 73 |
| clip_06 | 82 | 82 | 1.0000 | 100.00% | 82 |
| clip_06_noisy | 82 | 82 | 1.0000 | 100.00% | 82 |
| clip_07 | 71 | 71 | 1.0000 | 100.00% | 71 |
| clip_07_noisy | 71 | 71 | 1.0000 | 100.00% | 71 |
| clip_08 | 74 | 74 | 1.0000 | 100.00% | 74 |
| clip_08_noisy | 74 | 74 | 1.0000 | 100.00% | 74 |
| clip_09 | 79 | 79 | 1.0000 | 100.00% | 79 |
| clip_09_noisy | 79 | 79 | 1.0000 | 100.00% | 79 |
| clip_10 | 65 | 65 | 1.0000 | 100.00% | 65 |
| clip_10_noisy | 65 | 65 | 1.0000 | 100.00% | 65 |
| clip_11 | 77 | 77 | 1.0000 | 100.00% | 77 |
| clip_11_noisy | 77 | 77 | 1.0000 | 100.00% | 77 |
| clip_12 | 78 | 78 | 1.0000 | 100.00% | 78 |
| clip_12_noisy | 78 | 78 | 1.0000 | 100.00% | 78 |

重复集 seed=31415 的 12 条（6 段 clean + 6 段 SNR10）逐段同样全部 F1=1.0000、pitch=100%，总计 clean 441/441、noisy 441/441；明细见 `benchmark-tables.md` 与 `bench-31415.json`。

### 4.4 失败样例分析（SNR=0dB 压力集，非门禁）

4 条 SNR0 噪声音频的预测数量均与真值相同（79/67/80/70），音高准确率 100%，失败全部来自时长/起音联合窗口：

| clip (noisy, SNR0) | 真值/预测 | note F1 | 匹配数 | 主要原因 |
|---|---:|---:|---:|---|
| clip_01_snr0.wav | 79 / 79 | 0.4304 | 34 | duration ratio 中位 0.49（p10 0.42，p90 0.56） |
| clip_02_snr0.wav | 67 / 67 | 0.6119 | 41 | duration ratio 中位 0.52（p10 0.45，p90 0.57） |
| clip_03_snr0.wav | 80 / 80 | 0.4500 | 36 | duration ratio 中位 0.49（p10 0.41，p90 0.55） |
| clip_04_snr0.wav | 70 / 70 | 0.5857 | 41 | duration ratio 中位 0.51（p10 0.46，p90 0.59） |

机理证据（`failure-analysis.log`）：

- 起音误差中位数仅 **−5.1ms**（p10 −6.7ms，p90 −3.3ms），远在 ±50ms 容差内；MIDI 命中率 100%。
- 预测时长约为真值的 **0.49**（p10 0.42，p90 0.56），低于评分下界 0.5，因此大量音符被记为未匹配。
- 具体样例：pred `start=0.145 dur=0.134 midi=57` vs truth `start=0.150 dur=0.296 midi=57`，dt=−5ms、ratio=0.45。
- 结论：SNR=0dB 时，短音符 RMS 包络在 5% 峰值门限下更早落回，numpy 引擎把尾音截短；10dB 验收集接近理想，未受影响。此结果作为已知边界记录，不作为失败门禁。

样例音频与预测 MIDI 列表：

- 音频：`guitar-tab/artifacts/verification/bench-snr0/clip_01_snr0.wav`（及 clip_02/03/04_snr0.wav）
- 预测/真值音符明细：`guitar-tab/artifacts/verification/bench-predictions.json`（datasets[2]，clip_01_noisy 前 5 个预测 MIDI 为 57, 60, 62, 67, 72）
- 分析脚本：`guitar-tab/artifacts/verification/analyze_failure.py`；输出：`failure-analysis.log`

### 4.5 命令口径（受限）

任务合同给出的原始命令：

```bat
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/verification/bench --seed 2026 --json guitar-tab/artifacts/verification/bench.json --clips 12 --noisy-snr 10
```

原样执行 **exit 2**：argparse 报 `unrecognized arguments: ...bench.json`。原因：SPEC §4.7 将 `--json` 定义为“把报告 JSON 输出到 stdout”的布尔开关，而不是接收路径。为完成指标验收，使用等价重定向命令（结果完全一致）：

```bat
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/verification/bench --seed 2026 --clips 12 --noisy-snr 10 --json 1> guitar-tab/artifacts/verification/bench.json
```

- 合同原命令证据：`guitar-tab/artifacts/verification/bench-contract-command.log`
- 等价命令产物：`bench.json`（阈值、aggregate、24 条 clip 记录、elapsed_ms=21801）
- 说明：这是合同/文档口径问题，不是产品功能失败；SPEC 规定的 CLI 行为已由 `test_benchmark.py` 覆盖。

## 5. R3 API E2E

### 5.1 服务启动（post-t12）

以 t12 后的代码启动独立测试服务，端口 **8770**（避免占用用户 8765）：

```bat
cd /d guitar-tab
py.cmd run.py --port 8770 --no-browser --no-fallback
```

启动方式：`cmd /c guitar-tab\artifacts\verification\serve-8770.cmd`（分离进程，日志 `server-8770.out.log` / `server-8770.err.log`）；`/api/health` 返回 200 后开始测试。服务进程已在验收结束后关闭。

`/api/health` 关键字段：`ok=true`、`python=3.12.14`、`numpy=2.3.5`、`ffmpeg=9.0.2`、`ffmpeg_ok=true`、`sample_rate=22050`、4 种调弦 key/label、`engine.name=numpy`、`uptime_s`。

### 5.2 用例结果

自动化脚本：`guitar-tab/artifacts/verification/verify_api.py`（标准库 http.client，真实 TCP/HTTP，不使用 TestServer）。结果：**20 passed / 0 failed，wall 3.71s**；完整表见 `api-results.md`、`api-results.json`、`api-e2e.log`。

| # | 用例 | 结果 | 关键证据 |
|---|---|---|---|
| 1 | health | PASS | HTTP 200；11 键齐全；版本/ffmpeg/engine 正确 |
| 2 | health Cache-Control | PASS | `application/json; charset=utf-8`，`no-store` |
| 3 | index | PASS | HTTP 200；11,644 B；标题正确 |
| 4 | static app.js | PASS | HTTP 200；54,966 B；`text/javascript` |
| 5 | 30s wav 上传 | PASS | 200；elapsed_ms=**999**；notes=77；positions=77；measures=29；ascii 6 行×1423 字符；首字符 eBGDAE |
| 6 | schema | PASS | meta 15/15 键；notes 77/77 条均含 5 键 |
| 7 | 性能 | PASS | 客户端 wall **1.106s**；服务端 999ms，均 <15s |
| 8 | mp3（ffmpeg libmp3lame 转码）上传 | PASS | 200；wall 1.130s；30.0s；77 notes；文件 106,657 B |
| 9 | 损坏 wav | PASS | 400 `INVALID_AUDIO`，wall 0.123s，中文错误 |
| 10 | 坏文件后 keep-alive | PASS | 同连接后续 health=200，0.020s（t12 修复生效） |
| 11 | 不支持媒体类型 | PASS | 415 `UNSUPPORTED_MEDIA_TYPE`，0.016s |
| 12 | 超大 Content-Length | PASS | 声明 68,158,464 B；413，0.003s（未真正上传 65MB） |
| 13 | 空 body | PASS | 400 `EMPTY_BODY` |
| 14 | 不支持扩展名 | PASS | 400 `INVALID_AUDIO` |
| 15 | 非法参数 | PASS | 400 `INVALID_PARAM`，field=quantize，中文消息 |
| 16 | 未知 API | PASS | 404 |
| 17 | 错误方法 | PASS | 405 |
| 18 | 静态目录穿越 | PASS | 404（拒绝逃逸） |
| 19 | 参数往返 | PASS | 200；meta=(drop_d,2,8,100.0,user)；tab 同参数 |
| 20 | 临时目录清理 | PASS | `%TEMP%/guitartab-*` 残留=0 |

补充：30s 测试音频 `verifier_30s.wav` 由 benchmark 生成；同源 mp3 由 ffmpeg `libmp3lame` 转码后上传（`verifier_30s.mp3`，106,657 B）。ASCII 六行由 `result.tab.ascii` 校验：长度相等、六行齐全、首字符 eBGDAE；demo 的 A/E 行为空（无低音弦音符），因此“每行必须有数字”不是正确 schema 条件，已按 SPEC 以六行结构为准。

### 5.3 错误路径补充（浏览器侧）

损坏 wav 在真实浏览器中 `GTS.loadFile` **90ms resolve**，服务端返回 400 中文错误；随后同页 `fetch('/api/health')` 200/2ms，证明连接未被挂死（t12 修复的关键回归点）。详见 R4 第 5 条。

## 6. R4 浏览器 E2E

### 6.1 方法

- 浏览器：`browser_*` 工具（Chromium HeadlessChrome 156），访问 `http://127.0.0.1:8770`。
- 1280 宽度：直接以 1280×800 viewport 操作，滚动到各区域截图；长页面用 fullPage 截图（实际 PNG 尺寸见表）。
- 768 宽度：浏览器工具 viewport 固定 1280，故在同源页面内注入 768×800 iframe，iframe 内加载 demo 并读取真实布局指标；右侧指标面板同时展示读取值。这是在固定 headless viewport 下验证响应式的等效方法。
- 测试数据：页面内置 `demo.wav`（fetch `/static/demo.wav` + File + `GTS.loadFile`），与真实文件选择框走同一前端路径。
- 服务/浏览器均已在验收结束后关闭。

### 6.2 端到端断言

| 场景 | 结果 | 证据（DOM/数值） |
|---|---|---|
| 首页空态（1280） | PASS | title 正确；health“后端已连接 · ffmpeg 9.0.2 · 引擎 numpy”；无结果；doc scrollWidth=1280 |
| 上传 demo | PASS | `GTS.loadFile` 299ms 完成；31 notes、4 measures、8.00s、120 BPM auto、standard、capo 0、quantize 1/16；engine=numpy + 中文 fallback_reason；noteRows=31、tabCells=31 |
| 播放/高亮 | PASS | 播放中 activeIndex=13（3.507s）；`tr.is-active`、`.tab-cell.is-active`、`.fb-cell.is-active` 各恰好 1 个；暂停 seek 2.2s 后 activeIndex=8，界面显示“已暂停”，波形游标 2.2s |
| 控件切换 | PASS | tuning=drop_d、capo=2、quantize=1/8、bpm=100；268ms 后返回 meta=(drop_d,2,8,100.0,user)；positions=31、measures=4、ascii 6×102、首字符 eBGDAD；统计卡“Drop D | 2 品” |
| 导出 TXT/JSON | PASS | `GTS.downloads()` 记录 `text/plain` 与 `application/json`；TXT 18 行（12 头部+6 ASCII）、1,352 字符、CRLF；JSON meta 15 键、notes 31、tab.ascii 6 行、22,293 字符 |
| 复制 TAB | PASS | toast 显示“已复制六线 TAB 到剪贴板。”；截图可见 |
| 错误态（损坏 wav） | PASS | `GTS.loadFile` 90ms resolve，`{ok:false,status:400,message:"无法解码音频文件，请确认格式为 wav/mp3/flac/m4a/ogg"}`；error-bar 可见中文；busy 复位；同页 health 200/2ms；结果区为空、播放索引 -1 |
| 1280 布局 | PASS | viewport 1280，doc/body scrollWidth=1280，无横向溢出 |
| 768 响应式 | PASS | iframe innerWidth=768；documentElement/body scrollWidth=768；body overflow-x=hidden；布局列 744px；TAB 容器 client 716 / scroll 1297（仅在容器内横向滚动）；noteRows=31、measures=4、ascii=6 |

### 6.3 截图清单（8 张，均存于 `guitar-tab/artifacts/verification/`）

| 文件 | 内容 | PNG 尺寸 | 字节 | SHA-256 |
|---|---|---:|---:|---|
| `01-home-1280.png` | 首页空态、health 已连接、参数默认值、无结果 | 1280×1405 | 176,143 | `bc6fa6a6c365a10266255c40b5c22cde8f78df44cffa6a27c9b31e2a9da6518d` |
| `02-demo-result-1280.png` | demo 上传后的分析结果/波形/六线 TAB/指板/31 音符表 | 1280×2299 | 264,392 | `9163d5bfce8462ec395c194b4a6c7a4ce1a30809bec8e7f40e69ae414f31fbc1` |
| `03-playback-highlight-1280.png` | 暂停于 2.2s：第 9 行音符、TAB 格、指板 D2 三处同步高亮，波形游标 | 1280×2299 | 267,974 | `03d090388ede4f6d6790ad01edba0295a85f68da4160c1693d0c46da7bcc88d2` |
| `04-params-dropd-capo2-1280.png` | Drop D + capo 2 + 1/8 + BPM 100 重新分析后的结果与统计 | 1280×2299 | 268,045 | `37ea2688df2bf65058abc99ef76fe22b6c0761de35b8cb8f9756f28de410e7d9` |
| `05-error-corrupt-wav-1280.png` | 损坏 wav 的中文错误条，旧结果区清空 | 1280×800 | 125,864 | `3837f51f680fdd08f2cf804363ee6dc8cf164e75e93c0aa999d39b8cb095d0a8` |
| `06-export-copy-toast-1280.png` | 导出/复制后的 toast“已复制六线 TAB 到剪贴板。”与结果页 | 1280×800 | 147,755 | `210325653129266b2cd78280c7e9345a58e60605da78164cea4143893b487f8c` |
| `07-768-responsive-top.png` | 768×800 iframe：顶部表单 + 右侧实时布局指标（无横向溢出） | 1280×800 | 87,838 | `6405e66911deb8bb579933627c8206584ff1c63c997bc21831f8ae8ff487add3` |
| `08-768-tab-result.png` | 768 iframe 内滚动到六线 TAB/指板，TAB 容器内部横向滚动 | 1280×800 | 69,323 | `44da80e4b30ee2efa494e58b25daeecfe751ab23c9b7b0047d7a283c29420270` |

> 8 张截图均为 t12 完成后重新生成（01/02/06 在最终服务实例上重拍；03/04 为 post-t12 重新分析后的状态），不是 t7 旧图。

### 6.4 浏览器观察（不阻塞）

- 错误后统计卡保留旧值（31/4/8.00s），但结果对象、TAB、波形、指板均已清空，按钮可继续使用；属低优先级 UI 一致性问题。
- 1280 长页面截图高度 1405/2299，属正常文档高度；05–08 为 1280×800 viewport 截图。

## 7. R5 一键启动

### 7.1 内容检查

- `guitar-tab/start.cmd`：63 B，4 行，CRLF/ASCII：`@echo off`、`chcp 65001 >nul`、`cd /d "%~dp0"`、`call py.cmd run.py`。
- `guitar-tab/py.cmd`：设置 `PYTHONPATH`/`GT_ROOT`/`PYTHONUTF8`，优先 `.venv`（含 numpy 2.3.5），否则回退内置 Python 3.12.14。
- `guitar-tab/run.py`：默认 8765，端口占用时按 `[port, 8770, 8772, port+1..port+10]` 去重回退；启动横幅中文；Ctrl+C 打印“服务已停止”并返回 0。

### 7.2 实测（独立新控制台 + 真实控制台 Ctrl+C）

脚本：`guitar-tab/artifacts/verification/start_smoke.py`；结果：`start-smoke.json`（generated_at `2026-12-11T19:39:33`）；日志：`start-smoke-startcmd-*.log`、`start-smoke-runpy-direct-8770.log`。

| 阶段 | 启动方式 | 端口 | 启动耗时 | health | 首页 | Ctrl+C 后端口释放 | 退出码 | 结果 |
|---|---|---|---:|---|---|---|---:|---|
| startcmd-default-8765 | 新控制台 `cmd.exe /c start.cmd` | 8765 | 1.67s | 200，`ok=true` | 200，11,644 B，标题/JS 正确 | 0.6s 内 | 0 | **PASS** |
| startcmd-fallback-8770 | 同上，先占用 8765 | 8770 | 1.69s | 200 | 200，11,644 B | 0.61s 内（8770） | 0 | **PASS** |
| runpy-direct-8770 | `.venv\python.exe run.py --port 8770 --no-browser --no-fallback` | 8770 | 1.19s | 200 | 200，11,644 B | 0.6s 内 | 0 | **PASS** |

要点：

- Ctrl+C 是真实 console control event：`AttachConsole(child) + GenerateConsoleCtrlEvent(CTRL_C_EVENT, 0)`，不是 `taskkill` 硬杀；日志出现“服务已停止”，随后端口释放。
- 回退阶段验证了 8765 被占用时自动提示“端口 8765 已被占用，已改用 8770”，健康检查与首页均在 8770 正常。`listeners_after_stop` 中 8765 的监听是测试注入的 blocker，不是 start.cmd 残留。
- `start.cmd` 阶段 Python 服务退出后，cmd 批处理可能保留 `Terminate batch job (Y/N)?` 提示（批处理特性），但端口已释放、服务已停止；以“停止后端口释放”作为验收口径为 PASS，并记录为受限项。
- 测试结束后 8765/8770/8772 均无 LISTENING，未遗留 python 进程。

## 8. R7 未修改产品代码 / 清理

### 8.1 产品代码未被验收修改

- `git status --porcelain`（仓库根）：仅 `?? .agent-teams/`、`?? guitar-tab/`；`git log -1` = `a4f6c38 2026-12-10 23:17:44 +0800`。产品目录整体为未跟踪目录，无法用 git diff 证明内容；因此使用文件级 SHA-256 基线。
- 基线：`guitar-tab/artifacts/verification/baseline-sha256.txt`（t12 前采集，48 个产品文件，含路径/哈希/大小）。
- 当前与基线逐文件比较：只有 t12 的两个文件不同，且哈希与 t12 通知完全一致：
  - `backend/app.py`：`F6474C...` → `2F03C6B0...`（24,286→25,061 B）
  - `tests/test_api.py`：`42A08D...` → `ED758FBC...`（32,220→38,355 B）
- 除 `artifacts/` 外没有新增产品文件；`backend/`、`frontend/`、`tests/`、`tools/`、`run.py`、`start.cmd` 的最后写入时间均早于本次验收（app.py 19:15:20，test_api.py 19:15:34）。
- 本次验收只写：`guitar-tab/VERIFICATION.md`、`guitar-tab/artifacts/verification/**`（脚本、日志、benchmark、API 结果、截图）。没有修改任何产品文件。

### 8.2 清理结果（验收结束时）

- 端口：`netstat -ano` 检查 8765/8770/8772，**无 LISTENING**；仅客户端 TIME_WAIT（已关闭连接的正常残留）。
- 进程：无 `python`/`pythonw` 服务进程；测试服务 cmd/python 树已 `taskkill /T /F` 停止。
- 临时目录：`%TEMP%/guitartab-*` 残留数为 **0**。
- 浏览器：`browser_close` 已调用。
- 最终 `/api/health` 在关闭前返回 200（最后一次浏览器/API 验证）；随后 8770 服务停止。

## 9. 已知限制与范围说明

1. **basic-pitch 不可用**：环境无法完成其 TensorFlow 依赖安装，因此 `engine=auto` 回退 numpy；meta.engine 包含中文 fallback_reason。SPEC 已定义该回退路径，验收按 numpy 主路径执行。
2. **SNR=0dB 边界**：强噪声下短音符时长被 RMS 门限提前截断（ratio≈0.49），导致 F1 0.5135；10dB 验收集 F1=1.000，门禁不受影响。该压力集仅作失败样例分析，不参与通过判定。
3. **benchmark CLI 合同冲突（受限）**：合同中的 `--json <path>` 与 SPEC §4.7 布尔开关定义不一致，原命令 exit 2；等价重定向命令通过并产出全部指标。若下游需严格执行合同原文，应先统一 SPEC 与合同。
4. **start.cmd 控制台提示（受限）**：Ctrl+C 后批处理可能显示 `Terminate batch job (Y/N)?`；服务已停止、端口已释放，符合验收口径。
5. **错误态统计卡残留（低）**：损坏文件上传后面板结果清空，但统计卡仍显示旧值；不影响请求继续。
6. **ASCII A/E 行为空**：demo 音符集中在 2–4 弦，六行结构仍满足；schema 校验以“恰好 6 行、行等长、首字符 eBGDAE”为准，不要求每行有数字。
7. **单机结果**：指标为本机（Windows 11/Python 3.12.14/numpy 2.3.5/ffmpeg 9.0.2）实测；未覆盖其他平台/浏览器。
8. **浏览器 768**：在固定 1280 headless viewport 下通过同源 768 iframe 验证响应式；已读取 iframe 内真实 `innerWidth`/`scrollWidth` 并截图，属等效方法而非真实 768 设备。
9. **性能口径**：30s API 端到端 1.106s（服务端 999ms）；benchmark 的 21,801ms 是 24 条 30s 音频（12 clean + 12 noisy）批量分析总耗时，不是单条 30s 的端到端耗时。

## 10. 复现命令（仓库根目录）

```bat
REM R1 全量测试
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v

REM R2 主 benchmark（等价重定向；合同原文见 4.5 的 exit 2 说明）
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/verification/bench --seed 2026 --clips 12 --noisy-snr 10 --json 1> guitar-tab/artifacts/verification/bench.json
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/verification/bench-31415 --seed 31415 --clips 6 --noisy-snr 10 --json 1> guitar-tab/artifacts/verification/bench-31415.json
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/verification/bench-snr0 --seed 31415 --clips 4 --noisy-snr 0 --json 1> guitar-tab/artifacts/verification/bench-snr0.json

REM R3 API（先启动 8770；验收脚本读取 HTTP/127.0.0.1:8770）
guitar-tab\py.cmd guitar-tab\artifacts\verification\verify_api.py

REM R5 一键启动（独立控制台，脚本内真实 Ctrl+C）
guitar-tab\py.cmd guitar-tab\artifacts\verification\start_smoke.py
```

> 注：R3 的实际启动命令为 `cd /d guitar-tab && py.cmd run.py --port 8770 --no-browser --no-fallback`（由 `serve-8770.cmd` 包装）；`verify_api.py` 默认目标 `127.0.0.1:8770`。

## 11. 证据索引

| 路径 | 内容 |
|---|---|
| `guitar-tab/artifacts/verification/unittest-final.log` | 221 tests / 12.932s / OK / exit 0 |
| `guitar-tab/artifacts/verification/bench.json` | 主集 seed=2026 报告（aggregate/24 clip/elapsed 21801ms） |
| `guitar-tab/artifacts/verification/bench-31415.json` | 重复集 6 段×30s 报告 |
| `guitar-tab/artifacts/verification/bench-snr0.json` | 压力集 SNR0 报告 |
| `guitar-tab/artifacts/verification/bench-predictions.json` | 各数据集预测/真值音符（含失败样例 MIDI 列表） |
| `guitar-tab/artifacts/verification/failure-analysis.log` | SNR0 失败机理（onset/duration/ratio 分位数） |
| `guitar-tab/artifacts/verification/benchmark-tables.md` | 三组 benchmark 逐段 Markdown 表 |
| `guitar-tab/artifacts/verification/api-results.md` / `.json` | 20 条 API 用例逐条结果 |
| `guitar-tab/artifacts/verification/api-e2e.log` | API 运行汇总（20/20） |
| `guitar-tab/artifacts/verification/start-smoke.json` | 一键启动 3 阶段完整指标 |
| `guitar-tab/artifacts/verification/start-smoke-*.log` | 各阶段启动/停止日志（含“服务已停止”） |
| `guitar-tab/artifacts/verification/verify_bench.py` | benchmark 预测导出脚本 |
| `guitar-tab/artifacts/verification/verify_api.py` | 真实 HTTP API E2E 脚本 |
| `guitar-tab/artifacts/verification/start_smoke.py` | 独立控制台 + 真实 Ctrl+C 启动验收脚本 |
| `guitar-tab/artifacts/verification/analyze_failure.py` | SNR0 失败样例分析脚本 |
| `guitar-tab/artifacts/verification/serve-8770.cmd` | 8770 测试服务启动包装 |
| `guitar-tab/artifacts/verification/01-home-1280.png` … `08-768-tab-result.png` | 8 张浏览器 E2E 截图（尺寸/哈希见 6.3） |
| `guitar-tab/artifacts/verification/baseline-sha256.txt` | t12 前 48 个产品文件哈希基线 |

---

**最终判定：PASS（通过）。** 全量 221 测试通过；新种子 benchmark 在 12 段×30s、902 音符的 clean/SNR10 集上 F1=1.0000、音高=100%；API 20/20、30s 端到端 1.106s；浏览器 8 张截图覆盖上传/控件/播放高亮/导出/错误/1280+768；一键启动 3 阶段健康检查/首页/Ctrl+C 释放端口全部通过；未修改产品代码，测试服务器已关闭。

---

## 12. R8 第二轮最终复验（post-t10 冻结字节）

### 12.1 复验范围、时间与字节绑定

- 复验时间：**2026-12-11 22:00–22:22（Asia/Shanghai）**；t10 集成收尾于 21:42–21:44 写入文件，本轮在此之后执行，工作区未再改动。
- 本轮只写 `guitar-tab/VERIFICATION.md` 与 `guitar-tab/artifacts/verification/round2/**`，未改任何产品代码/测试。
- 变更引用：
  - **t12**：修复损坏 wav 在 `_stream_body` 已消费 body 后重复 drain 导致的挂起；`backend/app.py` 25,061 B（当时）、`tests/test_api.py` 扩为 36 tests；keep-alive 400 且 `Connection: close` 在 2s 内返回。
  - **t10**：集成收尾——`backend/app.py` 新增 `GET /assets/<file>` 白名单路由；`frontend/app.js` demo 回退 `/assets/demo_riff.wav` → `/static/demo.wav`、`window.GTS` 仅 `?debug=1`；新增 `tests/test_frontend_contract.py`（18 tests）；`assets/demo_riff.wav` 与 `frontend/demo.wav` 字节一致；README/SPEC v1.2.3 更新。
- 关键文件 SHA-256/大小（本轮重算，完整清单见 `round2/key-sha256-round2.txt`；绑定核对见 `round2/hash-diff-round2.txt`，5/5 MATCH）：

| 文件 | 大小 (B) | SHA-256 |
|---|---:|---|
| `backend/app.py` | 28,622 | `bfbd302df153c210890e04a12604b3614759b6f6a7a03441af9c01249e12e44d` |
| `frontend/app.js` | 57,309 | `bf01866b531e24bdae393f6748a3767a11bed440b0592e2657025964b50d9942` |
| `SPEC.md` | 58,685 | `761452db098c89e46eda93b99cc8ccf3e5211fad45519f3d1cb23848958eb41b` |
| `README.md` | 16,239 | `51611dc5d3c27ed3dec5042894cc29c64d6c8101b5ba8adaddc1d74e44d92d07` |
| `tests/test_api.py` | 38,355 | `ed758fbc00553d63605cf085a0ce9c3352414cf2428c98acb5924dc0d32f7c34` |

  其它绑定：`frontend/demo.wav` = `assets/demo_riff.wav` = `b226e7719c56da017c8d1ea980a2cf1fcfac8bff407c0d5c933c77691d62b378`（352,844 B）；`start.cmd` `608ae1a1…`、`py.cmd` `4a1c21bb…`、`run.py` `227740c5…`；`tests/test_frontend_contract.py` 14,358 B `638124a4…`。
- `git status --porcelain`（22:21:06）：仅 `?? .agent-teams/`、`?? guitar-tab/`（产品目录整体未跟踪，故以文件哈希绑定）；产品文件 mtime 为 21:42–21:44，早于本轮复验开始时间 21:52+。

### 12.2 全量测试与 py_compile（post-t10）

| 命令 | 执行时间 | 结果 | 耗时 | 证据 |
|---|---|---|---:|---|
| `guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v` | 22:20:50 | `Ran 239 tests ... OK`，exit 0 | 12.600s（wall 13.545s） | `round2/unittest-full-round2.log` |
| `... -p "test_api.py" ...` | 22:20:55 | `Ran 36 tests ... OK`，exit 0 | 3.894s | `round2/unittest-api-round2.log` |
| `... -p "test_ui_static.py" ...` | 22:20:56 | `Ran 15 tests ... OK`，exit 0 | 0.009s | `round2/unittest-ui-round2.log` |
| `... -p "test_frontend_contract.py" ...` | 22:21:00 | `Ran 18 tests ... OK`，exit 0 | 0.416s | `round2/unittest-contract-round2.log` |
| `python -m py_compile backend/*.py tests/*.py run.py` | 22:22:06 | exit 0，19 文件 | — | `round2/py_compile-round2.log` |

239 = 原有 221 + t10 新增 18 个前端契约测试；36 个 API 测试含损坏 wav keep-alive、500 有界与第二次 keep-alive 请求。**PASS**。

### 12.3 API E2E（post-t10 真实 HTTP，8770）

服务：`cd /d guitar-tab && py.cmd run.py --port 8770 --no-browser --no-fallback`，启动 1.621s；脚本 `round2/verify_api_round2.py`，结果 `round2/api-results.json`（`total=23, passed=23, failed=0, duration_s=3.87`，generated_at 22:00:30）。

| 用例 | 结果 | 关键指标 |
|---|---|---|
| `/api/health` | 200 | 11 键；python 3.12.14 / numpy 2.3.5 / ffmpeg 9.0.2 / `ffmpeg_ok=true` |
| 30s wav 上传 | 200 | wall **1.082s**；`elapsed_ms=1052`；notes 77 / positions 77 / measures 29；ascii 6 行×1423；首字符 eBGDAE；meta 15 键、note 5 键 |
| 30s mp3 上传（ffmpeg 转码 106,657 B） | 200 | wall 1.125s；duration 30.0；notes 77 |
| 损坏 wav | **400** | wall 0.122s（<2s）；`Connection: close`；`code=INVALID_AUDIO`；中文“无法解码音频文件…” |
| 损坏后 keep-alive 继续请求 | 200 | `/api/health` 0.023s，连接未被挂死 |
| 415（不支持媒体类型） | 415 | 0.004s（<2s），`UNSUPPORTED_MEDIA_TYPE` |
| 413（声明 Content-Length 68,158,464） | 413 | 0.004s（<2s），响应首行正确，连接有界 |
| 参数回传 | 200 | meta=(drop_d,2,8,100.0,user)；tab 同步 |
| `/assets/demo_riff.wav` | 200 | 352,844 B，`audio/wav` |
| 路径穿越 / 未知 API / 405 | 404/404/405 | 均按契约拒绝 |
| 临时目录 | 0 残留 | `%TEMP%/guitartab-*` = 0 |

500 有界与 keep-alive 第二次请求由 `tests/test_api.py` 覆盖（`test_internal_error_500_and_server_survives`：<2s、无内部细节泄露、请求后服务继续可用；`test_keepalive_second_request_gets_response`）。**PASS**。

### 12.4 浏览器 E2E（post-t10，8770）

真实 8770 服务 + `?debug=1` 暴露 `window.GTS`。8 张截图均在 `guitar-tab/artifacts/verification/round2/`（尺寸/哈希见 `round2/screenshot-manifest-round2.txt`）：

| 截图 | 尺寸 | 覆盖 |
|---|---|---|
| `01-home-1280.png` | 1280×1405 | 空态首页；health 已连接；播放/导出禁用；docW=1280 无横向溢出 |
| `02-demo-result-1280.png` | 1280×2299 | 载入 demo（`filename=demo_riff.wav`，来自 `/assets`）31 音符/4 小节/8s/120BPM/6 行 TAB/31 指板位置/31 行音符表；load 361ms，meta.elapsed 261ms |
| `03-playback-highlight-1280.png` | 1280×2299 | 暂停 seek 2.2s（activeIndex=8）；播放中 activeIndex=4 时 note-row/TAB-cell/fb-cell 各恰 1 个 `is-active`；TAB 格“2--”、指板 D2 高亮 |
| `04-params-dropd-capo2-1280.png` | 1280×2299 | Drop D + capo2 + 1/8 + BPM100；meta/tab 同步（user，elapsed 253ms）；6 行×102，首字符 eBGDAD |
| `05-error-corrupt-wav-1280.png` | 1280×1467 | 4KB 损坏 wav：163ms 返回中文 400；六统计卡全部“—”，播放/导出/复制禁用，空态恢复 |
| `06-export-copy-toast-1280.png` | 1280×2299 | TXT 782 字符/18 行/17 CRLF；JSON 21,207 字符（meta15/notes31/positions31/measures4/ascii6）；复制 toast“已复制六线 TAB 到剪贴板。” |
| `07-768-width-home.png` | 1280×800 | 同源 768×800 iframe：innerWidth/docW/bodyW=768，overflowX hidden，无横向溢出 |
| `08-768-width-tab.png` | 1280×800 | 768 iframe 滚动至 TAB：TAB 容器 client 716 / scroll 1297（内部滚动），页面仍 768 无溢出 |

补充断言：

- demo 回退：临时 patch `fetch` 令 `/assets/demo_riff.wav` 返回 404，`GTS.loadDemo()` 调用序列为 `/assets/demo_riff.wav` → `/static/demo.wav` → `/api/transcribe`，仍成功得到 31 音符，证明 t10 前端回退生效。
- 导出下载记录：`demo_riff_20261211-220645.txt`（mime `text/plain`）与同名 `.json`（mime `application/json`），文件名含时间戳；TXT 头部 + 六线 ASCII，JSON 可被 `JSON.parse` 解析。
- 768 方法说明：headless 固定 viewport 无法直接 resize，本轮与上一轮一致使用同源 iframe 读取真实 `innerWidth`/`scrollWidth` 并截图；属等效响应式验证，不是真实 768 设备。

**PASS**。

### 12.5 一键启动（post-t10）

脚本 `round2/start_smoke_round2.py`，结果 `round2/start-smoke-round2.json`（generated_at 22:20:21）；真实 console Ctrl+C（`AttachConsole + GenerateConsoleCtrlEvent`），不是 `taskkill` 硬杀。

| 阶段 | 启动方式 | 端口 | 启动耗时 | health | 首页 | Ctrl+C 后端口释放 | 退出码 | 结果 |
|---|---|---|---:|---|---|---|---:|---|
| startcmd-default-8765 | 新控制台 `cmd.exe /c start.cmd` | 8765 | 1.79s | 200，ok=true | 200，11,831 B，标题/JS 正确 | 0.6s | 0 | **PASS** |
| startcmd-fallback-8770 | 同上，先占用 8765 | 8770 | 1.60s | 200 | 200，11,831 B | 0.61s（8770） | 0 | **PASS** |
| runpy-direct-8770 | `.venv\python.exe run.py --port 8770 --no-browser --no-fallback` | 8770 | 1.11s | 200 | 200，11,831 B | 0.6s | 0 | **PASS** |

- 三阶段日志均含启动横幅与“服务已停止”；`start.cmd` 阶段日志另有批处理 `Terminate batch job (Y/N)?` 提示（批处理特性，端口已释放、服务已退出，按验收口径 PASS）。端口释放后对仍驻留的 `cmd.exe` 批处理树执行了 `taskkill /T /F` 清场（批处理提示不自动退出）；run.py 阶段进程自行退出，无需树杀。
- 回退阶段 `listeners_after_stop` 中 8765 的监听是测试注入的 blocker，非残留；`ports_free_after` 三端口均 true、`listeners_after={}`。
- 停止后 8765/8770/8772 无 LISTENING、无 python 进程、`%TEMP%/guitartab-*` 0 残留。**PASS**。

### 12.6 Benchmark sanity（post-t10，快速）

`py.cmd -m backend.benchmark --out .../round2/bench-sanity --seed 2026 --clips 3 --noisy-snr 10`（JSON 经重定向保存）→ clean 223/223、noisy 223/223，**F1=1.0、pitch=1.0**，elapsed 5,172ms；报告 `round2/bench-sanity.json`。完整 12 段主集指标沿用第 4 章（同一产品路径），本轮不再重复长跑。**PASS**。

### 12.7 未修改产品代码与清理（本轮结束）

- `git status --porcelain` 仍只有 `?? .agent-teams/`、`?? guitar-tab/`；产品文件哈希与 t10 绑定 5/5 MATCH，mtime 均早于本轮。
- 本轮写盘范围：`guitar-tab/VERIFICATION.md`、`guitar-tab/artifacts/verification/round2/**`（8 截图、日志、哈希、启动脚本、API 脚本）；没有触碰 `backend/`、`frontend/`、`tests/`、`run.py`、`start.cmd`。
- 端口/进程/临时目录：8765/8770/8772 均无 LISTENING；无 python 服务进程；`%TEMP%/guitartab-*` 与工作区 `guitartab-*` 均为 0；浏览器已 `browser_close`。
- 证据文件：`round2/key-sha256-round2.txt`、`round2/hash-diff-round2.txt`、`round2/git-status-round2.txt`、`round2/screenshot-manifest-round2.txt`、`round2/api-results.{json,md}`、`round2/start-smoke-round2.json`、`round2/bench-sanity.json`、各测试/启动日志。

### 12.8 已知限制（第二轮）

1. **768 响应式**：headless viewport 固定 1280，768 由同源 iframe 验证（读取 iframe 内真实尺寸并截图），非真实 768 设备；无横向溢出结论成立。
2. **start.cmd 批处理提示**：Ctrl+C 后 cmd 可能显示 `Terminate batch job (Y/N)?`；服务已停止、端口已释放，按验收口径通过。
3. **500 触发**：真实 HTTP 无公开的 500 注入入口，500 有界/不泄露/服务存活由 `tests/test_api.py` 覆盖；浏览器错误态用损坏 wav 的 400 验证。
4. **basic-pitch**：本机不可用，`engine=auto` 回退 numpy，meta 带中文 `fallback_reason`（既有环境限制，非本轮回归）。
5. **性能口径**：30s API 本轮 1.082s（服务端 1,052ms），与上一轮 1.106s 属正常波动；benchmark sanity 5,172ms 为 3 段×2（clean+noisy）批量分析总耗时。

### 12.9 第二轮结论

**PASS（第二轮，绑定 post-t10 冻结字节）。** 全量 239 tests + py_compile 通过；API 23/23（含损坏 wav keep-alive 400/Connection: close、415/413 有界、30s wav 1.082s）；浏览器 8 张截图覆盖上传/控件/播放高亮/导出/错误/1280+768；start.cmd 与 run.py 三阶段 health/首页/Ctrl+C 端口释放全部通过；TXT/JSON 导出成功；无产品代码改动、无残留服务。无阻塞项。

---

## 13. R9 最终复验 round 3（post-t10 冻结字节）

### 13.1 复验范围、时间与字节绑定

- 复验时间：**2026-12-11 22:24–22:29（Asia/Shanghai）**。本轮对当前工作区重新执行全量测试/py_compile/benchmark sanity/API/浏览器/一键启动，未复用 round 2 的运行时结论；round 2 仅用于哈希基线对比。
- 写盘范围：`guitar-tab/VERIFICATION.md` 本节 + `guitar-tab/artifacts/verification/round3/**`；产品代码/测试/文档/资产零改动。
- 关键文件 SHA-256/大小（本轮 22:24:18 重算，完整 27 项见 `round3/key-sha256-round3.txt`；与 round2 绑定逐项对比 `round3/hash-diff-round3.txt`：**27/27 相同、diff=0**）：

| 文件 | 大小 (B) | SHA-256 |
|---|---:|---|
| `backend/app.py` | 28,622 | `bfbd302df153c210890e04a12604b3614759b6f6a7a03441af9c01249e12e44d` |
| `frontend/app.js` | 57,309 | `bf01866b531e24bdae393f6748a3767a11bed440b0592e2657025964b50d9942` |
| `SPEC.md` | 58,685 | `761452db098c89e46eda93b99cc8ccf3e5211fad45519f3d1cb23848958eb41b` |
| `README.md` | 16,239 | `51611dc5d3c27ed3dec5042894cc29c64d6c8101b5ba8adaddc1d74e44d92d07` |
| `tests/test_api.py` | 38,355 | `ed758fbc00553d63605cf085a0ce9c3352414cf2428c98acb5924dc0d32f7c34` |

  其它绑定：`frontend/demo.wav` = `assets/demo_riff.wav` = `b226e771…`（352,844 B）；`start.cmd` `608ae1a1…`、`py.cmd` `4a1c21bb…`、`run.py` `227740c5…`；`tests/test_frontend_contract.py` 14,358 B `638124a4…`。
- 产品 mtime：app.py 21:42:30、app.js 21:42:43、README 21:43:34、SPEC 21:44:26、test_api.py 19:15:34，全部早于本轮开始 22:24；`git status --porcelain` 仅 `?? .agent-teams/`、`?? guitar-tab/`（产品目录整体未跟踪，以逐文件哈希绑定）。

### 13.2 全量测试与 py_compile（本轮重跑）

| 命令 | 执行时间 | 结果 | 耗时 | 证据 |
|---|---|---|---|---:|
| `guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab` | 22:24:20 | `Ran 239 tests ... OK`，exit 0 | 12.401s（wall 15.13s） | `round3/unittest-full-round3.log` |
| `guitar-tab\py.cmd -m py_compile guitar-tab/run.py guitar-tab/backend/audio_io.py ... backend/app.py` | 22:24:41 | exit 0（8 个源文件） | — | `round3/py_compile-round3.log` |

- 239 tests = 既有 221 + t10 新增 18 个前端契约测试，本轮一条未跳过、无 failure/error。
- py_compile 使用 `PYTHONPYCACHEPREFIX=<round3>/pycache`，避免在产品目录产生 `__pycache__`；日志已记录该环境变量。**PASS**。

### 13.3 Benchmark 快速 sanity（本轮重跑）

`guitar-tab\py.cmd -m backend.benchmark --out round3/bench-sanity --seed 2026 --clips 3 --noisy-snr 10 --json 1> round3/bench-sanity.json`（`--json` 为 SPEC §4.7 布尔开关，报告重定向保存）：

| 集 | matched / truth | precision | recall | F1 | pitch accuracy |
|---|---|---:|---:|---:|---:|
| clean（clip_01–03，30s） | 223 / 223 | 1.0 | 1.0 | **1.0** | 1.0 |
| noisy（SNR 10 dB） | 223 / 223 | 1.0 | 1.0 | **1.0** | 1.0 |

- 报告 `bench-sanity.json`：`ok=true`、seed=2026、`elapsed_ms=4921`、程序 wall 5.71s；逐段 clip_01/02/03 真值 77/74/72，clean 与 noisy 均 F1=1.0。
- 说明：本轮为交付前快速 sanity（3 段×2），完整 12 段主集指标见第 4 章；同一产品路径、本轮未改动代码。**PASS**。

### 13.4 API E2E（本轮重跑，真实 HTTP 8770）

服务：`cd /d guitar-tab && py.cmd run.py --port 8770 --no-browser --no-fallback`，启动 1.6s；脚本 `round3/verify_api_round3.py`；结果 `round3/api-results.json`（`total=23, passed=23, failed=0, duration_s=4.1`，run wall 4.23s）。

| 用例 | 结果 | 关键指标 |
|---|---|---|
| `/api/health` | 200 | 11 键；python 3.12.14 / numpy 2.3.5 / ffmpeg 9.0.2 / `ffmpeg_ok=true` |
| 30s wav 上传 | 200 | wall **1.028s**；`elapsed_ms=932`；notes 77 / positions 77 / measures 29；ascii 6 行×1423；首字符 eBGDAE |
| 30s mp3 上传（106,657 B） | 200 | wall 0.983s；duration 30.0；notes 77 |
| 损坏 wav | **400** | wall 0.109s（<2s）；`Connection: close`；`INVALID_AUDIO`；中文“无法解码音频文件…” |
| 损坏后 keep-alive 继续请求 | 200 | `/api/health` 0.012s，连接未挂死 |
| 415 / 413 | 415 / 413 | 0.015s / 0.015s（<2s），声明 Content-Length=68,158,464 仍即有界 413 |
| 参数回传 | 200 | meta=(drop_d,2,8,100.0,user)；tab 同步 |
| `/assets/demo_riff.wav` | 200 | 352,844 B，`audio/wav` |
| 路径穿越 / 未知 API / 405 / 空 body / 非法扩展名 / 非法参数 | 404/404/405/400/400/400 | 均按契约拒绝 |
| 临时目录 | 0 残留 | `%TEMP%/guitartab-*` = 0 |

- 500 有界与 keep-alive 第二次请求由 `tests/test_api.py` 覆盖（`test_internal_error_500_and_server_survives`、`test_keepalive_second_request_gets_response`），本轮全量测试已执行。**PASS**。

### 13.5 浏览器 E2E（本轮重跑，真实 8770 + `?debug=1`）

5 张截图存 `guitar-tab/artifacts/verification/round3/`，尺寸/哈希见 `round3/screenshot-manifest-round3.txt`：

| 截图 | 尺寸 | 覆盖 |
|---|---|---|
| `01-demo-result-1280.png` | 1280×2299 | 空态→demo 载入：31 音符/4 小节/8.00s/120BPM/6 行 TAB/31 指板位置/31 行音符表；load 405ms，meta.elapsed 334ms，`docW=1280` 无横向溢出 |
| `02-playback-highlight-1280.png` | 1280×2299 | 播放中 3.2s：note-row/TAB-cell/fb-cell 各恰 1 个高亮（activeIndex 13，TAB“3--”，指板 B3），与音频时钟同步 |
| `03-export-copy-toast-1280.png` | 1280×2299 | TXT 1357 字符/18 行/17 CRLF；JSON 22,319 字符（meta15/notes31/positions31/measures4/ascii6）；复制 toast“已复制六线 TAB 到剪贴板。” |
| `04-768-width-home.png` | 1280×800 | 同源 768×800 iframe：innerWidth/docW/bodyW=768，overflowX hidden，无横向溢出 |
| `05-768-width-tab.png` | 1280×800 | 768 iframe 滚动至 TAB：TAB 容器 client 716 / scroll 1297（内部滚动），页面仍 768 无溢出 |

- 播放断言：`GTS.isPlaying()=true`、audio `paused=false`、`currentTime=1.68s`，此时 `activeIndex=6` 且 note-row/TAB-cell/fb-cell 各 1 个 `is-active`；截图在 3.2s 处再次捕获唯一高亮。
- 导出断言：`triggerExport('txt'/'json')` 下载记录 mime `text/plain`/`application/json`，文件名含时间戳；TXT 18 行（12 头部 + 6 线 ASCII，17 个 CRLF）；JSON 可 `JSON.parse`，meta 15 键、notes 31、positions 31、measures 4、ascii 6。
- 768 方法：headless 固定 1280 viewport 下用同源 iframe 读取真实 `innerWidth`/`scrollWidth` 并截图（等效响应式验证，非真实 768 设备）。**PASS**。

### 13.6 一键启动（本轮重跑，真实 Ctrl+C）

脚本 `round3/start_smoke_round3.py`，结果 `round3/start-smoke-round3.json`（generated_at 22:28:03，`all_pass=true`）；Ctrl+C 为真实 console control event（AttachConsole + GenerateConsoleCtrlEvent），非 `taskkill` 硬杀：

| 阶段 | 启动方式 | 端口 | 启动耗时 | health | 首页 | Ctrl+C 后端口释放 | 退出码 | 结果 |
|---|---|---|---:|---|---|---|---:|---|
| startcmd-default-8765 | 新控制台 `cmd.exe /c start.cmd` | 8765 | 1.72s | 200 | 200，11,831 B，标题/JS 正确 | 0.6s | 0 | **PASS** |
| startcmd-fallback-8770 | 同上，先占用 8765 | 8770 | 1.66s | 200 | 200，11,831 B | 0.6s | 0 | **PASS** |
| runpy-direct-8770 | `.venv\python.exe run.py --port 8770 --no-browser --no-fallback` | 8770 | 1.10s | 200 | 200，11,831 B | 0.6s | 0 | **PASS** |

- 三阶段日志均含启动横幅与“服务已停止”；`start.cmd` 阶段另有批处理 `Terminate batch job (Y/N)?` 提示（端口已释放、服务已退出，按验收口径 PASS）；stop 后 `ports_free_after` 三端口均 true、`listeners_after={}`。
- 回退阶段 `listeners_after_stop` 的 8765 监听是测试注入 blocker（PID 18016），非残留；脚本已关闭。**PASS**。

### 13.7 未修改产品代码与清理（本轮结束）

- 本轮仅写 `guitar-tab/VERIFICATION.md` 与 `guitar-tab/artifacts/verification/round3/**`（5 截图、全部日志、哈希、脚本、报告 JSON）；未触碰 `backend/`、`frontend/`、`tests/`、`SPEC.md`、`README.md`、`assets/`、`run.py`、`start.cmd`、`py.cmd`。
- `round3/key-sha256-round3.txt` 的 27 项与 round2 绑定 **diff=0**；5 个关键文件哈希全部相同；`git status --porcelain` 仍只有 `?? .agent-teams/`、`?? guitar-tab/`。
- 结束态：8765/8770/8772 均无 LISTENING；无 python 服务进程；`%TEMP%/guitartab-*` 与工作区 `guitartab-*` 均为 0；浏览器已 `browser_close`。证据 `round3/final-cleanup-round3.txt`。

### 13.8 已知限制（round 3）

1. **768 响应式**：headless viewport 固定 1280，768 由同源 iframe 验证（读取 iframe 内真实尺寸并截图），非真实 768 设备；无横向溢出结论成立。
2. **start.cmd 批处理提示**：Ctrl+C 后 cmd 可能显示 `Terminate batch job (Y/N)?`；服务已停止、端口已释放，按验收口径通过。
3. **500 触发**：真实 HTTP 无公开 500 注入入口，500 有界/不泄露/服务存活由 `tests/test_api.py` 覆盖；浏览器错误态由损坏 wav 的 400 覆盖。
4. **benchmark sanity**：本轮只跑 3 段×2 快速 sanity；完整 12 段主集指标见第 4 章（同一产品路径，本轮未改代码）。
5. **basic-pitch**：本机不可用，`engine=auto` 回退 numpy，meta 带中文 `fallback_reason`（既有环境限制，非本轮回归）。

### 13.9 第三轮结论

**PASS（round 3，绑定 post-t10 冻结字节）。** 当前字节重跑全量 239 tests/12.401s + py_compile 通过；benchmark sanity clean/noisy 各 223/223、F1=1.0；API 23/23（含 30s wav 1.028s、mp3 0.983s、损坏 wav 0.109s+`Connection: close`、415/413 有界、keep-alive 存活）；浏览器 5 张截图覆盖 demo/播放高亮/TXT+JSON 导出/1280+768 无溢出；start.cmd 与 run.py 三阶段 health/首页/真实 Ctrl+C 端口释放全部通过；产品 27 项哈希与 round2 绑定 diff=0，仅改报告与 round3 证据，结束态无端口/进程/临时残留。无阻塞项，可交付。
