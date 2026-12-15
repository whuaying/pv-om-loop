# -*- coding: utf-8 -*-
"""闭环 API 冒烟测试：需先启动 server.py。"""
import json
import sys
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SCENARIO = sys.argv[2] if len(sys.argv) > 2 else "fuse"
TARGET = "A03" if SCENARIO == "fuse" else "A05-A06"
EXPECTED_STRING = "A03-S11" if SCENARIO == "fuse" else "A05/A06"


def call(path, payload=None, method=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = method or "POST"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=10) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if body.get("code") != 0:
        raise AssertionError(f"{path} failed: {body}")
    return body["data"]


def wait_until(fn, timeout=30, interval=0.5):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        state = call("/api/state", method="GET")
        last = fn(state)
        if last:
            return state, last
        time.sleep(interval)
    raise AssertionError(f"wait timeout, last={last}")


def main():
    call("/api/sim/reset", {})
    call("/api/sim/trigger", {"scenario": SCENARIO})
    state, _ = wait_until(lambda s: any(a["status"] == "活动" for a in s["alarms"]))
    expected_status = "fault" if SCENARIO == "fuse" else "warning"
    assert any(x["status"] == expected_status for x in state["strings"]), "异常组串状态未更新"

    call("/api/missions", {"type": "inspect", "target": TARGET})
    state, defect = wait_until(lambda s: s["defects"][0] if s["defects"] else None)
    assert defect["stringId"] == EXPECTED_STRING

    wo = call(f"/api/defects/{defect['id']}/confirm", {})
    wo_id = wo["id"]

    for action in ["dispatch", "accept", "arrive", "process", "complete"]:
        wo = call(f"/api/work-orders/{wo_id}/transition", {"action": action})
        print(action, "->", wo["status"])

    state, wo = wait_until(
        lambda s: next((w for w in s["workOrders"] if w["id"] == wo_id and w.get("verifyPassed")), None),
        timeout=30,
    )
    assert wo["status"] == "待复核"

    wo = call(f"/api/work-orders/{wo_id}/transition", {"action": "close"})
    assert wo["status"] == "已关闭"

    report = call("/api/report", method="GET")
    assert report["closedCount"] >= 1
    assert report["kpi"]["recoveredKwh"] > 0

    # 旧版原生前端挂在 /legacy/；/ 为新版前端入口（未构建时回退旧版）
    for path in ["/", "/legacy/", "/app.js", "/styles.css"]:
        with urllib.request.urlopen(BASE + path, timeout=10) as resp:
            assert resp.status == 200 and len(resp.read()) > 100

    print("SMOKE_TEST_OK")
    print("work_order:", wo["code"], wo["status"], "recovered:", report["kpi"]["recoveredKwh"])


if __name__ == "__main__":
    main()
