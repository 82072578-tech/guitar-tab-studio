# GuitarTab Studio

**音频 → 电吉他 / 木吉他六线 TAB**：上传或录制一段音乐，自动提取单声部旋律、生成六线 ASCII TAB、指板位置、和弦解读与效果器参数参考。

本项目是本地离线应用（Windows / macOS / Linux），提供三种使用形态：

- **Web / 移动网页**：guitar-tab\start.cmd（本机浏览器），或 guitar-tab\start-mobile.cmd（同一 Wi-Fi 下手机访问）
- **Windows 桌面版**：guitar-tab\start-desktop.cmd（Tkinter，独立于浏览器，支持高 DPI）
- **macOS / Linux**：`sh guitar-tab/setup_deps.sh`、`sh guitar-tab/start.sh`、`sh guitar-tab/start-mobile.sh`、`sh guitar-tab/start-desktop.sh`
- **Android 离线 APK**：内置 Pyodide + numpy，完全在手机本地分析，无需电脑/网络

> 完整工程位于 [guitar-tab/](guitar-tab/) 子目录。仓库保留该层级，文档中的 `guitar-tab\...` 命令可直接从仓库根复制运行。

## 快速开始

```bat
git clone https://github.com/82072578-tech/guitar-tab-studio.git
cd guitar-tab-studio
guitar-tab\start.cmd            :: Web 版，自动打开浏览器
guitar-tab\start-desktop.cmd    :: Windows 桌面版
```

依赖：Python 3.10+（推荐 3.12；`py.cmd`/`py.sh` 会自动发现解释器，也可使用 DSH 内置 Python）+ numpy + ffmpeg（非 WAV 格式需要，可选）。
可选增强：`guitar-tab\setup_deps.cmd`（Windows）/ `guitar-tab/setup_deps.sh`（POSIX）安装 scipy / soundfile / librosa。

**Android 安装包**：[guitar-tab/dist/GuitarTabStudio-android-2.8-offline.apk](guitar-tab/dist/GuitarTabStudio-android-2.8-offline.apk)
（10,997,116 字节，versionCode 10 / versionName 2.8，debug 签名 v2/v3，SHA-256 见 [SHA256SUMS.txt](guitar-tab/dist/SHA256SUMS.txt)）。

## 功能

- 音频格式：wav / mp3 / flac / m4a / ogg / webm；手机麦克风录音（安全上下文）
- 电吉他 / 木吉他（原声）模式；标准、Drop D、降半音、D 标准、DADGAD、Open D、Open G 共 7 套调弦
- 演奏模式切换：电吉他为冷蓝界面、效果器优先；木吉他为暖绿界面、和弦与参数优先。界面标明当前模式和可做事项；切换后清除另一种模式的旧结果并按当前模式重新分析；同一会话记住当前模式；PDF 标明木吉他或电吉他
- 导入或录音后先做底噪抑制（工频哼声与宽带底噪），再进行起音检测、单声部音高追踪（YIN）、节奏估计、吉他指法 DP、六线 ASCII TAB
- 和弦解读（启发式，实验性）、效果器分析（启发式，仅供参考；含逐项依据、建议效果链与风险提示）
- 环境适配：Web 顶部「环境」行显示运行方式、Python/numpy、安全上下文与录音能力；录音/存储不可用时自动降级；桌面版试听在 macOS/Linux 自动选择 `afplay`/`paplay`/`aplay`/`ffplay`
- 波形播放、音符/指板/TAB 联动高亮（网页与桌面）、TXT / JSON 导出；桌面支持拖放导入
- PDF 导出（纯标准库 + 内嵌 Noto Sans SC 子集，三端一致）：六线 TAB 谱 PDF、效果器分析 PDF；在线、Pyodide 离线与桌面版均可用
- 样本历史：最近成功选择的 5 个音频保存在本机，可重新载入或逐条删除（Web/安卓用 IndexedDB，桌面端使用本机历史目录）
- 可折叠结果卡片；响应式移动布局；桌面版高 DPI 清晰渲染
- 桌面版单实例（重复打开聚焦已有窗口）与界面稳定性（主线程 UI 回调队列、过期结果丢弃、Windows 原生重绘与空闲 watchdog，修复局部黑屏/文字残缺）；安卓端 `singleTask` 避免重复打开多个离线实例

## 文档

- 使用说明：[guitar-tab/README.md](guitar-tab/README.md)
- 规格与接口契约：[guitar-tab/SPEC.md](guitar-tab/SPEC.md)
- 安卓离线版：[guitar-tab/android/README.md](guitar-tab/android/README.md)
- 环境勘察：[guitar-tab/docs/ENV.md](guitar-tab/docs/ENV.md)
- PDF 导出说明：[guitar-tab/docs/PDF_EXPORT.md](guitar-tab/docs/PDF_EXPORT.md)
- 第三方组件与许可证：[guitar-tab/THIRD_PARTY_NOTICES.md](guitar-tab/THIRD_PARTY_NOTICES.md)

## 截图

| Web / 桌面 | 移动端 |
| --- | --- |
| ![桌面版](guitar-tab/artifacts/desktop/desktop-main.png) | ![移动端](guitar-tab/artifacts/mobile/mobile-390-top.png) |
| ![木吉他](guitar-tab/artifacts/acoustic/web-acoustic-1280.png) | ![移动端结果](guitar-tab/artifacts/mobile/mobile-390-results.png) |

## 测试

```bat
guitar-tab\py.cmd -m unittest discover -s guitar-tab/tests -t guitar-tab
```

当前 **355 项**测试通过（本机 Windows 11，Python 3.12.14 + numpy 2.3.5；含 PDF 生成/API、模式切换、效果器分析、桌面布局与拖放、底噪抑制、转写精度与和弦解读契约、桌面单实例与界面稳定性）。Android 侧无真机/模拟器，交付前完成构建、签名、APK 资源检查与桌面 Chromium 离线同构验证。

## 许可

本项目原创代码采用 **MIT License**，Copyright (c) 2026 82072578-tech。全文见 [LICENSE](LICENSE)。

Android 离线 APK 内置的第三方组件不适用 MIT 许可：
**Pyodide 0.28.2**（MPL-2.0，含 CPython 3.13.2 / PSF-2.0）、**NumPy 2.2.5**（BSD-3-Clause）、**Noto Sans SC 字体子集**（SIL OFL 1.1，内嵌于 `backend/pdf_font.py`）。
说明与许可证副本见 [guitar-tab/THIRD_PARTY_NOTICES.md](guitar-tab/THIRD_PARTY_NOTICES.md) 与 [guitar-tab/third_party_licenses/](guitar-tab/third_party_licenses/)。
FFmpeg 不随附，请自行安装并遵守其许可证。

---

维护者：[@82072578-tech](https://github.com/82072578-tech)
