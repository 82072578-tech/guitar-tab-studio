# GuitarTab Studio v1.2.0 · 合规音频导入与安全加固

**音频 → 电吉他 / 木吉他六线 TAB**：本地离线运行，支持 Web、Windows/macOS/Linux 桌面版与 Android 离线 APK。本版把音频导入限定在合规、可控的范围内：只接受本地音频、系统分享的音频文件，以及可公开直连的 http/https 音频直链；不解析音乐/视频平台分享页，不使用 `yt-dlp`、登录态或 Cookie，不绕过平台风控、付费或版权限制。

## 下载

| 产物 | 大小 | SHA-256 |
| --- | --- | --- |
| `GuitarTabStudio-android-3.2-offline.apk` | 11,050,442 字节 | `d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea` |
| `GuitarTabStudio-ui-standalone.zip` | 721,665 字节 | `d1a73c065a12649eb87b6db6e2c43c1ffa95a0765093080b6098c5b18a688290` |
| `SHA256SUMS.txt` | 208 字节 | 包含以上两者校验和 |

> 也可以在仓库 `guitar-tab/dist/` 直接获取相同文件；校验命令：`sha256sum -c SHA256SUMS.txt`（Windows 可用 `certutil -hashfile <文件> SHA256`）。

## 本版变化

- **移除平台分享页解析与 `yt-dlp`**：不再检测或调用 yt-dlp，不读取平台登录态、Cookie、账号凭据；`/api/import/url` 明确返回 `X-GuitarTab-Import-Policy: direct-audio-only`，`/api/health` 以 `import_policy` 取代 `ytdlp`。音乐平台内容请使用平台官方导出/下载功能，导入你有权使用的本地文件或直链音频。
- **SSRF 与导入边界加固（Web/桌面/后端）**：仅允许 http/https 公网音频直链；拒绝已知音乐/视频平台分享域名及其子域、带凭据或反斜杠的链接；域名解析后的所有地址必须为公网单播地址（拒绝本机/私网/链路本地/组播/CGNAT/保留地址及 IPv4 映射 IPv6）；每次重定向（≤5 次）前重新校验；拒绝 HTML/JSON/XML/文本 MIME 与伪装成音频的网页；单文件 ≤64 MB、30 秒超时。`allow_private` 仅用于受控测试。
- **Android 3.2 离线 APK（versionCode 14）**：`AssetServer` 的音频直链代理同步平台域名阻断、公网 IP 校验与逐次重定向重新校验，返回相同的 `direct-audio-only` 策略头；保留系统分享的音频文件（缓存 ≤64 MB）/文本直链接收、`/_shared` 与 `/_recording` 只读端点。关于对话框与提示文案更新为合规说明，`appInfo()` 为 `GuitarTabStudio/3.2 offline`。
- **前端与文档**：前端版本升至 1.2.0，上传卡片的离线/在线导入提示明确合规边界；根 README、Android README、SPEC §30、CHANGELOG 与发布说明同步；独立 UI 预览包重打包并更新 mock 接口（`1.2.0-ui`）。
- **测试**：新增平台分享页/短链、私网与 CGNAT/IPv4 映射地址、凭据/反斜杠、重定向到内网或平台、伪装网页、策略响应头与源码合规回归；全量 **409 项** unittest 通过。

## ⚠️ Android 升级须知

- Android 3.2 与 3.1、3.0 使用同一调试签名，**已安装 3.1/3.0 的手机可直接覆盖升级**。
- 仍安装 2.9 或更早版本的手机需先卸载旧版再安装 3.2（旧版签名不一致无法覆盖安装；卸载会清除手机上的样本历史）。
- 旧 `GuitarTabStudio-android-3.1-offline.apk` 与 `.idsig` 签名文件已从 `guitar-tab/dist/` 移除，避免误装。

## 验证情况

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1：全量 **409 项**测试通过；`node --check frontend/app.js frontend/offline.js` 通过；Android Java 源以 `javac -encoding UTF-8 --release 8` 对 `android.jar` 编译通过。
- APK：`apksigner verify` v2/v3 通过；`aapt2 dump badging` 为 `com.guitartab.studio` / versionCode 14 / versionName 3.2 / minSdk 24 / targetSdk 34；46 条目 / www 35 条目，包含 `techniques.py`、`app.js`、`offline.js` 与 `styles.css` 且与工作树一致，无测试页与 `__pycache__`。
- 独立 UI 包：13 个文件，721,665 字节，由当前源码生成（`index.html`/`manifest.webmanifest` 仅做离线预览相对路径与 `ui-adapter.js` 适配改写）。
- 本环境无 Android 真机；本次未做真机安装、系统分享链路与平台分享页线上实测（平台分享页按设计不再支持，不保证任何第三方平台分享链接可用）。App 为 debug 签名，适用于自用与内测。

## 已知限制

- 公网音频直链必须无需登录即可直接下载且目标站点允许访问；平台分享页/短链、需要登录/Cookie/风控校验的链接会返回明确错误，请改用官方导出或本地文件。
- 公网地址校验与实际连接之间存在理论上的 DNS 重绑定窗口，已通过校验所有解析地址与逐次重定向校验降低风险，不宣称绝对防护。
- 面向单声部主导旋律；复音/混音为“最佳努力”并附 warning；和弦解读与效果器分析为启发式结果，仅供参考。
- 离线 APK 不内置 ffmpeg；桌面版非 WAV 音频解码与元数据探测通常需要 ffmpeg（缺失 ffprobe 时回退 ffmpeg 或只返回基础信息）。

完整变更见 [CHANGELOG.md](CHANGELOG.md)，使用说明见 [README.md](README.md)。
