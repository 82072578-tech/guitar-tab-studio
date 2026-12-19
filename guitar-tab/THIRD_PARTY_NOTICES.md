# 第三方组件与许可声明

本项目原创代码按 **MIT License** 授权（见 [LICENSE](LICENSE)）。以下第三方组件随本仓库/安卓离线 APK 分发，适用各自的许可证，**不在本项目 MIT 许可的覆盖范围内**。许可证全文副本位于 `third_party_licenses/`。

## Pyodide 0.28.2 — MPL-2.0

- **位置**：`android/pyodide/`，并随 `dist/GuitarTabStudio-android-*-offline.apk` 打包。包含 `pyodide.js`、`pyodide.asm.js`、`pyodide.asm.wasm`、`pyodide-lock.json`、`python_stdlib.zip` 等。
- **许可**：Mozilla Public License 2.0（MPL-2.0），全文副本见 `third_party_licenses/Pyodide-MPL-2.0.txt`（来源 <https://raw.githubusercontent.com/pyodide/pyodide/0.28.2/LICENSE>，官方页面 <https://www.mozilla.org/MPL/2.0/>）。
- **源码**：<https://github.com/pyodide/pyodide/tree/0.28.2>。MPL-2.0 要求受 MPL 保护文件的源码可获取，可从该上游标签获取。
- Pyodide 内嵌 CPython 3.13.2 运行时与标准库，适用 Python Software Foundation License Version 2（PSF-2.0），全文副本见 `third_party_licenses/CPython-PSF-2.0.txt`（来源 <https://raw.githubusercontent.com/python/cpython/v3.13.2/LICENSE>）。

## NumPy 2.2.5 — BSD-3-Clause

- **位置**：`android/pyodide/numpy-2.2.5-cp313-cp313-pyodide_2025_0_wasm32.whl`，并随 APK 打包。
- **许可**：BSD-3-Clause；全文副本见 `third_party_licenses/NumPy-BSD-3-Clause.txt`（取自 wheel 内 `numpy-2.2.5.dist-info/LICENSE.txt`）。
- **源码**：<https://github.com/numpy/numpy>。

## Noto Sans SC（PDF 内嵌字体子集）— SIL OFL 1.1

- **位置**：`backend/pdf_font.py`（zlib + base64 内嵌的 TrueType 子集，运行时随 PDF 以 `/FontFile2` 嵌入）。
- **来源**：Google Fonts 的 Noto Sans SC（`https://github.com/google/fonts/tree/main/ofl/notosanssc`，可变字体 `NotoSansSC[wght].ttf`）；
  取 wght=400 实例并用 fontTools 子集化为 GB2312 一级字库 + ASCII + 常用标点（2,132,704 字节，SHA-256 `e9a645b9…`），重建方法见 `docs/PDF_EXPORT.md`。
- **许可**：SIL Open Font License 1.1，全文副本见 `third_party_licenses/NotoSansSC-OFL-1.1.txt`（来源 <https://raw.githubusercontent.com/google/fonts/main/ofl/notosanssc/OFL.txt>）。
  子集化为本项目对字体的修改；字体本身仍受 OFL 约束，不与本项目 MIT 许可混同。

## 未随附的第三方软件

- **FFmpeg**：不随本仓库、安装版或 APK 分发，仅在运行时从系统或用户自行安装的位置自动发现。若另行安装使用，请遵守对应构建的许可证（LGPL/GPL 等）。
- 前端不使用第三方 JS/CSS 库或构建工具；界面字体使用系统字体；应用图标为本项目原创，不在上述第三方声明范围内。

如发现遗漏或不准确之处，请通过仓库 Issue 反馈。
