# 贡献指南

感谢你愿意改进 GuitarTab Studio！本项目是一个**本地优先、零云服务**的音频转吉他 TAB 工具，覆盖 Web、Tkinter 桌面版与 Android 离线 APK 三种形态。

## 开发环境

- Python 3.12 推荐（代码目标 3.10+；锁定依赖见 `guitar-tab/requirements.txt`，核心硬依赖只有 numpy）。
- ffmpeg：仅 mp3 / flac / m4a / ogg / webm 转码测试需要；缺失时相关测试会自动跳过。
- Node.js 22+：仅用于 `node --check` 等前端静态检查，运行时不依赖 Node。
- Android 构建另需 JDK 17 + Android SDK platform-34 / build-tools 34.0.0（见 `guitar-tab/android/README.md`）。

Windows 首次准备：

```bat
guitar-tab\setup_deps.cmd
```

macOS / Linux 使用 `sh guitar-tab/setup_deps.sh`。

## 运行测试

在仓库根执行：

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab -v
```

POSIX（需自行 `chmod +x` 或使用 `sh`）：

```sh
PYTHONUTF8=1 PYTHONPATH=guitar-tab python3 -m unittest discover -s guitar-tab/tests -t guitar-tab -v
```

前端语法检查：

```sh
node --check guitar-tab/frontend/app.js
node --check guitar-tab/frontend/offline.js
```

测试约定：

- 单元测试不访问网络，临时文件写到临时目录；缺失可选依赖时自动回退/跳过。
- 最小环境只安装 `numpy==2.3.5` 也应全部通过（转码测试除外）。
- 涉及桌面版请尽量把逻辑写成无需真实窗口的纯函数，便于在无显示器的环境中测试；真实窗口视觉验收走 `desktop.py --screenshot`。

## 项目结构

| 路径 | 说明 |
| --- | --- |
| `guitar-tab/backend/` | 纯 Python + numpy 的音频管线：解码、底噪抑制、起音、音高、指法、和弦、效果器、技巧识别、PDF 导出 |
| `guitar-tab/frontend/` | 零构建原生 HTML/CSS/JS 单页界面（`app.js`、`offline.js`、`styles.css`） |
| `guitar-tab/desktop.py` | Tkinter 桌面版 |
| `guitar-tab/android/` | WebView + Pyodide 离线 APK 源码与构建脚本 |
| `guitar-tab/tools/package_ui.py` | 生成独立 UI 前端包（含 `ui-adapter.js`） |
| `guitar-tab/tests/` | `unittest` 测试套件 |
| `guitar-tab/dist/` | 交付产物：APK、独立 UI zip、`SHA256SUMS.txt` |
| `guitar-tab/artifacts/` | 截图与验证证据（随仓库提交） |
| `.github/ISSUE_TEMPLATE/` | 问题反馈 / 功能建议模板 |

接口契约、DSP 参数、HTTP JSON 与验收阈值以 `guitar-tab/SPEC.md` 为准。

## 代码约定

- **契约先行**：改动 HTTP API、JSON 字段、DSP 阈值或 TAB 规则时，同步更新 `guitar-tab/SPEC.md` 与对应测试。
- **依赖最小化**：后端硬依赖只有 numpy 与标准库；新增第三方依赖须提供缺失回退并更新 `THIRD_PARTY_NOTICES.md` 与许可证副本。
- **完全离线**：前端不得引用 CDN、远程字体或远程脚本；新增静态资源需同步 `offline.js` 的 `BACKEND_FILES`、`android/stage_www.ps1` 与 `tools/package_ui.py`。
- **三端同步**：影响在线 Web 的功能需评估离线 Pyodide 与桌面版的兼容性（`backend/` 保持纯 numpy/标准库，不得依赖 C 扩展）。
- **可移植**：脚本与文档不写死本机路径；Windows 与 POSIX 启动器同步维护。
- **中文界面**：新增界面文案保持中文术语一致；不要破坏既有 `data-testid` 与静态契约断言。
- **文档同步**：用户可见变化更新 `README.md`、`guitar-tab/README.md` 与 `guitar-tab/android/README.md`；发行记录写入 `CHANGELOG.md`。

## 提交与 Pull Request

1. Fork 仓库并从 `main` 创建分支。
2. 提交信息使用祈使句或中文短句说明“改了什么、为什么”（例如 `Fix offline BACKEND_FILES missing techniques.py`）。
3. PR 描述中列出：变更内容、影响的端、已运行的测试命令与结果、关联 Issue。
4. 确保本地测试矩阵（建议 Windows / Ubuntu、Python 3.12 / 3.13）与静态检查全部通过。
5. 不要提交 `__pycache__`、`.venv`、`artifacts/` 下的临时运行产物或 `android/assets/www/` staging 目录。

## 发版流程（维护者）

1. 在 `CHANGELOG.md` 顶部新增 `## [X.Y.Z] - YYYY-MM-DD`，并更新 `RELEASE_NOTES.md`。
2. 更新 Android `AndroidManifest.xml` 的 `versionName` / `versionCode`、`LocalBridge.appInfo()`、`MainActivity` 关于对话框与 `tests/test_frontend_contract.py` 的断言；同步 README 中的版本与下载信息。
3. 运行全量测试（建议含 ffmpeg）。
4. 重新生成独立 UI 包：`python guitar-tab/tools/package_ui.py`。
5. 重建 APK（需 JDK + Android SDK）：`powershell -ExecutionPolicy Bypass -File guitar-tab/android/build_apk.ps1`（构建脚本会自动写入 APK 与 UI zip 的 SHA-256）。
6. 提交产物与文档，`git tag vX.Y.Z` 并推送 tag。
7. 创建 tag 与 GitHub Release，并上传 `GuitarTabStudio-android-*.apk`、`GuitarTabStudio-ui-standalone.zip`、`SHA256SUMS.txt`；发布前重跑全量测试并核对 `CHANGELOG.md` 版本与校验和（例如 `gh release create vX.Y.Z --notes-file RELEASE_NOTES.md <三个产物路径>`）。
8. 提醒用户：调试签名证书若重新生成，Android 旧版需卸载后再装新版。

## 许可证

提交贡献即表示你同意以仓库的 **MIT License** 授权你的贡献。第三方组件（Pyodide、NumPy、Noto Sans SC 等）遵循各自许可证，详见 `guitar-tab/THIRD_PARTY_NOTICES.md`。
