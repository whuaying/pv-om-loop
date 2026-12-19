# -*- coding: utf-8 -*-
"""V4.6 新工作台入口：验证 /sim/real-station 与 /sim/baseline 可公开访问且返回离线 HTML。"""
import os
import tempfile
import threading
import unittest
import json
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-sim-entry-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "simentry.db")

import server as s  # noqa: E402


class SimConsoleEntryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        s.reset_state()
        cls.srv = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def _get(self, path):
        with urlopen(self.base + path, timeout=30) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()

    def _post(self, path, payload):
        body = json.dumps(payload).encode("utf-8")
        request = __import__("urllib.request", fromlist=["Request"]).Request(
            self.base + path, data=body, method="POST",
            headers={"Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_real_station_console_is_served_publicly(self):
        status, ctype, body = self._get("/sim/real-station")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())
        self.assertIn(b"SIMULATED THERMAL", body)

    def test_real_station_console_supports_embedded_mode(self):
        """GIS 页内嵌 ?embed=1：隐藏重复标题与底部说明，同时保持无参数独立打开不受影响。"""
        status, ctype, body = self._get("/sim/real-station?embed=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"html.embed .top .title{display:none}", body)
        self.assertIn(b"html.embed .bottom{display:none}", body)
        self.assertIn(b"embed=1", body)

    def test_baseline_console_is_served_publicly(self):
        status, ctype, body = self._get("/sim/baseline")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())

    def test_kubuqi_south_console_is_served_publicly(self):
        with urlopen(self.base + "/sim/kubuqi-south", timeout=30) as resp:
            status = resp.status
            ctype = resp.headers.get("Content-Type", "")
            cache = resp.headers.get("Cache-Control", "")
            body = resp.read()
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertEqual(cache, "no-cache")
        self.assertIn(b"<!DOCTYPE HTML>", body[:512].upper())
        self.assertIn(b"SIMULATED THERMAL", body)
        self.assertIn(b"SIMULATED DOCK CAM", body)
        self.assertIn(b"unverified_boundary", body)
        self.assertIn(b"embed", body)

    def test_kubuqi_south_embed_query_is_served(self):
        status, ctype, body = self._get("/sim/kubuqi-south?embed=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"SIMULATED DOCK CAM", body)

    def test_012_online_south_console_adds_parent_telemetry_bridge(self):
        status, ctype, body = self._get("/sim/online-kubuqi-south?embed=1")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"sceneId:'008'", body)
        self.assertIn(b"airborne_count", body)
        self.assertIn(b"simulation_only:true", body)
        self.assertIn(b"KUBUSH-PV-01_stageC", body)
        self.assertIn(b"sliding roof panel", body)
        self.assertIn(b"SIMULATED DOCK CAM", body)
        self.assertIn(b"simulation-control", body)

    def test_012_south_simulation_control_center_is_served(self):
        status, ctype, body = self._get("/sim/online-south-control")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn(b"/sim/online-kubuqi-south?embed=1", body)
        self.assertIn(b"event.source!==frame.contentWindow", body)
        self.assertIn(b"simulation_only!==true", body)

    def test_012_tracked_dock_model_asset_is_served(self):
        status, ctype, body = self._get("/sim/assets/kubush-pv-01-stageC.glb")
        self.assertEqual(status, 200)
        self.assertEqual(ctype.split(";")[0], "model/gltf-binary")
        self.assertEqual(body[:4], b"glTF")

    def test_sim_default_redirect_remains_command_console(self):
        import urllib.request

        class _NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(_NoRedirect)
        with self.assertRaises(HTTPError) as ctx:
            opener.open(self.base + "/sim", timeout=15)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(ctx.exception.headers.get("Location"), "/sim/command")

    def test_unknown_sim_asset_returns_404(self):
        with self.assertRaises(HTTPError) as ctx:
            self._get("/sim/not-a-console.html")
        self.assertEqual(ctx.exception.code, 404)

    def test_012_online_session_replans_and_recomputes_coverage(self):
        status, created = self._post("/api/sim/online-south/session", {"strategy": "S2"})
        self.assertEqual(status, 200)
        self.assertTrue(created["simulation_only"])
        session_id, revision = created["session_id"], created["revision"]
        event_status, event = self._post(
            f"/api/sim/online-south/session/{session_id}/event",
            {"session_id": session_id, "revision": revision,
             "type": "low_battery", "remaining_energy_wh": 80})
        self.assertEqual(event_status, 200)
        self.assertTrue(event["controls_paused"])
        self.assertTrue(event["plan"]["safe_degradation"]["active"])
        coverage_status, coverage = self._post(
            f"/api/sim/online-south/session/{session_id}/coverage",
            {"session_id": session_id, "revision": event["revision"],
             "asset_id": created["assets"][0]["asset_id"], "observations": []})
        self.assertEqual(coverage_status, 200)
        item = coverage["coverage"]
        self.assertGreater(item["target_area_m2"], 0)
        self.assertEqual(item["observation_count"], 0)
        self.assertTrue(item["simulation_only"])
        task = item["re_shoot_tasks"][0]
        reshoot_status, reshoot = self._post(
            f"/api/sim/online-south/session/{session_id}/reshoot",
            {"session_id": session_id, "revision": coverage["revision"],
             "asset_id": created["assets"][0]["asset_id"], "task_id": task["task_id"]})
        self.assertEqual(reshoot_status, 200)
        self.assertEqual(reshoot["coverage"]["observation_count"], 1)
        self.assertEqual(reshoot["reshoot"]["source"], "simulated_reshoot_footprint")

    def test_012_online_session_rejects_stale_revision(self):
        _, created = self._post("/api/sim/online-south/session", {"strategy": "S2"})
        status, payload = self._post(
            f"/api/sim/online-south/session/{created['session_id']}/event",
            {"session_id": created["session_id"], "revision": 0,
             "type": "road_closure", "zone": {"type": "polygon", "polygon_xy_m": [[1, 1], [2, 1], [2, 2]]}})
        self.assertEqual(status, 400)
        self.assertIn("stale_revision", payload["detail"])


if __name__ == "__main__":
    unittest.main()
