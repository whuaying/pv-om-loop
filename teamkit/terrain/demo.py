"""生成版本化六方阵样例，或用隔离数据库在本机运行 V4 主站。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from .inspection import HeightGrid
from .planner import schedule
from .provider import dunes


TEAMKIT = Path(__file__).resolve().parents[1]


def _read(name):
    return json.loads((TEAMKIT / name).read_text(encoding="utf-8"))


def context(seed=42):
    # 从冻结数据包重建。只改变地形、贴地高度和版本，不挪用参考区坐标。
    ctx = _read("examples/context.json")["data"]
    site = ctx["site"]
    if (site["siteId"], site["siteRevision"]) != ("KQ-SIM", "sim-01"):
        raise ValueError("此沙丘模型仅适配 KQ-SIM / sim-01 的水平布局")
    ctx["asOf"] = _read("shared/request.json")["asOf"]
    ctx["terrain"] = dunes(seed)
    grid = HeightGrid(ctx["terrain"])
    for a in site["arrays"]:
        a["center"][2] = grid.elevation(*a["center"][:2])
    for d in site["fleet"]:
        d["dock"][2] = grid.elevation(*d["dock"][:2])
    geometry = json.dumps([site, ctx["terrain"]], sort_keys=True, allow_nan=False)
    revision = "sim-dunes-" + hashlib.sha256(geometry.encode()).hexdigest()[:10]
    ctx["siteRevision"] = site["siteRevision"] = revision
    ctx["scene"]["revision"] = revision
    ctx["scene"]["anchors"] = [dict(id=d["id"], enu=d["dock"].copy()) for d in site["fleet"]]
    return ctx


def write_json(path, data):
    """先写完整 JSON，再原子替换，避免服务读取到半个数据包。"""
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(raw)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def export(directory, ctx):
    directory.mkdir(parents=True, exist_ok=True)
    write_json(directory / "context.json", dict(code=0, data=ctx))
    write_json(directory / "blocked-request.json", dict(schemaVersion=1, siteId=ctx["siteId"],
               siteRevision=ctx["siteRevision"], available=["U01"], survey=True, road=2))
    req = _read("shared/request.json")
    jobs = req["jobs"]
    assigned = {j["arrayId"] for j in jobs}
    jobs.extend(dict(id="survey-" + a["id"], scenario="survey", arrayId=a["id"])
                for a in ctx["site"]["arrays"] if a["id"] not in assigned)
    for name, fleet in (("dual", ["U01", "U02"]), ("single", ["U01"]), ("none", [])):
        result = schedule(ctx, jobs, fleet, ctx["asOf"])
        result.update(schemaVersion=1, siteId=ctx["siteId"], siteRevision=ctx["siteRevision"],
                      source="mock", requestId="offline-" + name, previewOnly=True,
                      asOf=ctx["asOf"], available=fleet, jobs=jobs)
        write_json(directory / (name + ".json"), dict(code=0, data=result))
        print(name, len(result["routes"]), "routes,", len(result["pending"]), "pending,",
              result["makespanSec"], "s")


def serve(ctx):
    # 每次启动独立演示库。忽略外部投递、账号及其他数据库配置，只绑定本机。
    with tempfile.TemporaryDirectory(prefix="pvom-terrain-") as tmp:
        path = Path(tmp) / "context.json"
        write_json(path, ctx)
        env = {k: v for k, v in os.environ.items() if not k.startswith("PVOM_")}
        env.update(PVOM_DB=str(Path(tmp) / "demo.db"), PVOM_HOST="127.0.0.1", PVOM_CONTEXT=str(path))
        print("六方阵沙丘模拟 · 临时库，退出后清空 · 在智能巡检决策页触发低电流和积灰，勾选全站周期普查。", flush=True)
        # Windows 上无限期 wait 会延迟 Ctrl+C，短轮询让启动器有机会处理退出。
        with subprocess.Popen([sys.executable, "-B", "-u", "backend/server.py"],
                              env=env, cwd=TEAMKIT.parent,
                              creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
                              start_new_session=os.name != "nt") as station:
            try:
                while station.poll() is None:
                    time.sleep(0.25)
                if station.returncode:
                    raise SystemExit(station.returncode)
            except KeyboardInterrupt:
                station.terminate()
                print("已停止六方阵演示。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--export", type=Path, help="导出场地和双机、单机、无机三套只读结果")
    parser.add_argument("--serve", action="store_true", help="用隔离的临时库启动主站")
    args = parser.parse_args()
    if not args.export and not args.serve:
        parser.error("请指定 --export 目录 或 --serve")
    ctx = context(args.seed)
    print(ctx["siteId"], ctx["siteRevision"], "seed", args.seed)
    if args.export:
        export(args.export, ctx)
    if args.serve:
        serve(ctx)


if __name__ == "__main__":
    main()
