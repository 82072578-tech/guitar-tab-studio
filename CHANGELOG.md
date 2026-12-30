# 变更日志

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/) 与 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式。
面向用户的发行版本从 `v1.0.0` 起按 SemVer 管理；`guitar-tab/SPEC.md` 的文档版本（当前 `v1.3.6`）与产品发行版本独立演进。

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
