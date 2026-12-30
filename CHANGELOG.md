# 变更日志

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/) 与 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式。
面向用户的发行版本从 `v1.0.0` 起按 SemVer 管理；`guitar-tab/SPEC.md` 的文档版本（当前 `v1.3.6`）与产品发行版本独立演进。

## [1.2.0] - 2026-12-30

合规与安全边界加固。彻底移除平台分享页解析、`yt-dlp` 集成与任何登录态/Cookie 使用；音频导入仅接受本地文件、系统分享的音频文件，以及可公开直连的 http/https 音频直链（`direct-audio-only`）。同步更新后端、Web/桌面端、Android 3.2 与全部发版文档。

### Removed

- 移除 `media_import.py` 中的 `yt-dlp` 检测/调用与平台分享页解析逻辑；移除 `/api/import/url` 响应头 `X-GuitarTab-Used-Ytdlp`、`/api/health` 字段 `ytdlp`，改由 `X-GuitarTab-Import-Policy: direct-audio-only` 与 `import_policy` 字段表达策略；不读取平台登录态、Cookie、账号凭据或令牌。
- 移除 Android `AssetServer` 中沿用桌面 `yt-dlp` 平台解析的路径与文档描述；不再支持音乐/视频平台分享页/短链解析。

### Added

- 后端 `media_import.py` 新增 `IMPORT_POLICY = "direct-audio-only"`、已知音乐/视频平台分享域名及子域阻断（YouTube、Bilibili、网易云音乐、QQ 音乐、酷狗/酷我/咪咕、抖音/TikTok/快手、Spotify、SoundCloud、Apple Music、喜马拉雅等）、域名解析后全球单播公网 IP 校验（拒绝回环、私网、链路本地、组播、CGNAT 100.64.0.0/10、未指定/保留地址与 IPv4 映射 IPv6）、拒绝 URL 内嵌凭据/反斜杠/控制字符、每次重定向前重新校验（最多 5 次）；下载保持 30 秒超时、64 MB 上限、拒绝网页/JSON/XML/文本 MIME 与伪装网页内容。
- Android 3.2 `AssetServer` 对 `POST /api/import/url` 同步实施平台分享域名阻断、公网 IP 校验（IPv4/IPv6 字面量、DNS 解析、保留网段）与逐次重定向校验；返回 `X-GuitarTab-Import-Policy: direct-audio-only`；保留系统分享音频/直链文本接收与 `/_shared/<token>`、`/_recording/<token>.wav` 只读端点。
- 测试新增平台分享页/短链拒绝、私网/回环/链路本地/CGNAT/IPv4 映射地址拒绝、凭据与反斜杠拒绝、重定向到平台/内网拒绝、网页/XML/伪装网页拒绝、策略响应头与源码合规回归。

### Changed

- 版本升级：后端 `guitar_tab_backend.__version__` 与前端 `APP_VERSION` 升至 `1.2.0`；Android `versionCode 14 / versionName 3.2`，`LocalBridge.appInfo()` 为 `GuitarTabStudio/3.2 offline`；`AndroidManifest.xml` 保留 3.1 的 SEND / SEND_MULTIPLE / VIEW 过滤；`frontend/index.html` 与 `frontend/app.js` 的导入提示改为合规文案；`tools/package_ui.py` mock 版本 `1.2.0-ui` 并同步 `import_policy`。
- 文档更新：根 `README.md`、`guitar-tab/README.md`、`guitar-tab/android/README.md`、`guitar-tab/SPEC.md`（§29 追加取代说明并新增 §30）、`CHANGELOG.md`、`RELEASE_NOTES.md`。
- 重新生成独立 UI 包（13 个文件，721,665 字节，SHA-256 `d1a73c065a12649eb87b6db6e2c43c1ffa95a0765093080b6098c5b18a688290`；由当前源码生成，`index.html`/`manifest.webmanifest` 仅做相对路径与 `ui-adapter.js` 离线适配改写）与 Android 3.2 APK（11,050,442 字节，SHA-256 `d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea`）；`dist/SHA256SUMS.txt` 同步两行；旧 3.1 APK 与 `.idsig` 删除。

### Security

- 阻止通过 `/api/import/url` 访问本机/内网资源（SSRF）、携带凭据或经重定向跳转到平台/内网；下载仅允许 http/https 公网音频直链，响应必须确认为音频而非网页/文本。
- 明确不绕过音乐/视频平台登录、验证码、封控、DRM、付费墙或版权保护；不提供账号系统、Cookie 池、代理池或抓取平台页面能力。

### Verification

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1 下全量 **409 项**测试通过（`guitar-tab/py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab`）；`node --check` 通过；Android Java 源以 `javac -encoding UTF-8 --release 8` 对 `android.jar` 编译通过。
- APK：`apksigner verify` v2/v3 通过（与 3.1/3.0 同一调试证书 SHA-256 `cfe84b4e4d9706b5b6f73ad1bc1e8860bd4c9b7fd38401b64b369a4e4869d437`）；`aapt2 dump badging` 为 `com.guitartab.studio` / versionCode 14 / versionName 3.2 / minSdk 24 / targetSdk 34；46 条目 / www 35 条目，含 `techniques.py`、`app.js`、`offline.js`、`styles.css` 且与工作树一致，无测试页与 `__pycache__`。
- 独立 UI 包：13 个文件，LF 行尾；`app.js`、`offline.js`、`styles.css` 等与当前源码字节一致，`index.html`/`manifest.webmanifest` 仅做离线预览路径改写。
- 本环境无 Android 真机：未做真实手机安装、系统分享与第三方平台线上解析实测（平台分享页解析按设计不再支持）；此前 v1.1.0 的安卓模拟器安装/启动/WebView 冒烟记录不适用于本次 3.2 结论，本次仅完成构建、签名与静态校验。

### Known limitations

- 仅支持系统分享的音频文件、聊天文本中的公网音频直链、本地音频文件；平台分享页与需要登录/Cookie/风控校验的链接一律拒绝并提示使用官方导出/下载或本地文件。
- Android APK 仍为 debug 签名（自用/内测用途）；公网直链解析与连接之间仍存在理论上的 DNS 重绑定窗口，已通过解析所有地址校验和逐次重定向校验降低风险，不宣称绝对防护。
- 面向单声部主导旋律；和弦解读与效果器分析为启发式参考；复音混音仅“最佳努力”并带 warning。桌面版需要系统 Tkinter；非 WAV 解码/探测通常需要 ffmpeg。

## [1.1.0] - 2026-12-30

多来源音频导入与跨环境适配。新增音频直链/聊天文本导入、系统分享接收、更多格式与音频元数据探测，并同步更新 Web/桌面端、Android 3.1 与文档。

### Added

- 后端 `audio_io.py` 扩展 `SUPPORTED_EXTS`（m4b/oga/opus/aac/wma/aiff/aif/amr/3gp/mp4/mkv/mov/mp2/mpga/caf 等），新增 `AUDIO_MIME_BY_EXT`、`ffprobe_path()`、`mime_type_for_ext()` 与 `probe_audio(path, filename=None)`：WAV 用标准库解析，其它格式优先 ffprobe，缺失时回退 ffmpeg 信息或基础文件字段，分析前不泄露临时路径。
- 新增仅标准库的 `backend/media_import.py`：从聊天/剪贴板文本提取第一个 http/https 链接（按 ASCII URL 字符集截断，紧跟中文正文或中文标点不会吞入链接）、直链下载（64 MB 上限、HTML/JSON/XML/文本响应与伪装网页内容拒绝、文件名清洗、MIME 扩展名回退、重名不覆盖），检测 `GUITARTAB_YTDLP`/`YT_DLP`/PATH 中 yt-dlp 时可选解析平台页面。
- `POST /api/audio/info?filename=...`：上传音频字节并返回格式、时长、采样率、声道、编码等元数据；`POST /api/import/url`：接收 JSON `{url, filename?}`，成功直接返回音频流并带 `X-GuitarTab-Filename`、`X-GuitarTab-Used-Ytdlp`、`Content-Disposition` 响应头，失败返回统一 JSON 错误。`GET /api/health` 新增 `ffprobe`、`ytdlp`、`supported_exts`（不含点号），`__version__` 升至 `1.1.0`。
- 前端上传卡片新增「粘贴音频直链/聊天文本」输入框、导入状态提示与音频元数据展示；离线/安卓模式通过 WebView/JS 探测音频元数据；版本升至 `1.1.0`。
- Android 3.1（versionCode 13）：`MainActivity` 接收系统 SEND / SEND_MULTIPLE / VIEW 分享的音频文件与文本链接（音频缓存 ≤64 MB），通过 `LocalBridge.getPendingShare()` 与 `window.__gtsNativeShareCallback` 注入页面；`AssetServer` 在仅本机回环上代理 `POST /api/import/url` 直链下载（手动重定向 ≤5 次、拒绝 HTML/JSON/XML、64 MB 上限、链接提取同样避免吞入中文正文）并提供 `/_shared/<token>` 当前分享文件；`AndroidManifest.xml` 新增对应 intent-filter；`appInfo()` 更新为 `GuitarTabStudio/3.1 offline`。
- 独立 UI 预览包（`guitar-tab/tools/package_ui.py`）补齐 1.1.0 API 模拟、健康字段、音频信息与导入接口示例以及 README 文档。
- 新增 `tests/test_media_import.py`（20 项）：链接提取、协议拒绝、直链下载/文件名清洗/扩展名回退/重复名、HTML/伪装网页/空响应/超大/HTTP 错误拒绝、`probe_audio`、`/api/health`、`/api/audio/info`、`/api/import/url` 端到端与临时目录清理；同时更新 `tests/test_api.py`、`tests/test_frontend_contract.py` 的版本与 health 字段断言。

### Changed

- 重新生成 Android 3.1 离线 APK 与独立 UI 包；仓库 `guitar-tab/dist/` 的 `SHA256SUMS.txt` 同步包含 APK（`fdc006e42a5e4e9e911557be0c063a9d0398b2d372f170d16fbc97b5216e0d3f`）与 UI 包（`936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663`）。
- 根 `README.md`、`guitar-tab/README.md`、`guitar-tab/android/README.md` 与 `guitar-tab/SPEC.md` §29 更新为 v1.1.0 的功能、下载大小、SHA-256、版本号、构建/验证结果与限制说明。
- 安卓 3.1 与 3.0 使用同一 debug 签名可直接覆盖升级；2.9 或更早版本仍需先卸载。

### Fixed

- 聊天分享文本中链接紧跟中文正文（无空格）或中文标点时，服务端与安卓端不再把中文文本并入下载 URL。
- `/api/health` 的 `ytdlp` 字段与前端能力提示、文档及 UI 预览模拟数据保持一致。
- 独立 UI 包与 APK 内嵌前后端版本、Android 版本契约与 SPEC/README 文档保持一致。

### Verification

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1 下全量 **401 项**测试通过（`guitar-tab/py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab`）；`node --check frontend/app.js frontend/offline.js` 通过；Android Java 源以 `javac --release 8` 对 `android.jar` 编译通过。
- APK：`apksigner verify` v2/v3 通过；`aapt2 dump badging` 显示 `com.guitartab.studio` / versionCode 13 / versionName 3.1 / minSdk 24 / targetSdk 34；46 条目 / www 35 条目，含 `techniques.py`、`app.js`、`offline.js`，无测试页与 `__pycache__`。
- 独立 UI 包：13 个文件，721,587 字节，SHA-256 `936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663`；与当前前端源码一致。
- 本环境无 Android 真机/模拟器：未做真机安装、系统分享链路、音乐平台页面解析与性能实测；yt-dlp 路径仅按可选依赖代码处理，APK 内不包含 yt-dlp。

### Known limitations

- 离线 APK 仅支持系统分享的音频文件、可直接下载的音频直链以及可从中提取直链的文本；音乐平台分享页面需在桌面/服务端配置 yt-dlp 后解析，且受平台风控/登录/版权限制。
- Android APK 仍为 debug 签名（自用/内测用途）；本环境无真机，分享 intent 与 WebView 回调链路仅通过编译与静态检查。
- 面向单声部主导旋律；和弦解读与效果器分析为启发式参考；复音混音仅“最佳努力”并带 warning。桌面版需要系统 Tkinter；非 WAV 解码/探测通常需要 ffmpeg。

## [1.0.0] - 2026-12-30

首个正式发行版。整合了从本地 Web 服务、Windows/macOS/Linux 桌面版到 Android 离线 APK 的全部现有功能，本次补齐正式发行所需的构建产物与项目文档。

### Added

- 重新构建并提交 **Android 3.0 离线 APK**：同步最新技巧识别模块（`backend/techniques.py`）、四向联动界面与 IndexedDB v2 缓存，包含原生 `AudioRecord` 录音；versionCode 12 / versionName 3.0，46 条目 / www 35 条目，debug 签名 v2/v3。
- 基于当前源码重新生成 **独立 UI 前端包**（13 个文件，LF 行尾，与仓库源码字节一致）。
- 新增 `CONTRIBUTING.md`、`CHANGELOG.md`、`RELEASE_NOTES.md` 与 GitHub Issue 模板（问题反馈 / 功能建议）。
- `tests/test_frontend_contract.py` 增加 Android 3.0（versionCode 12 / versionName 3.0）与 `appInfo()` 一致性断言。

### Changed

- Android 版本统一升至 **3.0**：`AndroidManifest.xml`（versionCode 12 / versionName 3.0）、`LocalBridge.appInfo()`（`GuitarTabStudio/3.0 offline`）、`MainActivity` 关于对话框与标题注释。
- `android/build_apk.ps1` 生成 `SHA256SUMS.txt` 时保留同目录独立 UI 包的校验和，避免重建 APK 后覆盖掉 UI 包条目。
- 根 `README.md`、`guitar-tab/README.md`、`guitar-tab/android/README.md` 更新为 v1.0.0 的下载链接、产物大小、SHA-256 与升级说明。

### Removed

- 旧的 `GuitarTabStudio-android-2.9-offline.apk` 与其 `.idsig` 签名文件（避免误装）。

### Fixed

- Android 2.9 APK 缺少技巧识别模块与最新前端界面的遗留问题（已由 3.0 补齐并静态校验 `techniques.py`、`app.js`）。
- `SHA256SUMS.txt` 在重建 APK 后丢失独立 UI 包条目的问题（构建脚本与本次发版均已修正）。

### Verification

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1 下全量 **381 项**测试通过。
- APK：`apksigner verify` v2/v3 通过；`aapt2 dump badging` 显示 `com.guitartab.studio` / versionCode 12 / versionName 3.0 / minSdk 24 / targetSdk 34；APK 内 `assets/www/backend/techniques.py` 存在，`app.js` 与工作树一致，无测试页与 `__pycache__`。
- 独立 UI 包：13 个文件，全部与当前前端源码一致。
- 本环境无 Android 真机/模拟器：未做真机安装、UI 自动化与性能实测。

### Known limitations

- APK 仍为 **debug 签名**（自用/内测用途）；本版重新生成了调试签名证书，已装 2.9 的设备需先卸载再安装 3.0，卸载会清除本机样本历史。
- 面向单声部主导旋律；和弦解读与效果器分析为启发式参考；复音混音仅“最佳努力”并带 warning。

## 历史版本（预发布）

v1.0.0 之前的迭代记录见 `guitar-tab/README.md` §13 与 `guitar-tab/SPEC.md` §15（含 v1.3.0–v1.3.6、Android 2.0–2.9 等）。
