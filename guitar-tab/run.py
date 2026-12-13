# GuitarTab Studio 启动器（SPEC.md §4.8）
"""一键启动本地 GuitarTab Studio 服务。

用法::

    python run.py [--host 127.0.0.1] [--port 8765] [--no-browser] [--no-fallback]

默认监听 ``127.0.0.1:8765``；端口被占用时依次尝试 ``8770``、``8772``，再按
``+1`` 递增最多 10 次。``--no-fallback`` 关闭回退；``--no-browser`` 不打开浏览器。
``Ctrl+C`` 停止服务并返回 0；无法绑定任何端口时打印中文错误并返回 1。
"""

from __future__ import annotations

import argparse
import errno
import sys
import socket
import webbrowser

#: SPEC.md §4.8 约定的前两个备用端口。
_PREFERRED_FALLBACK_PORTS: tuple[int, ...] = (8770, 8772)

#: 递增尝试的额外端口数。
_EXTRA_FALLBACK_COUNT: int = 10

_BANNER_WIDTH = 60


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="GuitarTab Studio — 本地音频转电吉他 TAB 服务（中文界面，离线运行）",
        epilog=(
            "示例：python run.py --port 8765  |  "
            "python run.py --no-browser  |  python run.py --no-fallback  |  "
            "python run.py --lan（允许同一局域网的手机访问）"
        ),
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="监听地址（默认 127.0.0.1，仅本机可访问）",
    )
    parser.add_argument(
        "--lan",
        action="store_true",
        help="监听所有网卡（0.0.0.0），允许同一局域网的手机/平板访问；无登录鉴权，仅建议在可信网络内临时使用",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="监听端口（默认 8765；被占用时自动回退）",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="启动后不自动打开浏览器",
    )
    parser.add_argument(
        "--open",
        action="store_true",
        dest="open_browser",
        help="启动后自动打开浏览器（默认行为，保留该参数便于脚本显式指定）",
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="端口被占用时不尝试备用端口，直接报错退出",
    )
    return parser


def fallback_ports(port: int, no_fallback: bool = False) -> list[int]:
    """返回按顺序尝试的端口列表（去重）。"""

    if no_fallback:
        return [int(port)]
    candidates: list[int] = [int(port)]
    for candidate in _PREFERRED_FALLBACK_PORTS:
        candidates.append(candidate)
    for offset in range(1, _EXTRA_FALLBACK_COUNT + 1):
        candidates.append(int(port) + offset)
    unique: list[int] = []
    for candidate in candidates:
        if candidate > 0 and candidate not in unique:
            unique.append(candidate)
    return unique


def _port_reason(exc: OSError) -> str:
    """把绑定失败翻译成可读中文原因。"""

    if exc.errno == errno.EADDRINUSE:
        return "端口已被占用"
    if exc.errno == errno.EACCES:
        return "没有权限绑定该端口"
    return str(exc) or "端口不可用"


def _display_host(host: str) -> str:
    cleaned = (host or "").strip()
    if cleaned in {"", "0.0.0.0", "::", "*"}:
        return "127.0.0.1"
    if ":" in cleaned and not cleaned.startswith("["):
        return f"[{cleaned}]"
    return cleaned


def _is_wildcard_host(host: str) -> bool:
    return (host or "").strip() in {"", "0.0.0.0", "::", "*"}


def lan_ipv4_addresses() -> list[str]:
    """尽力获取本机局域网 IPv4 地址，用于手机访问提示。"""

    addresses: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("10.255.255.255", 1))
            addresses.append(probe.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET, socket.SOCK_STREAM):
            candidate = info[4][0]
            if candidate and candidate not in addresses:
                addresses.append(candidate)
    except OSError:
        pass

    result: list[str] = []
    for address in addresses:
        cleaned = (address or "").strip()
        if not cleaned or cleaned.startswith("127.") or cleaned.startswith("169.254."):
            continue
        if cleaned == "0.0.0.0" or cleaned in result:
            continue
        result.append(cleaned)
    return result


def _print_startup_banner(host: str, port: int, version: str, fallback_note: str) -> None:
    line = "=" * _BANNER_WIDTH
    url = f"http://{_display_host(host)}:{port}/"
    print(line)
    print(f"  GuitarTab Studio {version} — 音频转电吉他 TAB")
    print(f"  服务已启动：{url}")
    if _is_wildcard_host(host):
        lan_addresses = lan_ipv4_addresses()
        if lan_addresses:
            print("  手机访问（同一 Wi-Fi 或局域网）：")
            for address in lan_addresses:
                print(f"    http://{address}:{port}/")
        else:
            print("  手机访问：未检测到局域网 IPv4 地址，请检查本机网络连接。")
        print("  提示：首次启动时 Windows 防火墙可能询问，请允许“专用网络”。")
        print("  安全提醒：本服务没有登录鉴权，请只在可信局域网内临时使用。")
    if fallback_note:
        print(f"  提示：{fallback_note}")
    print("  按 Ctrl+C 停止服务")
    print(line)
    sys.stdout.flush()


def main(argv: list[str] | None = None) -> int:
    # 延迟导入：保证 ``--help`` 在缺少 numpy 等依赖时仍可用。
    from backend import __version__
    from backend import app as backend_app

    args = build_parser().parse_args(argv)
    host = "0.0.0.0" if args.lan else (args.host or backend_app.DEFAULT_HOST)
    requested_port = int(args.port)
    open_browser = bool(args.open_browser) or not bool(args.no_browser)

    candidates = fallback_ports(requested_port, no_fallback=args.no_fallback)
    last_error: OSError | None = None
    server = None
    actual_port = requested_port

    print(f"GuitarTab Studio 正在启动：{host}:{requested_port} …")
    sys.stdout.flush()
    for index, port in enumerate(candidates):
        try:
            server = backend_app.create_server(host, port)
        except OSError as exc:
            last_error = exc
            if index + 1 < len(candidates):
                print(f"端口 {port} 不可用（{_port_reason(exc)}），尝试备用端口 {candidates[index + 1]} …")
                sys.stdout.flush()
                continue
            break
        except Exception as exc:  # pragma: no cover - 兜底：未预期错误给出中文提示
            print(f"无法启动服务：{exc}", file=sys.stderr)
            return 1
        actual_port = int(server.server_address[1])
        break

    if server is None:
        detail = f"：{last_error}" if last_error else ""
        print(
            f"无法启动服务：端口 {requested_port} 及备用端口均不可用{detail}。"
            "请关闭占用端口的程序，或使用 --port 指定其他端口。",
            file=sys.stderr,
        )
        sys.stderr.flush()
        return 1

    fallback_note = ""
    if actual_port != requested_port:
        fallback_note = f"端口 {requested_port} 已被占用，已改用 {actual_port}"
    url = f"http://{_display_host(host)}:{actual_port}/"
    _print_startup_banner(host, actual_port, __version__, fallback_note)

    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:  # pragma: no cover - 没有默认浏览器时不影响服务
            print("未能自动打开浏览器，请手动访问上方 URL。", file=sys.stderr)

    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        print("\n服务已停止")
        sys.stdout.flush()
        return 0
    finally:
        try:
            server.server_close()
        except Exception:  # pragma: no cover - 关闭失败不影响退出码
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
