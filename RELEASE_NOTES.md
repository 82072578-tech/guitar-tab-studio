# GuitarTab Studio v1.0.0 · 首个正式发行版

**音频 → 电吉他 / 木吉他六线 TAB**：本地离线运行，支持 Web、Windows/macOS/Linux 桌面版与 Android 离线 APK。上传或录制一段音频，即可获得单声部旋律六线 TAB、指板位置、和弦解读与效果器分析参考。

## 下载

| 产物 | 大小 | SHA-256 |
| --- | --- | --- |
| `GuitarTabStudio-android-3.0-offline.apk` | 11,034,058 字节 | `9e63f7ff7e12d4397baae6925a4a66628ea7e9b767f6ea62e69dfe238698e546` |
| `GuitarTabStudio-ui-standalone.zip` | 717,348 字节 | `672d794745006e2dcaa0c9fedd3766566aba12f8e3b5cf78719d56a282a242f9` |
| `SHA256SUMS.txt` | 206 字节 | 包含以上两者校验和 |

> 也可以在仓库 `guitar-tab/dist/` 直接获取相同文件；校验命令：`sha256sum -c SHA256SUMS.txt`（Windows 可用 `certutil -hashfile <文件> SHA256`）。

## 本版亮点

- **Android 3.0 离线 APK 重打**：同步最新技巧识别模块（`backend/techniques.py`：滑音 `/` `\`、击弦 `h`、勾弦 `p`、推弦 `b`、揉弦 `~`、闷音 `PM`）、技巧筛选条、实时指法条、乐句 A-B 循环、四向联动高亮与 IndexedDB v2 缓存；内置原生 `AudioRecord` 录音，完全离线运行。
- **独立 UI 前端包更新**：13 个文件，与当前前端源码字节一致，支持双击离线预览或接入真实后端。
- **完整项目文档**：补齐 `CHANGELOG.md`、`CONTRIBUTING.md`、`RELEASE_NOTES.md` 与 GitHub Issue 模板（问题反馈 / 功能建议）。
- **构建脚本修复**：`build_apk.ps1` 重写 `SHA256SUMS.txt` 时不再丢失独立 UI 包条目。

## ⚠️ Android 2.9 升级须知

本版重新生成了调试签名证书，**已安装 2.9 的手机请先卸载旧版再安装 3.0**（签名不一致无法覆盖安装；卸载会清除手机上的样本历史）。旧 `2.9` APK 已从仓库与发行资产中移除。

## 验证情况

- Python 3.12.14 + numpy 2.3.5 + ffmpeg 9.1：全量 **381 项**测试通过。
- APK：`apksigner verify` v2/v3 通过；`aapt2 dump badging` 为 `com.guitartab.studio` / versionCode 12 / versionName 3.0 / minSdk 24 / targetSdk 34；46 条目 / www 35 条目，包含 `techniques.py` 与最新 `app.js`，无测试页。
- 本环境无 Android 真机/模拟器：未做真机安装、UI 自动化与性能实测；App 为 debug 签名，适用于自用与内测。

## 已知限制

- 面向单声部主导旋律；复音/混音为“最佳努力”并附 warning。
- 和弦解读与效果器分析为启发式结果，仅供参考。
- 桌面版需要系统 Tkinter；非 WAV 音频解码需要 ffmpeg。

完整变更见 [CHANGELOG.md](CHANGELOG.md)，使用说明见 [README.md](README.md)。
