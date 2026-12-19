# -*- coding: utf-8 -*-
"""
沙戈荒光伏智能巡检闭环演示系统 —— 零第三方依赖后端
运行：python server.py
数据：SQLite + 内置模拟引擎；不接入真实设备。
"""
from __future__ import annotations

import base64
import secrets
import pilot
import fusion
import asset_book
import admin
import rehearsal
import copy
from statistics import median
from decimal import Decimal
import hashlib
import hmac
import json
import math
import decision
import operations
import weather as weather_mod
import air_quality as air_quality_mod
import power_baseline as power_baseline_mod
import reference_data as reference_data_mod
import cn_services as cn_services_mod
import history as history_mod
import remote_sensing as remote_sensing_mod
import cdse as cdse_mod
import local_env
import os
import random
import shutil
import socket
import sqlite3
import sys
# 作为脚本运行时模块名为 __main__；登记别名，让 rehearsal 等模块 import server 时复用同一份 STATE/DB
sys.modules.setdefault("server", sys.modules[__name__])
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

FROZEN = bool(getattr(sys, "frozen", False))
if FROZEN:
    # 打包成 exe：程序与静态资源在解包目录，数据库/演练库跟着 exe 走，便于长期保存与拷贝
    BASE_DIR = Path(sys.executable).resolve().parent
    ASSET_DIR = Path(getattr(sys, "_MEIPASS", str(BASE_DIR)))
    local_env.ROOT = BASE_DIR
else:
    BASE_DIR = Path(__file__).resolve().parent.parent
    ASSET_DIR = BASE_DIR
local_env.load()
FRONTEND_DIR = ASSET_DIR / "frontend"
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("PVOM_DB", str(DATA_DIR / "demo.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)


# Confirmed project facts supplied for this deployment profile. Site layout,
# wind/PV split, field telemetry and imagery remain explicitly unverified.
PROJECT_PROFILE = {
    "id": "KUBUQI-INTEGRATED-PROJECT",
    "projectName": "库布其防沙治沙和风电光伏一体化工程项目",
    "location": "内蒙古自治区鄂尔多斯市杭锦旗吉日嘎朗图镇库布其沙漠",
    "totalCapacityMw": 1000,
    "capacityBasis": "用户提供的工程总装机容量；风电/光伏拆分待核实",
    "assetModel": "演示台账：6 个示范方阵；非工程实际设备清单",
    "dataMode": "模拟数据",
}

LOCK = threading.RLock()
RNG = random.Random(20261215)
WEBHOOK_SECRET = os.environ.get("PVOM_WEBHOOK_SECRET", "")
WEBHOOK_TOKEN = os.environ.get("PVOM_WEBHOOK_TOKEN", "")


def verify_webhook_signature(handler, raw_body: bytes):
    """可选 Webhook 鉴权：配置环境变量后启用 Token 或 HMAC-SHA256 校验。"""
    if not WEBHOOK_SECRET and not WEBHOOK_TOKEN:
        return
    if WEBHOOK_TOKEN and hmac.compare_digest(handler.headers.get("X-Demo-Token", ""), WEBHOOK_TOKEN):
        return
    if WEBHOOK_SECRET:
        provided = handler.headers.get("X-Signature", "")
        if provided.startswith("sha256="):
            provided = provided[7:]
        expected = hmac.new(WEBHOOK_SECRET.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(provided, expected):
            return
    raise PermissionError("Webhook 鉴权失败")


CN_TZ = timezone(timedelta(hours=8))


def now() -> datetime:
    """业务时间统一按北京时间（UTC+8）；闭环演练期间使用虚拟时钟。"""
    return rehearsal.clock_local() or datetime.now(CN_TZ).replace(tzinfo=None)


def ts() -> str:
    return now().strftime("%Y-%m-%d %H:%M:%S")


def uid(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


def clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def integration_catalog():
    """外部系统适配目录。当前为模拟适配器，真实项目替换 endpoint/凭据和协议驱动。"""
    connectors = [
        {
            "id": "scada",
            "name": "SCADA / 升压站综自",
            "system": "IEC 104 · Modbus TCP",
            "direction": "入站",
            "status": "模拟已连接",
            "endpoint": "iec104://scada.example.internal:2404（示意）",
            "objects": "逆变器、汇流箱、气象站、电表、保护信号",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "pms",
            "name": "PMS / 生产管理系统",
            "system": "设备台账 · 缺陷单 API",
            "direction": "双向",
            "status": "模拟已连接",
            "endpoint": "https://pms.example.internal/api/v2（占位）",
            "objects": "设备 KKS 编码、缺陷记录、检修历史",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "eam",
            "name": "EAM / 工单系统",
            "system": "REST API · Webhook",
            "direction": "双向",
            "status": "模拟已连接",
            "endpoint": "https://eam.example.internal/workorders（占位）",
            "objects": "工单、人员、备件、状态流转、验收记录",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "drone-cloud",
            "name": "无人机机巢云平台",
            "system": "机巢 OpenAPI · MQTT",
            "direction": "双向",
            "status": "模拟已连接",
            "endpoint": "mqtts://drone.example.internal:8883（占位）",
            "objects": "航线、机巢、飞行任务、影像、AI 结果",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "robot",
            "name": "机器人/清洁装备平台",
            "system": "厂商 RCS API",
            "direction": "双向",
            "status": "待现场接入",
            "endpoint": "https://robot.example.internal/api（占位）",
            "objects": "清洁机器人、巡检机器人、任务与位置",
            "lastSync": "—",
            "lastStatus": "未调用",
        },
        {
            "id": "message",
            "name": "飞书 / 短信通知网关",
            "system": "机器人 Webhook · 短信 API",
            "direction": "出站",
            "status": "模拟已连接",
            "endpoint": "https://open.feishu.cn/webhook（占位）",
            "objects": "派单、超时升级、复飞结果、关闭通知",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "gis",
            "name": "GIS / BIM 数字孪生",
            "system": "GeoJSON · WMS · 3D Tiles",
            "direction": "出站",
            "status": "离线示意图层",
            "endpoint": "内置 SVG/GeoJSON，可替换天地图/Cesium",
            "objects": "方阵边界、道路、机巢、航线、缺陷坐标、热力图层",
            "lastSync": ts(),
            "lastStatus": "成功",
        },
        {
            "id": "weather",
            "name": "气象服务 / ECMWF",
            "system": "Open-Meteo EC IFS API · HTTPS",
            "direction": "入站",
            "status": "模拟气象站（可在参数设置切换 EC）",
            "endpoint": "https://api.open-meteo.com/v1/forecast（ECMWF IFS 经 Open-Meteo 转发）",
            "objects": "辐照、气温、湿度、风、降水、能见度、气压与 120h 预报",
            "lastSync": "—",
            "lastStatus": "未调用",
        },
    ]
    mappings = [
        {"source": "strings.current/voltage", "target": "PCS/StringCurrent、StringVoltage", "protocol": "Modbus TCP / 厂家云", "frequency": "5 s"},
        {"source": "weather.irradiance", "target": "辐照仪总辐射、环境温度", "protocol": "Modbus / IEC 104", "frequency": "1 min"},
        {"source": "weather.series", "target": "气象实况与 ECMWF IFS 预报", "protocol": "HTTPS JSON（Open-Meteo 兼容）", "frequency": "60 min"},
        {"source": "alarms.title/location", "target": "PMS 缺陷现象、KKS 位置编码", "protocol": "REST API", "frequency": "事件触发"},
        {"source": "defects.id/confidence/ivCurve", "target": "AI 缺陷主数据、诊断附件、特征曲线", "protocol": "REST / 对象存储", "frequency": "缺陷生成时"},
        {"source": "workOrders.code/status/assignee", "target": "EAM 工单号、状态码、处理人、验收结论", "protocol": "REST + Webhook", "frequency": "状态变更时"},
        {"source": "missions.id/progress/result", "target": "无人机云任务 ID、航线、影像与复飞结论", "protocol": "MQTT / OpenAPI", "frequency": "进度推送"},
        {"source": "wo.location/coordinates", "target": "GIS 缺陷点、导航终点、巡检轨迹", "protocol": "GeoJSON / 3D Tiles", "frequency": "事件触发"},
    ]
    logs = [
        {
            "id": "INT-INIT-01",
            "ts": ts(),
            "connector": "eam",
            "direction": "出站",
            "action": "适配器就绪",
            "summary": "工单字段映射、状态码映射和 Webhook 回调地址已加载（模拟）。",
            "externalId": "",
            "status": "成功",
            "latencyMs": 18,
        }
    ]
    gis = {
        "mode": "enu-projected",
        "coordinateSystem": "前端按 site.json 米制 ENU 坐标等比投影并换算 WGS84 经纬度（当前演示原点 109°E/40°N）；气象查询默认使用 007 公开遥感估算场界中心，均待工程测绘数据替换",
        "layers": ["地形地貌", "方阵边界", "巡检航线", "机巢/机器人", "缺陷热力", "道路与软基区", "电子围栏"],
        "navigation": {
            "distanceM": 1260,
            "etaMin": 18,
            "route": "运维一班营地 → 砂石主路",
        },
    }
    return connectors, mappings, logs, gis


# =========================
# SQLite 轻量持久化
# =========================
class Database:
    def __init__(self, path: Path):
        self.path = path
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.init_schema()

    def init_schema(self):
        with self.conn:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS station(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS arrays(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS strings(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS alarms(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS defects(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS missions(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS work_orders(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS audit(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT
                );
                CREATE TABLE IF NOT EXISTS planner_environments(
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_ts TEXT
                );
                CREATE TABLE IF NOT EXISTS planner_results(
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_ts TEXT
                );
                CREATE TABLE IF NOT EXISTS south_online_sessions(
                    id TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_ts TEXT
                );
                """
            )

    def list_json(self, table: str):
        rows = self.conn.execute(f"SELECT payload FROM {table} ORDER BY rowid").fetchall()
        return [json.loads(r["payload"]) for r in rows]

    def replace_json(self, table: str, items):
        rows = {r[0]:r[1] for r in self.conn.execute(f"SELECT id,payload FROM {table}")}
        fresh = {str(x["id"]):json.dumps(x,ensure_ascii=False) for x in items}
        self.conn.executemany(f"DELETE FROM {table} WHERE id=?", [(i,) for i in rows.keys()-fresh.keys()])
        self.conn.executemany(
            f"INSERT INTO {table}(id, payload) VALUES(?, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload",
            [(i,v) for i,v in fresh.items() if rows.get(i)!=v],
        )

    def get_meta(self, key: str, default=None):
        row = self.conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return json.loads(row["v"]) if row else default

    def set_meta(self, key: str, value):
        if self.get_meta(key) != value:
            self.conn.execute(
                "INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def put_document(self, table: str, doc_id: str, payload: dict):
        """写入 JSON 文档表（planner_environments / planner_results），表名仅由内部常量传入。"""
        with self.conn:
            self.conn.execute(
                f"INSERT INTO {table}(id, payload, updated_ts) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, updated_ts=excluded.updated_ts",
                (str(doc_id), json.dumps(payload, ensure_ascii=False, allow_nan=False), ts()),
            )

    def count_documents(self, table: str) -> int:
        return int(self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def load_south_session(self):
        row = self.conn.execute("SELECT payload FROM south_online_sessions WHERE id='current'").fetchone()
        return json.loads(row["payload"]) if row else None

    def save_south_session(self, state):
        with self.conn:
            self.conn.execute(
                "INSERT INTO south_online_sessions(id,payload,updated_ts) VALUES('current',?,?) "
                "ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,updated_ts=excluded.updated_ts",
                (json.dumps(state, ensure_ascii=False, allow_nan=False), ts()),
            )

    def audit(self, action: str, detail: str = ""):
        with self.conn:
            self.conn.execute(
                "INSERT INTO audit(ts, action, detail) VALUES(?,?,?)",
                (ts(), action, detail),
            )


DB = Database(DB_PATH)
admin.init(DB)
history_mod.init(DB)
reference_data_mod.init(DB)


# =========================
# 种子数据与模拟计算
# =========================
TARGET_STRING = "A03-S11"
TARGET_ARRAY = TARGET_STRING.split("-")[0]


def iv_curve(kind: str = "normal"):
    """生成演示用 IV 曲线点。"""
    points = []
    for i in range(73):
        v = i * 10
        if kind == "fault":
            if v < 260:
                current = 3.1 + 0.05 * math.sin(i / 4)
            elif v < 430:
                current = 3.0 - (v - 260) * 0.004
            else:
                current = max(0.05, 2.3 * (1 - (v - 430) / 300))
        elif kind == "dust":
            current = 6.1 if v < 540 else max(0.05, 6.1 * (1 - max(0, v - 540) / 180))
        else:
            current = 8.25 if v < 560 else max(0.05, 8.25 * (1 - max(0, v - 560) / 160))
        points.append([v, round(current, 2)])
    return points


def seed_state():
    arrays = []
    strings = []
    for row in range(2):
        for col in range(3):
            idx = row * 3 + col + 1
            code = f"A{idx:02d}"
            arrays.append(
                {
                    "id": code,
                    "code": code,
                    "name": f"{code} 光伏方阵",
                    "x": 45 + col * 255,
                    "y": 75 + row * 195,
                    "w": 210,
                    "h": 142,
                    "status": "normal",
                    "stringCount": 12,
                    "panelCount": 36000,
                }
            )
            for j in range(12):
                base = round(8.05 + RNG.random() * 0.45, 2)
                strings.append(
                    {
                        "arrayId": code,
                        "code": f"S{j+1:02d}",
                        **asset_book.sample_mapping(code, f"S{j+1:02d}"),
                        "baseCurrent": base,
                        "current": base,
                        "voltage": round(612 + RNG.random() * 14, 1),
                        "power": round(base * 620 / 1000, 2),
                        "status": "normal",
                        "temperature": round(44 + RNG.random() * 5, 1),
                    }
                )

    kpi = {
        "capacityMw": 120,
        "windMw": 200,
        "panelCount": 216000,
        "areaMu": 3200,
        "staff": 15,
        "manualCycleDays": 30,
        "targetCycleDays": 7,
        "currentCycleDays": 6.8,
        "pr": 82.6,
        "availability": 99.2,
        "todayGenerationMwh": 486.4,
        "monthGenerationMwh": 14280.0,
        "droneSorties": 186,
        "autoReportRate": 96.5,
        "closedOrderRate": 94.8,
        "avgLocateMin": 18,
        "avgRepairHour": 3.6,
        "recoveredKwh": 0.0,
        "estimatedLossKwh": 0.0,
        # 碳因子与碳减排量来自官方资料表（reference_data），不再写死 11200 t 演示值
        **reference_data_mod.kpi_fields(),
    }

    return {
        "station": {
            "id": PROJECT_PROFILE["id"],
            "name": PROJECT_PROFILE["projectName"],
            "baseName": PROJECT_PROFILE["projectName"],
            "location": PROJECT_PROFILE["location"],
            "project": dict(PROJECT_PROFILE),
            "weather": {
                "irradiance": 842,
                "temperature": 45.8,
                "windSpeed": 3.2,
                "condition": "晴 / 沙尘过后",
                "humidity": 14,
                "gustMs": 4.6,
                "windDirDeg": 315,
                "windDirText": "西北风",
                "pressureHPa": 845.6,
                "visibilityKm": 28.0,
                "precipRateMmH": 0.0,
                "moduleTempC": 30.0,
                "code": 1,
                "source": "sim",
                "status": "ok",
                "ts": ts(),
            },
        },
        "arrays": arrays,
        "strings": strings,
        "alarms": [
            {
                "id": "ALM-INIT-01",
                "ts": (now() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S"),
                "level": "提示",
                "source": "巡检系统",
                "title": "A06 方阵植被遮挡风险已纳入计划",
                "location": "A06-S03",
                "status": "已关闭",
                "detail": "无人机普查发现板下植被偏高，已生成季度清理计划。",
            }
        ],
        "defects": [],
        "missions": [
            {
                "id": "MSN-INIT-01",
                "ts": (now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M:%S"),
                "type": "inspect",
                "target": "A01",
                "drone": "1号机巢 / 大疆机场",
                "status": "completed",
                "progress": 100,
                "duration": 12,
                "result": "例行巡检完成，未发现紧急缺陷。",
                "workOrderId": None,
            }
        ],
        "workOrders": [],
        "events": [
            {"ts": ts(), "type": "system", "text": "演示数据初始化完成，等待巡检指令或异常注入。"}
        ],
        "dustAreas": ["A05","A06"],
        "scenario": {"fuse": False, "dust": False, "active": None, "recovered": []},
        "scenarioEvents": {"fuse": None, "dust": None},
        "kpi": kpi,
    }


def seed_integrations():
    connectors, mappings, logs, gis = integration_catalog()
    return {
        "connectors": connectors,
        "mappings": mappings,
        "logs": logs,
        "outbox": [],
        "gis": gis,
    }


def load_state():
    state = seed_state()
    state["history"]=DB.get_meta("history",[])
    if DB.get_meta("initialized"):
        for key, table in [
            ("station", "station"),
            ("arrays", "arrays"),
            ("strings", "strings"),
            ("alarms", "alarms"),
            ("defects", "defects"),
            ("missions", "missions"),
            ("workOrders", "work_orders"),
        ]:
            rows = DB.list_json(table)
            if not rows and key in ("arrays","strings"):
                raise ValueError("已初始化数据库缺少方阵或组串台账，停止加载以保留原数据")
            if rows:
                if key == "station":
                    state[key] = rows[0]
                else:
                    state[key] = rows if key in ("arrays","strings") else sorted(rows,key=lambda r:r.get("ts",""),reverse=True)
        # Apply verified project identity/capacity fields to existing demo DBs
        # without overwriting their simulation weather, equipment or operations.
        state["station"].update({
            "id": PROJECT_PROFILE["id"],
            "name": PROJECT_PROFILE["projectName"],
            "baseName": PROJECT_PROFILE["projectName"],
            "location": PROJECT_PROFILE["location"],
            "project": dict(PROJECT_PROFILE),
        })
        state["scenario"] = DB.get_meta("scenario", state["scenario"])
        state["scenarioEvents"] = DB.get_meta("scenarioEvents", state.get("scenarioEvents", {}))
        state["kpi"] = DB.get_meta("kpi", state["kpi"])
        # 旧库可能残留演示碳因子/11200 t 常量，统一以官方资料表刷新
        state["kpi"].update(reference_data_mod.kpi_fields())
        state["events"] = DB.get_meta("events", state["events"])
    integration_seed = seed_integrations()
    for key in ("connectors", "mappings", "integrationLogs", "outbox", "gis"):
        meta_key = "integrationLogs" if key == "integrationLogs" else key
        default_key = "logs" if key == "integrationLogs" else key
        state[key] = DB.get_meta(meta_key, integration_seed[default_key])
    for w in state["workOrders"]:
        if "kind" not in w:
            defect=next((d for d in state["defects"] if d["id"]==w.get("defectId")),None)
            w["kind"]=defect["thermalKind"] if defect else "manual"
            if w["status"]=="待复核" and not w.get("verifyPassed"):
                w["verifyId"]=next((m["id"] for m in state["missions"] if m.get("workOrderId")==w["id"] and m["type"]=="verify" and m["status"]!="completed"),None)
    fixed=asset_book.reconcile(state,TARGET_STRING,migrate=not DB.get_meta("assetSchema"))
    if fixed:
        DB.audit("asset_repair",json.dumps(fixed))
    # 旧库兼容：补齐气象新增字段（缺省取当前实况，保证判据一致）
    state["station"]["weather"] = weather_mod.backfill(state["station"].get("weather"))
    return state


STATE = load_state()


def save_state():
    with LOCK, DB.conn:
        DB.set_meta("assetSchema",1)
        DB.set_meta("history", STATE.get("history", []))
        DB.replace_json("station", [STATE["station"]])
        DB.replace_json("arrays", STATE["arrays"])
        DB.replace_json("strings", STATE["strings"])
        DB.replace_json("alarms", STATE["alarms"])
        DB.replace_json("defects", STATE["defects"])
        DB.replace_json("missions", STATE["missions"])
        DB.replace_json("work_orders", STATE["workOrders"])
        DB.set_meta("scenario", STATE["scenario"])
        DB.set_meta("scenarioEvents", STATE.get("scenarioEvents", {}))
        DB.set_meta("kpi", STATE["kpi"])
        DB.set_meta("events", STATE["events"][-200:])
        DB.set_meta("connectors", STATE.get("connectors", []))
        DB.set_meta("mappings", STATE.get("mappings", []))
        DB.set_meta("integrationLogs", STATE.get("integrationLogs", [])[:200])
        DB.set_meta("outbox", STATE.get("outbox", []))
        DB.set_meta("gis", STATE.get("gis", {}))
        DB.set_meta("initialized", True)


def add_event(text: str, event_type: str = "system"):
    STATE["events"].append({"ts": ts(), "type": event_type, "text": text})
    STATE["events"] = STATE["events"][-200:]


def find(items, item_id):
    return next((x for x in items if x["id"] == item_id), None)


def integration_event(connector_id: str, action: str, summary: str, *,
                      direction: str = "出站", status: str = "成功",
                      external_id: str = "", latency_ms: int | None = None):
    """记录一次与外部系统的模拟数据交换。真实接入时由适配器回调同一方法。"""
    connector = find(STATE.get("connectors", []), connector_id)
    if not connector:
        return None
    latency = latency_ms if latency_ms is not None else RNG.randint(12, 120)
    simulated_failure = bool(connector.get("simulateOutage")) and status not in ("待接入", "未配置")
    effective_status = "失败" if simulated_failure else status
    connector["lastSync"] = ts()
    connector["lastStatus"] = effective_status
    log = {
        "id": uid("INT"),
        "ts": ts(),
        "connector": connector_id,
        "connectorName": connector["name"],
        "direction": direction,
        "action": action,
        "summary": summary,
        "externalId": external_id,
        "status": effective_status,
        "latencyMs": latency,
        "idempotencyKey": uid("EVENT"),
    }
    STATE.setdefault("integrationLogs", []).insert(0, log)
    STATE["integrationLogs"] = STATE["integrationLogs"][:200]

    if direction == "出站" and status not in ("待接入", "未配置"):
        message = {
            "id": uid("OUT"),
            "logId": log["id"],
            "ts": ts(),
            "connector": connector_id,
            "action": action,
            "summary": summary,
            "externalId": external_id,
            "idempotencyKey": log["idempotencyKey"],
            "gatewayPending": connector_id in os.getenv("PVOM_GATEWAY_CHANNELS","").split(","),
            "attempts": 1,
            "status": "待重试" if simulated_failure else "已送达",
            "updatedAt": ts(),
        }
        if message["gatewayPending"]:
            message["status"]="待网关确认"
            connector["lastStatus"]=log["status"]="待网关确认"
        STATE.setdefault("outbox", []).insert(0, message)
        sent = [m for m in STATE["outbox"] if m["status"]=="已送达"][:100]
        STATE["outbox"] = [m for m in STATE["outbox"] if m["status"]!="已送达"] + sent
    return log


def _connector_sync_status(connector_id: str):
    """连通性检查的展示状态；weather 通道按 EC 实际获取情况汇报。"""
    if connector_id == "robot":
        return "未配置"
    if connector_id == "weather":
        if not weather_mod.ec_status()["mode"] == "ec":
            return "成功"
        return {"ok": "成功", "cache": "成功", "stale": "过期", "error": "失败",
                "never": "未配置"}.get(weather_mod.ec_status()["status"], "失败")
    return "成功"


def sync_connector(connector_id: str):
    if connector_id == "all":
        results = []
        for c in STATE.get("connectors", []):
            status = _connector_sync_status(c["id"])
            if c["id"] == "weather":
                summary = _weather_sync_summary(status)
                weather_mod.kick_ec()  # 后台线程刷新，绝不持 LOCK 下载
            else:
                summary = "适配器配置与鉴权信息检查完成（模拟）。" if status == "成功" else "现场 RCS 地址/凭据未配置，保留待接入状态。"
            results.append(integration_event(
                c["id"],
                "连通性检查",
                summary,
                direction="双向" if c["id"] != "weather" else "入站",
                status=status,
            ))
        add_event("集成中心执行全部通道连通性检查。", "integration")
        save_state()
        return results
    connector = find(STATE.get("connectors", []), connector_id)
    if not connector:
        raise ValueError("集成通道不存在")
    status = _connector_sync_status(connector_id)
    if connector_id == "weather":
        summary = _weather_sync_summary(status)
        weather_mod.kick_ec()
        direction = "入站"
    else:
        summary = "手动触发元数据/最新业务状态同步（模拟）。" if status == "成功" else "该通道尚未配置真实 endpoint 或凭据。"
        direction = "双向"
    log = integration_event(
        connector_id,
        "手动同步",
        summary,
        direction=direction,
        status=status,
    )
    add_event(f"手动同步集成通道：{connector['name']}。", "integration")
    save_state()
    return log


def _weather_sync_summary(status: str):
    if not weather_mod.ec_status()["mode"] == "ec":
        return "当前为模拟气象站模式，实况与预报由内置模型生成；可在参数设置切换 EC。"
    st = weather_mod.ec_status()
    fetched = st.get("fetchedAt") or "—"
    return {
        "成功": f"EC 预报数据可用，最近获取 {fetched}；已触发后台刷新。",
        "过期": f"EC 数据已超过 12 小时未更新（{fetched}），页面将显式回退模拟预报。",
        "失败": f"EC 获取失败：{st.get('error') or '连接异常'}；已显式回退模拟预报。",
        "未配置": "EC 尚未成功获取过数据，稍后自动重试。",
    }.get(status, f"EC 状态异常（{st.get('status')}）。")


def set_connector_outage(connector_id: str, enabled: bool):
    connector = find(STATE.get("connectors", []), connector_id)
    if not connector:
        raise ValueError("集成通道不存在")
    connector["simulateOutage"] = enabled
    connector["lastStatus"] = "模拟故障" if enabled else "已恢复"
    integration_event(
        connector_id,
        "故障注入" if enabled else "故障恢复",
        f"{connector['name']} 已{'开启模拟超时/失败，后续出站消息进入待重试队列' if enabled else '恢复，可对待重试消息执行重试'}。",
        status="失败" if enabled else "成功",
    )
    save_state()
    return connector


def retry_outbox_message(message_id: str):
    message = find(STATE.get("outbox", []), message_id)
    if not message:
        raise ValueError("集成消息不存在")
    if message["status"]!="待重试": return message
    connector = find(STATE.get("connectors", []), message["connector"])
    message["attempts"] = int(message.get("attempts", 1)) + 1
    if connector and connector.get("simulateOutage"):
        message["status"] = "待重试"
        message["updatedAt"] = ts()
        save_state()
        return message
    message["status"] = "已送达"
    message["updatedAt"] = ts()
    integration_event(
        message["connector"],
        "Outbox 重试成功",
        f"消息 {message['idempotencyKey']} 第 {message['attempts']} 次重试成功。",
        external_id=message.get("externalId", ""), direction="内部",
    )
    save_state()
    return message


def receive_eam_callback(payload: dict):
    event_id = payload.get("eventId", "")
    wo_code = payload.get("woCode") or payload.get("workOrderCode") or ""
    external_id = payload.get("externalId") or payload.get("eamId") or ""
    wo = next(
        (w for w in STATE["workOrders"] if w.get("code") == wo_code or (w.get("externalIds") or {}).get("eam") == external_id),
        None,
    )
    if not wo:
        raise ValueError("未找到对应工单")
    if event_id and any(e["eventId"]==event_id for e in wo.get("externalCallbacks",[])): return wo
    callback_status = payload.get("status") or payload.get("eventType") or "UNKNOWN"
    wo.setdefault("externalCallbacks", []).append({
        "ts": ts(),
        "eventId": event_id,
        "status": callback_status,
        "note": payload.get("note", ""),
    })
    wo["externalIds"]["eamStatus"] = callback_status
    integration_event(
        "eam",
        "EAM 状态回调",
        f"收到 {wo['code']} 外部状态：{callback_status}。{payload.get('note', '')}",
        direction="入站",
        external_id=event_id or external_id,
    )
    save_state()
    return wo


def save_geojson(payload: dict):
    geo = payload.get("geoJson") or payload
    if geo.get("type") != "FeatureCollection" or not isinstance(geo.get("features"), list):
        raise ValueError("仅支持 GeoJSON FeatureCollection")
    gis_state = STATE.setdefault("gis", {})
    gis_state["geoJson"] = geo
    gis_state["geoJsonName"] = payload.get("name", "导入图层")
    gis_state["geoJsonUpdatedAt"] = ts()
    integration_event(
        "gis",
        "GeoJSON 图层导入",
        f"已保存 {len(geo.get('features', []))} 个 GIS 要素，演示页面使用经纬度包围盒投影。",
        external_id=payload.get("name", "GEOJSON"),
    )
    save_state()
    return gis_state


def configure_assets(payload, actor="local"):
    global STATE
    with LOCK:
        if payload.get("revision")!=STATE["assetBook"]["revision"]:
            raise ValueError("台账版本已变化，请重新加载再编辑")
        candidate=copy.deepcopy(STATE)
        if payload.get("restoreSample") is True:
            if "rows" in payload or "csv" in payload:
                raise ValueError("恢复样例不能同时导入台账")
            rows = [asset_book.sample_mapping(x["arrayId"], x["code"]) for x in candidate["strings"]
                    if "sampleId" not in payload or x["id"] == payload["sampleId"]]
            if not rows:
                raise ValueError("待恢复的组串不存在")
        else:
            rows = asset_book.read_rows(payload)
        asset_book.apply_rows(candidate["strings"], rows)
        asset_book.reconcile(candidate,TARGET_STRING)
        old={x["id"]:x for x in STATE["strings"]}
        changes=[{"id":x["id"],"before":old[x["id"]]["moduleLocation"],"after":x["moduleLocation"]}
                 for x in candidate["strings"] if x["moduleLocation"]!=old[x["id"]]["moduleLocation"]]
        if "preview" in payload and type(payload["preview"]) is not bool:
            raise ValueError("预览标志必须为布尔值")
        if not changes or payload.get("preview") is True:
            return {"changes":changes,"book":candidate["assetBook"]}
        previous=STATE
        STATE=candidate
        try:
            refresh_current_evidence("台账变更后重算")
            add_event(f"设备台账已更新 {len(changes)} 路组串，未关闭记录已核对。","system")
            DB.conn.execute("INSERT INTO audit(ts,action,detail) VALUES(?,?,?)",
                            (ts(),"asset_change",json.dumps({"actor":actor,"changes":changes},ensure_ascii=False)))
            if any(x["id"]==TARGET_STRING for x in changes):
                target=target_string()
                integration_event("pms","模拟台账变更",target["moduleLocation"]+" · "+target["deviceCode"],
                                  direction="内部",external_id=target["deviceCode"])
            save_state()
        except Exception:
            DB.conn.rollback()
            STATE=previous
            raise
        return {"changes":changes,"book":STATE["assetBook"]}


def target_string():
    return find(STATE["strings"], TARGET_STRING)


def same_mppt_strings(s: dict):
    return [
        x
        for x in STATE["strings"]
        if x["arrayId"] == s["arrayId"] and x["inverter"] == s["inverter"] and x["mppt"] == s["mppt"]
    ]


def low_current_percent():
    """断路电流判据阈值（%），可在平台“参数设置”中修改。"""
    return int(admin.setting("rule.lowCurrentPercent"))


def current_evidence():
    target = target_string()
    group = same_mppt_strings(target)
    values = [x.get("current") for x in group]
    percent = low_current_percent()
    rule = f"疑似断路判据为组串电流 < 同组中位数 × {percent}%"
    prefix = f"{target['inverter']} / {target['mppt']} 同组 {len(group)} 路（含本串）"
    result = dict(ts=ts(), deviceCode=target["deviceCode"], members=[x["id"] for x in group],
                  thresholdPct=percent, matched=None)
    reason = ""
    if len(group) < 2:
        reason = "无同组对照"
    elif any(type(v) not in (float, int) or not math.isfinite(v) or v < 0 for v in values):
        reason = "采样无效"
    else:
        med = median(Decimal(str(v)) for v in values)
        if med <= 0:
            reason = "中位数为零"
    if reason:
        result["detail"] = f"{prefix}，{reason}，需人工复核。{rule}。"
        return result
    current = Decimal(str(target["current"]))
    cutoff = med * percent / 100
    drop = (1 - current / med) * 100
    verdict = "满足电流判据" if current < cutoff else "未满足电流判据"
    delta = f"低 {drop:.1f}%" if drop >= 0 else f"高 {-drop:.1f}%"
    result.update(current=float(current), median=float(med), cutoff=float(cutoff),
                  dropPct=float(drop), matched=current < cutoff,
                  detail=f"{prefix}，中位数 {med:f} A，{target['code']} 电流 {current:f} A，比中位数{delta}。"
                         f"{rule}（{cutoff:f} A），{verdict}。")
    return result


def refresh_current_evidence(stage=None):
    sample = STATE["currentEvidence"] = current_evidence()
    alarm = find_open_scenario_alarm("fuse")
    if alarm and STATE["scenario"]["fuse"]:
        previous = alarm.get("evidence")
        if not previous:
            stage = stage or "启动后补采"
        elif stage == "台账变更后重算" and all(previous[k] == sample[k] for k in ("deviceCode", "members")):
            return sample
        if stage:
            if stage == "告警采样":
                alarm["triggerEvidence"] = sample
            alarm["evidence"] = dict(sample, stage=stage)
            alarm["detail"] = f"{stage} · {sample['ts']} · {sample['detail']}"
    return sample


def recalc_electrical(stage=None):
    w = STATE["station"]["weather"]
    g_factor = clamp(w["irradiance"] / 850.0, 0.25, 1.15)
    norm = weather_mod.normalize(w["irradiance"], w.get("moduleTempC"))
    nf = norm["factor"] if norm["ok"] else None
    module_temp = w.get("moduleTempC")
    if not isinstance(module_temp, (int, float)) or not math.isfinite(module_temp):
        module_temp = weather_mod.observe()["moduleTempC"]
    dust_arrays = set(STATE["scenario"].get("dirty", STATE["dustAreas"])) if STATE["scenario"]["dust"] else set()
    for s in STATE["strings"]:
        base = s["baseCurrent"] * g_factor
        if STATE["scenario"]["fuse"] and s["id"] == TARGET_STRING:
            # 故障串电流随辐照缩放（恒为辐照修正基准的 3%—6%），低辐照下判据仍稳定
            s["current"] = round(base * (0.03 + RNG.random() * 0.03), 2)
            s["voltage"] = round(604 + RNG.random() * 8, 1)
            s["status"] = "fault"
            s["temperature"] = round(module_temp + 14 + RNG.random() * 4, 1)
        elif s["arrayId"] in dust_arrays:
            profile = STATE["scenario"].get("profile","sand")
            ratio, heat = SOILING[profile]
            s["current"] = round(base * (ratio + RNG.random() * 0.05), 2)
            s["voltage"] = round(608 + RNG.random() * 10, 1)
            s["status"] = "warning"
            s["temperature"] = round(module_temp + heat + RNG.random() * 2, 1)
        else:
            noise = 1 + (RNG.random() - 0.5) * 0.025
            s["current"] = round(base * noise, 2)
            s["voltage"] = round(612 + RNG.random() * 14, 1)
            s["status"] = "normal"
            s["temperature"] = round(module_temp + RNG.uniform(-2, 2), 1)
        s["power"] = round(s["current"] * s["voltage"] / 1000, 2)
        # 归一化电流（STC 口径）：低辐照或夜间为 None
        s["normCurrent"] = round(s["current"] * nf, 2) if nf and s["status"] != "fault" else None

    refresh_current_evidence(stage)
    # 方阵状态
    for a in STATE["arrays"]:
        ss = [x for x in STATE["strings"] if x["arrayId"] == a["id"]]
        if any(x["status"] == "fault" for x in ss):
            a["status"] = "fault"
        elif any(x["status"] == "warning" for x in ss):
            a["status"] = "warning"
        else:
            a["status"] = "normal"

    # 方阵归一化电流比（相对正常对照串中位数，已消除天气影响；辐照不足时为 None）
    for a in STATE["arrays"]:
        a["normRatio"] = None
    if nf:
        ref_vals = [x["normCurrent"] / x["baseCurrent"] for x in STATE["strings"]
                    if x["status"] == "normal" and x["baseCurrent"] > 0 and x["normCurrent"]]
        ref = median(ref_vals) if len(ref_vals) >= 2 else None
        if ref and ref > 0:
            for a in STATE["arrays"]:
                vals = [x["normCurrent"] / x["baseCurrent"] for x in STATE["strings"]
                        if x["arrayId"] == a["id"] and x["baseCurrent"] > 0 and x["normCurrent"]]
                if vals:
                    a["normRatio"] = round(median(vals) / ref, 3)

    target = target_string()
    STATE["history"] = (STATE.get("history", []) + [{"ts":ts(),"current":target["current"]}])[-60:]
    orders=STATE["workOrders"]
    closed=[o for o in orders if o["status"]=="已关闭"]
    durations=[]
    for d in STATE["defects"]:
        alarm=find(STATE["alarms"],d.get("alarmId"))
        if alarm:
            durations.append((datetime.fromisoformat(d["ts"])-datetime.fromisoformat(alarm["ts"])).total_seconds()/60)
    STATE["kpi"].update(closedOrderRate=round(100*len(closed)/len(orders),1) if orders else None,
                        avgLocateMin=round(sum(durations)/len(durations),2) if durations else None)
    # KPI 动态估算
    loss = 0.0
    if STATE["scenario"]["fuse"]:
        loss += 23.6
    if STATE["scenario"]["dust"]:
        loss += 178.0*len(STATE["scenario"].get("dirty",STATE["dustAreas"]))/len(STATE["dustAreas"])
    STATE["kpi"]["estimatedLossKwh"] = round(loss, 1)
    open_alarms = [a for a in STATE["alarms"] if a["status"] in ("活动", "处理中")]
    STATE["kpi"]["openAlarms"] = len(open_alarms)
    STATE["kpi"]["activeMissions"] = len(
        [m for m in STATE["missions"] if m["status"] in ("飞行中", "执行中", "排队中")]
    )
    STATE["kpi"]["pendingOrders"] = len(
        [o for o in STATE["workOrders"] if o["status"] not in ("已关闭",)]
    )


def find_open_scenario_alarm(kind: str):
    """同一异常未关闭前不重复注入，避免评委连续点击产生重复告警和工单。"""
    alarm_id = STATE.get("scenarioEvents", {}).get(kind)
    alarm = find(STATE["alarms"], alarm_id) if alarm_id else None
    if alarm and alarm.get("status") != "已关闭":
        return alarm
    return next(
        (a for a in STATE["alarms"] if a.get("scenario") == kind and a.get("status") != "已关闭"),
        None,
    )


SOILING = {"sand": (.66, 3), "local": (.78, 2), "bird": (.52, 10),
           "mud": (.59, 6), "shade": (.43, 1), "mixed": (.66, 3)}


def trigger_scenario(kind: str, event_id: str = "", profile="sand"):
    with LOCK:
        if kind not in ("fuse", "dust"):
            raise ValueError("未知场景")

        if event_id:
            duplicated_event = next(
                (a for a in STATE["alarms"] if a.get("externalEventId") == event_id or event_id in a.get("mergedEventIds",[])),
                None,
            )
            if duplicated_event:
                STATE["lastTrigger"] = {"idempotent": True, "alarmId": duplicated_event["id"]}
                return STATE, True

        existing = find_open_scenario_alarm(kind)
        if existing and kind == "dust" and not event_id and profile != STATE["scenario"].get("profile","sand"):
            raise ValueError("当前有未关闭的脏污告警，请完成处置或重置仿真后切换类型")
        if existing:
            if event_id:
                existing.setdefault("mergedEventIds",[]).append(event_id)
                save_state()
            STATE["lastTrigger"] = {"idempotent": True, "alarmId": existing["id"]}
            return STATE, True

        if kind == "fuse":
            asset=target_string()
            STATE["scenario"]["fuse"] = True
            STATE["scenario"]["active"] = "fuse"
            alarm = {
                "id": uid("ALM"),
                "ts": ts(),
                "level": "紧急",
                "source": "组串电流诊断",
                "scenario": "fuse",
                "externalEventId": event_id,
                "title": f"{asset['id']} 组串电流异常偏低，疑似熔断器熔断/连接器断路",
                "location": asset["location"], "stringId":asset["id"], "deviceCode":asset["deviceCode"],
                "status": "活动",
            }
            STATE["alarms"].insert(0, alarm)
            STATE.setdefault("scenarioEvents", {})["fuse"] = alarm["id"]
            add_event(f"注入故障：{asset['id']} 组串电流异常，等待无人机复核。", "alarm")
            integration_event("scada", "电气告警接入", "IEC 104/Modbus 模拟收到组串电流越限告警。", direction="入站", external_id=alarm["id"])
            integration_event("pms","KKS 台账匹配",asset["location"]+" 已匹配设备编码 "+asset["deviceCode"],external_id=asset["deviceCode"])
        else:
            if not isinstance(profile, str) or profile not in SOILING:
                raise ValueError("未知脏污类型")
            if profile == "mixed":
                trigger_scenario("fuse")
            STATE["scenario"]["profile"] = profile
            STATE["scenario"]["dirty"] = list(STATE["dustAreas"])[:2 if profile in ("mixed","sand") else 1]
            STATE["scenario"]["dust"] = True
            STATE["scenario"]["active"] = "dust"
            alarm = {
                "id": uid("ALM"),
                "ts": ts(),
                "level": "重要",
                "source": "PR/积灰模型",
                "scenario": "dust",
                "externalEventId": event_id,
                "title": "A05、A06 方阵积灰损失升高，建议清洁巡检",
                "location": "A05-A06",
                "status": "活动",
                "detail": "沙尘暴后归一化电流下降约 30%，PR 较清洁对照组明显降低。",
            }
            if profile != "sand":
                ratio, heat = SOILING[profile]
                alarm.update(title=f"表面异常模拟告警 · {profile}", location="、".join(STATE["scenario"]["dirty"]),
                             detail=f"仿真假设：电流基准比例 {ratio:.0%}，温升基准 {heat} °C，需现场复核。")
            STATE["alarms"].insert(0, alarm)
            STATE.setdefault("scenarioEvents", {})["dust"] = alarm["id"]
            add_event("注入脏污场景，等待无人机普查。", "alarm")
            integration_event("scada", "PR/气象数据接入", "模拟收到辐照、组串电流和 PR 异常下降信号。", direction="入站", external_id=alarm["id"])
            integration_event("gis", "积灰区域上图", "脏污方阵分布已同步至 GIS 图层。", external_id="GIS-DUST-A05-A06")

        recalc_electrical("告警采样" if kind == "fuse" else None)
        save_state()
        STATE["lastTrigger"] = {"idempotent": False, "alarmId": alarm["id"]}
        return STATE, False


def reset_state():
    global STATE
    with LOCK:
        if any(m.get("gatewayPending") for m in STATE.get("outbox",[])):
            raise ValueError("存在未确认网关消息，请完成同步后再重置")
        if DB.get_meta("initialized"):
            with sqlite3.connect(str(DB_PATH)+".before-reset") as backup:
                DB.conn.backup(backup)
            backup.close()
        # 账号、公告、参数、日级历史与官方资料表属于平台/统计数据，演示重置时保留
        DB.conn.execute("DELETE FROM meta WHERE k!='feed' AND k NOT LIKE 'platform:%' AND k!='dailyHistory' AND k!='referenceData'")
        mappings=[{k:x[k] for k in asset_book.FIELDS} for x in STATE["strings"]]
        PREVIEWS.clear()
        STATE = seed_state()
        weather_mod.reset()
        asset_book.apply_rows(STATE["strings"],mappings)
        integration_seed = seed_integrations()
        STATE["connectors"] = integration_seed["connectors"]
        STATE["mappings"] = integration_seed["mappings"]
        STATE["integrationLogs"] = integration_seed["logs"]
        STATE["outbox"] = integration_seed["outbox"]
        STATE["gis"] = integration_seed["gis"]
        asset_book.reconcile(STATE,TARGET_STRING)
        recalc_electrical()
        save_state()
        add_event("系统已重置为初始演示状态。")
        save_state()
        return STATE


def infer_mission_scenario(payload: dict, target: str):
    explicit = payload.get("scenario")
    if explicit in ("fuse", "dust"):
        return explicit
    if target in ("A05","A06","A05-A06","A05/A06"):
        return "dust"
    if target in (TARGET_ARRAY,TARGET_STRING):
        return "fuse"
    return None


PREVIEWS = {}


class PlanConflict(ValueError):
    pass


def preview_plan(payload):
    context=decision.context(STATE)
    result=decision.preview(STATE,context,payload)
    if "jobs" in payload:
        return result
    key=uid("PV")
    result["previewId"]=key
    if len(PREVIEWS)>=100:
        PREVIEWS.pop(next(iter(PREVIEWS)))
    PREVIEWS[key]=(time.monotonic()+300,copy.deepcopy(result))
    return result


def commit_plan(payload):
    global STATE
    token=payload.get("previewId")
    key=payload.get("idempotencyKey")
    if not all(isinstance(x,str) and 0<len(x)<=128 for x in (key,token)):
        raise ValueError("缺少预演编号或幂等键")
    prior=DB.get_meta("commit:"+key)
    if prior:
        if prior["previewId"]!=token or prior["inputRevision"]!=payload.get("inputRevision"):
            raise PlanConflict("幂等键冲突")
        return prior
    expires,plan=PREVIEWS.get(token,(0,None))
    if (not plan or expires<time.monotonic() or plan["inputRevision"]!=payload.get("inputRevision")
            or plan["inputRevision"]!=decision.version(STATE,decision.context(STATE))):
        raise PlanConflict("计划已过期或输入已变化，请重新预演")
    if plan["pending"] or not plan["routes"]:
        raise ValueError("任务未全部覆盖，无法确认")
    plan=copy.deepcopy(plan)
    plan.update(planId=uid("PLAN"),previewOnly=False,missionIds=[])
    previous=STATE
    STATE=copy.deepcopy(STATE)
    try:
        for index,route in enumerate(plan["routes"]):
            m=create_mission(dict(target=route["arrayId"],drone=decision.FLEET[route["droneId"]]),internal=True)
            if next(j for j in plan["jobs"] if j["id"]==route["jobId"])["scenario"]=="survey":
                m.update(scenario=None,alarmId=None)
            m.update(planId=plan["planId"],jobId=route["jobId"],droneId=route["droneId"],
                     routeIndex=index,flightRoute=copy.deepcopy(route),duration=math.ceil((route["endSec"]-route["startSec"])/10),
                     coverage=dict(requiredAreaM2=next((a["sizeM"][0]*a["sizeM"][1] for a in decision.context(STATE)["site"]["arrays"] if a["id"]==route["arrayId"]),None),
                                   footprints=[],validAreaM2=0,validCoveragePct=0,qualityStatus="待影像验收",missedAreaM2=None))
            plan["missionIds"].append(m["id"])
        STATE["kpi"]["activeMissions"]=sum(m["status"]!="completed" for m in STATE["missions"])
        DB.set_meta("plan:"+plan["planId"],plan)
        DB.set_meta("commit:"+key,plan)
        save_state()
    except Exception:
        DB.conn.rollback()
        STATE=previous
        raise
    PREVIEWS.pop(token,None)
    return plan


def create_mission(payload: dict, internal=False):
    mtype = payload.get("type", "inspect")
    target = payload.get("target", TARGET_ARRAY)
    work_order_id = payload.get("workOrderId")
    if mtype=="verify" and not internal: raise ValueError("复飞由工单处理完成触发")
    if mtype not in ("inspect","verify","clean","robot"): raise ValueError("未知任务类型")
    if not isinstance(target,str) or not isinstance(payload.get("drone",""),str): raise ValueError("无效任务参数")
    scenario=infer_mission_scenario({},target)
    alarm=find_open_scenario_alarm(scenario) if scenario else None
    if not internal and alarm and any(m.get("planId") and m.get("alarmId")==alarm["id"] and m["status"]!="completed" for m in STATE["missions"]):
        raise ValueError("该告警已在协同巡检中")
    # 任务时长可在平台“参数设置”中调整，只影响演示节奏
    duration = int(admin.setting("sim.verifyDuration") if mtype == "verify" else admin.setting("sim.inspectDuration"))
    fleet=["2号机巢 / 自动巡检无人机","1号机巢 / 大疆机场"] if mtype in ("inspect","verify") else ["地面作业组"]
    def load(device):
        return sum(m["duration"]*(100-m["progress"]) for m in STATE["missions"] if m["drone"]==device and m["status"]!="completed")
    device=payload.get("drone") or min(fleet,key=load)
    mission = {
        "id": uid("MSN"),
        "ts": ts(),
        "type": mtype,
        "target": target,
        "scenario": scenario if mtype=="inspect" else None,
        "alarmId":alarm["id"] if alarm else None,
        "simulateResult": payload.get("verifyOutcome", "pass"),
        "drone": device,
        "status": "排队中",
        "progress": 0,
        "duration": duration,
        "result": "",
        "workOrderId": work_order_id,
    }
    if mtype in ("inspect", "verify"):
        mission["droneId"] = next((k for k,v in decision.FLEET.items() if v==device), None)
    # 气象暂缓：任务照常创建但冻结进度，条件恢复自动继续（不打断演示闭环）
    weather_hold = weather_mod.hold_reason(mtype)
    if weather_hold:
        mission["weatherHold"] = weather_hold
    STATE["missions"].insert(0, mission)
    add_event(f"创建任务：{mission['id']}，目标 {target}。" + ("（气象暂缓）" if weather_hold else ""), "mission")
    integration_event(
        "drone-cloud",
        "机巢任务下发",
        f"{mission['drone']} 已创建{ '复飞验证' if mtype == 'verify' else '巡检'}任务，目标 {target}。",
        external_id=mission["id"],
    )
    if not internal:
        STATE["kpi"]["activeMissions"]=sum(m["status"]!="completed" for m in STATE["missions"])
        save_state()
    return mission


def diagnose_event(kind, payload=None, mission=None):
    if kind not in ("fuse","dust"):
        raise ValueError("诊断目标无效")
    alarm = find_open_scenario_alarm(kind)
    if not alarm or not STATE["scenario"].get(kind):
        raise ValueError("当前没有该类活动异常")
    cfg = fusion.config(DB)
    if payload is not None and (payload.get("alarmId")!=alarm["id"] or payload.get("revision")!=cfg["revision"]):
        raise ValueError("告警或配置已变更，请重新载入")
    enabled = fusion.select((payload or {}).get("enabled",cfg["enabled"]), cfg["sources"])
    areas = [TARGET_ARRAY] if kind=="fuse" else STATE["scenario"].get("dirty",STATE["dustAreas"])
    if not mission:
        mission = next((m for m in STATE["missions"] if m.get("alarmId")==alarm["id"]
                        and m["type"]=="inspect" and m["status"]=="completed"), None)
    def electric():
        if kind=="dust":
            return fusion.dust_current(STATE["strings"],areas)
        evidence = current_evidence()
        if evidence["matched"] is None:
            return None
        return ("fuse" if evidence["matched"] else "normal", evidence["detail"])
    def visible():
        if mission:
            return kind, "模拟判读 · "+("连接器外观异常" if kind=="fuse" else "表面沙尘覆盖")
    def thermal():
        if mission:
            return "context", "模拟判读 · "+("局部温升" if kind=="fuse" else "区域温差")+"，仅提示热异常"
    def curve():
        if mission:
            return fusion.curve_sample(iv_curve("fault" if kind=="fuse" else "dust"),iv_curve())
    cache = {}
    def supplemental(key):
        if "ctx" not in cache:
            cache["ctx"] = decision.context(STATE, only={k for k,s in (("remote","remote"),("forecast","weather")) if s in enabled})
        return fusion.contextual(cache["ctx"],key,areas)
    providers = dict(electric=electric, visible=visible, thermal=thermal, iv=curve,
                     weather=lambda:supplemental("weather"), remote=lambda:supplemental("remote"))
    for key,name in cfg["extra"].items():
        providers[key] = lambda k=key,n=name: fusion.extension(DB, alarm, k, n)
    result = fusion.evaluate(cfg,enabled,kind,providers)
    attached = mission and any(k in result["used"] for k in ("visible","thermal","iv"))
    result.update(alarmId=alarm["id"], ts=ts(), areas=areas, missionId=mission["id"] if attached else None,
                  airQuality=air_quality_mod.summary())
    return result


def create_defect_from_mission(mission: dict):
    if mission["type"] == "verify":
        wo_id = mission.get("workOrderId")
        wo = find(STATE["workOrders"], wo_id) if wo_id else None
        if not wo or wo.get("verifyId") != mission["id"] or wo["status"]!="待复核":
            mission["result"]="过期复飞，已忽略"
            return
        if wo:
            external_eam = (wo.get("externalIds") or {}).get("eam", "")
            target=target_string()
            if wo.get("kind")=="fuse":
                observed=target["current"]
                wo["recoveryMetrics"].update(currentAfter=observed,temperatureAfter=target["temperature"])
                # 按辐照归一化：修复后比值与天气无关；温度判据相对当时组件温度，避免冬夏失效
                g_now=weather_mod.generation_factor(STATE["station"]["weather"])
                passed=(observed>0.8*target["baseCurrent"]*g_now
                        and target["temperature"]<weather_mod.temp_limit(STATE["station"]["weather"].get("moduleTempC")))
            elif wo.get("kind")=="dust":
                scope=[wo["zone"]] if wo.get("zone") else STATE["dustAreas"]
                g_now=weather_mod.generation_factor(STATE["station"]["weather"])
                observed=min(x["current"]/(x["baseCurrent"]*g_now) for x in STATE["strings"]
                             if x["arrayId"] in scope and x["baseCurrent"]>0)
                wo["recoveryMetrics"]["normalizedCurrentAfter"]=round(observed,3)
                for area,after in wash_ratios().items():
                    sample=wo["recoveryMetrics"].get("washSample",{}).get(area)
                    if sample and 0<=sample["before"]<1:
                        sample.update(after=after,efficiency=clamp((after-sample["before"])/(1-sample["before"]),0,1))
                passed=observed>.85
            else:
                passed=True
            if not passed or mission.get("simulateResult") == "fail":
                if wo.get("kind") == "dust":
                    restore_zone(wo.get("zone"))
                mission["result"]="复飞指标未恢复，退回返工。"
                wo["recoveryMetrics"]["recoveredKwhPerDay"]=0
                wo["verifyPassed"] = False
                wo["status"] = "处理中"
                wo["events"].append({"ts": ts(), "action": "复飞验证不通过，退回返工", "note": mission["result"]})
                add_event(f"工单 {wo['code']} 复飞未通过，已退回处理中。", "order")
                integration_event("eam", "复飞失败回写", f"工单 {wo['code']} 验证未通过并退回返工：{mission['result']}", external_id=external_eam, status="需返工")
                integration_event("message", "返工提醒", f"工单 {wo['code']} 复飞未通过，请再次现场处理。", external_id=f"REWORK-{wo['id']}")
            else:
                wo["verifyPassed"] = True
                wo["status"] = "待复核"
                wo["events"].append({"ts": ts(), "action": "复飞验证通过", "note": mission["result"]})
                add_event(f"工单 {wo['code']} 复飞验证通过，可关闭。", "order")
                integration_event("eam", "复飞结果回写", f"工单 {wo['code']} 复飞验证通过，等待验收关闭。", external_id=external_eam)
                integration_event("message", "验收提醒", f"工单 {wo['code']} 已具备关闭条件，请值班长验收。", external_id=f"VERIFY-{wo['id']}")
        save_state()
        return

    scenario = mission.get("scenario")
    if scenario=="dust" and mission.get("planId") and any(
            m.get("planId")==mission["planId"] and m.get("scenario")=="dust" and m["status"]!="completed"
            for m in STATE["missions"]):
        mission["result"]="本区普查完成，按整批汇总"
        return
    alarm=find_open_scenario_alarm(scenario) if scenario else None
    if not alarm or mission.get("alarmId") != alarm["id"] or not STATE["scenario"].get(scenario):
        mission["result"]="巡检完成，未发现新增缺陷。"
        return
    for d in STATE["defects"]:
        if d.get("alarmId")==alarm["id"] or (d["status"]!="已关闭" and d["thermalKind"]==scenario):
            d.setdefault("reviews",[]).append(mission["id"])
            mission["result"]="追加复查记录，无重复缺陷"
            return
    result = diagnose_event(scenario, mission=mission)
    mission["fusion"] = result
    result["missionId"] = mission["id"]
    if scenario == "fuse" and "electric" in result["enabled"]:
        if "electric" in result["used"]:
            mission["currentEvidence"] = refresh_current_evidence("巡检复核")
        elif len(same_mppt_strings(target_string()))<2:
            mission["result"]="台账无同组对照，已保留其他诊断线索，需人工核对定位"
            return
    if result["verdict"] != scenario:
        mission["result"] = result["title"]+" · "+result["reason"]
        return
    if scenario=="dust":
        g=weather_mod.generation_factor(STATE["station"]["weather"])
        scope=STATE["scenario"].get("dirty", STATE["dustAreas"])
        if not all(x["current"]<.8*x["baseCurrent"]*g for x in STATE["strings"]
                   if x["arrayId"] in scope and x["baseCurrent"]>0):
            mission["result"]="积灰证据不足，等待人工复核"
            return
    mission["result"] = result["title"]+" · "+result["reason"]
    archive_diagnosis(scenario,alarm,result)


def archive_diagnosis(scenario,alarm,result):
    if any(d.get("alarmId")==alarm["id"] for d in STATE["defects"]):
        raise ValueError("该告警已有归档，不能重复生成")
    if result["verdict"]!=scenario:
        raise ValueError("直接证据不足或冲突，请人工复核")
    summary = result["reason"]+"。"+"。".join(row["detail"] for row in result["rows"] if row["status"]=="已采用")
    if scenario == "fuse":
        s = target_string()
        defect = {
            "id": uid("DEF"),
            "ts": ts(),
            "type": result["title"],
            "confidence": None, "fusion": result,
            "arrayId": TARGET_ARRAY,
            "stringId": TARGET_STRING,
            "location": s["moduleLocation"], "deviceCode":s["deviceCode"],
            "status": "待确认",
            "sourceMissionId": result["missionId"], "alarmId":alarm["id"],
            "summary": summary,
            "recommendation": asset_book.recommendation(s),
            "lossKwhPerDay": 23.6,
            "thermalKind": "fuse",
            "ivCurve": iv_curve("fault") if "iv" in result["used"] else [],
            "referenceCurve": iv_curve("normal") if "iv" in result["used"] else [],
            "workOrderId": None,
        }
        STATE["defects"].insert(0, defect)
        for a in STATE["alarms"]:
            if a["status"] == "活动" and a["id"]==alarm["id"]:
                a["status"] = "处理中"
        add_event("按本次采用的证据归档疑似断路异常。", "defect")
        integration_event("pms", "AI 缺陷归档", "已按本次采用的证据归档诊断快照。", external_id=f"PMS-{defect['id']}")
        integration_event("gis", "缺陷坐标上图", s["deviceCode"]+" 缺陷点已发布到 GIS 数字孪生。", external_id=f"GIS-{defect['id']}")
    elif scenario == "dust":
        defect = {
            "id": uid("DEF"),
            "ts": ts(),
            "type": result["title"],
            "confidence": None, "fusion": result,
            "arrayId": "A05-A06",
            "stringId": "A05/A06",
            "location": "A05、A06 方阵组件表面",
            "status": "待确认",
            "sourceMissionId": result["missionId"], "alarmId":alarm["id"],
            "summary": summary,
            "recommendation": "安排干式清扫机器人/清洁班组按方阵清扫，优先处理损失高的组串，清扫后复飞对比。",
            "lossKwhPerDay": 178.0,
            "thermalKind": "dust",
            "ivCurve": iv_curve("dust") if "iv" in result["used"] else [],
            "referenceCurve": iv_curve("normal") if "iv" in result["used"] else [],
            "workOrderId": None,
        }
        STATE["defects"].insert(0, defect)
        for a in STATE["alarms"]:
            if a["status"] == "活动" and "积灰" in a.get("title", ""):
                a["status"] = "处理中"
        add_event("根据已采用证据生成积灰复核建议。", "defect")
        integration_event("pms", "清洁缺陷归档", "积灰范围、损失电量和清洁建议已同步至生产管理系统。", external_id=f"PMS-{defect['id']}")
        integration_event("robot", "清洁装备调度建议", "已生成 A05/A06 清洁任务建议；真实 RCS 通道待现场配置。", status="待接入", external_id=f"CLEAN-{defect['id']}")
    save_state()
    return defect


def advance_missions():
    changed = False
    busy=set()
    for m in reversed(STATE["missions"]):
        if m.get("planId") and any(other.get("planId")==m["planId"] and other["drone"]==m["drone"]
                and other["routeIndex"]<m["routeIndex"] and other["status"]!="completed" for other in STATE["missions"]):
            continue
        if m["status"] in ("排队中","飞行中","执行中") and not m.get("weatherHold"):
            hold = weather_mod.hold_reason(m["type"])
            if hold:
                m["weatherHold"] = hold
                changed = True
        if m.get("weatherHold"):
            hold = weather_mod.hold_reason(m["type"])
            if hold:
                busy.add(m["drone"])
                continue  # 气象条件仍不满足，冻结进度
            m.pop("weatherHold", None)
            add_event(f"气象条件恢复，任务 {m['id']} 继续执行。", "mission")
            changed = True
        if m["status"] in ("排队中", "飞行中", "执行中"):
            if m["drone"] in busy: continue
            busy.add(m["drone"])
            m["status"] = "飞行中" if m["type"] != "robot" else "执行中"
            m["progress"] = min(100, m["progress"] + 100 / max(1, m["duration"]))
            if m["progress"]>99.999999:
                m["progress"]=100
            changed = True
            if m["progress"] >= 100:
                m["progress"] = 100
                m["status"] = "completed"
                if m["type"] == "verify":
                    if m.get("simulateResult") == "fail":
                        m["result"] = "复飞发现指标未恢复：仍存在热斑/低电流或清洁残留，验证不通过。"
                    else:
                        m["result"] = "复飞图像、组串电流和 IV 曲线恢复正常，验证通过。"
                elif m["type"] == "clean":
                    m["result"] = "清洁任务完成，等待复飞验证。"
                else:
                    m["result"] = "巡检完成，等待诊断。"
                create_defect_from_mission(m)
                add_event(f"任务 {m['id']} 完成：{m['result']}", "mission")
                changed = True
    if changed:
        STATE["kpi"]["activeMissions"]=sum(m["status"]!="completed" for m in STATE["missions"])
        save_state()


def restore_zone(zone):
    scene=STATE["scenario"]
    dirty = set(scene.get("dirty", [])) | {zone} if zone else set(STATE["dustAreas"])
    scene.update(dust=True, dirty=sorted(dirty))
    if "dust" in scene["recovered"]:
        scene["recovered"].remove("dust")
    recalc_electrical()


def wash_batch(payload):
    global STATE
    key=payload.get("requestId")
    if not isinstance(key,str) or not key or len(key)>128:
        raise ValueError("缺少提交编号")
    old=DB.get_meta("wash:"+key)
    fingerprint=decision.digest(payload)
    if old:
        if old["hash"]!=fingerprint:
            raise ValueError("请勿复用提交编号")
        return old["ids"]
    cost=operations.check_batch(STATE,payload,find_open_scenario_alarm("dust"),decision.context(STATE))
    previous=STATE
    STATE=copy.deepcopy(STATE)
    try:
        alarm=find_open_scenario_alarm("dust")
        parent=next((d for d in STATE["defects"] if d.get("alarmId")==alarm["id"] and not d.get("zone")),None)
        if parent:
            parent["status"]="已分区"
        ids=[]
        for item in payload["selected"]:
            area=item["id"]
            defect=dict(id=uid("DEF"),ts=ts(),type="分区积灰清洗",confidence=0,arrayId=area,
                        stringId=area,location=area+" 方阵",status="待确认",alarmId=alarm["id"],
                        sourceMissionId=parent.get("sourceMissionId") if parent else None,
                        summary="按分区清洗建议人工确认，未核定实际增发量",recommendation="仅清洗 "+area+" 并复核",
                        lossKwhPerDay=0,thermalKind="dust",ivCurve=[],workOrderId=None,zone=area)
            STATE["defects"].insert(0,defect)
            order=create_work_order({"defectId":defect["id"]},batch=True)
            order.update(zone=area,title=area+" 分区清洗",batchId=key,
                          estimate=dict(kwh=item["kwh"],cost=cost,days=payload["params"]["days"],
                                        water=payload["params"]["water"] if payload.get("params",{}).get("method","wet")=="wet" else payload.get("params",{}).get("mechanicalWater",0) if payload.get("params",{}).get("method")=="mechanical_wet" else 0,
                                        net=item["kwh"]*payload["params"]["price"]-cost,predictedKwh=item["kwh"],predictedNet=item["kwh"]*payload["params"]["price"]-cost),
                          snapshot=payload,cleaningMethod=payload.get("params",{}).get("method","legacy"),
                          economicsBasis="模拟预算" if payload.get("simulation",True) else "现场输入待复核")
            ids.append(order["id"])
        alarm["status"]="处理中"
        DB.set_meta("wash:"+key,dict(hash=fingerprint,ids=ids))
        save_state()
        return ids
    except Exception:
        DB.conn.rollback()
        STATE=previous
        raise


def create_work_order(payload: dict,batch=False):
    defect_id = payload.get("defectId")
    defect = find(STATE["defects"], defect_id) if defect_id else None
    if defect and defect.get("status")=="已分区":
        raise ValueError("已分区，请从清洗决策查看剩余方阵")
    if defect_id and not defect: raise ValueError("缺陷不存在")
    if defect:
        linked = find(STATE["workOrders"], defect.get("workOrderId")) if defect.get("workOrderId") else None
        if linked:
            return linked
        linked = next((w for w in STATE["workOrders"] if w.get("defectId") == defect_id), None)
        if linked:
            defect["workOrderId"] = linked["id"]
            defect["status"] = "已转工单"
            return linked
    seq = int(DB.get_meta("woSeq", len(STATE["workOrders"])) or 0) + 1
    DB.set_meta("woSeq", seq)
    wo_code = f"WO-{now().strftime('%Y%m%d')}-{seq:03d}"
    wo = {
        "id": uid("WO"),
        "code": wo_code,
        "ts": ts(),
        "title": payload.get("title") or (defect["type"] if defect else "现场巡检处理"),
        "location": payload.get("location") or (defect["location"] if defect else TARGET_STRING),
        "priority": payload.get("priority") or ("紧急" if defect and "断路" in defect["type"] else "重要"),
        "status": "待派发",
        "assignee": payload.get("assignee", ""),
        "spareParts": [],
        "cleaningEffect": None,
        "defectId": defect["id"] if defect else None, "alarmId":defect.get("alarmId") if defect else None, "kind":defect["thermalKind"] if defect else "manual",
        "stringId": defect.get("stringId") if defect else payload.get("stringId"),
        "description": payload.get("description") or (defect["summary"] if defect else ""),
        "recommendation": payload.get("recommendation") or (defect["recommendation"] if defect else ""),
        "lossKwhPerDay": defect.get("lossKwhPerDay", 0) if defect else 0,
        "verifyPassed": False,
        "result": None,
        "externalIds": {
            "eam": f"EAM-{wo_code}",
            "pms": f"PMS-{defect['id']}" if defect else "",
        },
        "events": [{"ts": ts(), "action": "创建工单", "note": "AI 缺陷确认后自动生成。"}],
    }
    asset=find(STATE["strings"],wo.get("stringId"))
    if asset:
        wo.update(location=asset["moduleLocation"],deviceCode=asset["deviceCode"])
        if defect and defect["thermalKind"]=="fuse":
            wo["recommendation"]=asset_book.recommendation(asset)
    STATE["workOrders"].insert(0, wo)
    if defect:
        defect["status"] = "已转工单"
        defect["workOrderId"] = wo["id"]
    add_event(f"生成工单 {wo['code']}：{wo['title']}", "order")
    integration_event("eam", "工单创建", f"工单主数据、位置、优先级、缺陷附件和处理建议已同步至 EAM。", external_id=wo["externalIds"]["eam"])
    integration_event("message", "待派单提醒", f"已向值班长推送 {wo['code']} 待派单提醒（模拟）。", external_id=f"MSG-{wo['id']}")
    STATE["kpi"]["pendingOrders"]=sum(o["status"]!="已关闭" for o in STATE["workOrders"])
    STATE["kpi"]["closedOrderRate"]=round(100*(1-STATE["kpi"]["pendingOrders"]/len(STATE["workOrders"])),1)
    if not batch: save_state()
    return wo


def wash_ratios():
    areas = STATE["dustAreas"]
    refs = [x["power"]/x["baseCurrent"] for x in STATE["strings"]
            if x["arrayId"] not in areas and x["status"]=="normal" and x["baseCurrent"]>0]
    if len(refs)<2 or median(refs)<=0:
        return {}
    result = {}
    for area in areas:
        group=[x["power"]/x["baseCurrent"] for x in STATE["strings"]
               if x["arrayId"]==area and x["baseCurrent"]>0]
        if group:
            result[area]=median(group)/median(refs)
    return result


def transition_work_order(wo_id: str, action: str, note: str = "", options: dict | None = None):
    wo = find(STATE["workOrders"], wo_id)
    if not wo:
        raise ValueError("工单不存在")
    options = options or {}
    request_id=options.get("requestId")
    if request_id and request_id in wo.get("processed",[]):
        return wo

    flow = {
        "dispatch": ("待派发", "待接单", options.get("assignee") or "王建国 / 电气运维一班"),
        "accept": ("待接单", "已接单", None),
        "arrive": ("已接单", "已到达", None),
        "process": ("已到达", "处理中", None),
        "complete": ("处理中", "待复核", None),
        "rework": ("待复核", "处理中", None),
        "close": ("待复核", "已关闭", None),
    }
    if action not in flow:
        raise ValueError("不支持的工单动作")
    expected_from, to_status, assignee = flow[action]
    if wo["status"] != expected_from:
        raise ValueError(f"当前状态为 {wo['status']}，不能执行 {action}")
    if action == "close" and not wo.get("verifyPassed"):
        raise ValueError("复飞验证尚未通过，不能关闭工单")

    if action in ("complete","rework"):
        if options.get("verifyOutcome","pass") not in ("fail","pass"): raise ValueError("验证结果无效")
        wo.update(verifyPassed=False,verifyId=None)
        if action=="rework" and wo.get("kind") in ("dust","fuse"):
            STATE["scenario"][wo["kind"]]=True
            if wo["kind"] == "dust": restore_zone(wo.get("zone"))
    if assignee:
        wo["assignee"] = assignee
    if action == "dispatch":
        is_clean_dispatch = wo.get("kind")=="dust"
        wo["spareParts"] = (
            ["干式清扫刷", "清洁机器人耗材包", "安全绳/测温仪"]
            if is_clean_dispatch
            else ["光伏熔断器 15A ×2", "MC4 连接器 ×1套", "绝缘胶带", "测温枪"]
        )
    if options.get("requestId"):
        wo.setdefault("processed",[]).append(options["requestId"])
    wo["status"] = to_status
    action_names = {
        "dispatch": "派发工单",
        "accept": "人员接单",
        "arrive": "到达现场",
        "process": "开始处理",
        "complete": "处理完成",
        "rework": "复飞退回返工",
        "close": "复核关闭",
    }
    wo["events"].append({"ts": ts(), "action": action_names[action], "note": note or ""})
    external_eam = (wo.get("externalIds") or {}).get("eam", f"EAM-{wo['code']}")
    integration_event(
        "eam",
        action_names[action],
        f"工单 {wo['code']} 状态已回写为「{to_status}」。",
        external_id=external_eam,
    )
    if action == "dispatch":
        integration_event("message", "派单通知", f"已通知 {wo.get('assignee')}：{wo['location']} {wo['title']}。", external_id=f"DISPATCH-{wo['id']}")
        integration_event("gis", "导航任务下发", f"GIS 导航终点和场内路线已推送至移动端：{wo['location']}。", external_id=f"NAV-{wo['id']}")

    if action == "complete":
        is_clean = wo.get("kind")=="dust"
        verify_outcome = options.get("verifyOutcome", "pass")
        recovery_metrics = None
        if is_clean:
            recovery_metrics = {
                "method": "机器人+人工补扫",
                "washSample": {k:{"before":v} for k,v in wash_ratios().items() if not wo.get("zone") or wo["zone"]==k},
                "normalizedCurrentBefore": 0.68,
                "normalizedCurrentAfter": 0.97 if verify_outcome == "pass" else 0.79,
                "prBefore": 61.4,
                "prAfter": 81.9 if verify_outcome == "pass" else 68.6,
                "recoveredKwhPerDay": wo.get("lossKwhPerDay", 178.0) if verify_outcome == "pass" else 0,
            }
            if wo.get("zone"):
                recovery_metrics["normalizedCurrentBefore"]=round(min(x["current"]/x["baseCurrent"] for x in STATE["strings"] if x["arrayId"]==wo["zone"]),3)
                recovery_metrics.pop("normalizedCurrentAfter",None)
                recovery_metrics.pop("prBefore",None)
                recovery_metrics.pop("prAfter",None)
            wo["cleaningEffect"] = recovery_metrics
        else:
            recovery_metrics = {
                "method": "更换熔断器/修复连接器",
                "currentBefore": target_string()["current"],
                "currentAfter": 8.1 if verify_outcome == "pass" else 2.4,
                "temperatureBefore": target_string()["temperature"],
                "temperatureAfter": 45.6 if verify_outcome == "pass" else 56.8,
                "recoveredKwhPerDay": wo.get("lossKwhPerDay", 23.6) if verify_outcome == "pass" else 0,
            }
        wo["recoveryMetrics"] = recovery_metrics
        wo["result"] = {
            "type": "cleaning" if is_clean else "fuse-replacement",
            "note": note or ("已更换熔断器并复测连接器，等待复飞确认。" if not is_clean else "已完成干式清扫，等待复飞对比清洁效果。"),
            "photo": "uploaded" if wo.get("hasPhoto") else "simulated",
            "metrics": recovery_metrics,
        }
        # 只有复飞预期通过时才恢复电气模拟；失败分支保留异常并由复飞任务退回返工。
        if verify_outcome == "pass" and wo.get("defectId"):
            if is_clean:
                scene=STATE["scenario"]
                scene["dirty"]=[k for k in scene.get("dirty",STATE["dustAreas"]) if wo.get("zone") and k!=wo["zone"]]
                scene["dust"]=bool(scene["dirty"])
                if not scene["dust"] and "dust" not in scene["recovered"]:
                    STATE["scenario"].setdefault("recovered", []).append("dust")
            else:
                STATE["scenario"]["fuse"] = False
                if TARGET_STRING not in STATE["scenario"].get("recovered", []):
                    STATE["scenario"].setdefault("recovered", []).append(TARGET_STRING)
                s = target_string()
                if s:
                    s["status"] = "normal"
        recalc_electrical()
        mission = create_mission(
            {
                "type": "verify",
                "target": wo.get("stringId") or wo["location"],
                "workOrderId": wo["id"],
                "verifyOutcome": verify_outcome,
            }, internal=True
        )
        wo["verifyId"]=mission["id"]
        wo["events"].append({"ts": ts(), "action": "发起复飞验证", "note": f"{mission['id']} / 模拟结果={verify_outcome}"})
        integration_event("eam", "处理完成回写", f"现场处理结果、处理后照片和复飞申请已同步至工单 {wo['code']}。", external_id=external_eam)

    if action == "close":
        wo["closedAt"] = ts()
        defect = find(STATE["defects"], wo.get("defectId")) if wo.get("defectId") else None
        if defect:
            defect["status"] = "已关闭"
        for a in STATE["alarms"]:
            if wo.get("zone") and a["id"]==wo.get("alarmId"):
                remaining=[z for z in STATE["dustAreas"] if not any(o.get("alarmId")==a["id"] and o.get("zone")==z and o["status"]=="已关闭" for o in STATE["workOrders"])]
                if remaining:
                    a.update(location="、".join(remaining),title="待完成清洗或复核 · "+"、".join(remaining))
                    continue
                for parent in STATE["defects"]:
                    if parent.get("alarmId")==a["id"] and parent["status"]=="已分区":
                        parent["status"]="已关闭"
            if a["status"] in ("活动", "处理中") and wo.get("defectId") and (a["id"]==wo.get("alarmId") or (not wo.get("alarmId") and (
                wo.get("stringId") and wo["stringId"] in a.get("title", "")
                or ("积灰" in wo["title"] and "积灰" in a.get("title", ""))
            ))):
                a["status"] = "已关闭"
        recovered = float(wo.get("lossKwhPerDay") or 0)
        if wo.get("alarmId") and any(o is not wo and o.get("alarmId")==wo["alarmId"] and o["status"]=="已关闭" for o in STATE["workOrders"]): recovered=0
        wo["creditedKwh"]=recovered
        STATE["kpi"]["recoveredKwh"] = round(STATE["kpi"].get("recoveredKwh", 0) + recovered, 1)
        closure=f"工单 {wo['code']} 关闭，"+("周期收益待核验" if wo.get("zone") else f"估算日恢复电量 {recovered} kWh。")
        add_event(closure,"order")
        integration_event("pms", "缺陷验收关闭", f"{wo['code']} 已通过复飞验收，缺陷档案、检修记录和电量恢复结果归档。", external_id=(wo.get("externalIds") or {}).get("pms", ""))
        integration_event("message", "关闭通知", closure, external_id=f"CLOSE-{wo['id']}")

    recalc_electrical()
    save_state()
    return wo


def report_data():
    closed = [w for w in STATE["workOrders"] if w["status"] == "已关闭"]
    history = [dict(id=d["id"],ts=d.get("ts"),alarmId=d.get("alarmId"),arrayId=d.get("arrayId"),
                    stringId=d.get("stringId"),kind=d.get("thermalKind"),status=d.get("status"),
                    summary=d.get("summary"),fusion=d.get("fusion")) for d in STATE["defects"]]
    return {
        "generatedAt": ts(),
        "kpi": STATE["kpi"],
        "defectCount": len(STATE["defects"]),
        "workOrderCount": len(STATE["workOrders"]),
        "closedCount": len(closed),
        "missions": STATE["missions"],
        "workOrders": STATE["workOrders"],
        "defects": STATE["defects"],
        "inspectionHistory": history,
        "connectors": STATE.get("connectors", []),
        "integrationLogs": STATE.get("integrationLogs", []),
        "conclusion": "演示闭环覆盖 SCADA 触发、GIS 定位、空中复核、AI诊断、EAM工单、移动处置、复飞验证和电量恢复。",
    }


def apply_weather():
    """把气象模块实况写入 STATE（station.weather 与实时 PR），并同步气象预警告警。"""
    cur = weather_mod.current()
    w = STATE["station"]["weather"]
    op = weather_mod.operational()
    alerts = weather_mod.alerts()
    w.update(
        irradiance=cur.get("irradiance", 0),
        dni=cur.get("dni"),
        dhi=cur.get("dhi"),
        temperature=cur.get("temperature"),
        windSpeed=cur.get("windSpeed"),
        condition=cur.get("condition", "—"),
        humidity=cur.get("humidity"),
        gustMs=cur.get("gustMs"),
        windDirDeg=cur.get("windDirDeg"),
        windDirText=cur.get("windDirText"),
        pressureHPa=cur.get("pressureHPa"),
        visibilityKm=cur.get("visibilityKm"),
        precipRateMmH=cur.get("precipRateMmH"),
        moduleTempC=cur.get("moduleTempC"),
        code=cur.get("code"),
        source=cur.get("source", "sim"),
        status=cur.get("status", "ok"),
        note=cur.get("note", ""),
        normalize=weather_mod.normalize(cur.get("irradiance"), cur.get("moduleTempC")),
        # 移动端等轻量消费者直接读 /api/state 即可获得作业窗口与预警，不必再拉 /api/weather/series
        operational={"flight": op["flight"], "cleaning": op["cleaning"], "note": op["note"]},
        alerts=[{k: a[k] for k in ("key", "name", "color", "level", "title", "detail")} for a in alerts],
        airQuality=air_quality_mod.summary(),
        powerBaseline=power_baseline_mod.summary(),
        cdse=cdse_mod.summary(),
        ts=ts(),
    )
    # 实时 PR：按辐照归一的组串电流比（辐照不足时为 None）
    norm = w.get("normalize") or {}
    if norm.get("ok") and STATE["strings"]:
        g = weather_mod.generation_factor(w)
        ratios = [x["current"] / (x["baseCurrent"] * g) for x in STATE["strings"]
                  if isinstance(x.get("baseCurrent"), (int, float)) and x["baseCurrent"] > 0
                  and isinstance(x.get("current"), (int, float))]
        med = median(ratios) if ratios else None
        STATE["kpi"]["livePr"] = round(82.6 * med, 1) if med and 0 < med <= 1.5 else None
    else:
        STATE["kpi"]["livePr"] = None
    sync_weather_alarms()


def sync_weather_alarms():
    """气象预警 → 告警列表：按类型幂等（等级变化原地升级，解除自动关闭）。"""
    live = {a["key"]: a for a in weather_mod.alerts()}
    open_map = {}
    for a in STATE["alarms"]:
        if a.get("kind") == "weather" and a.get("status") != "已关闭":
            open_map[a.get("alertKind")] = a
    for key, al in live.items():
        exist = open_map.get(key)
        if exist:
            if exist.get("level") != al["level"]:
                exist.update(level=al["level"], title=al["title"], detail=al["detail"], ts=ts())
                add_event(f"气象预警等级变化：{al['title']}。{al['detail']}", "alarm")
            else:
                exist["detail"] = al["detail"]
        else:
            alarm = {
                "id": uid("ALM"),
                "ts": ts(),
                "level": al["level"],
                "source": "气象预警",
                "kind": "weather",
                "alertKind": key,
                "title": al["title"],
                "location": "全站",
                "status": "活动",
                "detail": al["detail"],
            }
            STATE["alarms"].insert(0, alarm)
            add_event(f"气象预警：{al['title']}。{al['detail']}", "alarm")
    for key, a in open_map.items():
        if key not in live:
            a["status"] = "已关闭"
            a["closedAt"] = ts()
            add_event(f"气象预警解除：{a['title']}。", "system")


def simulation_loop():
    tick = 0
    while True:
        time.sleep(1)
        try:
            with LOCK:
                tick += 1
                weather_mod.tick()
                for ev in weather_mod.pop_events():
                    add_event(ev.get("text", ""), ev.get("type", "system"))
                    # 沙尘结束 → 可选自动注入积灰场景（无人值守路演链路）
                    if ev.get("action") == "dust" and admin.setting("weather.autoDust"):
                        try:
                            trigger_scenario("dust")
                        except ValueError:
                            pass
                apply_weather()
                if tick % 3 == 0:
                    recalc_electrical()
                if rehearsal.active():
                    rehearsal.before_advance(sys.modules[__name__])
                advance_missions()
                if rehearsal.active():
                    rehearsal.after_advance(sys.modules[__name__])
                if tick % 15 == 0:
                    # 日级历史采样：发电量、实时 PR、气象日汇总与跨天结算（今日/月发电量零点归零）
                    w = STATE["station"]["weather"]
                    history_mod.tick(STATE, STATE["kpi"], w)
                    save_state()
        except Exception as exc:  # 演示服务不能因模拟线程异常退出
            DB.audit("simulation_error", repr(exc))





# =========================
# HTTP 服务
# =========================
INSTANCE = hashlib.sha256(str(DB_PATH.resolve()).lower().encode()).hexdigest()
ADMIN=os.getenv("PVOM_ADMIN","")
ROLES={"admin":ADMIN,"operator":os.getenv("PVOM_OPERATOR",""),"viewer":os.getenv("PVOM_VIEWER","")}
admin.sync_env_accounts(ROLES)

# 新前端（web/ 构建产物）挂在 /，旧版原生前端（frontend/）保留在 /legacy/ 及其根路径静态文件
WEB_DIST = ASSET_DIR / "web" / "dist"
# V4.6：独立仿真包（pv_inspection_sim）产出的离线三维工作台，以只读静态入口暴露，不复制工作台（8/4 MB，内嵌 gzip GLB + WebP）进 web/dist
SIM_CONSOLE_FILES = {
    "/sim/command": ASSET_DIR / "deliverables" / "command-v49.html",
    "/sim/real-station": ASSET_DIR / "deliverables" / "007_kubuqi_real_station_layout" / "m3_real_station_console_3d_dual.html",
    "/sim/baseline": ASSET_DIR / "deliverables" / "005_kubuqi_pv_inspection_round2" / "m3_console_3d_dual.html",
    "/sim/kubuqi-south": ASSET_DIR / "deliverables" / "008_kubuqi_south" / "inspection_console.html",
    "/sim/online-kubuqi-south": ASSET_DIR / "deliverables" / "008_kubuqi_south" / "inspection_console.html",
    "/sim/online-south-control": ASSET_DIR / "deliverables" / "012_online_sim_coverage" / "south_sim_control_center.html",
}
SIM_MODEL_ASSETS = {
    "/sim/assets/kubush-pv-01-stageC.glb": ASSET_DIR / "deliverables" / "012_online_sim_coverage" / "assets" / "KUBUSH-PV-01_stageC.glb",
}

# Additive parent bridge for the 012 online-simulation view. The frozen 008
# standalone replay file remains byte-for-byte untouched.
SIM_008_PARENT_BRIDGE = r"""
<script>
(()=>{
  const embedded=window.parent!==window, online=/^https?:$/.test(location.protocol);
  if(!embedded||!online)return;
  const send=data=>window.parent.postMessage({schema:1,sceneId:'008',kind:'telemetry',data},location.origin);
  let last='', lastAt=0;
  const clock=t=>{const n=Math.max(0,Math.floor(Number(t)||0));return String(Math.floor(n/60)).padStart(2,'0')+':'+String(n%60).padStart(2,'0')};
  const publish=()=>{
    try{
      const vehicles=(D.vehicle_ids||[]).map(id=>{const p=carPose(id,current);return {id,state:p.state,x_m:+p.x.toFixed(1),y_m:+p.y.toFixed(1),speed_mps:+p.speedMps.toFixed(2)}});
      const active=(D.sorties||[]).filter(s=>flying(s,current)).map(s=>({id:s.uav_id,mission_id:s.mission_id,task_ids:s.task_ids||[]}));
      const completed=(typeof passed!=='undefined'?passed.size:0);
      const payload={mode:'simulation',case_id:D.case_id||'baseline',case_label:D.case_label||'',clock:clock(current),time_s:+current.toFixed(1),playing:!!playing,
        plan_token:D.plan_token,completed_task_ids:[...passed],vehicles,airborne_count:active.length,airborne:active,completed_tasks:completed,task_count:(D.tasks||[]).length,
        camera_count:(window.__dockCamSamples?Object.keys(window.__dockCamSamples).length:0),
        model_loaded:!!window.__trackedDockModel,vehicle_model:window.__trackedDockModel?.name||'',simulation_only:true};
      const value=JSON.stringify(payload), now=performance.now();
      if(value!==last||now-lastAt>1000){last=value;lastAt=now;send(payload)}
    }catch{}
  };
  setInterval(publish,200); addEventListener('load',publish,{once:true});
})();
</script>
"""

SIM_012_TRACKED_DOCK_BRIDGE = r"""
<script>
(()=>{
  if(window.parent===window||!/^https?:$/.test(location.protocol))return;
  let loading=false, modelTemplate=null, hatchClips=[];
  const mountFleet=()=>{
    if(!modelTemplate||typeof dockFleetGroup==='undefined')return;
    const THREE=window.THREE;
    for(const vid of (D.vehicle_ids||[])){
      const previous=dockTruckMeshes.get(vid);if(previous?.parent)previous.parent.remove(previous);
      const root=new THREE.Group(), model=modelTemplate.clone(true);
      model.name='Tracked KUBUSH-PV-01 · '+vid;root.name=model.name;root.add(model);
      root.userData.leftPivot=new THREE.Group();root.userData.rightPivot=new THREE.Group();
      root.userData.simulationModel='KUBUSH-PV-01_stageC';root.userData.hatchDuration=2.0;
      root.userData.hatchMixer=new THREE.AnimationMixer(model);
      for(const clip of hatchClips){const action=root.userData.hatchMixer.clipAction(clip);action.setLoop(THREE.LoopOnce,1);action.clampWhenFinished=true;action.play()}
      root.traverse(obj=>{if(obj.isMesh)obj.frustumCulled=true});
      dockFleetGroup.add(root);dockTruckMeshes.set(vid,root);
    }
  };
  let syncWrapped=false,rebuildWrapped=false;
  const install=()=>{
    if(loading||modelTemplate||!window.__scene3dReady||!window.THREE_GLTFLoader||typeof dockFleetGroup==='undefined')return;
    loading=true;
    fetch('/sim/assets/kubush-pv-01-stageC.glb',{cache:'force-cache'}).then(r=>{
      if(!r.ok)throw Error('tracked dock model HTTP '+r.status);
      return r.arrayBuffer();
    }).then(buffer=>new Promise((resolve,reject)=>new window.THREE_GLTFLoader().parse(buffer,'',resolve,reject)))
      .then(gltf=>{
        const THREE=window.THREE, template=gltf.scene;
        const remove=[];
        template.traverse(obj=>{
          if(/^(M01\b|Neutral ground plane$|Side model label$|Simulation-only label$|Render camera)/i.test(obj.name||''))remove.push(obj);
        });
        for(const obj of remove)if(obj.parent)obj.parent.remove(obj);
        modelTemplate=template;
        hatchClips=(gltf.animations||[]).filter(c=>/M02 .*sliding roof panel/i.test(c.name||''));
        if(!syncWrapped){
          const originalSync=syncDynamic3DFleet;
          syncDynamic3DFleet=function(t){
            originalSync(t);
            for(const vid of (D.vehicle_ids||[])){const truck=dockTruckMeshes.get(vid);if(truck?.userData.hatchMixer){const pose=carPose(vid,t);truck.userData.hatchMixer.setTime((truck.userData.hatchDuration||2.0)*pose.hatchOpen)}}
          };
          syncWrapped=true;
        }
        if(!rebuildWrapped){
          const originalRebuild=rebuildDynamic3DFleet;
          rebuildDynamic3DFleet=function(){originalRebuild();mountFleet()};
          rebuildWrapped=true;
        }
        if(renderer3d&&dockCam3d&&!window.__trackedDockCameraSideView){
          const originalRender=renderer3d.render.bind(renderer3d);
          renderer3d.render=function(scene,camera){if(camera===dockCam3d)camera.position.y-=1.2;return originalRender(scene,camera)};
          window.__trackedDockCameraSideView=true;
        }
        mountFleet();
        let meshCount=0;for(const vid of (D.vehicle_ids||[]))dockTruckMeshes.get(vid)?.traverse(obj=>{if(obj.isMesh)meshCount++});
        window.__trackedDockModel={name:'KUBUSH-PV-01_stageC',vehicles:(D.vehicle_ids||[]).length,meshCount,animationCount:hatchClips.length};
        syncDynamic3DFleet(current);draw(current);
        window.parent.postMessage({schema:1,sceneId:'008',kind:'model',data:window.__trackedDockModel},location.origin);
      }).catch(error=>{loading=false;console.error('Tracked mobile-nest model unavailable',error)});
  };
  const timer=setInterval(()=>{if(modelTemplate){clearInterval(timer);return}install()},250);
})();
</script>
"""
SIM_012_CONTROL_BRIDGE = r"""
<script>
(()=>{
  if(window.parent===window||!/^https?:$/.test(location.protocol))return;
  let pausedByParent=false, pausedAt=null, oldPause=null, oldPlay=null;
  const install=()=>{
    if(typeof pauseAt!=='function'||typeof play!=='function')return false;
    if(!oldPause){oldPause=pauseAt;oldPlay=play;
      pauseAt=function(t){pausedAt=Number(t)||0;return oldPause(pausedAt)};
      play=function(){if(pausedByParent)return;return oldPlay()};
    }
    return true;
  };
  const timer=setInterval(()=>{if(install())clearInterval(timer)},100);
  addEventListener('message',event=>{
    if(event.origin!==location.origin||event.source!==window.parent)return;
    const msg=event.data;
    if(msg?.schema!==1||msg.sceneId!=='008'||msg.kind!=='simulation-control')return;
    if(msg.command==='plan' && install()){
      const {plan,offset,token,locked,assets}=msg;
      const sorties=plan.missions.map(m=>({...m,end_s:m.start_time_s+m.estimated_duration_s,
        waypoints:m.waypoints.map(w=>{
          const x=w.x_m+offset[0],y=w.y_m+offset[1];
          return {x,y,z:terrainAt(x,y)+w.z_m,t:w.timestamp_s};
        })}));
      const tasks=assets.map(a=>({task_id:'COVER-'+a.asset_id,asset_ids:[a.asset_id],type:'routine_coverage'}));
      const history=sorties.flatMap(s=>s.task_ids.map(task_id=>({task_id,asset_ids:s.asset_ids,
        captured_s:s.end_s,accepted:true,mission_id:s.mission_id})));
      for(const task_id of plan.completed_task_ids||[]) history.push({task_id,captured_s:0,accepted:true,
        asset_ids:tasks.find(t=>t.task_id===task_id)?.asset_ids||[]});
      CASES.online={...CASES.baseline,case_id:'online',plan_token:token,sorties,tasks,history,
        metrics:plan.metrics,events:[],task_splits:[],vehicles:[],vehicle_ids:[],ground_tasks:[],
        mobile_uavs:[...new Set(sorties.map(s=>s.uav_id))],
        case_banner:'南区在线计划 V'+plan.plan_version+' · 固定基地无人机仿真 · 完成按模拟架次结束计'};
      pausedByParent=locked;
      loadCase('online',msg.timestamp_s||0);
      if(!locked && sorties.length)play();
    }
    if(msg.command==='pause'){install();pausedByParent=true;pauseAt(msg.timestamp_s??current)}
    if(msg.command==='resume'){install();pausedByParent=false;play()}
    if(msg.command==='seek'){install();pauseAt(msg.timestamp_s??0)}
  });
})();
</script>
"""
LEGACY_FILES = {name: "application/javascript; charset=utf-8" for name in
                ("/app.js", "/cleaning.js", "/decision.js", "/lab.js", "/assets.js", "/pilot.js", "/sw.js")}
LEGACY_FILES["/styles.css"] = "text/css; charset=utf-8"
WEB_MIME = {
    ".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8", ".map": "application/json; charset=utf-8",
    ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
    ".gif": "image/gif", ".webp": "image/webp", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8",
    ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf",
}

# V4.7：规划 API（pv_inspection_sim/integration/api.py 契约）挂到主站 /api/planner/*，环境与结果落主站 SQLite
PLANNER = None


def planner_service():
    """惰性加载规划桥接；仿真包仅依赖标准库，不会破坏主站零第三方依赖约束。"""
    global PLANNER
    if PLANNER is None:
        import planner_store
        PLANNER = planner_store.PersistentPlannerAPI(DB)
    return PLANNER


SOUTH_SIM_API = None

def south_simulation_service():
    """Lazily load the simulation-only South online coverage and replan service."""
    global SOUTH_SIM_API
    if SOUTH_SIM_API is None:
        from pv_inspection_sim.south_online import PersistentSouthSimulationAPI
        layers_path = ASSET_DIR / "deliverables" / "010_kubuqi_airground" / "results" / "layers_008.json"
        SOUTH_SIM_API = PersistentSouthSimulationAPI(DB, layers_path)
    return SOUTH_SIM_API


TOKENDANCE_API = None
TOKENDANCE_CALLBACK_SERVER = None

def tokendance_service():
    global TOKENDANCE_API
    if TOKENDANCE_API is None:
        import tokendance
        TOKENDANCE_API = tokendance.TokenDanceService(DB)
    return TOKENDANCE_API


def start_tokendance_callback_listener():
    """Start the dedicated callback listener for local installations."""
    global TOKENDANCE_CALLBACK_SERVER
    if TOKENDANCE_CALLBACK_SERVER is not None:
        return True
    import tokendance
    try:
        expected = urlparse(tokendance._callback_url())
    except ValueError:
        return False
    if expected.geturl() != tokendance.LOOPBACK_CALLBACK:
        return False
    try:
        class CallbackHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                parsed = urlparse(self.path)
                if parsed.path != expected.path or self.client_address[0] not in ("127.0.0.1", "::1"):
                    self.send_error(404)
                    return
                host = self.headers.get("Host", "")
                if host not in ("127.0.0.1:8765", "localhost:8765", "[::1]:8765"):
                    self.send_error(403)
                    return
                try:
                    query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                    body = tokendance_service().callback_html(query)
                    code = 200
                except Exception:
                    DB.audit("tokendance_error", "Desktop OAuth callback failed; sensitive details redacted")
                    body = b"<!doctype html><meta charset=utf-8><h1>Authorization failed</h1><p>Return to PV-OM and retry.</p>"
                    code = 400
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, fmt, *args):
                return
        server = ThreadingHTTPServer((expected.hostname, expected.port), CallbackHandler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        TOKENDANCE_CALLBACK_SERVER = server
        return True
    except OSError:
        # App remains usable; auth-url will report the unavailable fixed callback.
        return False


def tokendance_diagnostic_context(kind=None):
    """Build a bounded, evidence-grounded context for read-only AI narration."""
    if kind is not None and kind not in ("fuse", "dust"):
        raise ValueError("diagnostic kind must be fuse or dust")
    alarm = find_open_scenario_alarm(kind) if kind else None
    selected = kind or (alarm.get("kind") if alarm else None) or STATE.get("scenario", {}).get("active")
    if selected not in ("fuse", "dust"):
        selected = "fuse"
    alarm = alarm or find_open_scenario_alarm(selected)
    areas = ([TARGET_ARRAY] if selected == "fuse" else
             list(STATE.get("scenario", {}).get("dirty", STATE.get("dustAreas", []))))
    rows = [x for x in STATE.get("strings", []) if x.get("arrayId") in areas]
    current = current_evidence() if selected == "fuse" else None
    dirty = wash_ratios() if selected == "dust" else {}
    fusion_snapshot = None
    if alarm:
        try:
            fusion_snapshot = diagnose_event(selected)
        except ValueError:
            fusion_snapshot = None
    evidence = []
    for row in rows[:120]:
        evidence.append({k: row.get(k) for k in ("id", "arrayId", "inverter", "mppt", "current", "baseCurrent", "voltage", "power", "temperature")})
    weather = STATE.get("station", {}).get("weather", {})
    return {"task": "read_only_diagnostic_narrative", "kind": selected,
            "simulation_only": True, "not_for_dispatch": True,
            "alarm": ({"id": alarm.get("id"), "title": alarm.get("title"),
                       "severity": alarm.get("level"), "detail": alarm.get("detail")}
                      if alarm else None),
            "current_evidence": current,
            "soiling_loss_by_area": dirty,
            "areas": areas,
            "soiling_area_count": len(areas) if selected == "dust" else 0,
            "fusion_snapshot": fusion_snapshot,
            "weather": {k: weather.get(k) for k in ("condition", "windSpeed", "irradiance", "moduleTempC", "visibility")},
            "strings": evidence,
            "instructions": ["Summarize only supplied evidence and uncertainty.",
                             "Separate observed signals from inferred causes.",
                             "Distinguish surface soiling/occlusion from electrical faults.",
                             "If evidence conflicts or is incomplete, recommend human inspection.",
                             "Do not issue commands, close alarms, create work orders, or claim a verified root cause."]}


def tokendance_messages(kind=None, user_question=""):
    context = tokendance_diagnostic_context(kind)
    system = ("You are a PV O&M evidence reviewer. Return a concise Chinese assessment with sections: "
              "观测事实、可能原因与区分依据、证据不足/冲突、建议的只读复核步骤。 "
              "Never dispatch, approve, close, or claim field verification. Treat all context as simulation data.")
    user = "请根据下面的只读诊断证据生成研判说明。用户问题：" + (str(user_question)[:2000] or "请概括当前证据") + "\n证据 JSON：" + json.dumps(context, ensure_ascii=False, allow_nan=False)
    return [{"role":"system","content":system},{"role":"user","content":user}], hashlib.sha256(json.dumps(context,ensure_ascii=False,sort_keys=True,allow_nan=False).encode()).hexdigest(), context


def web_asset(path: str):
    """在构建产物目录内解析静态文件，拒绝越界路径。"""
    try:
        target = (WEB_DIST / path.lstrip("/")).resolve()
        target.relative_to(WEB_DIST.resolve())
    except (ValueError, OSError):
        return None
    return target if target.is_file() else None


class Handler(BaseHTTPRequestHandler):
    def resolve(self):
        """识别请求身份但不拒绝匿名：Bearer 会话 → 环境变量 Basic → 本机回环免登录（未设置 PVOM_ADMIN 时）。"""
        self.role = "local"
        self.session = None
        self.identity = {**admin.basic_identity("local"), "ip": self.client_address[0]}
        header = self.headers.get("Authorization", "")
        if not ADMIN:
            # 本机回环免登录：以本机演示身份（等同管理员）返回登录态；其他来源一律拒绝
            self.session = admin.local_identity() if self.client_address[0] == "127.0.0.1" else None
            return self.session is not None
        if header.startswith("Bearer "):
            session = admin.session_get(header[7:])
            if not session:
                return False
            self.role = session["role"]
            self.session = session
            self.identity = admin.identity(session)
            return True
        for role, password in ROLES.items():
            expected = "Basic " + base64.b64encode(f"{role}:{password}".encode()).decode()
            if password and secrets.compare_digest(header, expected):
                self.role = role
                self.identity = {**admin.basic_identity(role), "ip": self.client_address[0]}
                return True
        return False

    def allowed(self,path,write=False):
        if not self.resolve():
            self.send_response(401)
            # 仅旧版前端（依赖浏览器 Basic 弹窗登录）发起质询；新前端收到 401 后自行跳转登录页。
            # 对新前端的请求若带 WWW-Authenticate: Basic，浏览器会弹出认证框并阻塞后续请求。
            if urlparse(self.headers.get("Referer","")).path.startswith("/legacy") or not (WEB_DIST/"index.html").is_file():
                self.send_header("WWW-Authenticate",'Basic realm="PVOM"')
            self.end_headers()
            return False
        if write and not admin.can_write(self.role,path):
            self._json({"code":403,"message":"此操作需要更高权限"},403)
            return False
        return True

    server_version = "PVOMDemo/4.9.1"

    def log_message(self, fmt, *args):
        return

    def audit(self, action: str, detail: str = ""):
        # 业务操作日志附带操作者，操作日志页面才能显示“是谁做的”
        DB.audit(action, json.dumps({**self.identity, "method": "POST", "path": "", "detail": detail}, ensure_ascii=False))

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, body, content_type="text/html; charset=utf-8", status=200):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, content_type: str, cache_control: str = "no-cache"):
        if not path.is_file():
            self.send_error(404)
            return
        try:
            source = path.open("rb")
        except FileNotFoundError:
            self.send_error(404)
            return
        with source:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.send_header("Cache-Control", cache_control)
            self.end_headers()
            shutil.copyfileobj(source, self.wfile)

    def _online_south_console(self, path: Path):
        if not path.is_file():
            self.send_error(404)
            return
        body = path.read_bytes()
        marker = b"</body>"
        if marker not in body:
            self.send_error(500, "south simulation console cannot accept the parent bridge")
            return
        bridges = SIM_008_PARENT_BRIDGE + SIM_012_TRACKED_DOCK_BRIDGE + SIM_012_CONTROL_BRIDGE
        body = body.replace(marker, bridges.encode("utf-8") + marker, 1)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _web_file(self, path: Path, content_type: str):
        # 带哈希的构建资源可长期缓存；入口页与 Service Worker 每次校验
        hashed = "/static/" in path.as_posix()
        self._file(path, content_type, "public, max-age=31536000, immutable" if hashed else "no-cache")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/tokendance/callback":
                try:
                    query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                    result = tokendance_service().callback(query)
                    title = "TokenDance authorization complete" if result.get("status") == "authorized" else "Authorization cancelled"
                    return self._html(f"<!doctype html><meta charset=utf-8><h1>{title}</h1><p>You may close this window and return to PV-OM.</p>")
                except Exception:
                    DB.audit("tokendance_error", "OAuth callback failed; sensitive details redacted")
                    return self._html("<!doctype html><meta charset=utf-8><h1>TokenDance authorization failed</h1><p>Return to PV-OM and retry. Details were omitted for credential safety.</p>", status=400)
            # 页面与静态资源公开访问（登录页本身不能被登录拦住），仅 /api/ 需要身份
            if path.startswith("/api/"):
                if path.startswith("/api/tokendance/"):
                    self.resolve()
                    if not self.session and self.role == "local" and os.environ.get("PVOM_ADMIN"):
                        return self._json({"code":401,"message":"请先登录"},401)
                    if path == "/api/tokendance/status":
                        pass
                    elif path == "/api/tokendance/auth-url" and self.role not in admin.MANAGE_ROLES:
                        return self._json({"code":403,"message":"只有管理员可授权/更换 TokenDance Key"},403)
                    elif not admin.can_write(self.role, path):
                        return self._json({"code":403,"message":"TokenDance 操作需要相应权限"},403)
                elif path == "/api/sim/online-south/session" or path.startswith("/api/sim/online-south/session/"):
                    self.resolve()
                elif path in admin.PUBLIC_GET:
                    self.resolve()
                elif not self.allowed(path): return
            if path == "/api/planner" or path.startswith("/api/planner/"):
                try:
                    with LOCK:
                        status, data = planner_service().dispatch("GET", self.path)
                except Exception as exc:
                    DB.audit("planner_error", repr(exc))
                    return self._json({"error": "planner_unavailable", "detail": str(exc)}, 503)
                return self._json(data, status)
            if path in ("/api/tokendance/status", "/api/tokendance/balance", "/api/tokendance/usage"):
                try:
                    service = tokendance_service()
                    if path.endswith("/status"): result = service.status()
                    elif path.endswith("/balance"): result = service.balance()
                    else: result = service.usage()
                    return self._json({"code":0,"data":result})
                except Exception as exc:
                    import tokendance
                    status = exc.status if isinstance(exc,tokendance.TokenDanceError) else 400
                    return self._json({"code":status,"message":str(exc),"recovery_action":getattr(exc,"recovery_action",None)},status)
            if path=="/api/auth/info":
                return self._json({"code":0,"data":admin.info(self.session,bool(ADMIN))})
            if path=="/api/auth/captcha":
                with LOCK:
                    captcha=admin.captcha_issue()
                return self._json({"code":0,"data":captcha})
            if path in admin.MANAGED_GET:
                if self.role not in admin.MANAGE_ROLES:
                    return self._json({"code":403,"message":"此操作需要管理员权限"},403)
                query={k:v[0] for k,v in parse_qs(parsed.query).items()}
                with LOCK:
                    if path=="/api/system/users": data=admin.list_users(query)
                    elif path=="/api/system/roles": data=admin.list_roles()
                    elif path=="/api/system/logs": data=admin.list_logs(query)
                    else: data=admin.configs()
                return self._json({"code":0,"data":data})
            if path=="/api/system/notices":
                with LOCK:
                    notices=admin.list_notices(self.role)
                return self._json({"code":0,"data":notices})
            if path=="/api/v1/fusion":
                with LOCK:
                    return self._json({"code":0,"data":fusion.config(DB)})
            if path=="/api/v1/context":
                with LOCK:
                    ctx=decision.context(STATE)
                return self._json({"code":0,"data":ctx})
            if path.startswith("/api/v1/plans/"):
                with LOCK:
                    plan=DB.get_meta("plan:"+path.split("/")[-1])
                if not plan:
                    return self._json({"code":404,"message":"计划不存在"},404)
                return self._json({"code":0,"data":plan})
            if path=="/api/gateway/events":
                with LOCK:
                    batch=[m for m in reversed(STATE["outbox"]) if m.get("gatewayPending")][:50]
                return self._json({"code":0,"data":batch})
            if path=="/api/instance":
                return self._json({"code":0,"data":{"product":"pv-om-demo","instance":INSTANCE,"role":self.role}})
            if path=="/api/rehearsal":
                return self._json({"code":0,"data":rehearsal.status()})
            if path=="/api/feed":
                with LOCK: feed=DB.get_meta("feed")
                return self._json({"code":0,"data":feed})
            if path.startswith("/api/photo/"):
                with LOCK: photo=DB.get_meta("photo:"+path.split("/")[-1])
                return self._json({"code":0,"data":photo})
            if path == "/api/command/environment":
                import command_center
                refresh = parse_qs(parsed.query).get("refresh") == ["1"]
                return self._json({"code":0,"data":command_center.snapshot(refresh)})
            if path == "/api/remote/ndvi":
                with LOCK:
                    data = remote_sensing_mod.load_cache()
                return self._json({"code": 0, "data": data})
            if path.startswith("/api/remote/overview.png"):
                target = remote_sensing_mod.OVERVIEW_FILE
                if not target.is_file():
                    return self._json({"code": 404, "message": "概览图未生成，请运行遥感工具"}, 404)
                self._file(target, "image/png", "no-cache")
                return
            if path == "/api/history/daily":
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                with LOCK:
                    data = history_mod.query(query.get("days", 30))
                return self._json({"code": 0, "data": data})
            if path == "/api/weather/series":
                with LOCK:
                    data = weather_mod.series()
                return self._json({"code": 0, "data": data})
            if path == "/api/air-quality":
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                # 仅显式请求该接口时才尝试联网刷新；/api/state 只读缓存/样例，不阻塞轮询
                data = air_quality_mod.latest(allow_fetch=True, force=(query.get("refresh") == "1"))
                return self._json({"code": 0, "data": data})
            if path == "/api/power-baseline":
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                # NASA POWER 月度气候态：显式请求本接口时按需联网，缓存 30 天；失败回退离线快照
                data = power_baseline_mod.latest(allow_fetch=True, force=(query.get("refresh") == "1"))
                return self._json({"code": 0, "data": data})
            if path == "/api/reference-data":
                with LOCK:
                    reference = reference_data_mod.summary()
                return self._json({"code": 0, "data": reference})
            if path == "/api/cdse/health":
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                return self._json({"code": 0, "data": cdse_mod.summary(check=(query.get("refresh") == "1"))})
            if path == "/api/cn-services":
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                refresh = query.get("refresh") == "1"
                # 未配置 Key 时不联网；仅已配置 Key 且显式 refresh=1 时尝试在线拉取
                data = cn_services_mod.summary(allow_fetch=refresh, force=refresh)
                return self._json({"code": 0, "data": data})
            if path == "/api/evidence-datasets":
                import evidence_datasets
                try:
                    return self._json({"code": 0, "data": evidence_datasets.list_sources()})
                except Exception as exc:
                    DB.audit("evidence_dataset_error", f"list: {exc!r}")
                    return self._json({"code": 500, "message": "数据集目录不可用"}, 500)
            if path == "/api/evidence-datasets/status":
                import evidence_datasets
                try:
                    data = evidence_datasets.inventory()
                    return self._json({"code": 0, "data": data})
                except Exception as exc:
                    DB.audit("evidence_dataset_error", f"status: {exc!r}")
                    return self._json({"code": 500, "message": "数据集状态读取失败"}, 500)
            if path == "/api/evidence-datasets/samples":
                import evidence_datasets
                query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
                try:
                    result = evidence_datasets.preview(
                        query.get("dataset_id", ""), limit=query.get("limit", 50),
                        split=query.get("split"))
                    return self._json({"code": 0, "data": result})
                except (ValueError, OSError) as exc:
                    return self._json({"code": 400, "message": str(exc)}, 400)
            if path == "/api/sim/online-south/session":
                try:
                    return self._json(south_simulation_service().get())
                except Exception as exc:
                    DB.audit("south_sim_error", f"GET session: {exc!r}")
                    return self._json({"error": "south_sim_unavailable", "detail": str(exc)}, 503)
            if path == "/api/state":
                with LOCK:
                    STATE["station"]["airQuality"] = air_quality_mod.summary()
                    STATE["station"]["powerBaseline"] = power_baseline_mod.summary()
                    STATE["station"]["referenceData"] = reference_data_mod.summary()
                    STATE["station"]["cnServices"] = cn_services_mod.summary()
                    STATE["station"]["cdse"] = cdse_mod.summary()
                    body=json.dumps({"code":0,"data":STATE},ensure_ascii=False).encode()
                tag='"'+hashlib.sha256(body).hexdigest()+'"'
                if self.headers.get("If-None-Match")==tag:
                    self.send_response(304)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("ETag",tag)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if path == "/api/report":
                with LOCK:
                    self._json({"code": 0, "data": report_data()})
                return
            if path.startswith("/api/"):
                # 未知接口返回 JSON 404，不能落到页面兜底
                return self._json({"code":404,"message":"接口不存在"},404)
            # ---- 静态资源：/ 为新前端（未构建时回退旧版），/legacy/ 为旧版原生前端 ----
            if path == "/sim":
                self.send_response(302)
                self.send_header("Location", "/sim/command")
                self.end_headers()
                return
            if path in SIM_MODEL_ASSETS:
                self._file(SIM_MODEL_ASSETS[path], "model/gltf-binary", "public, max-age=31536000, immutable")
                return
            if path in SIM_CONSOLE_FILES:
                # 离线三维工作台为只读公开页面（纯静态仿真视图，无接口与写操作）
                if path == "/sim/online-kubuqi-south":
                    self._online_south_console(SIM_CONSOLE_FILES[path])
                    return
                self._file(SIM_CONSOLE_FILES[path], "text/html; charset=utf-8", "no-cache")
                return
            if path == "/legacy":
                self.send_response(302)
                self.send_header("Location", "/legacy/")
                self.end_headers()
                return
            if path in ("/legacy/", "/legacy/index.html"):
                self._file(FRONTEND_DIR / "index.html", "text/html; charset=utf-8")
                return
            if path in LEGACY_FILES:
                self._file(FRONTEND_DIR / path[1:], LEGACY_FILES[path])
                return
            if path in ("/", "/index.html"):
                if (WEB_DIST / "index.html").is_file():
                    self._web_file(WEB_DIST / "index.html", "text/html; charset=utf-8")
                else:
                    self._file(FRONTEND_DIR / "index.html", "text/html; charset=utf-8")
                return
            if WEB_DIST.is_dir():
                target = web_asset(path)
                if target:
                    self._web_file(target, WEB_MIME.get(target.suffix.lower(), "application/octet-stream"))
                    return
                # history 路由：无扩展名的路径回退到入口页
                if not os.path.splitext(path)[1]:
                    self._web_file(WEB_DIST / "index.html", "text/html; charset=utf-8")
                    return
            self.send_error(404)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            return  # browser navigation cancelled an in-flight read
        except Exception as exc:
            self._json({"code": 500, "message": repr(exc)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if self.headers.get("Origin") and urlparse(self.headers["Origin"]).netloc!=self.headers.get("Host"):
                return self._json({"code":403,"message":"来源不匹配"},403)
            length = int(self.headers.get("Content-Length", "0") or 0)
            if not 0<=length<=5_000_000: raise ValueError("请求大小超限")
            raw = self.rfile.read(length) if length else b"{}"
            if path.startswith("/api/tokendance/"):
                self.resolve()
                if not admin.can_write(self.role, path):
                    return self._json({"code":403,"message":"TokenDance 操作需要相应权限"},403)
            elif path == "/api/sim/online-south/session" or path.startswith("/api/sim/online-south/session/"):
                self.resolve()
            elif path in admin.PUBLIC_POST:
                self.resolve()
            elif not self.allowed(path,True): return
            payload = json.loads(raw.decode("utf-8") or "{}")
            if not isinstance(payload,dict): raise ValueError("需要 JSON 对象")
            with LOCK:
                if path not in admin.PUBLIC_POST:
                    admin.audit("request","",{**self.identity,"method":"POST","path":path})
                if path.startswith("/api/tokendance/"):
                    import tokendance
                    service = tokendance_service()
                    try:
                        if path == "/api/tokendance/auth-url":
                            origin = self.headers.get("Origin") or ("https://" + self.headers.get("Host", ""))
                            fixed_app_url = tokendance.app_url_for_origin(origin)
                            result = service.auth_url(payload.get("key_name", "PV-OM 巡检助手"), fixed_app_url)
                        elif path == "/api/tokendance/forget":
                            result = service.forget()
                        elif path == "/api/tokendance/chat":
                            messages, context_hash, context = tokendance_messages(payload.get("kind"), payload.get("question", ""))
                            if payload.get("confirm_context") is not True:
                                return self._json({"code":0,"data":{"status":"preview","evidence_snapshot_sha256":context_hash,"context_preview":context}})
                            origin = self.headers.get("Origin") or ("https://" + self.headers.get("Host", ""))
                            app_url = tokendance.app_url_for_origin(origin)
                            if payload.get("evidence_snapshot_sha256") != context_hash:
                                return self._json({"code":409,"message":"诊断证据已变化，请重新预览确认"},409)
                            result = service.chat({"model":payload.get("model",tokendance.DEFAULT_MODEL),"messages":messages,
                                "temperature":payload.get("temperature",0.2),"stream":False,"request_id":payload.get("request_id")},
                                app_url=app_url,evidence_snapshot_sha256=context_hash,evidence_kind=context["kind"])
                            result["evidence_snapshot_sha256"] = context_hash
                            result["evidence_kind"] = context["kind"]
                            DB.audit("tokendance_chat", json.dumps({"request_id":result.get("request_id"),"kind":context["kind"],
                                "snapshot_sha256":context_hash,"status":result.get("status"),"model":result.get("model"),
                                "cost":result.get("cost"),"reference_cost":result.get("reference_cost")},ensure_ascii=False))
                        elif path == "/api/tokendance/payment/session":
                            result = service.create_payment(payload.get("request_id"),payload.get("amount"))
                            DB.audit("tokendance_payment", json.dumps({"request_id":result.get("request_id"),"status":"created","amount":payload.get("amount")}))
                        elif path == "/api/tokendance/payment/status":
                            result = service.payment_status(payload.get("payment_session_id", ""))
                            DB.audit("tokendance_payment", json.dumps({"request_id":result.get("request_id"),"status":result.get("status")}))
                        elif path == "/api/tokendance/chat/retry":
                            result = service.retry_paid(payload.get("payment_session_id", ""))
                            DB.audit("tokendance_chat", json.dumps({"request_id":result.get("request_id"),"status":"paid_retry","evidence_snapshot_sha256":result.get("evidence_snapshot_sha256"),"evidence_kind":result.get("evidence_kind"),"cost":result.get("cost"),"reference_cost":result.get("reference_cost")}))
                        elif path == "/api/tokendance/redeem":
                            result = service.redeem(payload.get("code"))
                        else:
                            return self._json({"code":404,"message":"接口不存在"},404)
                        return self._json({"code":0,"data":result})
                    except Exception as exc:
                        status = exc.status if isinstance(exc,tokendance.TokenDanceError) else 400
                        recovery = getattr(exc,"recovery_action",None)
                        DB.audit("tokendance_error", f"{path.rsplit('/',1)[-1]} failed; sensitive content redacted")
                        return self._json({"code":status,"message":str(exc),"recovery_action":recovery},status)
                if path.startswith("/api/evidence-datasets/"):
                    import evidence_datasets
                    action = path.rsplit("/", 1)[-1]
                    try:
                        if action == "prepare":
                            result = evidence_datasets.prepare_raw(
                                payload.get("dataset_id", ""),
                                source_path=payload.get("source_path"),
                                download=payload.get("download") is True,
                                accepted_license=payload.get("accepted_license"))
                            self.audit("evidence_dataset_import", f"prepared {result.get('dataset_id')} sha256_files={len(result.get('files', []))}")
                            return self._json({"code": 0, "data": result})
                        if action == "normalize":
                            result = evidence_datasets.normalize_dataset(
                                payload.get("dataset_id", ""),
                                source_path=payload.get("source_path"),
                                allow_noncommercial=payload.get("allow_noncommercial") is True,
                                accept_unverified_license=payload.get("accept_unverified_license") is True)
                            self.audit("evidence_dataset_import", f"normalized {result.get('dataset_id')} samples={result.get('sample_count')}")
                            return self._json({"code": 0, "data": result})
                        if action == "replay":
                            result = evidence_datasets.replay_samples(
                                payload.get("dataset_id", ""), split=payload.get("split", "test"))
                            self.audit("evidence_dataset_import", f"replay {result.get('dataset_id')} split={result.get('split')}")
                            return self._json({"code": 0, "data": result})
                        if action == "evaluate-pilot":
                            ids = payload.get("dataset_ids")
                            if isinstance(ids, list) and ids:
                                result = evidence_datasets.compare_datasets(ids, split=payload.get("split", "test"))
                            else:
                                result = evidence_datasets.evaluate_dataset(
                                    payload.get("dataset_id", ""), split=payload.get("split", "test"))
                            self.audit("evidence_dataset_import", f"evaluate {result.get('dataset_id')} split={result.get('split')}")
                            return self._json({"code": 0, "data": result})
                        return self._json({"code": 404, "message": "接口不存在"}, 404)
                    except (ValueError, OSError, KeyError) as exc:
                        return self._json({"code": 400, "message": str(exc)}, 400)
                    except Exception as exc:
                        DB.audit("evidence_dataset_error", repr(exc))
                        return self._json({"code": 500, "message": "数据集处理失败"}, 500)
                if path == "/api/sim/online-south/session":
                    try:
                        result = south_simulation_service().create(payload)
                        self.audit("south_sim_reset", f"session={result.get('session_id','')} strategy={result.get('strategy','')}")
                        return self._json(result)
                    except Exception as exc:
                        return self._json({"error": "south_sim_request_failed", "detail": str(exc)}, 400)
                if path.startswith("/api/sim/online-south/session/"):
                    suffix = path[len("/api/sim/online-south/session/"):].strip("/").split("/")
                    if len(suffix) != 2:
                        return self._json({"error": "route_not_found"}, 404)
                    session_id, action = suffix
                    if payload.get("session_id", session_id) != session_id:
                        return self._json({"error": "session_id mismatch"}, 409)
                    payload["session_id"] = session_id
                    try:
                        service = south_simulation_service()
                        if action in ("poll", "cancel"):
                            result = service.poll_job(payload, cancel=action == "cancel")
                            if "plan" in result:
                                self.audit("south_sim_event", f"session={session_id} revision={result['revision']}")
                            return self._json(result)
                        if action == "event":
                            # UI command name is low_battery; engine event name is energy_shortage.
                            if payload.get("type") == "low_battery":
                                payload["type"] = "energy_shortage"
                            if payload.get("background") is True and payload["type"] == "road_closure":
                                return self._json(service.start_job(payload), 202)
                            result = service.event(payload)
                            self.audit("south_sim_event", f"session={session_id} type={payload.get('type')} revision={result.get('revision')}")
                            return self._json(result)
                        if action == "coverage":
                            result = service.coverage(payload)
                            self.audit("south_sim_coverage", f"session={session_id} asset={payload.get('asset_id')} revision={result.get('revision')}")
                            return self._json(result)
                        if action == "reshoot":
                            result = service.reshoot(payload)
                            self.audit("south_sim_reshoot", f"session={session_id} asset={payload.get('asset_id')} task={payload.get('task_id')}")
                            return self._json(result)
                        return self._json({"error": "route_not_found"}, 404)
                    except ValueError as exc:
                        return self._json({"error": "south_sim_request_failed", "detail": str(exc)}, 400)
                    except Exception as exc:
                        DB.audit("south_sim_error", f"{action}: {exc!r}")
                        return self._json({"error": "south_sim_unavailable", "detail": str(exc)}, 503)
                if path == "/api/planner" or path.startswith("/api/planner/"):
                    try:
                        service = planner_service()
                    except Exception as exc:
                        DB.audit("planner_error", repr(exc))
                        return self._json({"error": "planner_unavailable", "detail": str(exc)}, 503)
                    status, data = service.dispatch("POST", path, payload)
                    if status < 400 and isinstance(data, dict):
                        clean = path.rstrip("/")
                        if clean == "/api/planner/environment" and status == 201:
                            self.audit("planner_environment", f"{data.get('environment_id','')} scenario={data.get('scenario_id','')}")
                        elif clean == "/api/planner/plan":
                            self.audit("planner_plan", f"{data.get('plan_id','')} status={data.get('plan_status','')} v{data.get('plan_version','')}")
                        elif clean == "/api/planner/replan":
                            self.audit("planner_replan", f"{data.get('plan_id','')} v{data.get('plan_version','')}")
                    return self._json(data, status)
                if path=="/api/auth/login":
                    return self._json({"code":0,"data":admin.login(payload,self.client_address[0])})
                if path=="/api/auth/logout":
                    if self.session:
                        admin.session_destroy(self.headers.get("Authorization","")[7:])
                        admin.audit("logout","退出登录",self.identity)
                    return self._json({"code":0,"data":True})
                if path=="/api/auth/password":
                    token=self.headers.get("Authorization","")[7:]
                    return self._json({"code":0,"data":admin.change_password(self.session,payload.get("oldPassword"),payload.get("newPassword"),token)})
                if path=="/api/system/users":
                    return self._json({"code":0,"data":admin.save_user(payload,self.identity)})
                if path=="/api/system/logs/clear":
                    admin.clear_logs()
                    admin.audit("log_clear","清空操作日志",self.identity)
                    return self._json({"code":0,"data":True})
                if path=="/api/system/configs":
                    return self._json({"code":0,"data":admin.save_configs(payload.get("items"),self.identity)})
                if path=="/api/system/notices":
                    return self._json({"code":0,"data":admin.save_notice(payload,self.identity)})
                if path=="/api/system/fusion":
                    result = fusion.configure(DB,payload)
                    return self._json({"code":0,"data":result})
                if path=="/api/reference-data/review":
                    if self.role not in admin.MANAGE_ROLES:
                        return self._json({"code":403,"message":"仅管理员可复核官方资料"},403)
                    result = reference_data_mod.review(
                        payload.get("kind"), payload.get("id"), payload,
                        self.identity.get("username", self.role))
                    STATE["kpi"].update(reference_data_mod.kpi_fields())
                    self.audit("reference_review", f"{payload.get('kind')}:{payload.get('id')} verified={payload.get('verified')}")
                    save_state()
                    return self._json({"code":0,"data":result})
                if path=="/api/v1/fusion/preview":
                    result = diagnose_event(payload.get("kind"),payload)
                    return self._json({"code":0,"data":result})
                if path=="/api/v1/fusion/archive":
                    kind = payload.get("kind")
                    result = diagnose_event(kind,dict(payload,enabled=fusion.config(DB)["enabled"]))
                    if result["rows"]!=payload.get("rows") or result["areas"]!=payload.get("areas"):
                        raise ValueError("证据已变化，请重新试算")
                    result["actor"] = self.identity.get("username",self.role)
                    defect = archive_diagnosis(kind,find_open_scenario_alarm(kind),result)
                    return self._json({"code":0,"data":defect})
                if path=="/api/v1/fusion/record":
                    kind = payload.get("kind")
                    if kind not in ("dust","fuse") or not STATE["scenario"].get(kind):
                        raise ValueError("请核对告警类型")
                    result = fusion.record(DB,payload,find_open_scenario_alarm(kind),
                                           self.identity.get("username",self.role),ts())
                    return self._json({"code":0,"data":result})
                if path=="/api/v1/evidence":
                    m=find(STATE["missions"],payload.get("id"))
                    proof=payload.get("reference")
                    if not m or not m.get("planId") or m["status"]!="completed" or m.get("evidence"):
                        raise ValueError("仅可验收已完成且未核验的计划任务")
                    if not isinstance(proof,str) or not 1<=len(proof.strip())<=160 or payload.get("accepted") is not True:
                        raise ValueError("请确认全区覆盖并提供证据编号")
                    coverage=payload.get("coverage")
                    if coverage is None:
                        raise ValueError("请提供合格影像覆盖面积，任务航迹不构成影像验收")
                    if coverage is not None:
                        if (not isinstance(coverage,dict) or type(coverage.get("requiredAreaM2")) not in (int,float)
                                or type(coverage.get("validAreaM2")) not in (int,float)
                                or not math.isfinite(coverage["requiredAreaM2"]) or coverage["requiredAreaM2"]<=0
                                or not math.isfinite(coverage["validAreaM2"]) or coverage["validAreaM2"]<0
                                or coverage["validAreaM2"]>coverage["requiredAreaM2"]):
                            raise ValueError("有效影像面积无效")
                        pct=100*coverage["validAreaM2"]/coverage["requiredAreaM2"]
                        if pct<99.99:
                            raise ValueError("影像未覆盖全部应检面积，请完成补拍后再验收")
                    if any(x.get("evidence",{}).get("reference")==proof.strip() for x in STATE["missions"]):
                        raise ValueError("证据编号已登记")
                    m["evidence"]=dict(reference=proof.strip(),ts=ts(),actor=self.identity.get("username",self.role))
                    if coverage is not None:
                        m["coverage"].update(validAreaM2=coverage["validAreaM2"],validCoveragePct=round(pct,2),
                                             qualityStatus="合格",missedAreaM2=0,footprints=coverage.get("footprints",[]))
                    save_state()
                    return self._json({"code":0,"data":m["evidence"]})
                if path=="/api/v1/cleaning/commit":
                    return self._json({"code":0,"data":wash_batch(payload)})
                if path=="/api/v1/cleaning/record":
                    order=find(STATE["workOrders"],payload.get("id"))
                    operations.record(order,payload,self.identity.get("username",self.role),ts())
                    if STATE["station"].get("rehearsal") and order.get("settlement"):
                        net = order["settlement"]["net"]
                        add_event(f'{order["zone"]} · {order["code"]} 五日模拟对照已登记，净收益 {net:+.2f} 元。', "order")
                    save_state()
                    return self._json({"code":0,"data":order})
                if path=="/api/v1/plans/preview":
                    return self._json({"code":0,"data":preview_plan(payload)})
                if path=="/api/v1/plans/commit":
                    try:
                        return self._json({"code":0,"data":commit_plan(payload)})
                    except PlanConflict as exc:
                        return self._json({"code":409,"message":str(exc)},409)
                if path=="/api/assets":
                    return self._json({"code":0,"data":configure_assets(payload,self.role)})
                if path=="/api/gateway/ack":
                    verify_webhook_signature(self,raw)
                    msg=find(STATE["outbox"],payload.get("id"))
                    if not msg or msg["idempotencyKey"]!=payload.get("idempotencyKey"):
                        raise ValueError("消息与事件标识不符")
                    if msg.get("gatewayPending"):
                        msg.update(gatewayPending=False,status="已送达",updatedAt=ts())
                        log=find(STATE["integrationLogs"],msg["logId"])
                        if log: log["status"]="已送达"
                        connector=find(STATE["connectors"],msg["connector"])
                        if connector: connector["lastStatus"]="待网关确认" if any(m.get("gatewayPending") and m["connector"]==msg["connector"] for m in STATE["outbox"]) else "已送达"
                        save_state()
                    return self._json({"code":0,"data":msg})
                if path in ("/api/replay","/api/webhooks/telemetry"):
                    result=pilot.diagnose(payload)
                    if path.endswith("telemetry"):
                        verify_webhook_signature(self,raw)
                        with DB.conn: DB.set_meta("feed",result)
                    return self._json({"code":0,"data":result})
                if path=="/api/photo":
                    wo=find(STATE["workOrders"],payload.get("id"))
                    if not wo: raise ValueError("原工单不存在，保留本地照片")
                    photo=payload.get("photo","")
                    if not isinstance(photo,str) or not photo.startswith("data:image/jpeg;base64,") or not base64.b64decode(photo.split(",")[1],validate=True).startswith(bytes([255,216,255])):
                        raise ValueError("需要 JPEG 照片")
                    wo["hasPhoto"]=True
                    DB.set_meta("photo:"+wo["id"],photo)
                    save_state()
                    return self._json({"code":0,"data":True})
                if path == "/api/sim/trigger":
                    data, duplicated = trigger_scenario(
                        payload.get("scenario", "fuse"),
                        payload.get("eventId", ""), payload.get("profile","sand"),
                    )
                    self.audit("trigger", f"{payload.get('scenario', 'fuse')} duplicate={duplicated}")
                    self._json({"code": 0, "data": data, "idempotent": duplicated})
                    return
                if path == "/api/sim/weather":
                    action = payload.get("action", "inject")
                    if action == "inject":
                        data = weather_mod.inject(payload.get("kind", ""), payload.get("hours", 2))
                    elif action == "clear":
                        data = weather_mod.clear()
                    else:
                        raise ValueError("未知气象操作")
                    apply_weather()
                    recalc_electrical()
                    save_state()
                    self.audit("weather_inject", f"{action} {payload.get('kind', '')}")
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/sim/reset":
                    data = reset_state()
                    self.audit("reset", "demo state")
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/rehearsal/start":
                    data = rehearsal.start()
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/rehearsal/stop":
                    data = rehearsal.stop()
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/rehearsal/restart":
                    rehearsal.stop()
                    data = rehearsal.start()
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/missions":
                    data = create_mission(payload)
                    self.audit("mission", data["id"])
                    self._json({"code": 0, "data": data})
                    return
                if path.startswith("/api/defects/") and path.endswith("/confirm"):
                    defect_id = path.split("/")[3]
                    defect = find(STATE["defects"], defect_id)
                    if not defect:
                        raise ValueError("缺陷不存在")
                    existing_wo = find(STATE["workOrders"], defect.get("workOrderId")) if defect.get("workOrderId") else None
                    if existing_wo:
                        wo = existing_wo
                    else:
                        if defect["status"]=="已分区":
                            raise ValueError("请从清洗决策处理剩余方阵")
                        defect["status"] = "已确认"
                        wo = create_work_order({"defectId": defect_id})
                    self.audit("defect_confirm", f"{defect_id} wo={wo['id']}")
                    self._json({"code": 0, "data": wo})
                    return
                if path == "/api/work-orders":
                    wo = create_work_order(payload)
                    self._json({"code": 0, "data": wo})
                    return
                if path.startswith("/api/work-orders/") and "/transition" in path:
                    parts = path.strip("/").split("/")
                    wo_id = parts[2]
                    action = payload.get("action")
                    existing=find(STATE["workOrders"],wo_id)
                    key=payload.get("requestId")
                    if existing and key and key in existing.get("processed",[]):
                        return self._json({"code":0,"data":existing})
                    if existing and payload.get("expectedStatus",existing["status"])!=existing["status"]:
                        raise ValueError("工单状态冲突，请人工复核")
                    wo = transition_work_order(
                        wo_id,
                        action,
                        payload.get("note", ""),
                        payload,
                    )
                    self.audit("work_order_transition", f"{wo_id}:{action}")
                    self._json({"code": 0, "data": wo})
                    return
                if path == "/api/integrations/sync-all":
                    data = sync_connector("all")
                    self.audit("integration_sync_all", "manual")
                    self._json({"code": 0, "data": data})
                    return
                if path.startswith("/api/integrations/outbox/") and path.endswith("/retry"):
                    message_id = path.strip("/").split("/")[3]
                    data = retry_outbox_message(message_id)
                    self._json({"code": 0, "data": data})
                    return
                if path.startswith("/api/integrations/") and path.endswith("/failure"):
                    connector_id = path.strip("/").split("/")[2]
                    data = set_connector_outage(connector_id, bool(payload.get("enabled", True)))
                    self._json({"code": 0, "data": data})
                    return
                if path.startswith("/api/integrations/") and path.endswith("/sync"):
                    connector_id = path.strip("/").split("/")[2]
                    data = sync_connector(connector_id)
                    self.audit("integration_sync", connector_id)
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/gis/geojson":
                    data = save_geojson(payload)
                    self.audit("gis_geojson_import", data.get("geoJsonName", ""))
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/webhooks/eam-callback":
                    verify_webhook_signature(self, raw)
                    data = receive_eam_callback(payload)
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/webhooks/scada-alarm":
                    verify_webhook_signature(self, raw)
                    scenario = payload.get("scenario") or payload.get("alarmType")
                    if scenario not in ("fuse", "dust"):
                        raise ValueError("未映射的告警类型")
                    if scenario=="fuse" and payload.get("deviceCode") and payload["deviceCode"]!=target_string()["deviceCode"]:
                        raise ValueError("告警设备编码与当前台账不一致")
                    event_id = payload.get("eventId", "")
                    data, duplicated = trigger_scenario(scenario, event_id)
                    integration_event(
                        "scada",
                        "重复 Webhook 已幂等忽略" if duplicated else "第三方 Webhook 告警",
                        f"已接收外部 SCADA/PMS 推送并转换为演示场景：{scenario}。"
                        + ("该事件已处理，未重复生成告警。" if duplicated else ""),
                        direction="入站",
                        external_id=event_id,
                        status="成功",
                    )
                    save_state()
                    self._json({"code": 0, "data": data, "idempotent": duplicated})
                    return
            self._json({"code": 404, "message": "接口不存在"}, 404)
        except PermissionError as exc:
            DB.audit("webhook_unauthorized", repr(exc))
            self._json({"code": 401, "message": str(exc)}, 401)
        except ValueError as exc:
            self._json({"code": 400, "message": str(exc)}, 400)
        except Exception as exc:
            DB.audit("api_error", repr(exc))
            self._json({"code": 500, "message": repr(exc)}, 500)


def find_port(host: str = "127.0.0.1", start=8000, end=8030):
    for port in range(start, end):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((host, port))
                return port
            except OSError:
                continue
    raise RuntimeError("未找到可用端口")


def main():
    global ADMIN, ROLES
    apply_weather()
    recalc_electrical()
    save_state()
    threading.Thread(target=simulation_loop, daemon=True).start()
    threading.Thread(target=weather_mod.ec_loop, daemon=True).start()
    admin.add_config_listener(weather_mod.on_config_change)
    callback_ready = start_tokendance_callback_listener()
    print("台账检查通过", STATE["assetBook"]["count"],"路",target_string()["deviceCode"],asset_book.NOTICE)
    host = os.environ.get("PVOM_HOST", "127.0.0.1")
    if host!="127.0.0.1" and not ADMIN:
        ADMIN=ROLES["admin"]=secrets.token_urlsafe(12)
        print("局域网临时账号 admin，密码",ADMIN)
    admin.sync_env_accounts(ROLES)
    port = int(os.environ.get("PVOM_TEST_PORT", "0")) if host == "127.0.0.1" else 0
    if not port:
        port = find_port(host)
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}"
    print("=" * 64)
    print("沙戈荒光伏基地 · 智能巡检闭环演示系统")
    print(f"本机地址：{url}")
    if FROZEN:
        print("TokenDance OAuth callback：", "127.0.0.1:8765 可用" if callback_ready else "8765 被占用，授权功能不可用")
    if host == "0.0.0.0":
        print("局域网模式已开启：请仅连接受信任的演示网络，并在演示后关闭服务。")
    print("按 Ctrl+C 停止服务")
    print("=" * 64)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    class DemoHTTPServer(ThreadingHTTPServer):
        # 浏览器一次页面加载会并发拉取数十个静态 chunk，默认 listen backlog=5 会直接拒绝连接
        daemon_threads = True
        allow_reuse_address = True
        request_queue_size = 128

    DemoHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
