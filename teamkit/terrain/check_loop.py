"""V4 主站本机联调。独立进程运行 python -B -m teamkit.terrain.check_loop -v。"""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import demo


class MainStationLoop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # server 导入时直接打开 SQLite。只使用本次进程自己创建的库。
        if "server" in sys.modules:
            raise RuntimeError("请用独立进程运行本联调，避免复用已经打开的业务库")
        tmp = tempfile.TemporaryDirectory(prefix="pvom-terrain-test-")
        cls.addClassCleanup(tmp.cleanup)
        cls.path = Path(tmp.name) / "context.json"
        env = {k: v for k, v in os.environ.items() if not k.startswith("PVOM_")}
        # Match the frozen terrain/weather fixtures. Without an explicit replay
        # clock the main station derives asOf from the host's current weather,
        # which can fall outside the fixture's 2026-12-16 normal window.
        env.update(PVOM_DB=str(Path(tmp.name) / "test.db"), PVOM_CONTEXT=str(cls.path),
                   PVOM_WEATHER_NOW="2026-12-16T02:00:00Z")
        isolated = patch.dict(os.environ, env, clear=True)
        isolated.start()
        cls.addClassCleanup(isolated.stop)
        with patch.object(sys, "path", [str(demo.TEAMKIT.parent / "backend"), *sys.path]):
            import server
        cls.s = server
        cls.addClassCleanup(server.DB.conn.close)
        http = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.addClassCleanup(http.server_close)
        threading.Thread(target=http.serve_forever, daemon=True).start()
        cls.addClassCleanup(http.shutdown)
        cls.base = f"http://127.0.0.1:{http.server_port}/api"

    def setUp(self):
        demo.write_json(self.path, demo.context())
        self.s.reset_state()
        self.before = self.api("/state")["missions"]

    def api(self, path, body=None, status=200):
        payload = json.dumps(body).encode() if body is not None else None
        req = Request(self.base + path, data=payload, headers={"Content-Type": "application/json"})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            result = json.load(response)
            self.assertEqual(response.status, status, (path, result.get("message")))
            self.assertEqual(result["code"], 0 if status == 200 else status)
            return result.get("data")

    def commit(self, p, status=200):
        return self.api("/v1/plans/commit", dict(previewId=p["previewId"],
                        inputRevision=p["inputRevision"], idempotencyKey="test-" + p["previewId"]), status)

    def tick_until_idle(self):
        # 只加速模拟时钟，任务状态、诊断和写库均由主站执行。
        for _ in range(200):
            with self.s.LOCK:
                self.s.advance_missions()
                active = [m for m in self.s.STATE["missions"] if m["status"] != "completed"]
                if any(m.get("scenario") == "dust" and m.get("planId") for m in active):
                    self.assertFalse(any(d["thermalKind"] == "dust" for d in self.s.STATE["defects"]))
                if not active:
                    return
        self.fail("任务未在 200 次主站时钟内结束")

    def test_snapshot_and_fixture(self):
        self.api("/sim/trigger", dict(scenario="dust"))
        p = self.api("/v1/plans/preview", {})
        demo.write_json(self.path, demo.context(7))
        self.commit(p, 409)
        self.api("/v1/plans/preview", dict(siteRevision=p["siteRevision"]), 400)
        ctx = self.api("/v1/context")
        fixture = json.loads((demo.TEAMKIT / "shared/request.json").read_text(encoding="utf-8"))
        fixture["siteRevision"] = ctx["siteRevision"]
        result = self.api("/v1/plans/preview", fixture)
        self.assertNotIn("previewId", result)
        self.assertEqual(len(result["routes"]), 3)
        self.assertEqual(self.api("/state")["missions"], self.before)

    def test_degraded(self):
        self.api("/sim/trigger", dict(scenario="dust"))
        p = self.api("/v1/plans/preview", dict(available=[], survey=True))
        self.assertEqual([j["reason"] for j in p["pending"]], ["NO_DEVICE"] * 6)
        self.commit(p, 400)
        p = self.api("/v1/plans/preview", dict(available=["U01"], survey=True, road=2))
        self.assertEqual({r["droneId"] for r in p["routes"]}, {"U01"})
        self.assertEqual(len(p["comparison"][0]["missed"]), 6)
        self.assertFalse(p["comparison"][2]["missed"])
        ctx = demo.context()
        ctx["forecast"]["windows"][0]["end"] = "2026-12-16T02:03:30Z"
        demo.write_json(self.path, ctx)
        short = self.api("/v1/plans/preview", dict(available=["U01"], survey=True))
        self.assertTrue(short["routes"] and short["pending"])
        self.assertEqual({j["reason"] for j in short["pending"]}, {"WINDOW_END"})
        self.commit(short, 400)
        self.assertEqual(self.api("/state")["missions"], self.before)

    def test_fault_dust_and_rework(self):
        self.api("/sim/trigger", dict(scenario="dust"))
        old = self.api("/v1/plans/preview", {})
        self.api("/sim/trigger", dict(scenario="fuse"))
        self.commit(old, 409)
        p = self.api("/v1/plans/preview", dict(survey=True))
        self.assertEqual(p["routes"][0]["arrayId"], "A03")
        self.assertEqual({r["arrayId"] for r in p["routes"]}, set(p["required"]))
        committed = self.commit(p)
        self.assertEqual(self.commit(p), committed)
        self.assertEqual(self.api("/v1/plans/" + committed["planId"]), committed)
        self.assertEqual(len(set(committed["missionIds"])), 6)
        busy = self.api("/v1/plans/preview", dict(survey=True))
        self.assertFalse(busy["routes"])
        self.assertEqual({r["reason"] for r in busy["pending"]}, {"NO_DEVICE"})
        proof = dict(id=committed["missionIds"][0], reference="模拟-未完成", accepted=True)
        self.api("/v1/evidence", proof, 400)
        # 重新从 SQLite 读入，验证队列恢复后仍能按计划完成。
        with self.s.LOCK:
            self.s.STATE = self.s.load_state()
        self.tick_until_idle()
        state = self.api("/state")
        batch = [m for m in state["missions"] if m.get("planId") == committed["planId"]]
        self.assertCountEqual([m["id"] for m in batch], committed["missionIds"])
        self.assertCountEqual([m for m in state["missions"] if m not in batch], self.before)
        self.assertCountEqual([d["thermalKind"] for d in state["defects"]], ["dust", "fuse"])
        for index, m in enumerate(batch):
            self.assertFalse(m.get("evidence"))
            route = committed["routes"][m["routeIndex"]]
            self.assertEqual((m["jobId"], m["target"], m["droneId"]),
                             (route["jobId"], route["arrayId"], route["droneId"]))
            required_area = m["coverage"]["requiredAreaM2"]
            coverage = dict(requiredAreaM2=required_area, validAreaM2=required_area, footprints=[])
            if index == 1:
                # 不能给第二个方阵重复登记上一条证据，即使影像覆盖合格。
                self.api("/v1/evidence", dict(id=m["id"], accepted=True,
                                               reference="模拟-" + batch[0]["target"], coverage=coverage), 400)
            self.api("/v1/evidence", dict(id=m["id"], accepted=True,
                                          reference="模拟-" + m["target"], coverage=coverage))
        for defect in state["defects"]:
            if defect["thermalKind"] == "fuse":
                self.assertEqual(defect["stringId"], "A03-S11")
            order = self.api("/defects/" + defect["id"] + "/confirm", {})
            path = "/work-orders/" + order["id"] + "/transition"
            for action in ("dispatch", "accept", "arrive", "process"):
                self.api(path, dict(action=action))
            if defect["thermalKind"] == "dust":
                self.api(path, dict(action="complete", verifyOutcome="fail"))
                self.tick_until_idle()
                self.api(path, dict(action="close"), 400)
                failed = next(w for w in self.api("/state")["workOrders"] if w["id"] == order["id"])
                self.assertFalse(failed["verifyPassed"])
                self.assertEqual(failed["status"], "处理中")
            self.api(path, dict(action="complete"))
            self.api(path, dict(action="close"), 400)
            self.tick_until_idle()
            closed = self.api(path, dict(action="close"))
            self.assertTrue(closed["verifyPassed"])
            self.assertEqual(closed["status"], "已关闭")
        report = self.api("/report")
        self.assertEqual((report["defectCount"], report["workOrderCount"], report["closedCount"]), (2, 2, 2))
        stored = self.s.load_state()
        self.assertEqual(sum(bool(m.get("evidence")) for m in stored["missions"]), 6)
        self.assertTrue(all(w["status"] == "已关闭" for w in stored["workOrders"]))


if __name__ == "__main__":
    unittest.main()
