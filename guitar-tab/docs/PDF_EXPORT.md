# PDF 导出说明（v1.3.0）

GuitarTab Studio 在 v1.3.0 增加两类 PDF 导出：

- **六线 TAB 谱**（`kind="tab"`）：曲目信息、木吉他模式下的和弦解读、分小节六线 TAB、分析提示；
- **效果器分析**（`kind="effects"`）：曲目信息、置信度与摘要、建议效果链、6 项效果器参数与分项依据、音频特征明细、风险提示。PDF 标题为「效果器分析」。

## 1. 纯标准库实现

- 生成器：`backend/pdf_export.py`（不依赖 reportlab/fpdf/weasyprint，离线 Pyodide 环境同样可用）。
- 公开接口：
  - `build_pdf(kind, result) -> bytes`：`kind` 为 `tab` 或 `effects`；失败抛 `PdfExportError`；
  - `default_pdf_filename(kind, result) -> str`：默认名 `<stem>_<yyyymmdd-HHMMSS>_tab.pdf` 或 `_effects.pdf`；
  - `export_pdf_b64(kind, result, filename=None) -> dict`：返回 `{"ok": true, "filename", "base64", "bytes"}`（安卓离线桥接使用）。
- 版式：A4 纵向 595.28 × 841.89 pt，左右边距 46 pt、上下 42 pt；深蓝表头、浅灰斑马行、浅蓝提示条；页脚 `GuitarTab Studio · <标题> · 第 N 页 / 共 M 页`。
- 在线接口：`POST /api/export/pdf`，JSON 请求 `{"kind": "tab"|"effects", "result": <转写成功响应>, "filename": "可选"}`，返回 `application/pdf`（上限 16 MB）。见 SPEC §6.7 与 §22.2。
- 离线/桌面：`window.GTSOffline.exportPdf()` 动态加载 `backend/pdf_export.py` 与 `backend/pdf_font.py` 后在浏览器内生成；安卓经 `LocalBridge.saveBase64()` 保存到「下载/GuitarTab」；桌面版直接写 `asksaveasfilename` 选择的路径。
- 文本：使用内置字体子集并把每个用到的字符映射到 ToUnicode CMap，因此中文可检索、可复制；子集外的字符回退为 `?`。

## 2. 内嵌字体

- 文件：`backend/pdf_font.py`（自动生成，勿手改），以 zlib(level=9) + base64 内嵌 **Noto Sans SC** 子集（TrueType，2,132,704 字节，SHA-256 `e9a645b9ae8adcc8a501a6561b29006f3fa019c0144270733b0c6b0d8addbc1a`）。
- 字符集：ASCII 0x20–0x7E、GB2312 一级汉字（0xB0A1–0xD7FE）、常见中文标点与符号（`·—…“”‘’「」『』（）【】《》、。，；：？！％℃×÷→←↓↑•●○■□★☆`）以及 0x00A0–0x00FF、0x2000–0x206F 区间。
- 运行时：`pdf_font.font_bytes()` 解压并缓存；`pdf_export` 解析 TTF 的 `cmap`/`hmtx`/`head`/`hhea`/`maxp`/`OS/2`/`post`，把字体作为 CIDFontType2 + FontFile2 嵌入，并写出 ToUnicode CMap。
- 许可：Noto Sans SC 以 **SIL Open Font License 1.1** 分发；全文见 `third_party_licenses/NotoSansSC-OFL-1.1.txt`，来源与版权见 `THIRD_PARTY_NOTICES.md`。子集化属于对字体的修改，字体仍受 OFL 约束，不并入本项目 MIT 许可。
- 体积：PDF 约 1.3 MB（主要是字体子集），换行/分页后大小基本稳定。

### 重建字体模块（仅维护时）

运行期无需 fontTools；仅重建字体时需要：

1. 从 Google Fonts 取 `NotoSansSC[wght].ttf`（<https://github.com/google/fonts/tree/main/ofl/notosanssc>）。
2. 用 fontTools `instantiateVariableFont(font, {"wght": 400})` 实例化，再 `subset` 到第 2 节字符集（保留 `name`、`cmap`、`glyf`、`hmtx` 等，去掉 GSUB/GPOS/GDEF 等可选表，`flavor=None`）。
3. 将得到的 TTF 以 `zlib.compress(data, 9)` + base64 写回 `backend/pdf_font.py` 的 `FONT_DATA`，并同步 `FONT_SOURCE_SHA256` 与 `FONT_BYTES`。

（`backend/pdf_font.py` 文件头记录了当前字体的 SHA-256 与字节数；实际交付只保留生成后的模块。）

## 3. 版式细节

- **TAB 谱**：抬头 `GUITARTAB STUDIO`、导出时间、标题「六线 TAB 谱」、源文件名与模式横幅（「当前模式：木吉他」或「当前模式：电吉他」）；曲目信息两列；木吉他模式先「和弦解读」（调性/进行/逐段表格/注意）再「六线 TAB」，电吉他模式 TAB 优先且不渲染和弦解读；每个小节重绘 6 条弦线（e B G D A E），品位数字放在对应弦上，空弦为 0；小节超宽时自动换页并作为新小节继续排版；末页附「分析提示」（未落位音符、原声模式效果器参考提示等）。
- **效果器分析**：抬头「效果器分析」与曲目信息、模式提示（写明当前是木吉他还是电吉他）、置信度与摘要、建议效果链表（未启用项灰显）、6 项参数表（效果器/参数值/分项依据/状态）、音频特征明细、风险提示列表。
- 分页策略：所有内容按页面剩余高度排版，必要时换页；页脚在每页结束时生成，总页数在文档结束时回填到 `/Pages` 树。

## 4. 测试

- `tests/test_pdf.py`：生成两类 PDF、结构断言（`/FontFile2`、`/ToUnicode`、`/CIDFontType2`、A4 MediaBox、页数）、最小结果、文件名与非法参数。
- `tests/test_api.py`：`POST /api/export/pdf` 两类成功、自定义文件名与 Content-Disposition、400/415/413。
- 手工验收：用 pypdfium2 等工具把真实 `demo_riff.wav` / `demo_acoustic.wav` 结果渲染为 PNG 检查中文、线条、分页与表格。
