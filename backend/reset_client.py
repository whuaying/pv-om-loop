# -*- coding: utf-8 -*-
"""扫描本机演示端口并调用重置接口；服务未运行时删除本地 SQLite。"""
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "demo.db"


def reset_online() -> bool:
    for port in range(8000, 8030):
        url = f"http://127.0.0.1:{port}/api/sim/reset"
        try:
            req = urllib.request.Request(
                url,
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    print(f"已重置运行中的服务：{url}")
                    return True
        except Exception:
            continue
    return False


def main():
    if reset_online():
        return 0
    if DB.exists():
        DB.unlink()
        print(f"未检测到运行中的服务，已删除本地数据库：{DB}")
    else:
        print("未检测到运行中的服务，也没有旧数据库；下次启动将自动初始化。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
