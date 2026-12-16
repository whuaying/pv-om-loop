"""Minimal local REST mock supporting both fixed-base and v1.0 air-ground plans."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from ..airground.closure import replan_closed_loop, run_closed_loop
from ..core import Planner, optimize_fleet, replan
from .schemas import (
    AIRGROUND_CONTRACT_V1,
    validate_airground_plan,
    validate_environment,
    validate_plan,
)


def _is_airground_env(env: dict, body: dict | None = None) -> bool:
    if body and body.get("mode") == "airground":
        return True
    if body and body.get("mode") == "core":
        return False
    return bool(env.get("vehicles") and env.get("stops"))


class PlannerAPI:
    def __init__(self):
        self.environments = {}
        self.results = {}

    def dispatch(self, method, path, body=None):
        parts = [p for p in urlparse(path).path.split("/") if p]
        if method == "GET" and parts == ["api", "planner", "health"]:
            return 200, {
                "status": "ok",
                "service": "tmuci-planner-mock",
                "schema_version": AIRGROUND_CONTRACT_V1["schema_version"],
                "storage": "in_memory",
            }
        if method == "GET" and parts == ["api", "planner", "schema"]:
            return 200, AIRGROUND_CONTRACT_V1
        if method == "POST" and parts == ["api", "planner", "environment"]:
            env = validate_environment(body)
            key = env.get("environment_id", env["scenario_id"])
            self.environments[key] = env
            return 201, {
                "environment_id": key,
                "schema_version": env["schema_version"],
                "boundary_status": env.get("boundary_status", "unverified_boundary"),
                "status": "stored",
            }
        if method == "GET" and len(parts) == 4 and parts[:3] == ["api", "planner", "environment"]:
            env = self.environments.get(parts[3])
            return (200, env) if env else (404, {"error": "environment_not_found"})
        if method == "POST" and parts == ["api", "planner", "plan"]:
            env = self._environment(body)
            if _is_airground_env(env, body):
                plan = run_closed_loop(
                    env,
                    launch_mode=body.get("launch_mode", "mobile"),
                    screened=bool(body.get("screened", True)),
                    use_vtol=bool(body.get("use_vtol", False)),
                    strategy=body.get("strategy", "S4"),
                    blocked_road_ids=tuple(body.get("blocked_road_ids", ())),
                    unavailable_uavs=tuple(body.get("unavailable_uavs", ())),
                    unavailable_vehicles=tuple(body.get("unavailable_vehicles", ())),
                )
                if body.get("plan_id"):
                    plan["plan_id"] = body["plan_id"]
                plan["station_id"] = env["station_id"]
                plan["environment_id"] = env["environment_id"]
                validate_airground_plan(plan)
            else:
                plan = Planner(env, body.get("strategy", "S2")).plan(body.get("plan_id", "API-PLAN"))
                plan["station_id"] = env["station_id"]
                plan["environment_id"] = env["environment_id"]
                validate_plan(plan)
            result_id = plan["plan_id"]
            self.results[result_id] = plan
            return 200, plan
        if method == "GET" and len(parts) == 4 and parts[:3] == ["api", "planner", "result"]:
            result = self.results.get(parts[3])
            return (200, result) if result else (404, {"error": "result_not_found"})
        if method == "POST" and parts == ["api", "planner", "replan"]:
            env = self._environment(body)
            raw_plan = body["plan"]
            if _is_airground_env(env, body) or "sorties" in raw_plan:
                prev_plan = validate_airground_plan(raw_plan)
                result = replan_closed_loop(env, prev_plan, body["event"])
                result["station_id"] = env["station_id"]
                result["environment_id"] = env["environment_id"]
                validate_airground_plan(result, previous_plan=prev_plan)
            else:
                prev_plan = validate_plan(raw_plan)
                result = replan(env, prev_plan, body["event"], body.get("strategy"))
                result["station_id"] = env["station_id"]
                result["environment_id"] = env["environment_id"]
                validate_plan(result)
            self.results[result["plan_id"]] = result
            return 200, result
        if method == "POST" and parts == ["api", "planner", "optimize-fleet"]:
            env = self._environment(body)
            return 200, optimize_fleet(env, body.get("counts"), body.get("strategy", "S2"))
        return 404, {"error": "route_not_found"}

    def _environment(self, body):
        if "environment" in body:
            return validate_environment(body["environment"])
        key = body.get("environment_id")
        if key not in self.environments:
            raise KeyError("environment_id not found")
        return self.environments[key]


def make_handler(api=None):
    service = api or PlannerAPI()

    class Handler(BaseHTTPRequestHandler):
        def _respond(self, status, data):
            payload = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            try:
                status, data = service.dispatch("GET", self.path)
            except Exception as exc:
                status, data = 400, {"error": str(exc)}
            self._respond(status, data)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                status, data = service.dispatch("POST", self.path, body)
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                status, data = 400, {"error": str(exc)}
            self._respond(status, data)

        def log_message(self, format, *args):
            pass

    return Handler


def serve(host="127.0.0.1", port=8765):
    server = ThreadingHTTPServer((host, int(port)), make_handler())
    server.serve_forever()
