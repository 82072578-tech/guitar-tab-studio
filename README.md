# GuitarTab Studio

[![Release](https://img.shields.io/github/v/release/82072578-tech/guitar-tab-studio?label=release)](https://github.com/82072578-tech/guitar-tab-studio/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](guitar-tab/requirements.txt)

**音频 → 电吉他 / 木吉他六线 TAB**：上传或录制一段音乐，自动提取单声部旋律、生成六线 ASCII TAB、指板位置、和弦解读与效果器参数参考。

本项目是本地离线应用（Windows / macOS / Linux），提供三种使用形态：

- **Web / 移动网页**：guitar-tab\start.cmd（本机浏览器），或 guitar-tab\start-mobile.cmd（同一 Wi-Fi 下手机访问）
- **Windows 桌面版**：guitar-tab\start-desktop.cmd（Tkinter，独立于浏览器，支持高 DPI）
- **macOS / Linux**：`sh guitar-tab/setup_deps.sh`、`sh guitar-tab/start.sh`、`sh guitar-tab/start-mobile.sh`、`sh guitar-tab/start-desktop.sh`
- **Android 离线 APK**：内置 Pyodide + numpy，完全在手机本地分析，无需电脑/网络

> 完整工程位于 [guitar-tab/](guitar-tab/) 子目录。仓库保留该层级，文档中的 `guitar-tab\...` 命令可直接从仓库根复制运行。

## 下载（v1.2.0）

- **Android 离线 APK（3.2）**：[GuitarTabStudio-android-3.2-offline.apk](guitar-tab/dist/GuitarTabStudio-android-3.2-offline.apk)
  — 11,050,442 字节，versionCode 14 / versionName 3.2，支持系统分享音频/文本与受控的音频直链导入、更多格式支持、音频元数据探测（`/api/audio/info`），保留技巧识别与四向联动界面、原生 `AudioRecord` 录音，debug 签名 v2/v3。3.2 移除了音乐/视频平台分享页解析与 `yt-dlp`，仅下载用户有权使用的公网音频直链或本地/分享文件，不使用登录态、Cookie，不绕过平台风控或版权限制。
  **升级提示**：3.2 与 3.1/3.0 使用同一调试签名，可直接覆盖升级；仍在使用 2.9 或更早版本时需先卸载（签名不一致无法覆盖安装，卸载会清除手机上的样本历史）。
- **独立 UI 前端包**：[GuitarTabStudio-ui-standalone.zip](guitar-tab/dist/GuitarTabStudio-ui-standalone.zip)
  — 721,665 字节（纯前端原生 UI + 零依赖 `ui-adapter.js`，支持双击离线预览或接入真实后端，可通过 `python guitar-tab/tools/package_ui.py` 重新生成）。
- **SHA-256 校验和**：[SHA256SUMS.txt](guitar-tab/dist/SHA256SUMS.txt)；发行说明见 [CHANGELOG.md](CHANGELOG.md) 与 [GitHub Release v1.2.0](https://github.com/82072578-tech/guitar-tab-studio/releases/tag/v1.2.0)。

## 快速开始

```bat
git clone https://github.com/82072578-tech/guitar-tab-studio.git
cd guitar-tab-studio
guitar-tab\start.cmd            :: Web 版，自动打开浏览器
guitar-tab\start-desktop.cmd    :: Windows 桌面版
```

依赖：Python 3.10+（推荐 3.12；`py.cmd`/`py.sh` 会自动发现解释器，也可使用 DSH 内置 Python）+ numpy + ffmpeg（非 WAV 格式需要，可选）。
可选增强：`guitar-tab\setup_deps.cmd`（Windows）/ `guitar-tab/setup_deps.sh`（POSIX）安装 scipy / soundfile / librosa。

## 功能

- 音频输入：支持本地文件、麦克风录音、公网音频直链导入（`/api/import/url`，仅支持可直接下载的 http/https 音频直链，拒绝音乐/视频平台分享页与本机/局域网/保留地址，不使用登录态/Cookie/yt-dlp，不绕过平台风控或版权限制），安卓端接收系统「分享」的音频文件/文本（微信、文件管理器等）并可从页面粘贴直链导入；除 wav / mp3 / flac / m4a / ogg / webm 外，后端按 ffmpeg 能力扩展支持 m4b / oga / opus / aac / wma / aiff / amr / 3gp / mp4 / mkv / mov / mp2 / mpga / caf 等，分析前先探测格式/时长/采样率/声道（`/api/audio/info`）
- 三端麦克风录音（Web Audio PCM WAV + 实时电平条/取消、桌面端 `backend/mic_record.py`、安卓原生 `AudioRecord`）
- 电吉他 / 木吉他（原声）模式；标准、Drop D、降半音、D 标准、DADGAD、Open D、Open G 共 7 套调弦
- 演奏模式切换：电吉他为冷蓝界面、效果器优先；木吉他为暖绿界面、和弦与参数优先。界面标明当前模式和可做事项；切换后清除另一种模式的旧结果并按当前模式重新分析；同一会话记住当前模式；PDF 标明木吉他或电吉他
- 导入或录音后先做底噪抑制（工频哼声与宽带底噪），再进行起音检测、单声部音高追踪（YIN）、节奏估计、吉他指法 DP、六线 ASCII TAB
- 细化吉他指法与技巧识别（`backend/techniques.py`）：上/下滑音（`/` `\`）、击弦（`h`）、勾弦（`p`）、推弦（`b`）、揉弦（`~`）、闷音（`PM`），含同弦对齐、左手 4 品把位框、0–4 手指分配与 3 字符对齐的技巧标注 TAB
- 和弦解读（启发式，实验性）、效果器分析（启发式，仅供参考；含逐项依据、建议效果链与风险提示）
- 环境适配：Web 顶部「环境」行显示运行方式、Python/numpy、安全上下文与录音能力；录音/存储不可用时自动降级；桌面版试听在 macOS/Linux 自动选择 `afplay`/`paplay`/`aplay`/`ffplay`
- 波形播放与四向联动高亮（`frontend/app.js`）：波形 / TAB / 指板 / 音符表悬停与点击定位、左手把位框与滑音/击勾弦路径高亮、技巧分类筛选、乐句 A-B 循环、`←`/`→`/`Esc` 快捷键；TXT / JSON 导出；桌面支持拖放导入
- PDF 导出（纯标准库 + 内嵌 Noto Sans SC 子集，三端一致）：六线 TAB 谱 PDF、效果器分析 PDF；在线、Pyodide 离线与桌面版均可用
- 样本历史：最近成功选择的 5 个音频保存在本机（Web/安卓 IndexedDB v2 自动兼容 v1 升级，展示时长/BPM/模式/技巧数摘要，同模式同参数零请求即时恢复，配额异常自动降级为仅存摘要；桌面端使用本机历史目录）
- 可折叠结果卡片；响应式移动布局；桌面版高 DPI 清晰渲染
- 桌面版单实例（重复打开聚焦已有窗口）与界面稳定性（主线程 UI 回调队列、过期结果丢弃、Windows 原生重绘与空闲 watchdog，修复局部黑屏/文字残缺）；安卓端 `singleTask` 避免重复打开多个离线实例

## 文档

- 使用说明：[guitar-tab/README.md](guitar-tab/README.md)
- 变更日志：[CHANGELOG.md](CHANGELOG.md)
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)
- 规格与接口契约：[guitar-tab/SPEC.md](guitar-tab/SPEC.md)
- 安卓离线版：[guitar-tab/android/README.md](guitar-tab/android/README.md)
- 环境勘察：[guitar-tab/docs/ENV.md](guitar-tab/docs/ENV.md)
- 移动端说明：[guitar-tab/docs/MOBILE.md](guitar-tab/docs/MOBILE.md)
- PDF 导出说明：[guitar-tab/docs/PDF_EXPORT.md](guitar-tab/docs/PDF_EXPORT.md)
- 第三方组件与许可证：[guitar-tab/THIRD_PARTY_NOTICES.md](guitar-tab/THIRD_PARTY_NOTICES.md)
- 验证记录：[guitar-tab/VERIFICATION.md](guitar-tab/VERIFICATION.md) · 代码审查记录：[guitar-tab/REVIEW.md](guitar-tab/REVIEW.md)

## 截图

| Web / 桌面 | 移动端 |
| --- | --- |
| ![桌面版](guitar-tab/artifacts/desktop/desktop-main.png) | ![移动端](guitar-tab/artifacts/mobile/mobile-390-top.png) |
| ![木吉他](guitar-tab/artifacts/acoustic/web-acoustic-1280.png) | ![移动端结果](guitar-tab/artifacts/mobile/mobile-390-results.png) |

## 测试

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab
```

v1.2.0 全量 **409 项**测试通过（Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1；其中 2 项转码测试在未安装 ffmpeg 时自动跳过；含新增合规边界、SSRF/内网地址拒绝与平台分享页拒绝测试），`node --check` 通过。Android 3.2 APK 已重新构建，并完成 v2/v3 签名校验、`aapt2 badging` 与资源检查（含 `techniques.py`、`app.js`/`offline.js` 与工作树一致、无测试页）；本环境无真机，音乐平台分享页按合规边界不再解析，未做真机安装/外网平台解析与性能实测。

## 许可

本项目原创代码采用 **MIT License**，Copyright (c) 2026 82072578-tech。全文见 [LICENSE](LICENSE)。

Android 离线 APK 内置的第三方组件不适用 MIT 许可：
**Pyodide 0.28.2**（MPL-2.0，含 CPython 3.13.2 / PSF-2.0）、**NumPy 2.2.5**（BSD-3-Clause）、**Noto Sans SC 字体子集**（SIL OFL 1.1，内嵌于 `backend/pdf_font.py`）。
说明与许可证副本见 [guitar-tab/THIRD_PARTY_NOTICES.md](guitar-tab/THIRD_PARTY_NOTICES.md) 与 [guitar-tab/third_party_licenses/](guitar-tab/third_party_licenses/)。
FFmpeg 不随附，请自行安装并遵守其许可证。

---

维护者：[@82072578-tech](https://github.com/82072578-tech)
