# GuitarTab Studio 后端包
"""GuitarTab Studio 后端（音频解码 / 起音检测 / 音高追踪 / TAB 生成 / HTTP 服务）。

本文件只承载包元信息，不导入任何重量级依赖，保证 `import backend` 在
骨架阶段即可通过（见 SPEC.md §3）。
"""

__version__ = "1.0.0"
__all__ = ["__version__"]
