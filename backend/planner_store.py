# -*- coding: utf-8 -*-
"""Planner API 与主站 SQLite 的桥接。

独立仿真包 pv_inspection_sim.integration.api.PlannerAPI 只把环境与结果保存在内存 dict，
供 8765 端口的本地 Mock 使用。主站通过本类把同一份契约挂到 /api/planner/*：
环境与规划结果写入主站 SQLite（planner_environments / planner_results），服务重启后仍可读取；
校验、求解、重规划与机队对比仍复用仿真包实现，不改变 v1.0 契约字段。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pv_inspection_sim.integration.api import PlannerAPI  # noqa: E402
from pv_inspection_sim.integration.schemas import AIRGROUND_CONTRACT_V1  # noqa: E402

_ENV_TABLE = "planner_environments"
_RESULT_TABLE = "planner_results"


class PersistentPlannerAPI(PlannerAPI):
    """PlannerAPI with SQLite-backed environment/result storage for the main station."""

    def __init__(self, db):
        super().__init__()
        self.db = db
        for table, target in ((_ENV_TABLE, self.environments), (_RESULT_TABLE, self.results)):
            rows = self.db.conn.execute(f"SELECT id, payload FROM {table} ORDER BY rowid").fetchall()
            for row in rows:
                target[row["id"]] = json.loads(row["payload"])

    def _persist(self, table, doc_id, payload):
        self.db.put_document(table, doc_id, payload)

    def dispatch(self, method, path, body=None):
        clean = urlparse(path).path.rstrip("/") or "/"
        if method == "GET" and clean == "/api/planner/health":
            return 200, {
                "status": "ok",
                "service": "pv-om-demo-planner",
                "schema_version": AIRGROUND_CONTRACT_V1["schema_version"],
                "storage": "sqlite",
                "storage_tables": [_ENV_TABLE, _RESULT_TABLE],
                "environment_count": self.db.count_documents(_ENV_TABLE),
                "result_count": self.db.count_documents(_RESULT_TABLE),
                "boundary": "simulation_only",
            }
        if method == "GET" and clean == "/api/planner/results":
            items = []
            for plan_id, plan in reversed(list(self.results.items())):
                if not isinstance(plan, dict):
                    continue
                items.append({
                    "plan_id": plan_id,
                    "environment_id": plan.get("environment_id"),
                    "scenario_id": plan.get("scenario_id"),
                    "plan_version": plan.get("plan_version"),
                    "plan_status": plan.get("plan_status"),
                    "strategy": plan.get("strategy"),
                })
            return 200, {"count": len(items), "items": items}
        try:
            status, data = super().dispatch(method, path, body)
        except (ValueError, KeyError, TypeError) as exc:
            return 400, {"error": str(exc)}
        if isinstance(data, dict):
            if method == "POST" and clean == "/api/planner/environment" and status == 201:
                env_id = data.get("environment_id")
                if env_id in self.environments:
                    self._persist(_ENV_TABLE, env_id, self.environments[env_id])
            elif method == "POST" and clean in ("/api/planner/plan", "/api/planner/replan") and status == 200:
                plan_id = data.get("plan_id")
                if plan_id:
                    self._persist(_RESULT_TABLE, plan_id, self.results.get(plan_id, data))
        return status, data