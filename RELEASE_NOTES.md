# GuitarTab Studio v1.1.0 · 多来源音频导入与跨环境适配

**音频 → 电吉他 / 木吉他六线 TAB**：本地离线运行，支持 Web、Windows/macOS/Linux 桌面版与 Android 离线 APK。现在除了上传本地音频或麦克风录音，还可以粘贴音频直链/聊天文本、在 Android 上接收系统分享的音频文件与文本，并在分析前显示格式、时长、采样率、声道等元数据。

## 下载

| 产物 | 大小 | SHA-256 |
| --- | --- | --- |
| `GuitarTabStudio-android-3.1-offline.apk` | 11,050,442 字节 | `fdc006e42a5e4e9e911557be0c063a9d0398b2d372f170d16fbc97b5216e0d3f` |
| `GuitarTabStudio-ui-standalone.zip` | 721,587 字节 | `936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663` |
| `SHA256SUMS.txt` | 208 字节 | 包含以上两者校验和 |

> 也可以在仓库 `guitar-tab/dist/` 直接获取相同文件；校验命令：`sha256sum -c SHA256SUMS.txt`（Windows 可用 `certutil -hashfile <文件> SHA256`）。

## 本版亮点

- **多来源音频导入**：网页/桌面上传卡片新增「粘贴音频直链/聊天文本」输入框，自动从聊天文本中提取第一个 http/https 链接（紧跟中文正文或标点不会误吞），后端 `POST /api/import/url` 代理下载音频并带文件名响应头返回；上传卡片还支持音频元数据展示（`POST /api/audio/info`）。
- **更多音频格式**：除 wav / mp3 / flac / m4a / ogg / webm 外，扩展支持 m4b / oga / opus / aac / wma / aiff / aif / amr / 3gp / mp4 / mkv / mov / mp2 / mpga / caf 等（非 WAV 依赖 ffmpeg，分析前先探测格式/时长/采样率/声道）。
- **Android 3.1 离线 APK（versionCode 13）**：支持接收微信、文件管理器、音乐 App 等通过系统「分享 / 用其他应用打开」发送的音频文件（复制到应用缓存，≤64 MB）和文本链接；也可在 App 内粘贴直链，由本机 `AssetServer` 代理下载（拒绝 HTML/JSON/XML 响应，重定向最多 5 次）；保留 Android 3.0 的技巧识别、四向联动界面与原生 `AudioRecord` 录音，完全离线运行。
- **yt-dlp 可选解析**：桌面/服务端检测到 `yt-dlp`（`GUITARTAB_YTDLP` / `YT_DLP` / PATH）时可尝试解析部分音乐平台/视频平台分享页；离线 APK 不内置 yt-dlp，平台页面链接请先在桌面/服务端解析为音频文件或直链后再导入。
- **完整项目文档与测试**：更新 README、Android README、SPEC §29、CHANGELOG 与发布说明；新增 20 项媒体导入/元数据探测/接口测试，全量 **401 项**测试通过；独立 UI 预览包同步支持新接口的模拟演示。

## ⚠️ Android 升级须知

- Android 3.1 与 3.0 使用同一调试签名，**已安装 3.0 的手机可直接覆盖升级**。
- 仍安装 2.9 或更早版本的手机需先卸载旧版再安装 3.1（旧版签名不一致无法覆盖安装；卸载会清除手机上的样本历史）。
- 旧 3.0 APK、`.idsig` 签名文件已从 `guitar-tab/dist/` 移除，避免误装。

## 验证情况

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1：全量 **401 项**测试通过；`node --check frontend/app.js frontend/offline.js` 通过；Android Java 源以 `javac --release 8` 编译通过。
- APK：`apksigner verify` v2/v3 通过；`aapt2 dump badging` 为 `com.guitartab.studio` / versionCode 13 / versionName 3.1 / minSdk 24 / targetSdk 34；46 条目 / www 35 条目，包含 `techniques.py`、`app.js`、`offline.js` 与 `styles.css`，无测试页与 `__pycache__`。
- 独立 UI 包：13 个文件，721,587 字节，与当前前端源码一致。
- 本环境无 Android 真机/模拟器：未做真机安装、系统「分享」链路、音乐平台页面的外网解析实测与性能测试；App 为 debug 签名，适用于自用与内测。

## 已知限制

- 面向单声部主导旋律；复音/混音为“最佳努力”并附 warning。
- 和弦解读与效果器分析为启发式结果，仅供参考。
- 离线 APK 仅支持可直接下载的音频直链、可提取直链的文本与系统分享的音频文件；音乐平台分享页面受平台风控、登录与版权限制，不保证可解析。
- 桌面版需要系统 Tkinter；非 WAV 音频解码与元数据探测通常需要 ffmpeg（元数据探测缺失 ffprobe 时会回退 ffmpeg 或只返回基础信息）。

完整变更见 [CHANGELOG.md](CHANGELOG.md)，使用说明见 [README.md](README.md)。
