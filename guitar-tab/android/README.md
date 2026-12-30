# GuitarTab Studio · 安卓离线版（APK 3.2）

本目录是安卓安装包的源码与构建脚本。产物：

```
guitar-tab/dist/GuitarTabStudio-android-3.2-offline.apk
```

- 包名：`com.guitartab.studio`；versionCode 14 / versionName 3.2
- minSdk 24（Android 7.0）/ targetSdk 34；debug 签名（APK Signature Scheme v2/v3）
- 大小 11,050,442 字节；SHA-256 见 `guitar-tab/dist/SHA256SUMS.txt`（`d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea`）

## 1. 这是什么

- **完全离线**：APK 内置 Pyodide 0.28.2（CPython 3.13.2 + numpy 2.2.5，WebAssembly）与全部前端/后端代码；
  安装后不需要电脑、不需要联网、不需要局域网服务，音频分析与 TAB 生成全部在手机上完成。
- 界面与桌面版/网页版一致：TAB、音符（默认折叠 5 行）、指板、和弦解读、效果器分析、播放高亮、乐器（电吉他/木吉他）、调弦（7 套）/变调夹/量化/BPM、卡片折叠。
- 同步 v1.3.1–v1.3.5：底噪抑制（`backend/denoise.py`）、效果器分析改名与优化、分析/导出状态与模式一致性改进、转写精度与和弦解读改进；`MainActivity` 使用 `singleTask` + `onNewIntent`，同一时间只保留一个离线实例（再次打开回到当前页面，不叠加 WebView/内存占用）。
- 同步 v1.3.6 与技巧识别增量：三端录音修复（Web Audio PCM WAV 优先 / 原生 `AudioRecord`）、细化指法与技巧识别（`backend/techniques.py`：滑音 `/` `\`、击弦 `h`、勾弦 `p`、推弦 `b`、揉弦 `~`、闷音 `PM`）、技巧筛选条、实时指法条、乐句 A-B 循环、四向联动高亮与 IndexedDB v2 缓存（兼容 v1 升级）。
- 演奏模式切换：顶部「电吉他模式 / 木吉他模式」可自由切换，并同步乐器参数与重新分析；电吉他模式优先展示效果器分析，木吉他模式优先展示参数与和弦解读、效果器分析仅作辅助参考。内置 `demo_acoustic.wav` 示例。
- 支持 wav / mp3 / flac / m4a / m4b / ogg / oga / opus / webm / aac / 3gp / mp4 等音频文件上传，内置原生 `AudioRecord` 麦克风录音（直出 16-bit WAV，绕过 OEM WebView `getUserMedia` / `MediaRecorder` 无声或编码不兼容问题），并带实时音量电平条与取消按钮；分析前通过 WebView 解码探测格式/时长/采样率/声道。
- **系统分享与受控链接导入（3.1 新增，3.2 合规加固）**：在微信、文件管理器等选择「分享 / 用其他应用打开」→ GuitarTab Studio，可接收你有权使用的音频文件或文本链接（音频复制到应用缓存，单文件 ≤64 MB）；也可在 App 上传卡片粘贴公网 http/https 音频直链，由本机 `AssetServer` 代理下载（仅支持可直接下载的音频，拒绝 HTML/JSON/XML 等页面响应）。**不解析音乐/视频平台分享页，不使用登录态/Cookie/yt-dlp，不绕过平台风控、DRM 或版权限制**；平台内容请使用官方导出/下载功能，或导入本地文件/有权使用的音频直链。
- 样本历史：最近成功选择的 5 个音频自动保存在本机浏览器 IndexedDB（`gts-samples`），可在「1 · 选择音频」卡片的历史列表重新载入或逐条删除；示例音频不会占用名额。
- 导出 PDF：六线 TAB 谱与效果器分析均可导出 PDF（内置中文字体，约 1.36 MB/份）；PDF、TXT、JSON 均保存到系统「下载 / GuitarTab」目录（Android 10+ 走 MediaStore，旧系统走应用下载目录）。

## 2. 安装

1. 把 `GuitarTabStudio-android-3.2-offline.apk` 传到手机（数据线、微信文件传输、网盘均可）。
2. 在手机上点开 APK，按提示允许「安装未知应用」。
   - APK 使用 **debug 签名**（仅自用/内测）。Play Protect 若提示未知来源，请选择仍要安装。
3. 安装后桌面出现「GuitarTab Studio」图标，首次打开会花几秒加载内置 Python 引擎（界面会显示「离线引擎 · 本机运行 · 无需电脑」）。

> 旧版 1.0/2.0/2.1/2.2/2.3/2.4/2.5/2.6/2.7/2.8/2.9/3.0/3.1 已从 `dist/` 删除；**3.2 与 3.1/3.0 使用同一调试签名，可直接覆盖升级**。若手机仍安装 2.9 或更早版本，需先卸载旧版再安装（签名不一致无法覆盖安装；卸载会清除本机样本历史）。

## 3. 使用

1. 打开 App；等状态栏显示「离线引擎 · 本机运行 · 无需电脑」。
2. 在顶部选择「电吉他模式 / 木吉他模式」（会同步「2 · 参数」乐器），再点「拖拽音频到这里」选择手机里的音频，或点「● 录音」（首次会请求麦克风权限），或「载入示例」。
3. 分析完成后查看六线 TAB、音符、指板、和弦解读与效果器分析；可折叠卡片、播放试听、修改参数后点「重新分析」。
4. 「导出 PDF」（六线 TAB 谱）/「导出效果器分析 PDF」以及「导出 TXT / 导出 JSON」都会保存到系统「下载 / GuitarTab」。

### 常见问题

- **一直显示「离线引擎未就绪」/ 页面空白**：多为系统 WebView 过旧或损坏。到应用商店更新「Android System WebView」或 Chrome，再重开 App。
  本 App 需要 WebView 支持 WebAssembly（Android 8+ 通常满足；Android 7 旧机型请先更新 WebView）。
- **录音按钮无反应**：请在系统设置里给「GuitarTab Studio」麦克风权限；或改用「选择音频文件」。
- **导出找不到文件**：Android 10+ 在系统「文件」App →「下载」→「GuitarTab」；旧系统在 `Android/data/com.guitartab.studio/files/Download/GuitarTab`。
- **分析很慢/闪退**：Pyodide + numpy 需要约 300 MB 内存；低内存旧机建议先关闭其他 App。8 秒示例在电脑 Chromium 约 0.4–1 秒，
  手机上会明显更慢（估算数秒），属正常。
- **完全没有联网也能用**：App 只在本机 `127.0.0.1` 起一个只读资源服务给 WebView 使用，不访问外网。

## 4. 权限与安全

- `INTERNET`：用于本机回环 `http://127.0.0.1:<随机端口>` 加载内置前端/Pyodide 资源；只有在你主动粘贴音频直链导入时，才由本机代理请求该 http/https 地址（不向任何服务器上传你的音频或分析结果）。
- `RECORD_AUDIO` / `MODIFY_AUDIO_SETTINGS`：仅在你点「● 录音」时请求；可拒绝，拒绝后仍可用文件上传。
- 应用不申请存储写权限：导出通过 MediaStore（Android 10+）或应用专属目录完成。

## 5. 重新构建

构建工具链（非仓库内容，需自行安装）：Corretto JDK 17 + Android SDK platform-34 / build-tools 34.0.0 + debug.keystore。
默认构建根为 `%LOCALAPPDATA%\AndroidBuild`，也可用环境变量覆盖：

```powershell
# 可选覆盖（示例）
$env:GT_ANDROID_BUILD = "D:\AndroidBuild"   # 内含 jdk\ 与 sdk\（或 android-sdk\）
$env:ANDROID_SDK_ROOT = "D:\AndroidBuild\sdk"
$env:JAVA_HOME = "D:\AndroidBuild\jdk\jdk17.0.21_1"
```

```powershell
powershell -ExecutionPolicy Bypass -File guitar-tab\android\build_apk.ps1
```

流程：

1. `stage_www.ps1`：先清空 `android/assets/www/`，再把 `frontend/`（index.html、styles.css、app.js、offline.js、manifest、图标、demo.wav）、
    `backend/`（含 `constants.py`、`frames.py`、`denoise.py`、`pipeline.py`、`offline_entry.py`、`pdf_export.py`、`pdf_font.py`、`techniques.py`）与 `assets/demo_riff.wav`、`assets/demo_acoustic.wav`
   复制到 `android/assets/www/`，并复制 `pyodide/` 运行时（见下）。
2. `aapt2 compile/link`（资源 + Manifest，版本从 `AndroidManifest.xml` 读取：versionCode 14 / versionName 3.2；
   可用 `GT_ANDROID_VERSION_CODE` / `GT_ANDROID_VERSION_NAME` 覆盖）。
3. `javac`（android.jar）→ `d8` → 写入 `classes.dex`。
4. 以正斜杠路径把 `assets/www/**` 写入 APK（避免 Windows 下 aapt2 生成反斜杠资源名）。
5. `zipalign` → `apksigner`（debug keystore）→ 输出 `dist/GuitarTabStudio-android-<version>-offline.apk`，
   并写入 `dist/SHA256SUMS.txt`（APK 与同目录独立 UI 包的 SHA-256）；构建结束清理 `android/assets/www/`。

签名证书：`<GT_ANDROID_BUILD>\debug.keystore`（`androiddebugkey`，口令 `android`）。

### Pyodide 运行时（离线内置）

`android/assets/www/pyodide/` 需要以下文件（来自 Pyodide 0.28.2 官方发行）：

| 文件 | 字节 |
| --- | --- |
| `pyodide.js` | 17,340 |
| `pyodide.asm.js` | 1,072,977 |
| `pyodide.asm.wasm` | 8,645,911 |
| `python_stdlib.zip` | 2,416,715 |
| `pyodide-lock.json` | 109,732 |
| `numpy-2.2.5-cp313-cp313-pyodide_2025_0_wasm32.whl` | 3,109,648 |

`stage_www.ps1` 只把这些文件复制进 `www/pyodide/`（不打包其他包），保证 APK 体积可控。

### 构建后静态验收

构建脚本执行静态验收，建议在真机/模拟器上按以下命令人工复核：

```powershell
# 签名
& "...\build-tools\34.0.0\apksigner.bat" verify --verbose dist\GuitarTabStudio-android-3.2-offline.apk
# 清单/版本/权限
& "...\build-tools\34.0.0\aapt2.exe" dump badging dist\GuitarTabStudio-android-3.2-offline.apk
# 类
& "...\build-tools\34.0.0\dexdump.exe" classes.dex | findstr "MainActivity AssetServer LocalBridge NativeAudioRecorder"
```

另需检查 APK 内 `assets/www` 条目全部使用正斜杠、包含 `index.html / static/ / backend/ / pyodide/ / assets/demo_riff.wav / assets/demo_acoustic.wav`（含 `denoise.py`、`techniques.py`、`pdf_export.py`、`pdf_font.py`），
且不含任何 `test-*.html` 或 `__pycache__`。离线前端可在电脑 Chromium 打开 `?offline=1` 做同构验收（见仓库根 README）。

## 6. 架构速览

- `java/com/guitartab/studio/MainActivity.java`：启动 `AssetServer`，WebView 加载
  `http://127.0.0.1:<port>/?offline=1&app=android`；文件选择、录音权限、返回键、菜单。
- `AssetServer.java`：只绑定 `127.0.0.1` 的本机 HTTP 服务（4 个 daemon 线程），从 APK 的 `assets/www/` 读文件（无目录遍历、`no-store`），另提供 `/_recording/<token>.wav`、`/_shared/<token>`（当前分享缓存文件）只读端点，以及 `POST /api/import/url` 音频直链代理（仅公网 http/https，拒绝音乐/视频平台分享域名、本机/局域网/链路本地/CGNAT/保留地址与网页/JSON/XML 响应，重定向 ≤5 次且逐次重校验，≤64 MB，响应头 `X-GuitarTab-Import-Policy: direct-audio-only`）；不提供任意文件写入或目录访问。
- `java/com/guitartab/studio/NativeAudioRecorder.java`：原生 `AudioRecord` 录音器，直出 16-bit PCM 单声道 WAV，支持实时电平、5 分钟 / 60 MB 上限与自动清理。
- `LocalBridge.java`：`GTSAndroid.saveText(filename, text)` / `saveBase64(filename, base64, mime)` → 系统下载目录（MediaStore / 应用目录），桥接原生录音（`startNativeRecord` / `stopNativeRecord` / `cancelNativeRecord` / `getNativeRecordLevel` / `isNativeRecording`），提供 `getPendingShare()` 读取 `MainActivity` 从系统分享接收的待导入文件/文本；`appInfo()` 为 `GuitarTabStudio/3.2 offline`。
- 前端 `static/offline.js`：加载 `pyodide.js` → `loadPackage('numpy')` → 把内置 `backend/*.py` 写入 Pyodide 虚拟文件系统 →
  音频解码（WAV 自研 / 其他格式交给 Web Audio）→ 重采样 22050 → 写 float32 → 调用 `backend.offline_entry.transcribe_f32` → 返回与桌面相同的 JSON。
- 后端：`backend/pipeline.transcribe_samples` 与 HTTP 版共用同一套 onset/pitch/tab/chords/effects。

## 7. 版本记录

- **3.2 合规与安全加固（v1.2.0，2026-12-30）**：彻底移除平台分享页解析与 `yt-dlp` 集成，改为 `direct-audio-only` 策略。`AssetServer` 对 `POST /api/import/url` 增加平台分享域名阻断、公网 IP 校验（拒绝回环、私网、链路本地、组播、CGNAT、保留地址及 IPv4 映射 IPv6）与每次重定向重校验，并返回 `X-GuitarTab-Import-Policy`；`MainActivity` 关于对话框同步合规说明，`AndroidManifest.xml` 升至 versionCode 14 / versionName 3.2，`LocalBridge.appInfo()` 为 `GuitarTabStudio/3.2 offline`，前端版本 `1.2.0`、`/api/health` 以 `import_policy` 取代 `ytdlp`。APK `dist/GuitarTabStudio-android-3.2-offline.apk`，11,050,442 字节，SHA-256 `d36521ca545ec518fdfc153b0f90db6d78c8b883630f48b0f75788b087b043ea`；versionCode 14 / versionName 3.2，minSdk 24 / targetSdk 34，debug v2/v3；46 条目 / www 35 条目（`app.js`/`offline.js`/`styles.css`/`index.html` 与工作树一致，无测试页）；独立 UI 包 13 个文件，721,665 字节，SHA-256 `d1a73c065a12649eb87b6db6e2c43c1ffa95a0765093080b6098c5b18a688290`；全量 409 项测试通过；旧 `3.1` APK（含 `.idsig`）已删除，3.2 与 3.1/3.0 同签名可直接覆盖升级。本环境无真机，未做平台分享页/线上第三方平台解析实测（按设计不再支持，只接受公网音频直链、本地文件与系统分享的音频文件）。
- **3.1 多来源音频导入与分享接收（v1.1.0，2026-12-30）**：`AssetServer` 新增 `POST /api/import/url` 直链代理与 `/_shared/<token>` 当前分享文件端点；`MainActivity` 新增 SEND / SEND_MULTIPLE / VIEW 接收（音频流复制到缓存，≤64 MB；文本链接生成待导入事件并通过 `window.__gtsNativeShareCallback` 通知页面），`LocalBridge` 新增 `getPendingShare()` 并将 `appInfo()` 更新为 `GuitarTabStudio/3.1 offline`；`AndroidManifest.xml` 升至 versionCode 13 / versionName 3.1 并补充分享/打开意图过滤；同步前端直链导入、音频元数据探测与扩展格式支持（web 引擎版本 1.1.0）。APK `dist/GuitarTabStudio-android-3.1-offline.apk`，11,050,442 字节，SHA-256 `fdc006e42a5e4e9e911557be0c063a9d0398b2d372f170d16fbc97b5216e0d3f`；versionCode 13 / versionName 3.1，minSdk 24 / targetSdk 34，debug v2/v3；APK 46 条目 / www 35 条目（含 `techniques.py`、最新 `app.js`/`offline.js`/`styles.css`，无测试页）；独立 UI 包 13 个文件，721,587 字节，SHA-256 `936231f33c8f3c815b736b8eeb4e84fb44e3c8cdce985bb826ff74bd758e2663`；全量 401 项测试通过；旧 `3.0` APK 与 `.idsig` 已删除。3.1 与 3.0 同签名，可直接覆盖升级。本环境无真机/模拟器，未做系统分享与真机安装实测。
- **3.0 首个正式发行版（v1.0.0，2026-12-30）**：重新打包并同步最新技巧识别模块（`backend/techniques.py`）与四向联动 / IndexedDB v2 界面（`app.js`、`offline.js`、`styles.css`）；`AndroidManifest.xml` 升至 versionCode 12 / versionName 3.0，`LocalBridge.appInfo()` 与关于对话框同步为 3.0。APK `dist/GuitarTabStudio-android-3.0-offline.apk`，11,034,058 字节，SHA-256 `9E63F7FF7E12D4397BAAE6925A4A66628EA7E9B767F6EA62E69DFE238698E546`；versionCode 12 / versionName 3.0，minSdk 24 / targetSdk 34，debug v2/v3；APK 46 条目 / www 35 条目（页脚 SPEC v1.3.6，含 `techniques.py` 与原生录音，无测试页）。全量 381 项测试通过；旧 `2.9` APK 与 `.idsig` 已删除。**因调试签名证书重新生成，2.9 需卸载后再安装 3.0。**
- **2.9 原生录音与权限加固（2026-12-28）**：新增 `NativeAudioRecorder.java`（Android `AudioRecord` 直出 16-bit PCM WAV，绕过部分 OEM WebView `getUserMedia`/`MediaRecorder` 无声或解码失败），`AssetServer` 仅只读提供 `/_recording/<token>.wav`，`LocalBridge` 暴露原生录音桥接并更新 `appInfo()` 为 `GuitarTabStudio/2.9 offline`；`AndroidManifest.xml` 补齐 `MODIFY_AUDIO_SETTINGS`；`MainActivity` 完善 `onPermissionRequest`（仅授 `RESOURCE_AUDIO_CAPTURE`、异常保护）、`onPermissionRequestCanceled` 与 `onDestroy` 资源清理，并将 `setMediaPlaybackRequiresUserGesture` 设为 `false`；同步新版 Web 录音面板（实时音量电平条、取消、低音量提示）与 `offline.js` WAV/重采样回退。
  APK `dist/GuitarTabStudio-android-2.9-offline.apk`，11,009,404 字节，
  SHA-256 `18F67C5B3DBE77BCF2F9B08F7BDB6AEF28AF301112B9D05DE679AFC2B8080A22`；versionCode 11 / versionName 2.9，
  minSdk 24 / targetSdk 34，debug v2/v3；`aapt2` 验证 `launchMode=2`（singleTask）、`RECORD_AUDIO` 与 `MODIFY_AUDIO_SETTINGS`；APK 45 条目 / www 34 条目（页脚 SPEC v1.3.6，含 `NativeAudioRecorder`）；
  全量 370 项测试通过；旧 `2.8` APK 已删除。
- **2.8 桌面稳定性与单实例同步（2026-12-21）**：安卓 `AndroidManifest.xml` 的 `MainActivity` 增加 `android:launchMode="singleTask"` 并在 `onNewIntent` 中回到当前页面，避免重复打开多个离线实例/WebView；关于对话框更新到 2.8 并说明单实例策略；`LocalBridge.appInfo()` 为 `GuitarTabStudio/2.8 offline`。
  APK `dist/GuitarTabStudio-android-2.8-offline.apk`，10,997,116 字节，
  SHA-256 `3FE866EDBC9BE6209CDA67A2B22AE2EDEBB56A4E153ADD6ADF6294B0CDD28234`；versionCode 10 / versionName 2.8，
  minSdk 24 / targetSdk 34，debug v2/v3；`aapt2` 验证 `launchMode=2`（singleTask），内置 Pyodide 0.28.2 + numpy 2.2.5 与新版 Web 资源（34 个 www 条目，页脚 SPEC v1.3.5，无测试页）；
  全量 355 项测试通过；旧 `2.7` APK 与 `.idsig` 已删除。
- **2.7 同步 v1.3.1–v1.3.3 与离线打包修复（2026-12-21）**：同步底噪抑制（`backend/denoise.py`）、效果器分析优化、转写精度/和弦解读改进与桌面播放联动等上游更新；
  修复 `frontend/offline.js` 的 `BACKEND_FILES` 与 `android/stage_www.ps1` 遗漏 `denoise.py` 导致离线引擎启动失败的问题；
  APK `dist/GuitarTabStudio-android-2.7-offline.apk`，10,997,116 字节，
  SHA-256 `C32B63AE945667B7456CDE87D097AEE77BBA0D3094F52E82D1F99D0C54D6F3A5`；versionCode 9 / versionName 2.7，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5、新版 Web 资源（34 个 www 条目，无测试页）；
  全量 349 项测试通过；旧 `2.6` APK 已删除；离线 Chromium 实测 `?offline=1` 下示例转写 31 音符，TAB/效果器两类 PDF 均可导出。
- **2.6 模式切换与 PDF 导出（2026-12-19）**：三端新增「电吉他模式 / 木吉他模式」切换（电吉他优先效果器参数，木吉他优先参数与和弦解读），
  新增六线 TAB 谱 PDF 与效果器参数表 PDF 导出（Web/安卓/桌面），`LocalBridge.saveBase64` 保存 PDF；
  APK `dist/GuitarTabStudio-android-2.6-offline.apk`，10,980,657 字节，
  SHA-256 `2A7E68D55C14C3F24D3FB5BAB40D380289FC4290490BC5DBC5A304CD4B0FF1F2`；versionCode 8 / versionName 2.6，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5、新版 Web 资源（33 个 www 条目，无测试页）；
  全量 315 项测试通过；旧 `2.5` APK 已删除。
- **2.5 环境适配与效果器细化（2026-12-19）**：同步 Web 前端「环境」行（离线引擎/安全上下文/录音能力）、录音约束降级与存储降级、
  效果器置信度/逐项依据/建议效果链/warnings 显示；APK `dist/GuitarTabStudio-android-2.5-offline.apk`，9,575,575 字节，
  SHA-256 `F7AF32AFA7F161A1C93F812436693B56DCC5F43CA9AD25A6D502053A8F6ED67B`；versionCode 7 / versionName 2.5，
  签名 v2/v3 验证通过；全量 298 项测试通过；旧 `2.4` APK 已删除。
- **2.4 样本历史（2026-12-15）**：同步 Web 前端新增「最近 5 个样本」自动保存、历史列表载入与删除（IndexedDB `gts-samples`）；
  APK `dist/GuitarTabStudio-android-2.4-offline.apk`，9,571,479 字节，
  SHA-256 `004E23808B288A2EFAC14D802B849F33973728F49B85D5C95ED5FA8A9DD59834`；versionCode 6 / versionName 2.4，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5 与新版 Web 资源（42 条目 / 31 assets，无测试页）；
  全量 293 项测试通过；旧 `2.3` APK 已删除。
- **2.3 移植性增量（2026-12-13）**：构建脚本不再写死本机路径，支持 `GT_ANDROID_BUILD`/`ANDROID_SDK_ROOT`/`ANDROID_HOME`/`JAVA_HOME`；
  自动选最新 build-tools/platform、从 Manifest 读取并支持覆盖版本、输出名与 SHA256SUMS 自动生成、构建后清理 staging；
  图标脚本默认使用仓库 `guitar.ico`。APK `dist/GuitarTabStudio-android-2.3-offline.apk`，9,567,383 字节，
  SHA-256 `2C7683C61F904D074C8739BF0275773A87DAC96E5D80394E01B488D454FB4474`；versionCode 5 / versionName 2.3，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5 与 Web 资源（42 条目 / 31 assets，无测试页）；
  全量 288 项测试通过；旧 `2.2` APK 已删除。
- **2.2 木吉他/乐器模式（2026-12-13）**：三端同步新增乐器选择（电吉他/木吉他（原声））、7 套调弦（新增 DADGAD / Open D / Open G）、
  内置 `demo_acoustic.wav` 示例与木吉他效果器说明；APK `dist/GuitarTabStudio-android-2.2-offline.apk`，9,567,383 字节，
  SHA-256 `45B22E53CA2BA12C24C2E4DA60F4FDEF72AEDF7AA419516BA44ADC0F298EFE89`；versionCode 4 / versionName 2.2，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5 与新版 Web 资源（42 条目 / 31 assets，含 acoustic demo，无测试页）；
  全量 278 项测试通过；旧 `2.1` APK 已删除。
- **2.1 视觉升级（2026-12-13）**：三端统一 UI v2 视觉（品牌顶栏、卡片层级、和弦渐变卡、效果器双列对比条、
  移动端卡片头折行与双列和弦图）；APK `dist/GuitarTabStudio-android-2.1-offline.apk`，9,239,622 字节，
  SHA-256 `88C1FC68E47524997E201531ED554FD32680A05004A4964D85C8A894F7CFA642`；versionCode 3 / versionName 2.1，
  minSdk 24 / targetSdk 34，debug v2/v3；内置 Pyodide 0.28.2 + numpy 2.2.5 与新版 Web 资源（41 条目 / 30 assets，无测试页）；
  全量 273 项测试通过；旧 `2.0` APK 已删除。
- **2.0 离线版（2026-12-12）**：内置 Pyodide 0.28.2 + numpy 2.2.5；本机回环资源服务；离线分析、手机录音、
  TXT/JSON 导出到「下载/GuitarTab」；WebAssembly 能力检测与 `largeHeap`；深色 ActionBar/图标。
  APK 9,239,622 字节，SHA-256 `EEF75B471B8A0CC9960842B16756AE5F79FDCAF4A502293D47DA5F57CEB87B2D`。
  静态验收：`aapt2 badging`（com.guitartab.studio / 2.0 / minSdk 24 / targetSdk 34）、`apksigner` v2/v3、`dexdump` 类齐全、
  APK 内资源 41 项且无测试页；离线 Chromium 实测 demo 31 音符/4 小节/12 和弦/6 参数，TAB 与桌面 golden 完全一致。
  本机无真机/模拟器，未做真机安装与性能实测。
- **1.0 LAN 客户端（2026-12-12，已删除）**：WebView 加载电脑端 `--lan` 页面；被 2.0 离线版取代，旧 APK 已从 `dist/` 删除。

---

## 许可与第三方组件

安卓端代码采用 **MIT License**（见仓库根 `LICENSE`）。APK 内置的第三方组件：
**Pyodide 0.28.2**（MPL-2.0，含 CPython 3.13.2 / PSF-2.0）与 **NumPy 2.2.5**（BSD-3-Clause），
许可证副本与说明见 `../third_party_licenses/` 与 `../THIRD_PARTY_NOTICES.md`。
