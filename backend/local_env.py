# -*- coding: utf-8 -*-
"""零依赖本地环境变量加载：读取仓库根目录 `.env` 与 `.env.local`。

- `.env` 可提交默认值；`.env.local` 已被 `.gitignore` 忽略，用于本机密钥。
- 已存在于进程环境中的变量不覆盖；不解析命令、不扩展 shell。
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOADED = False


def _parse_line(line: str) -> tuple[str, str] | None:
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    key, value = line.split("=", 1)
    key = key.strip()
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    if not key:
        return None
    return key, value


def load(force: bool = False) -> None:
    """加载 `.env`、`.env.local`；`.env.local` 中的同名键优先。"""
    global LOADED
    if LOADED and not force:
        return
    merged: dict[str, str] = {}
    for filename in (".env", ".env.local"):
        path = ROOT / filename
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            parsed = _parse_line(line)
            if not parsed:
                continue
            key, value = parsed
            merged[key] = value
    for key, value in merged.items():
        if force or key not in os.environ:
            os.environ[key] = value
    LOADED = True
