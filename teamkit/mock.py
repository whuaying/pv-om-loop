"""平台组维护。只读样例 + 无副作用预演。Python 3.10+，无外部依赖。"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from terrain import provider as terrain, planner
from scene import provider as scene
from gis import provider as gis
from weather import provider as weather

ROOT = Path(__file__).resolve().parent
PREFIX = "/api/v1/"


def load(name):
    return json.loads((ROOT/"shared"/(name+".json")).read_text(encoding="utf-8"))


def context():
    site = load("site")
    return dict(schemaVersion=1, siteId=site["siteId"], siteRevision=site["siteRevision"],
                site=site, terrain=terrain.build(site), scene=scene.build(site),
                remote=gis.build(site), forecast=weather.build(site))


def plan(ctx, req):
    if not isinstance(req, dict) or any(req.get(k) != ctx[k] for k in ("siteId","schemaVersion","siteRevision")):
        raise ValueError("站点、版本不一致")
    if not isinstance(req.get("requestId"),str) or not req["requestId"].strip():
        raise ValueError("缺少 requestId")
    devices, jobs = req["available"], req["jobs"]
    if (not isinstance(devices,list) or len(devices)!=len(set(devices))
            or not set(devices) <= {d["id"] for d in ctx["site"]["fleet"]}):
        raise ValueError("设备重复或不存在")
    if not isinstance(jobs,list) or not 1 <= len(jobs) <= 100:
        raise ValueError("需要 1 到 100 个任务")
    seen = set()
    for j in jobs:
        if not isinstance(j,dict) or not isinstance(j.get("id"),str) or not j["id"] or j["id"] in seen:
            raise ValueError("任务标识为空或重复")
        seen.add(j["id"])
        if j["arrayId"] not in {a["id"] for a in ctx["site"]["arrays"]} or j["scenario"] not in ("dust","fuse"):
            raise ValueError("未知方阵或场景")
        if j["scenario"]=="fuse" and j.get("stringId") not in {f"{j['arrayId']}-S{i:02d}" for i in range(1,13)}:
            raise ValueError("样例组串不属于方阵")
    return dict(schemaVersion=1, siteId=ctx["siteId"], siteRevision=ctx["siteRevision"],
                **planner.preview(ctx,req))


class Handler(BaseHTTPRequestHandler):
    def respond(self, result, status=200):
        payload = dict(code=0,data=result) if status==200 else dict(code=status,message=result)
        body = json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type","application/json; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        key = urlsplit(self.path).path
        if key == PREFIX+"context":
            return self.respond(context())
        if key == PREFIX+"example":
            return self.respond(plan(context(),load("request")))
        self.respond("未知路径",404)

    def do_POST(self):
        if self.path != PREFIX+"plans/preview":
            return self.respond("未知路径",404)
        try:
            size = int(self.headers.get("Content-Length",0))
            if not 0 < size <= 65536:
                raise ValueError("请求大小须为 1 至 65536 字节")
            result = plan(context(),json.loads(self.rfile.read(size)))
        except (ValueError,TypeError,KeyError) as e:
            return self.respond("请求字段或格式错误 "+str(e),400)
        self.respond(result)


def bind(start):
    """默认 8765 起顺延，避免被输入法、网盘等本机程序占用后直接起不来。"""
    for port in range(start, start+15):
        try:
            return ThreadingHTTPServer(("127.0.0.1",port),Handler)
        except OSError:
            print("端口 %d 被占用，试下一个" % port,flush=True)
    return None


if __name__=="__main__":
    import os
    start = os.environ.get("TEAMKIT_PORT") or "8765"
    if not (start.isdigit() and 0 < int(start) < 65536):
        print("TEAMKIT_PORT 需为 1—65535 的整数，当前为 "+start,flush=True)
        raise SystemExit(1)
    server = bind(int(start))
    if server is None:
        print("8765 起连续 15 个端口都被占用，请用 TEAMKIT_PORT 指定空闲端口",flush=True)
        raise SystemExit(1)
    base = "http://127.0.0.1:%d/api/v1/" % server.server_address[1]
    print("离线样例 "+base+"context",flush=True)
    print("默认排程 "+base+"example",flush=True)
    with server:
        server.serve_forever()
