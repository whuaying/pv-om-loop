"""Only reset a running instance backed by the expected demo database."""
import base64
import hashlib
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

db = Path(os.getenv("PVOM_DB", Path(__file__).resolve().parents[1] / "data/demo.db"))
identity = hashlib.sha256(str(db.resolve()).lower().encode()).hexdigest()
headers = {"Content-Type":"application/json"}
if os.getenv("PVOM_ADMIN"):
    headers["Authorization"]="Basic "+base64.b64encode(("admin:"+os.environ["PVOM_ADMIN"]).encode()).decode()

if __name__ == "__main__":
    for port in range(8000,8030):
        root=f"http://127.0.0.1:{port}/api/"
        try:
            with urlopen(root+"instance",timeout=.6) as res:
                info=json.load(res)["data"]
            if info["product"]!="pv-om-demo" or info["instance"]!=identity:
                continue
        except (OSError,ValueError,KeyError,TypeError):
            continue
        with urlopen(Request(root+"sim/reset",data=b"{}",headers=headers),timeout=10) as res:
            if json.load(res)["code"]==0:
                print("已重置并保留重置前快照",db)
                break
    else:
        print("未找到匹配的本机演示服务，请启动后在控制台重置。未删除数据库。")
        raise SystemExit(1)
