# GuitarTab Studio —— 音频转电吉他 / 木吉他 TAB（本地离线版）

把一首音乐音频（`.wav` / `.mp3` / `.flac` / `.m4a` / `.ogg` / `.webm` 等；本地文件、音频直链或安卓系统分享）变成**电吉他或木吉他的六线 ASCII TAB + 指板位置**：
服务端用 Python 3.10+（推荐 3.12）+ numpy（可选 scipy / soundfile / librosa）完成解码、底噪抑制、起音检测、单音旋律提取、
吉他指法动态规划与 TAB 渲染；浏览器端提供中文单页界面（波形、音符表、TAB、指板、播放高亮、TXT/JSON/PDF 导出），
并新增可折叠结果卡片、和弦解读与效果器分析（实验性/启发式，仅供参考；含逐项依据、建议信号链与风险提示）。

- **本地运行**：默认只监听 `127.0.0.1`；可选 `--lan` 让同一局域网的手机访问（见 §1.4），无需云服务、账号或数据库。
- **离线运行**：启动后不访问任何 CDN / 外部网络；前端零构建（原生 HTML/CSS/JS）。
- **手机可用**：响应式单列布局、PWA 图标/主屏幕、麦克风录音或手机录音后上传。
- **样本历史**：最近成功选择的 5 个音频自动保存在本机（Web/安卓用浏览器 IndexedDB v2，自动兼容 v1 升级、展示时长/BPM/模式/技巧数摘要、同模式同参数零请求即时恢复、配额异常自动降级；桌面复制到本机历史目录），可一键重新载入或逐条删除，不上传网络。
- **细化指法与技巧识别**：新增 `backend/techniques.py` 识别上/下滑音（`/` `\`）、击弦（`h`）、勾弦（`p`）、推弦（`b`）、揉弦（`~`）、闷音（`PM`），完成同弦对齐、左手 4 品把位框、0–4 手指分配与 3 字符对齐的技巧标注 TAB；`frontend/app.js` 支持波形/TAB/指板/音符表四向联动高亮、把位框与技巧路径显示、技巧分类筛选、乐句循环及 `←`/`→`/`Esc` 快捷键。
- **多来源音频导入**：上传卡片新增「粘贴音频直链」输入框，后端 `POST /api/import/url` 仅支持公网 http/https 音频直链（不解析音乐/视频平台分享页，不使用登录态/Cookie/yt-dlp，不绕过平台风控或版权限制，并拒绝本机/局域网/保留地址），下载后自动探测格式、时长、采样率与声道（`POST /api/audio/info`）再进入分析；安卓端同时支持从微信、文件管理器等系统「分享」音频文件或文本链接到 App，也可在页面粘贴直链导入；后端支持 wav / mp3 / flac / m4a / m4b / ogg / oga / opus / webm / aac / wma / aiff / aif / amr / 3gp / mp4 / mkv / mov / mp2 / mpga / caf 等（非 WAV 依赖 ffmpeg），独立 UI 预览包对直链导入给出明确提示。
- **独立 UI 前端包**：`dist/GuitarTabStudio-ui-standalone.zip`（由 `tools/package_ui.py` 生成）附带零依赖 `ui-adapter.js`，支持双击离线预览或接入真实后端。
- **电吉他 / 木吉他**：可选乐器模式；木吉他按原声模式给出和弦、指板与音色参考（效果器参数标注为“仅作音色参考”）。
- **模式切换**：顶栏两块模式卡片分别写明电吉他（冷蓝，效果器分析优先）与木吉他（暖绿，和弦/参数优先）。当前模式、可做事项和重点卡片会一起切换。切换后立即清除另一种模式的旧结果，再按当前模式重新分析；分析、谱面、效果器分析和导出都跟当前模式走。同一会话记住当前模式。PDF 标明当前是木吉他还是电吉他。
- **PDF 导出**：六线 TAB 谱 PDF（曲目信息、和弦解读、分小节六线谱、分析提示）与效果器分析 PDF（置信度、建议效果链、6 项参数与分项依据、特征明细、风险提示）；Web/安卓/桌面均可导出，中文可检索复制。
- **环境适配**：Windows（`.cmd`）与 POSIX（`.sh`：macOS/Linux）启动器自动发现 Python + numpy 与 ffmpeg；网页端显示当前环境（在线/离线引擎、安全上下文、录音能力），录音失败自动降级；桌面版在 macOS/Linux 自动选择 `afplay`/`paplay`/`aplay`/`ffplay` 试听。
- **桌面版稳定性**：单实例运行（重复打开会聚焦已有窗口）、分析/波形回调统一回主线程、窗口恢复/切换/移动后强制重绘，避免 Windows 上 Tk 子控件出现局部黑块；监听异常断开后自动重新抢占单实例锁。
- **安卓离线版**：`android/` 提供 WebView + Pyodide 离线 APK（`dist/GuitarTabStudio-android-3.2-offline.apk`，音频分析全部在手机上完成，含技巧识别与四向联动界面、原生 `AudioRecord` 录音、系统分享接收与受控的音频直链代理导入，见 `android/README.md`）。
- **单声部**：v1 面向“主导旋律/单音 solo”；复音混音只做最佳努力，并在 `meta.warnings` 中说明。

---

## 1. 快速开始

### 1.1 安装依赖（可选，推荐第一次运行前执行一次）

```bat
guitar-tab\setup_deps.cmd
```

macOS / Linux：在仓库根执行 `sh guitar-tab/setup_deps.sh`（或 `./guitar-tab/setup_deps.sh`，首次需先 `chmod +x`）。

该脚本会：

1. **自动发现可用的 Python 3**（顺序：`GUITARTAB_PYTHON`/`GT_PYTHON` → 项目 `.venv` → `py.exe -3` → `python.exe` → DSH 运行时），
   并校验能 `import numpy`；找不到时给出安装提示。
2. 若没有 `.venv`，用找到的解释器创建 `guitar-tab\.venv`（`--system-site-packages`，可直接复用已有 numpy）；
3. 缺少 numpy 时按 `guitar-tab\requirements.txt` 安装（numpy 必选；scipy / soundfile / librosa 为可选增强）；
4. 通过后端统一探测 ffmpeg（`GUITARTAB_FFMPEG`/`FFMPEG`、PATH、WinGet/choco/scoop 与常见安装目录），并打印结果。

网络受限时，可选依赖安装失败**只警告、不阻塞**：主流程会自动回退到“仅 numpy + 标准库”的实现，
验收指标不变（见 §10）。首次安装可能联网；安装完成后整个软件可离线运行。

> **换机器/换盘符**：脚本与后端不含写死的用户目录；可用 `GUITARTAB_PYTHON`、`GUITARTAB_PYTHONW`、
> `GUITARTAB_FFMPEG`、`GT_ANDROID_BUILD`、`ANDROID_SDK_ROOT`/`ANDROID_HOME`、`JAVA_HOME` 覆盖自动发现。
> 不装虚拟环境也可直接启动：`py.cmd` 会优先 `.venv`，否则依次尝试上述解释器（见 `docs/ENV.md`）。
> POSIX 下对应 `py.sh` / `setup_deps.sh` / `start.sh` / `start-mobile.sh` / `start-desktop.sh`，同样支持 `GUITARTAB_PYTHON`/`GT_PYTHON` 与 `.venv`。

### 1.2 启动

双击：

```bat
guitar-tab\start.cmd
```

或命令行：

```bat
guitar-tab\py.cmd run.py
```

macOS / Linux：`sh guitar-tab/start.sh`（或 `./guitar-tab/start.sh`）。

启动后会自动打开默认浏览器（默认地址 `http://127.0.0.1:8765/`）。
常用参数：

```bat
guitar-tab\py.cmd run.py --no-browser          :: 不自动开浏览器（适合脚本/远程终端）
guitar-tab\py.cmd run.py --no-fallback         :: 端口被占用时直接失败，不回退
guitar-tab\py.cmd run.py --port 9000           :: 指定端口
```

端口回退顺序：`8765` → `8770` → `8772` → `8766..8775`（去重；可用 `--no-fallback` 关闭）。
服务只监听 `127.0.0.1`，不要暴露到公网。

### 1.3 使用界面

1. 点击「选择音频」或把文件拖到虚线区域；也可以点击「载入示例」直接体验（见 §7 演示资产）。
2. 等待分析完成：进度条依次经过“解码 → 起音 → 音高 → 指法/TAB”；成功后显示波形、音符表、六线 TAB 和指板图，
   以及新增的「和弦解读」（调性、进行、按法图）与「效果器分析」（失真/音色/混响/延迟/压缩/噪声门参考）面板。
   效果器面板显示置信度、逐项判定等级与依据（如波峰因数、削波比例、频段占比、延迟毫秒/相关度、动态范围、底噪 dBFS）、
   「建议效果链（按信号流顺序）」（● 启用 / ○ 未启用，灰显为当前信号中未启用）与风险提示（过载削波、节拍与延迟重合、木吉他原声参考等）。
   页面顶部「环境」行显示运行方式（在线后端/离线引擎）、Python/numpy、安全上下文与录音可用性，便于判断手机网页录音为何不可用。
3. 顶部两块模式卡片可切换电吉他 / 木吉他（也可在参数卡选乐器）。电吉他模式是冷蓝界面，重点看效果器分析、建议效果链和 TAB；木吉他模式是暖绿界面，重点看调弦、变调夹、和弦解读和指法。切换后旧结果立即清空，再按新模式重新分析。
4. 修改 **调弦 / 变调夹 / 量化 / BPM** 后会自动重新请求并刷新 TAB 与指板。
5. 播放：点击播放按钮（或按空格）播放上传的音频，波形、当前音符行、TAB 列与指板位置同步高亮；拖动进度条可跳转。
6. 导出：TXT（含中文头部 + 六线 TAB）与 JSON（完整接口响应，含 `analysis`）；可复制 TAB 文本；
   「导出 PDF」输出当前结果的六线 TAB 谱 PDF，「导出效果器分析 PDF」输出效果器分析 PDF（效果器分析卡片提供入口）。切换模式或重新分析时会先清空旧的效果器分析结果。
7. 折叠：每张结果卡片右上角的「折叠/展开」可单独收起，顶部「全部折叠/全部展开」可一键切换；
   折叠状态保存在浏览器 LocalStorage，刷新后保持。

### 1.4 手机 / 平板访问（局域网）

**方式 A：局域网直连（推荐同一 Wi-Fi 下使用）**

```bat
guitar-tab\start-mobile.cmd
```

或：

```bat
guitar-tab\py.cmd run.py --lan
```

启动横幅会打印形如 `http://192.168.x.x:8765/` 的手机访问地址；在手机浏览器打开即可。
首次启动时 Windows 防火墙可能询问，请选择“专用网络”允许。`--lan` 会监听 `0.0.0.0`，
**服务没有登录鉴权**，请只在可信局域网内临时使用，用完关闭窗口。

**方式 B：手机录音后上传**

用手机系统录音机录一段清晰的单音旋律（m4a/mp3/wav 等），在手机浏览器页面中选择文件上传即可。
页面已适配 390px 等手机宽度：上传、参数、结果、TAB 均为单列，TAB 与指板支持横向滚动，底部有「↓ TAB」浮动按钮可快速跳到结果。

> **浏览器安全策略**：除 `localhost` 外，普通 `http://` 页面会禁止麦克风。因此：
> - 在电脑本机 `http://127.0.0.1:8765/` 可以点「● 录音」直接录；
> - 手机通过局域网 http 打开时，请用系统录音机录好后上传（页面对此有提示）；
> - 若要手机网页直接录音，需要 HTTPS 部署（v1 不提供证书/云部署）。

**方式 C：安装安卓离线版 APK（推荐：手机上完全离线分析）**

APK 位于 `guitar-tab/dist/GuitarTabStudio-android-3.2-offline.apk`（约 10.5 MiB）。安装后**不再需要电脑**：
APP 内置 Python 3.13（Pyodide/WebAssembly）与 numpy，音频解码、TAB、和弦解读、效果器分析全部在手机本地完成；
支持 wav / mp3 / flac / m4a / m4b / ogg / oga / opus / webm / aac / 3gp / mp4 等与原生麦克风录音（直出 WAV，不依赖 WebView 编码）；可接收系统「分享」的音频文件或文本链接，也可在页面粘贴音频直链导入（仅支持可直接下载的音频链接，不解析音乐平台分享页，不使用登录态/Cookie，不绕过平台风控或版权限制；请使用平台官方导出或导入你有权使用的本地文件/直链）；TXT/JSON/PDF 导出保存到系统「下载/GuitarTab」；支持木吉他/电吉他模式切换与两类 PDF 导出。
首次打开需几秒加载内置引擎；建议 Android 8+ 且「Android System WebView」可更新（需支持 WebAssembly）。
详细安装、导出路径与限制见 `android/README.md`。

> 说明：APK 使用 debug 签名（自用/内测）；旧版 APK（1.0 局域网客户端、2.0–2.9、3.0、3.1 离线版）已按清理规则删除，避免误装。3.2 与 3.1/3.0 使用同一调试签名，可直接覆盖升级；若手机仍安装 2.9 或更早版本，需先卸载（签名不一致无法覆盖安装，卸载会清除本机样本历史）。

**添加到主屏幕（PWA）**：页面提供 `manifest.webmanifest` 与 192/512/maskable/Apple Touch 图标，
Android Chrome 菜单、iPhone Safari「分享 → 添加到主屏幕」可生成独立图标；v1 不注册 service worker，
因此不提供离线缓存（服务仍需开着）。

### 1.5 桌面版（独立于浏览器）

```bat
guitar-tab\start-desktop.cmd
```

或（控制台版，便于看日志）：

```bat
guitar-tab\py.cmd desktop.py
guitar-tab\py.cmd desktop.py path\to\audio.wav
```

- 原生 **Tkinter** 窗口，不启动 HTTP 服务、不依赖浏览器；与网页版共用同一后端分析代码，结果一致。
- 布局与网页美化对齐：实色底、1px 边框、收紧间距、模式卡片（电声/原声说明）以及效果器分析两列卡片。电吉他冷蓝 `#4eb6e8`、木吉他暖绿 `#6fbf8d` 保持不变。
- **高 DPI 清晰渲染**：启动即启用 DPI 感知，并按系统缩放统一放大字体、控件与画布（150% 时窗口约 1860×1110），不再被 Windows 整窗位图拉伸而发虚；100%/125%/150% 均按同一设计比例布局。
- 顶部按钮：试听 / 录音 / 打开音频 / 载入示例 / 开始分析；快捷键：`Ctrl+O` 打开、`Ctrl+Enter` 分析、`F5` 载入示例、空格暂停/继续试听。
- 可直接点击「● 录音」通过系统麦克风录音（Windows 走 `winmm.dll` 直出 WAV，macOS/Linux 走 `ffmpeg`/`arecord`），实时显示音量电平条并支持取消；停止后自动加入样本历史并分析。
- 可把音频文件拖进窗口导入；分析前会按需做底噪抑制。
- **单实例与界面稳定**：同一时间只运行一个桌面版实例；再次双击快捷方式会恢复并聚焦已有窗口，不会叠加两个窗口。波形与分析的线程回调统一进入主线程队列，过期的分析/波形结果自动丢弃；窗口恢复、切换、移动或空闲 3.5 秒后会触发 Windows 原生 `RedrawWindow` 重绘，修复 Tk 子控件局部黑块/文字残缺。
- 效果器标签页显示置信度、逐项等级与依据、建议效果链（● 启用 / ○ 未启用，灰显为未启用）与风险提示；旧版分析结果（无 `details`/`chain`）仍可正常显示。
- 右侧为六线 TAB、音符表、和弦解读 / 效果器分析 / 指板位置三个标签页；左侧为音频信息、参数、摘要与波形。
- **音符常态折叠**：默认只展示前 5 行（标题显示总条数），点「展开全部」只加载更多行，
  列表高度固定、内部滚动——展开不会拉长窗口或推挤下方内容。
- 试听：Windows 用 `winsound`；macOS 用 `afplay`；Linux 依次尝试 `paplay`/`aplay`/`ffplay`（均缺失时提示改用网页版）。播放前写成临时 WAV，支持暂停、点击波形定位，并联动波形指针、音符、TAB 与指板。可导出 TXT / JSON / PDF。
- 启动：Windows 用 `start-desktop.cmd`；macOS/Linux 用 `sh guitar-tab/start-desktop.sh`（也支持 `GUITARTAB_PYTHONW`/`GT_PYTHONW` 与 `.venv`）。
- 截图验收（开发用）：

```bat
guitar-tab\py.cmd desktop.py assets\demo_riff.wav --screenshot artifacts\desktop\desktop-main.png --expand-notes --tab chords
```

安装目录中的 `desktop.py` 与 `start-desktop.cmd` 随 Web 版一并同步，桌面快捷方式「GuitarTab Studio 桌面版」直接启动。

---

## 2. 参数说明

| 参数 | 取值 | 默认 | 说明 |
|---|---|---|---|
| 调弦 `tuning` | `standard` / `drop_d` / `eb_standard` / `d_standard` | `standard` | 标准、Drop D、降半音（Eb）、D 标准；空弦音高见 `backend/tab.py` 的 `TUNINGS` |
| 变调夹 `capo` | `0..12` | `0` | 所有空弦整体升高 `capo` 半音；`fret = midi - open - capo` |
| 量化 `quantize` | `0` / `4` / `8` / `16` / `32` | `16` | 0=不吸附；4=四分、8=八分、16=十六分、32=三十二分音符 |
| 速度 `bpm` | `30..300` 或留空 | 自动 | 留空时由起音序列估计；手动值会写入 `meta.tempo_source="user"` |

约束：单音（不重叠）、音符不超过所选调弦 + 变调夹的音域（超界音跳过并写入 warning）、
TAB 每格固定 3 字符、品位 0 使用 `0`。

---

## 3. 输出与导出

- **TAB**：`<弦名>|` + 每小节格串 + `|`，弦顺序 `e B G D A E`（1 弦在前）；整曲行与 `measures[].ascii` 逐字符一致。
- **TXT 导出**：中文头部（文件名/时长/采样率/速度/调弦/变调夹/量化/音符数/导出时间）+ 六线 TAB，
  UTF-8 无 BOM、`\r\n` 换行；文件名 `<原文件名去扩展名>_<YYYYMMDD-HHMMSS>.txt`。
- **JSON 导出**：`POST /api/transcribe` 的完整成功响应（`ok` / `meta` / `notes` / `tab` / `analysis`），
  `analysis.chords` 为调性/和弦段/进行/按法图，`analysis.effects` 为效果器启发式参数；
  文件名 `<原文件名去扩展名>_<YYYYMMDD-HHMMSS>.json`（与 TXT 使用同一 stem，见 SPEC §6.7）。
- **PDF 导出**：
  - 六线 TAB 谱（`kind="tab"`）：曲目信息、木吉他模式下的和弦解读、分小节六线 TAB（每小节 6 条弦线，品位数字对位）、分析提示；自动分页。
  - 效果器分析（`kind="effects"`）：曲目信息、置信度与摘要、建议效果链、6 项参数及分项依据、音频特征明细、风险提示。
  - 在线通过 `POST /api/export/pdf`（`{"kind","result","filename"}`，返回 `application/pdf`，上限 16 MB）；安卓离线版走本地 Pyodide 生成并经 `saveBase64` 保存到「下载/GuitarTab」。
  - 默认文件名 `<原文件名去扩展名>_<YYYYMMDD-HHMMSS>_tab.pdf` 或 `_effects.pdf`；PDF 内嵌 Noto Sans SC 子集，中文可检索复制（SPEC §6.7、§22）。
- 多扩展名只去掉最后一段：`solo.v2.wav` → `solo.v2_20261211-140000.txt`。

---

## 4. 目录结构

```text
guitar-tab/
├── SPEC.md                  # 唯一契约：模块签名 / HTTP-JSON / DSP 参数 / TAB 规则 / 验收阈值
├── README.md                # 本文件（安装、启动、使用、限制、测试、FAQs）
├── py.cmd                   # Python 统一入口（设置 PYTHONPATH / PYTHONUTF8，优先 .venv）
├── start.cmd                # 一键启动（chcp 65001 + py.cmd run.py）
├── start-mobile.cmd         # 手机访问：py.cmd run.py --lan（监听 0.0.0.0 并打印局域网地址）
├── start-desktop.cmd        # 桌面版启动（pythonw + desktop.py，无控制台窗口）
├── android/                 # 安卓离线版源码：WebView 壳、本地资源服务器、Pyodide 打包与 APK 构建脚本
├── dist/                    # 交付安装包（GuitarTabStudio-android-3.2-offline.apk、GuitarTabStudio-ui-standalone.zip）与 SHA256SUMS
├── desktop.py               # 桌面版（Tkinter）：原生窗口、折叠音符、分析标签页、截图验收模式
├── setup_deps.cmd           # 可选依赖安装（创建 .venv，网络失败不阻塞）
├── requirements.txt         # numpy 必选 + scipy/soundfile/librosa 可选增强（锁定版本）
├── run.py                   # HTTP 服务启动器（端口回退、自动开浏览器）
├── backend/
│   ├── audio_io.py          # 解码：wav 标准库；mp3/flac/m4a/ogg/webm 等走 ffmpeg → 22050Hz mono 临时 WAV；ffprobe 元数据探测
│   ├── media_import.py      # 公网音频直链/聊天文本提取与安全下载（拒绝平台分享页/内网地址，64 MB 限制）
│   ├── mic_record.py        # 跨平台纯标准库麦克风录音（Windows waveIn / macOS ffmpeg / Linux arecord）
│   ├── onset.py             # 起音检测（谱通量 + 峰值）与 BPM 估计
│   ├── pitch.py             # YIN 音高追踪、八度纠错、音符切分
│   ├── tab.py               # 四套调弦 + capo、指法 DP、六线 ASCII TAB
│   ├── transcribe.py        # 编排：解码→onset→pitch→tab，组装 meta/notes
│   ├── benchmark.py         # 合成吉他音、基准数据集、评分与 CLI
│   ├── pdf_export.py        # 纯标准库 PDF 生成（TAB 谱 / 效果器分析）
│   ├── pdf_font.py          # 内嵌 Noto Sans SC 子集（zlib+base64，自动生成）
│   └── app.py               # 标准库 ThreadingHTTPServer（/、/static、/assets、/api/*）
├── frontend/
│   ├── index.html           # 中文单页（含 manifest/移动端 meta）
│   ├── styles.css           # 样式（无外部字体/CDN；1023/768/480 响应式）
│   ├── app.js               # 上传、参数、播放高亮、录音、导出（原生 JS）
│   ├── manifest.webmanifest # PWA manifest（名称/图标/主题色）
│   ├── icon-192.png         # PWA 图标
│   ├── icon-512.png         # PWA 图标
│   ├── icon-512-maskable.png# Android maskable 图标
│   ├── apple-touch-icon.png # iOS 主屏幕图标
│   └── demo.wav             # 旧版 /static 示例回退（与 assets/demo_riff.wav 同一份字节）
├── assets/
│   └── demo_riff.wav        # 演示 riff（8 s / 22050Hz / mono / 16-bit），页面优先加载 /assets/demo_riff.wav
├── tests/                   # unittest：audio_io/onset/pitch/tab/transcribe/api/pdf/ui_static/frontend_contract/desktop_ui/portability
├── docs/ENV.md              # 本机环境勘察记录（Python/ffmpeg/浏览器/端口等）
├── docs/MOBILE.md           # 手机访问/录音/PWA/排障说明
├── docs/PDF_EXPORT.md       # PDF 导出接口、字体子集与重建说明
├── artifacts/               # 运行产物（bench、demo、验收截图等；已 gitignore）
└── .venv/                   # 可选虚拟环境（已 gitignore）
```

`assets/demo_riff.wav` 由 `backend.benchmark --demo` 生成；`frontend/demo.wav` 是旧路径兼容副本，
两者内容一致，页面先请求 `/assets/demo_riff.wav`，失败再回退 `/static/demo.wav`（见 §7）。

---

## 5. 测试

全量回归（产品冻结前的验收命令）：

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_*.py" -v
```

当前全量 **409 项**测试覆盖 Web/分析、桌面、录音输入、音频信息探测/链接导入与合规边界、移植性、PDF、模式切换、效果器分析、桌面布局、单实例/界面稳定性、底噪抑制、转写精度与和弦解读契约。
本轮合入模式切换与效果器分析后，继续做结果一致性、导出与界面优化。

安卓离线版没有 JVM/真机单测：`build_apk.ps1` 构建后检查 APK 内资源（`assets/www`，含 `pyodide/` 与 `backend/`）、
签名（v2/v3）、`aapt2 dump badging` 与 `dexdump`；离线前端另用 Chromium 以 `?offline=1` 跑通 demo 并与桌面 golden 对比。
Android 真机安装与系统分享链路需在设备上自验；安装步骤见 `android/README.md`。

按文件运行：

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_tab.py" -v
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_api.py" -v
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_ui_static.py" -v
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -p "test_frontend_contract.py" -v
```

语法检查：

```bat
guitar-tab\py.cmd -m py_compile guitar-tab\backend\audio_io.py guitar-tab\backend\onset.py guitar-tab\backend\pitch.py guitar-tab\backend\tab.py guitar-tab\backend\transcribe.py guitar-tab\backend\benchmark.py guitar-tab\backend\app.py guitar-tab\run.py
```

`tests/test_frontend_contract.py` 是 t10 新增的前端契约与交付完整性回归：
覆盖 README/演示资产/`/assets` 路由、空格键防误触（F1）、失败上传清空结果（F2）、
超长文件名边界（F3）、`window.GTS` 调试门控（F12）、导出命名与 SPEC 示例一致性等。

---

## 6. Benchmark（合成吉他 + 已知真值）

```bat
:: 默认 3 × 30 s clean + 评分（结果写 guitar-tab/artifacts/bench/report.json）
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/bench --seed 7

:: 加噪集（SNR 10 dB）
guitar-tab\py.cmd -m backend.benchmark --noisy-snr 10 --seconds 30 --clips 3

:: 机器可读报告：--json 是布尔开关（stdout 输出 JSON），需要保存时用重定向
guitar-tab\py.cmd -m backend.benchmark --out guitar-tab/artifacts/bench --seed 7 --json > guitar-tab/artifacts/bench/stdout.json
```

注意：`--json` **不接受路径参数**（写 `<out>/report.json` 由程序完成）；`--json <path>` 会报
`unrecognized arguments`（t8 验收命令曾误用；SPEC §4.7 与本节以布尔开关为准）。

生成/刷新演示音频（同时写入 `assets/demo_riff.wav`）：

```bat
guitar-tab\py.cmd -m backend.benchmark --demo --out guitar-tab/artifacts/demo/bench --clips 1 --seconds 5 --seed 7
```

---

## 7. 演示资产与路径

- **电吉他 canonical**：`guitar-tab/assets/demo_riff.wav`，服务路由 `GET /assets/demo_riff.wav`（`audio/wav`，`max-age=3600`）。
- **木吉他 canonical**：`guitar-tab/assets/demo_acoustic.wav`（8.0 s / 22050Hz / mono / 16-bit / 352,844 B，C–Am–F–G 扫弦），
  路由 `GET /assets/demo_acoustic.wav`；「载入示例」按当前乐器自动选择。
- **兼容回退**：`guitar-tab/frontend/demo.wav`，服务路由 `GET /static/demo.wav`（旧版页面路径，仅电吉他示例）。
- 页面逻辑：电吉他先请求 `/assets/demo_riff.wav`，木吉他先请求 `/assets/demo_acoustic.wav`；失败再请求 `/static/demo.wav`；
  两者都缺失时错误条给出修复命令 `guitar-tab\py.cmd -m backend.benchmark --demo ...`。

---

## 8. 调试接口（`?debug=1`）

默认页面**不挂载**调试对象。需要自动化/排查时在地址后加 `?debug=1`：

```text
http://127.0.0.1:8765/?debug=1
```

此时 `window.GTS` 提供：`loadFile(file)`、`loadDemo()`、`transcribe()`、`setParams({tuning,capo,quantize,bpm})`、
`seekTo(t)`、`play()`、`pause()`、`isPlaying()`、`activeIndex()`、`snapshot()`、`exportTexts()`、
`triggerExport('txt'|'json')`、`downloads`、`clearDownloads()`、`copy()`、`hideError()`、`refreshHealth()` 等。
未加 `?debug=1` 时 `window.GTS` 为 `undefined`，避免普通用户误触内部状态。

---

## 9. 离线与依赖说明

- **硬依赖**：Python 3.10+（推荐 3.12）+ numpy；mp3/flac/m4a/ogg 解码需要 **ffmpeg**（WAV 不需要）。
  `py.cmd` 设置的 `PYTHONPATH`/`PYTHONUTF8=1` 是运行前提（见 `docs/ENV.md`）。
- **可选增强**：scipy（重采样/滤波）、soundfile（快速读写）、librosa（谱通量/评测）——缺失自动回退，不影响功能与阈值。
- **basic-pitch**：SPEC §10 预留的可选引擎；本机 TensorFlow 依赖未安装成功，因此默认 `engine=auto`
  会回退 numpy，并在 `meta.engine.fallback_reason` 写中文原因（`engine=numpy` 时为 `null`）。前端会显示该提示。
- **运行期离线**：页面不引用任何 CDN/外部字体/远程脚本；只有首次 `setup_deps.cmd` 需要联网。
- **本地安全**：默认仅绑定 `127.0.0.1`；上传限制 64 MB；临时目录响应前删除；文件名只取 basename 且仅用于展示。
- **手机访问**：默认仍只监听本机；只有 `start-mobile.cmd` / `--lan` 才监听 `0.0.0.0`，且服务没有登录鉴权，请只在可信局域网临时使用。局域网普通 http 下浏览器会禁用麦克风（见 §1.4），文件上传不受影响。
- **安卓离线版（3.2）**：WebView + Pyodide/CPython 3.13 + numpy，全部计算在手机本地完成；内置原生 `AudioRecord` 录音（直出 WAV）；单文件 APK，无需联网/电脑；
  支持电吉他/木吉他与 7 套调弦、模式切换与两类 PDF 导出，并同步最新技巧识别（`backend/techniques.py`）与四向联动界面；接收系统分享的音频/文本与受控的音频直链代理导入（仅公网音频直链，不解析平台分享页，不使用登录态/Cookie）。
  限制：WebView 必须支持 WebAssembly（旧机型需更新 Android System WebView）；首次加载约数秒；内存占用约 300 MB；
  导出 TXT/JSON/PDF 到「下载/GuitarTab」；APK 为 debug 签名（自用/内测）；本机无真机可做安装验证（详见 `android/README.md`）。

---

## 10. v1 限制（明确非目标）

- 只处理**单声部**主导旋律；复音/和弦/混音只能“最佳努力”，不保证准确，结果会带 warning。
- 新增的**和弦解读**是「8 分音符 chroma 模板 + Krumhansl 调性」启发式：适合三和弦/七和弦原位与转位，对强失真、加音、转调频繁的片段可能把和弦名判错；界面标注「实验性」，以听觉为准。
- 新增的**效果器分析**是单声道音频的启发式分析（失真/音色/混响/延迟/压缩），不是真实设备建模；调制（合唱/镶边）因单声道难以区分暂不输出，延迟在节拍重合或回声强度接近原音时可能无法确认。仅供参考。
- 不支持 MusicXML / Guitar Pro / 多轨分轨 / 鼓/贝斯分轨。
- 不做移动端原生 App（提供手机浏览器适配，见 §1.4）、云部署、账号或数据库；不做实时流式转写。
- 起音/音高对强混响、失真、快速扫拨、极端降调可能不稳；建议用清晰单音 solo 或 demo riff 体验。
- 浏览器导出依赖 Blob 下载；部分浏览器的剪贴板 API 需要用户授权（失败会提示手动复制）。

---

## 11. 常见问题（FAQ）

**Q：上传后提示“无法解码音频文件”？**
确认扩展名属于支持范围（常见 wav / mp3 / flac / m4a / ogg / webm；后端另支持 m4b / oga / opus / aac / wma / aiff / aif / amr / 3gp / mp4 / mkv / mov / mp2 / mpga / caf，实际取决于 ffmpeg 解码器）；损坏/截断文件或过短/过长音频会返回 400 `INVALID_AUDIO`（前端清空旧结果并显示中文错误）。
WAV 必须为 PCM；其它格式需安装 ffmpeg。

**Q：可以直接粘贴音乐/视频链接或聊天里收到的音频吗？**
- 网页/桌面：上传卡片中的「粘贴音频直链」支持公网 http/https 音频直链；若链接是 HTML 页面或音乐/视频平台分享页，会提示改用本地音频、官方导出或你有权使用的音频直链。服务端/桌面和安卓一样不解析平台分享页，不使用登录态/Cookie/yt-dlp，不绕过平台风控或版权限制。
- 安卓：在微信、文件管理器、音乐 App 等选择「分享 / 用其他应用打开」→ GuitarTab Studio 即可导入音频文件或文本链接（先复制到应用缓存，≤64 MB）；也可在 App 上传卡片粘贴直链。请仅导入你有权使用的内容。
- 分析前会通过 `/api/audio/info` 或 WebView 解码探测格式、时长、采样率与声道；独立 UI 预览包（无后端）仅提示错误，不执行链接下载。

**Q：提示未找到 ffmpeg（500 `FFMPEG_MISSING`）？**
按以下顺序自动探测：`GUITARTAB_FFMPEG`（可执行文件或目录）→ `FFMPEG` → `PATH` → `%LOCALAPPDATA%\Python\bin` →
WinGet Links/包目录 → Program Files / chocolatey / scoop / `C:\ffmpeg\bin` → 项目 `tools\ffmpeg`。
也可手动把 ffmpeg 放进 PATH 后重启页面；仅 WAV 时可不装 ffmpeg。

**Q：为什么 `engine` 显示“已回退 numpy”？**
`basic-pitch` 未安装（本机 TensorFlow 不可用）。这是预期回退，不影响 numpy 主流程指标；见 SPEC §10。

**Q：TAB 与我听到的旋律不完全一致？**
v1 是单声部主导旋律提取：混音、强失真、和弦会干扰；可尝试量化 1/8 或 1/16、调整 BPM/变调夹，或换清晰音频。

**Q：端口被占用？**
服务会自动尝试 8770/8772 等备用端口并打印实际地址；也可 `--port` 指定或 `--no-fallback` 直接失败。

**Q：启动时中文乱码 / 找不到模块？**
请使用 `guitar-tab\start.cmd` 或 `guitar-tab\py.cmd`（它们设置 UTF-8 与 PYTHONPATH）；不要直接 `python run.py`。

**Q：下载的 TXT/JSON 文件名为什么少了扩展名？**
按 SPEC §6.7：TXT 与 JSON 都使用“原文件名去扩展名 + `_YYYYMMDD-HHMMSS`”，JSON 不再保留 `.wav` 段。

**Q：页面示例按钮报“示例音频不可用”？**
运行 §6 的 `--demo` 命令生成 `assets/demo_riff.wav`，刷新即可；或直接选择本地音频。

**Q：和弦解读 / 效果器分析准吗？**
两者都是本地启发式分析，不是 AI 模型或真实设备建模：和弦适合单声部/块状和弦，效果器分析用于给练习方向参考（如「失真约 35%」）。页面与 JSON 都带 `confidence` 与 warning；请以听觉和实际设备为准。

**Q：页面卡片太多，怎么快速收起？**
每张卡片右上角有「折叠/展开」，顶部有「全部折叠/全部展开」；状态记在浏览器 LocalStorage。折叠波形卡不会停止播放，展开后波形会自动重绘。

**Q：怎么把折叠状态恢复默认？**
在开发者工具执行 `localStorage.removeItem('gts-collapsed-cards')` 后刷新，或清空该站点数据。

**Q：手机打不开 / 页面一直转圈？**
确认手机和电脑在同一 Wi-Fi；用启动横幅打印的局域网地址；首次启动时在 Windows 防火墙弹窗选择“专用网络允许”。
可先用手机浏览器访问 `http://<电脑IP>:8765/api/health` 判断网络与端口是否通（见 `docs/MOBILE.md`）。

**Q：手机上点「录音」提示麦克风被拒绝 / 不可用？**
局域网普通 `http://` 不是安全上下文，浏览器会禁用麦克风。请用手机系统录音机录成 m4a/mp3/wav 后在本页上传；
或只在电脑本机 `http://127.0.0.1:8765/` 使用网页录音（见 §1.4）。

**Q：手机录音文件是 .webm / .m4a，能上传吗？**
可以。v1 支持 `wav/mp3/flac/m4a/ogg/webm`，webm 由 ffmpeg 解码；浏览器录音（`audio/webm` 或 `audio/mp4`）会自动命名后上传分析。

---

## 12. 评审问题处理记录（t9/t14/t15 → t10）

t9 评审共 15 条（F1–F15），t14 修复 F1/F2/F3/F5–F9/F15，t10 完成 F4/F10–F14 与文档收尾。
**无 blocker/high 未修复项**；以下逐条回应：

| 编号 | 级别 | 状态 | 本版处理与验证 |
|---|---|---|---|
| F1 | high | 已修复（t14） | 全局空格仅非交互焦点生效（`SPACE_GUARD_SELECTOR`、`defaultPrevented`、`#drop-zone` 单独处理）；契约测试 `test_frontend_contract.py::test_space_key_guard` |
| F2 | high | 已修复（t14） | 失败上传/非法文件清空六张统计卡、TAB、音符、导出/播放；`resetResults()` 全覆盖；契约测试 `test_failed_upload_clears_results` |
| F3 | high | 已修复（t14） | `_basename` 先清洗、`_clean_filename` 先取后缀再截断（≤120 且保留后缀）；新增 HTTP 长文件名/路径注入回归 |
| F4 | medium | 已修复（t10） | 本 README、`tests/test_frontend_contract.py`、`assets/demo_riff.wav` 全部落地并通过全量 discover |
| F5 | low | 已修复（t14） | 文件输入 `tabindex=-1` + `aria-label` |
| F6 | low | 已修复（t14） | `.drop-zone` / `#seek` 增加 `:focus-visible` 焦点环 |
| F7 | low | 已修复（t14） | 次要文字色 `--faint:#7c8a9c`，对比度 ≥ 4.5:1 |
| F8 | low | 已修复（t14） | `PATCH/TRACE` 等未知方法在 `/api/*` 返回 JSON 405 + `Allow` |
| F9 | low | 已修复（t14 + t10 文档） | TXT/JSON 共用 `exportBaseName()`；SPEC §6.7 明确 JSON 也用“去扩展名 stem” |
| F10 | medium | 已修复（t10） | 新增 `GET /assets/<file>` 路由；页面优先 `/assets/demo_riff.wav`，回退 `/static/demo.wav`；错误文案与 README 路径一致 |
| F11 | low | 已处理（t10 文档） | 明确播放使用 `HTMLAudioElement`（`<audio>` play/pause/currentTime），`AudioContext` 仅用于波形解码；SPEC §4.9/§13 同步 |
| F12 | low | 已修复（t10） | `window.GTS` 仅 `?debug=1` 挂载；README §8 文档化 |
| F13 | low | 已修复（t10） | SPEC §6.6 的 `fallback_reason` 改为真实中文原因；§10.2 补注 `null` 条件 |
| F14 | low | 已修复（t10） | README/Spec 明确 `--json` 为布尔开关，保存用 stdout 重定向 |
| F15 | low | 已修复（t14） | 音符表增加 caption |

约束：t10 结束后**产品代码与测试冻结**；后续 t13 只做独立复验，不再改字节。
移动端适配为该冻结之后追加的本地扩展（见 §13），未改动 SPEC 接口、DSP 参数与验收阈值，全量 241 项测试通过。

---

## 13. 版本

- 当前文档版本：SPEC v1.3.6；产品版本 `1.2.0`（2026-12-30，新增音频信息探测、受控的公网音频直链导入与安卓分享接收；移除平台分享页解析与 `yt-dlp`，加固 SSRF/合规边界）。
- 移动端增量（本次本地扩展）：`start-mobile.cmd` / `run.py --lan`、手机单列布局与录音上传、PWA manifest/图标、`.webm` 支持；
  未改动 SPEC 接口、DSP 参数与验收阈值，全量 241 项测试通过（截图见 `artifacts/mobile/`）。
- 分析增量（本次本地扩展）：可折叠结果卡片、和弦解读（chroma 模板 + Krumhansl 调性 + 吉他按法图）、
  效果器参数启发式估计（6 项，前端面板与 JSON `analysis` 字段）；新增 `backend/chords.py`、`backend/effects.py`、
  `tests/test_chords.py`，全量 253 项测试通过（截图见 `artifacts/analysis/`）。未改动原有接口字段与验收阈值。
- 桌面版增量（本次本地扩展）：新增 `desktop.py`（Tkinter 原生窗口，独立于浏览器）与 `start-desktop.cmd`；
  音符常态折叠前 5 行、展开不改变列表/窗口高度；含 TAB、音符、和弦解读/效果器/指板标签页与截图验收模式；
  新增 `tests/test_desktop_ui.py` 19 项，全量 **272 项**测试通过（截图见 `artifacts/desktop/`）。未改动后端接口与验收阈值。
- 桌面版清晰度增量（本次）：桌面进程始终启用 DPI 感知，并按系统 DPI（96→1.0 / 144→1.5）统一放大窗口、控件像素、
  样式内边距与画布坐标；150% 下设计基准 1240×740 → 1860×1110，文字原生清晰。截图改用 `PrintWindow` 抓窗口客户区
  （回退 `ImageGrab`），避免桌面歌词等置顶浮层入镜。新增 1 项缩放测试（共 20 项桌面测试），全量 **273 项**通过
  （截图见 `artifacts/desktop/`）。未改动后端接口、DSP 参数与验收阈值。
- 安卓客户端增量（历史，1.0 已删除）：新增 `android/`（极简 WebView 客户端，`com.guitartab.studio`，minSdk 24 / targetSdk 34）与
  `dist/GuitarTabStudio-android-1.0.apk`（局域网客户端；已被 2.0 离线版取代并从 `dist/` 删除）；通过局域网访问电脑端 `--lan` 服务，支持连接设置/刷新/错误重试、地址持久化、
  返回键历史；深色 ActionBar 与图标。构建脚本 `android/build_apk.ps1`（aapt2/javac/d8/zipalign/apksigner，debug 签名）。
  限制：需电脑端同 Wi-Fi、不能离线分析；录音（非安全上下文）与 WebView 内导出不可用。静态验收：badging/signature/dex 检查通过。
- 安卓离线版增量（本次）：`android/` 从「局域网 WebView 客户端」升级为「本机离线 WebView 应用」：
  内置 Pyodide 0.28.2（CPython 3.13.2）+ numpy 2.2.5、本地 `AssetServer`（127.0.0.1 随机端口）与前端 `?offline=1` 模式；
  后端拆出 `backend/pipeline.py`（`transcribe_samples`）供 HTTP 与离线共用，`backend/offline_entry.py` 为 Pyodide 入口，
  新增 `backend/constants.py`、`backend/frames.py`（wasm32 安全分帧）；支持手机录音、TXT/JSON 导出到系统下载目录；
  APK `dist/GuitarTabStudio-android-2.0-offline.apk`（9,239,622 字节，SHA256 `EEF75B47…`），包名 `com.guitartab.studio`，
  versionCode 2 / versionName 2.0，minSdk 24 / targetSdk 34，debug 签名 v2/v3；删除旧 `1.0` LAN 版 APK。
  桌面/网页/移动网页接口与 273 项测试不变；离线 Chromium 实测 31 音符、4 小节、12 和弦、6 参数，ASCII 与桌面 golden 完全一致。
- UI v2 视觉升级（本次）：三端统一新版界面——顶栏品牌卡、卡片渐变细线与强调条、按钮/输入控件、摘要数字加大提亮、
  波形蓝绿配色、和弦图渐变卡片、效果器双列对比条、移动端卡片头折行与双列和弦图；桌面版 `desktop.py` 同步调色板与 ttk 样式，
  Web/移动 `frontend/styles.css` 增加最终覆盖层并修正 `app.js` 回退提示。全量 **273 项**测试通过。
  安卓随三端同步重建为 `dist/GuitarTabStudio-android-2.1-offline.apk`（versionCode 3 / versionName 2.1，9,239,622 字节，
  SHA-256 `88C1FC68…`），APK 内含新版 Web 资源与 Pyodide；旧 `2.0` APK 已删除。截图：`artifacts/desktop/`、`artifacts/mobile/`、
  `artifacts/android/`。
- 木吉他/乐器模式（本次）：新增乐器选择（电吉他/木吉他（原声）），木吉他按原声模式给出和弦/TAB/指板，
  效果器参数标注为“仅作音色参考”；调弦扩到 7 套（新增 DADGAD / Open D / Open G）；新增 `assets/demo_acoustic.wav`
  与 `--instrument` 桌面参数；meta 增至 17 键（`instrument`/`instrument_label`），HTTP/离线/桌面全链路透传。
  全量 **278 项**测试通过；三端同步，安卓重建为 `dist/GuitarTabStudio-android-2.2-offline.apk`
  （versionCode 4 / versionName 2.2，9,567,383 字节，SHA-256 `45B22E53…`），旧 `2.1` APK 已删除。
  截图：`artifacts/acoustic/web-acoustic-1280.png`、`artifacts/desktop/desktop-acoustic.png`。
- 移植性增量（本次）：三端脚本与后端移除写死的用户路径——`py.cmd`/`setup_deps.cmd` 自动发现 Python 3
  （环境变量 → `.venv` → `py.exe -3`/`python.exe` → DSH 运行时）并校验 numpy；`start-desktop.cmd` 发现 pythonw；
  `backend/audio_io.py` 统一发现 ffmpeg（环境变量、PATH、WinGet/choco/scoop、项目 tools 等）；桌面字体按系统可用字体回退；
  `build_apk.ps1` 支持 `GT_ANDROID_BUILD`/`ANDROID_SDK_ROOT`/`ANDROID_HOME`/`JAVA_HOME` 与版本覆盖，自动读取
  manifest 版本、生成 SHA256SUMS 并清理 staging；`make_icons.py` 默认使用仓库图标。新增 `tests/test_portability.py`
  10 项，全量 **288 项**测试通过。安卓重建为 `dist/GuitarTabStudio-android-2.3-offline.apk`
  （versionCode 5 / versionName 2.3，9,567,383 字节，SHA-256 `2c7683c6…`），旧 `2.2` APK 已删除；三端同步。
- 样本历史增量（本次）：最近成功选择的 5 个音频自动保存并支持重新载入/删除——Web 与安卓端用 IndexedDB（库 `gts-samples`），
  桌面端复制到本机历史目录（`%LOCALAPPDATA%\GuitarTabStudio\history`，可用 `GUITARTAB_HOME` 覆盖）；
  示例音频与历史再载入不会重复保存；同一「文件名+大小」去重并按时间保留最新 5 个。新增 `SampleHistoryTest` 5 项（桌面）
  与 UI 静态断言，全量 **293 项**测试通过。安卓重建为 `dist/GuitarTabStudio-android-2.4-offline.apk`
  （versionCode 6 / versionName 2.4，9,571,479 字节，SHA-256 `004e2380…`），旧 `2.3` APK 已删除；三端同步。
- 环境适配与效果器细化（本次，v1.2.7）：新增 POSIX 启动/依赖脚本（`py.sh`/`setup_deps.sh`/`start.sh`/`start-mobile.sh`/`start-desktop.sh`）；
  网页端新增「环境」行（在线后端/离线引擎、Python/numpy、安全上下文、录音可用性）与录音失败自动降级、存储不可用降级、
  在线/离线与前台切换自动刷新；桌面端试听支持 macOS `afplay` / Linux `paplay`/`aplay`/`ffplay` 并在底部显示平台；
  效果器后端在 v1 字段上**新增** `parameters[].details`（逐项依据）与顶层 `chain`（建议信号链，`enabled` 表示当前信号是否启用），
  前端/桌面显示置信度、依据、建议效果链与风险提示；新增/扩展测试后全量 **298 项**通过。
  安卓重建为 `dist/GuitarTabStudio-android-2.5-offline.apk`（versionCode 7 / versionName 2.5，9,575,575 字节，
  SHA-256 `f7af32af…`），旧 `2.4` APK 已删除；三端与安装版同步。
- 模式切换与 PDF 导出（本次，v1.3.0）：三端新增「电吉他模式 / 木吉他模式」切换——木吉他模式优先展示和弦解读并高亮参数卡、效果器面板降级为辅助，
  电吉他模式优先展示效果器参数；切换同步乐器参数并重新分析，Web/安卓端模式记忆到本机（`localStorage` 键 `gts-play-mode`，桌面端不持久化）。新增纯标准库 PDF 生成器 `backend/pdf_export.py`
  与内嵌 Noto Sans SC 子集 `backend/pdf_font.py`（SIL OFL 1.1），在线新增 `POST /api/export/pdf`；Web/桌面/安卓三端支持
  六线 TAB 谱 PDF 与效果器参数表 PDF（安卓桥接 `saveBase64` 保存到「下载/GuitarTab」）。全量 **315 项**测试通过。
  安卓重建为 `dist/GuitarTabStudio-android-2.6-offline.apk`（versionCode 8 / versionName 2.6，10,980,657 字节，
  SHA-256 `2a7e68d5…`），旧 `2.5` APK 已删除；三端与安装版同步。
- 同步上游与安卓 2.7 补建（本次，v1.3.4，2026-12-21）：同步 origin/main `6904e83`（v1.3.1 效果器分析改名与优化、v1.3.2 整体优化、v1.3.3 底噪抑制 `backend/denoise.py`、桌面播放联动/拖放/JSON 导出、转写精度与和弦解读改进），
  开发版、发布副本与安装版三处文件一致；修复 Windows 桌面拖放 WndProc 在 64 位下未声明 ctypes 签名导致的崩溃/黑屏，并补上离线 `BACKEND_FILES` 与 `stage_www.ps1` 遗漏的 `denoise.py`。
  全量 **349 项**测试通过。安卓重建为 `dist/GuitarTabStudio-android-2.7-offline.apk`（versionCode 9 / versionName 2.7，10,997,116 字节，
  SHA-256 `c32b63ae945667b7456cde87d097aee77bba0d3094f52e82d1f99d0c54d6f3a5`，34 个 www 条目），旧 `2.6` APK 已删除；桌面安装版已删除旧版并重新安装。
- 桌面界面稳定性与单实例（本次，v1.3.5，2026-12-21）：修复 Windows 上桌面版局部黑屏/文字块缺失与可双开问题。`desktop.py` 新增 Windows 命名互斥体 + POSIX 文件锁的单实例保护（再次启动聚焦已有窗口，监听断开后自动重新锁），线程安全的 `UiCallbackQueue` 让波形/分析回调在主线程执行，过期分析/波形结果丢弃，窗口映射/恢复/前台/配置变化与 3.5 秒空闲时通过 `RedrawWindow` 强制重绘；新增 6 项桌面测试。安卓 `MainActivity` 改为 `singleTask`，重复打开不再叠加离线实例；版本 2.8/versionCode 10。全量 **355 项**测试通过。安卓重建为 `dist/GuitarTabStudio-android-2.8-offline.apk`（10,997,116 字节，SHA-256 `3fe866edbc9be6209cda67a2b22ae2edebb56a4e153add6adf6294b0cdd28234`，34 个 www 条目），旧 `2.7` APK 与 `.idsig` 已删除；截图已同步更新。
- 语音 / 麦克风录音输入修复与三端升级（本次，v1.3.6，2026-12-28）：Web 端录音优先改为 Web Audio PCM 16-bit WAV（`MediaRecorder` 兜底），修复 `recordExtension` 扩展名映射、`recordPending` 权限双击竞态、录音期文件导入/模式切换冲突、麦克风拔出/`pagehide` 清理、`setBusy` 禁用策略与实时音量电平条/取消/低音量提醒；`offline.js` 补齐 `WAVE_FORMAT_EXTENSIBLE`（`0xFFFE`）、流式 `0xFFFFFFFF` 裁剪、`AudioContext.resume()` 与纯 JS 线性重采样回退；后端补充 `.webm` MIME 与过短/过长中文错误细分；新增 `backend/mic_record.py` 并为桌面版接入「● 录音」；安卓新增 `NativeAudioRecorder`（原生 `AudioRecord` 直出 WAV）、补充 `MODIFY_AUDIO_SETTINGS` 与 `onPermissionRequestCanceled`，升至 `dist/GuitarTabStudio-android-2.9-offline.apk`（11,009,404 字节，SHA-256 `18f67c5b3dbe77bcf2f9b08f7bdb6aef28af301112b9d05de679afc2b8080a22`，versionCode 11/versionName 2.9，45 条目/www 34 条目），旧 `2.8` APK 已删除；全量 **370 项**测试通过。
- 细化指法、技巧识别、`app.js` 四向联动与 IndexedDB v2 缓存（2026-12-28）：`pitch.py` 提取 `extract_notes_with_contour` 复用 YIN 轮廓；新增纯标准库 + 可选 numpy 模块 `backend/techniques.py`（滑音 `/` `\`、击弦 `h`、勾弦 `p`、推弦 `b`、揉弦 `~`、闷音 `PM`、同弦对齐、左手 4 品把位框、0–4 指号与 3 字符对齐 `annotated_ascii`），接入 `pipeline.py`（`analysis["techniques"]`）、`offline.js` 与 `stage_www.ps1`；`frontend/index.html`、`styles.css` 与 `app.js` 升级技巧筛选条、实时指法条、技巧标注/标准 TAB 切换、乐句 A-B 循环、四向联动高亮与 IndexedDB v2 即时缓存恢复（兼容 v1 升级与配额降级）；同步 `tools/package_ui.py` 并生成 `dist/GuitarTabStudio-ui-standalone.zip`（13 个文件，717,756 字节）。新增 `tests/test_techniques.py`（9 项），`test_tab.py` + `test_techniques.py` + `test_ui_static.py` 共 **102 项**通过，Node DOM / Fake IndexedDB 行为校验通过（注：当时安卓 `2.9` APK 基于 v1.3.6 构建，未包含技巧识别模块；已在 v1.0.0 的 Android 3.0 中补齐）。
- **v1.0.0 首个正式发行版（2026-12-30）**：重新打包 Android `3.0`（versionCode 12，`dist/GuitarTabStudio-android-3.0-offline.apk`，11,034,058 字节，SHA-256 `9e63f7ff7e12d4397baae6925a4a66628ea7e9b767f6ea62e69dfe238698e546`，46 条目 / www 35 条目，已包含 `techniques.py` 与最新 `app.js`/`offline.js`，页脚 SPEC v1.3.6，debug v2/v3 签名）；旧 `2.9` APK 与 `.idsig` 已删除。因调试签名证书重新生成，2.9 无法原地覆盖安装，需先卸载旧版。独立 UI 包基于当前工作树重新生成（13 个文件，717,348 字节，SHA-256 `672d794745006e2dcaa0c9fedd3766566aba12f8e3b5cf78719d56a282a242f9`）；新增 `CHANGELOG.md`、`CONTRIBUTING.md`、`RELEASE_NOTES.md` 与 Issue 模板；Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1 下全量 **381 项**测试通过。
- **v1.1.0 多来源音频导入与跨环境适配（2026-12-30）**：后端 `audio_io.py` 扩展常见音频扩展名并新增 `probe_audio`（ffprobe 可选，未知时回退基础信息），新增 `media_import.py` 解析 http/https 直链与聊天文本（可选 yt-dlp 解析平台页面，64 MB 限制），`app.py` 新增 `POST /api/audio/info`（探测格式/时长/采样率/声道）与 `POST /api/import/url`（返回音频流与 `X-GuitarTab-Filename`/`X-GuitarTab-Used-Ytdlp` 响应头），`GET /api/health` 增加 `ffprobe`、`ytdlp`、`supported_exts`；前端上传卡片新增直链导入与元数据展示，离线模式通过 WebView 探测元数据；安卓 `AssetServer` 在仅本机回环上代理音频直链导入，`MainActivity` 接收系统分享的音频文件/文本（缓存 ≤64 MB）并通过 `LocalBridge.getPendingShare` 注入页面，`MainActivity`/`AndroidManifest` 新增 SEND/SEND_MULTIPLE/VIEW 过滤，版本升至 3.1（versionCode 13），`appInfo()` 为 `GuitarTabStudio/3.1 offline`；独立 UI 包重新生成（13 个文件，721,587 字节，SHA-256 `936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663`）；安卓 APK `dist/GuitarTabStudio-android-3.1-offline.apk`（11,050,442 字节，SHA-256 `fdc006e42a5e4e9e911557be0c063a9d0398b2d372f170d16fbc97b5216e0d3f`，46 条目 / www 35 条目，debug v2/v3）；旧 `3.0` APK 与 `.idsig` 已删除。全量 **401 项**测试通过（Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1），新增 `tests/test_media_import.py` 覆盖 URL 提取（含中文聊天文本紧邻链接）、直链下载/文件名清洗/扩展名回退/重复名、HTML/伪装音频/超大文件拒绝、`probe_audio`、`/api/health`、`/api/audio/info` 与 `/api/import/url` 端到端接口；安卓链接提取同步改用 ASCII URL 字符集避免吞入中文正文。本环境无真机，未做系统分享与真机安装实测。
- **v1.2.0 合规与安全边界加固（2026-12-30）**：彻底移除 `media_import.py` 与安卓 `AssetServer` 中的 `yt-dlp`/平台分享页解析及登录态、Cookie 使用；`/api/import/url` 仅接受可公开直连的 http/https 音频（拒绝音乐/视频平台分享页、本机/局域网/链路本地/CGNAT/保留地址、携带登录凭据或反斜杠混淆的链接，每次重定向前重新校验，拒绝 HTML/JSON/XML/文本响应，单文件 ≤64 MB），响应头改为 `X-GuitarTab-Import-Policy: direct-audio-only`；`/api/health` 用 `import_policy` 替换 `ytdlp`；安卓 `AssetServer` 同步公网 IP 校验、平台域名阻断与重定向重校验。版本升至后端/前端 `1.2.0`、Android `3.2`（versionCode 14，`appInfo()` 为 `GuitarTabStudio/3.2 offline`），独立 UI 包更新为 721,665 字节（SHA-256 `d1a73c065a12649eb87b6db6e2c43c1ffa95a0765093080b6098c5b18a688290`），安卓 APK `dist/GuitarTabStudio-android-3.2-offline.apk`（11,050,442 字节，SHA-256 `d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea`，46 条目 / www 35 条目，debug v2/v3）；全量 **409 项**测试通过（新增平台分享页/内网地址/凭据/重定向/响应头与源码合规回归）；旧 `3.1` APK 与 `.idsig` 已删除，3.2 与 3.1/3.0 同签名可直接覆盖升级。本环境无真机；平台分享页按设计不再解析，外网平台实测不在支持范围。
- 变更历史见 `SPEC.md` §15；环境勘察见 `docs/ENV.md`。

---

## 14. 许可证与第三方组件

本项目原创代码采用 **MIT License**，Copyright (c) 2026 82072578-tech，全文见 [LICENSE](LICENSE)。

第三方组件不适用本项目 MIT 许可，随仓库/安卓离线 APK 分发：

- **Pyodide 0.28.2**：Mozilla Public License 2.0（MPL-2.0），内含 **CPython 3.13.2**（PSF-2.0）
- **NumPy 2.2.5**：BSD-3-Clause
- **Noto Sans SC（字体子集，内嵌于 PDF 生成源码）**：SIL Open Font License 1.1，全文见 `third_party_licenses/NotoSansSC-OFL-1.1.txt`

详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；许可证全文副本在 `third_party_licenses/`。ffmpeg 不随附，请自行安装并遵守其许可证。
