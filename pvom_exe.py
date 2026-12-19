# -*- coding: utf-8 -*-
"""桌面版入口：把主站后端与静态资源打包成单个 exe，双击即启动并打开浏览器。"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _force_utf8_stdio() -> None:
    """控制台被重定向时（CI、管道、日志文件）Windows 默认按 cp1252/cp936 编码，
    打印中文会直接 UnicodeEncodeError 把进程打崩，这里统一改成 UTF-8 且不因个别字符失败。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _bootstrap() -> None:
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent)))
    else:
        root = Path(__file__).resolve().parent
    for p in (str(root / "backend"), str(root)):
        if p not in sys.path:
            sys.path.insert(0, p)
    os.environ.setdefault("PYTHONUTF8", "1")
    _force_utf8_stdio()


if __name__ == "__main__":
    _bootstrap()
    import server

    server.main()