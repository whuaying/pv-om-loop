# -*- coding: utf-8 -*-
"""桌面版入口：把主站后端与静态资源打包成单个 exe，双击即启动并打开浏览器。"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _bootstrap() -> None:
    if getattr(sys, "frozen", False):
        root = Path(getattr(sys, "_MEIPASS", str(Path(sys.executable).resolve().parent)))
    else:
        root = Path(__file__).resolve().parent
    for p in (str(root / "backend"), str(root)):
        if p not in sys.path:
            sys.path.insert(0, p)
    os.environ.setdefault("PYTHONUTF8", "1")


if __name__ == "__main__":
    _bootstrap()
    import server

    server.main()