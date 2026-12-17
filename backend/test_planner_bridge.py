# -*- coding: utf-8 -*-
"""V4.7 规划 API 主站联调测试：/api/planner/* 走主站鉴权、审计与 SQLite 持久化，不影响演示库。"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-planner-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "planner.db")

# 同时兼容 `unittest discover -s backend` 与从仓库根目录按模块路径执行。
_BACKEND_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _BACKEND_DIR.parent
for _path in (str(_BACKEND_DIR), str(_PROJECT_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import server as s  # noqa: E402

EXAMPLES = s.BASE_DIR / "pv_inspection_sim" / "integration" / "examples"


def _cleanup():
    try:
        s.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


class PlannerBridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = s.ThreadingHTTPServer(("127.0.0.1", 0), s.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_port
        cls.env_example = json.loads((EXAMPLES / "environment_request.json").read_text(encoding="utf-8"))
        cls.plan_example = json.loads((EXAMPLES / "plan_request.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        with s.LOCK:
            for table in ("planner_environments", "planner_results"):
                with s.DB.conn:
                    s.DB.conn.execute(f"DELETE FROM {table}")
            s.PLANNER = None

    def _call(self, method, path, body=None):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = Request(self.base + path, data=data, method=method,
                      headers={"Content-Type": "application/json; charset=utf-8"})
        try:
            with urlopen(req, timeout=60) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def _store_and_plan(self):
        status, stored = self._call("POST", "/api/planner/environment", json.loads(json.dumps(self.env_example)))
        self.assertEqual(status, 201)
        self.assertEqual(stored["status"], "stored")
        request = dict(self.plan_example, environment_id=stored["environment_id"])
        status, plan = self._call("POST", "/api/planner/plan", request)
        self.assertEqual(status, 200)
        return stored, plan

    def test_health_and_schema_report_sqlite_storage(self):
        status, health = self._call("GET", "/api/planner/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["storage"], "sqlite")
        self.assertEqual(health["service"], "pv-om-demo-planner")
        self.assertEqual(health["schema_version"], "1.0")
        self.assertEqual(health["boundary"], "simulation_only")
        self.assertEqual(health["environment_count"], 0)
        self.assertEqual(health["result_count"], 0)
        status, schema = self._call("GET", "/api/planner/schema")
        self.assertEqual(status, 200)
        self.assertEqual(schema["schema_version"], "1.0")
        self.assertIn("required_plan_fields", schema)

    def test_environment_and_plan_persist_in_business_database(self):
        stored, plan = self._store_and_plan()
        self.assertEqual(plan["plan_id"], "API-PLAN-DEMO")
        self.assertEqual(plan["plan_status"], "feasible")
        self.assertGreaterEqual(len(plan["missions"]), 1)
        env_id = stored["environment_id"]
        self.assertEqual(plan["environment_id"], env_id)
        status, env = self._call("GET", f"/api/planner/environment/{env_id}")
        self.assertEqual(status, 200)
        self.assertEqual(env["data_source"], "image_reference_synthetic")
        status, result = self._call("GET", "/api/planner/result/API-PLAN-DEMO")
        self.assertEqual(status, 200)
        self.assertEqual(result["plan_id"], plan["plan_id"])
        status, listing = self._call("GET", "/api/planner/results")
        self.assertEqual(status, 200)
        self.assertEqual(listing["count"], 1)
        self.assertEqual(listing["items"][0]["plan_id"], "API-PLAN-DEMO")
        # 主站 SQLite 确实落盘，且审计日志记录了环境登记与规划结果
        self.assertEqual(s.DB.count_documents("planner_environments"), 1)
        self.assertEqual(s.DB.count_documents("planner_results"), 1)
        actions = [row["action"] for row in s.DB.conn.execute(
            "SELECT action FROM audit WHERE action IN ('planner_environment','planner_plan')").fetchall()]
        self.assertIn("planner_environment", actions)
        self.assertIn("planner_plan", actions)
        health_status, health = self._call("GET", "/api/planner/health")
        self.assertEqual(health_status, 200)
        self.assertEqual(health["environment_count"], 1)
        self.assertEqual(health["result_count"], 1)
        # 模拟主站重启：清空进程内缓存，从 SQLite 重新加载后仍可查询环境与规划结果
        s.PLANNER = None
        status, env_again = self._call("GET", f"/api/planner/environment/{env_id}")
        self.assertEqual(status, 200)
        self.assertEqual(env_again["environment_id"], env_id)
        status, plan_again = self._call("GET", "/api/planner/result/API-PLAN-DEMO")
        self.assertEqual(status, 200)
        self.assertEqual(plan_again["plan_status"], "feasible")

    def test_replan_and_fleet_reuse_contract_and_persist(self):
        stored, plan = self._store_and_plan()
        event = {
            "type": "uav_unavailable",
            "timestamp_s": 300,
            "uav_id": self.env_example["uavs"][0]["uav_id"],
            "completed_task_ids": plan["missions"][0]["task_ids"] if plan["missions"] else [],
        }
        status, replanned = self._call("POST", "/api/planner/replan", {
            "environment_id": stored["environment_id"], "plan": plan, "event": event,
        })
        self.assertEqual(status, 200)
        self.assertEqual(int(replanned["plan_version"]), 2)
        self.assertNotEqual(replanned["plan_id"], plan["plan_id"])
        status, fetched = self._call("GET", f"/api/planner/result/{replanned['plan_id']}")
        self.assertEqual(status, 200)
        self.assertEqual(int(fetched["plan_version"]), 2)
        status, fleet = self._call("POST", "/api/planner/optimize-fleet", {
            "environment_id": stored["environment_id"], "counts": [1, 2],
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(fleet["candidates"]), 2)
        self.assertEqual(s.DB.count_documents("planner_results"), 2)

    def test_invalid_requests_return_contract_errors(self):
        status, body = self._call("POST", "/api/planner/environment", {"schema_version": "0.9"})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        status, body = self._call("POST", "/api/planner/plan", {"environment_id": "missing-env"})
        self.assertEqual(status, 400)
        self.assertIn("error", body)
        status, body = self._call("GET", "/api/planner/result/not-found")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "result_not_found")
        status, body = self._call("GET", "/api/planner/environment/not-found")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "environment_not_found")
        status, body = self._call("GET", "/api/planner/not-a-route")
        self.assertEqual(status, 404)
        self.assertEqual(body["error"], "route_not_found")

    def test_role_matrix_allows_operator_but_not_viewer_to_write(self):
        self.assertFalse(s.admin.can_write("viewer", "/api/planner/plan"))
        self.assertFalse(s.admin.can_write("viewer", "/api/planner/environment"))
        self.assertTrue(s.admin.can_write("operator", "/api/planner/plan"))
        self.assertTrue(s.admin.can_write("operator", "/api/planner/environment"))

    def test_planner_api_imports_without_gis_dependencies(self):
        code = (
            "import sys; sys.path.insert(0, %r); "
            "from pv_inspection_sim.integration.api import PlannerAPI; "
            "status, data = PlannerAPI().dispatch('GET', '/api/planner/health'); "
            "print(status, data['schema_version'])"
        ) % str(s.BASE_DIR)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        completed = subprocess.run([sys.executable, "-B", "-c", code], cwd=str(s.BASE_DIR),
                                   env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("200 1.0", completed.stdout)

    def test_demo_client_round_trip_against_main_station(self):
        script = s.BASE_DIR / "pv_inspection_sim" / "integration" / "demo_client.py"
        with tempfile.TemporaryDirectory(prefix="pvom-planner-client-") as out_dir:
            completed = subprocess.run(
                [sys.executable, "-B", str(script), "--base-url", self.base, "--output-dir", out_dir],
                cwd=str(s.BASE_DIR), capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            summary = json.loads(completed.stdout.strip().splitlines()[-1])
            self.assertEqual(summary["health"]["storage"], "sqlite")
            self.assertEqual(summary["plan_version"], 1)
            self.assertEqual(summary["replan_version"], 2)
            self.assertEqual(summary["fleet_candidates"], 3)
            for name in ("health.json", "environment.json", "plan_result.json",
                         "replan_result.json", "fleet_comparison.json"):
                self.assertTrue((Path(out_dir) / name).is_file(), name)


if __name__ == "__main__":
    unittest.main()