# 变更日志

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/) 与 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 的组织方式。
面向用户的发行版本从 `v1.0.0` 起按 SemVer 管理；`guitar-tab/SPEC.md` 的文档版本（当前 `v1.3.6`）与产品发行版本独立演进。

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
