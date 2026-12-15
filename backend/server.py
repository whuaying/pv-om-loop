# -*- coding: utf-8 -*-
"""
沙戈荒光伏智能巡检闭环演示系统 —— 零第三方依赖后端
运行：python server.py
数据：SQLite + 内置模拟引擎；不接入真实设备。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import random
import socket
import sqlite3
import threading
import time
import uuid
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("PVOM_DB", str(DATA_DIR / "demo.db")))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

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


def now() -> datetime:
    return datetime.now()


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
    ]
    mappings = [
        {"source": "strings.current/voltage", "target": "PCS/StringCurrent、StringVoltage", "protocol": "Modbus TCP / 厂家云", "frequency": "5 s"},
        {"source": "weather.irradiance", "target": "辐照仪总辐射、环境温度", "protocol": "Modbus / IEC 104", "frequency": "1 min"},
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
        "mode": "offline-schematic",
        "coordinateSystem": "演示用方阵局部坐标；真实项目转换为 CGCS2000/WGS84",
        "layers": ["地形地貌", "方阵边界", "巡检航线", "机巢/机器人", "缺陷热力", "道路与软基区", "电子围栏"],
        "navigation": {
            "distanceM": 1260,
            "etaMin": 18,
            "route": "运维一班营地 → 砂石主路 → A03 检修通道 → M-018 箱变",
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
                """
            )

    def list_json(self, table: str):
        rows = self.conn.execute(f"SELECT payload FROM {table} ORDER BY id").fetchall()
        return [json.loads(r["payload"]) for r in rows]

    def replace_json(self, table: str, items):
        self.conn.execute(f"DELETE FROM {table}")
        self.conn.executemany(
            f"INSERT INTO {table}(id, payload) VALUES(?, ?)",
            [(str(x["id"]), json.dumps(x, ensure_ascii=False)) for x in items],
        )

    def get_meta(self, key: str, default=None):
        row = self.conn.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return json.loads(row["v"]) if row else default

    def set_meta(self, key: str, value):
        with self.conn:
            self.conn.execute(
                "INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def audit(self, action: str, detail: str = ""):
        with self.conn:
            self.conn.execute(
                "INSERT INTO audit(ts, action, detail) VALUES(?,?,?)",
                (ts(), action, detail),
            )


DB = Database(DB_PATH)


# =========================
# 种子数据与模拟计算
# =========================
TARGET_ARRAY = "A03"
TARGET_STRING = "A03-S11"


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
                sid = f"{code}-S{j+1:02d}"
                base = round(8.05 + RNG.random() * 0.45, 2)
                strings.append(
                    {
                        "id": sid,
                        "arrayId": code,
                        "code": f"S{j+1:02d}",
                        "mppt": f"MPPT{(j // 4) + 1:02d}",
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
        "carbonReductionT": 11200,
    }

    return {
        "station": {
            "id": "DEMO-PV-BASE",
            "name": "某沙戈荒光伏基地（演示）",
            "baseName": "沙戈荒风光储一体化智能运维示范基地",
            "location": "中国西北·沙戈荒地区",
            "weather": {
                "irradiance": 842,
                "temperature": 45.8,
                "windSpeed": 3.2,
                "condition": "晴 / 沙尘过后",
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
            if rows:
                if key == "station":
                    state[key] = rows[0]
                else:
                    state[key] = rows
        state["scenario"] = DB.get_meta("scenario", state["scenario"])
        state["scenarioEvents"] = DB.get_meta("scenarioEvents", state.get("scenarioEvents", {}))
        state["kpi"] = DB.get_meta("kpi", state["kpi"])
        state["events"] = DB.get_meta("events", state["events"])
    integration_seed = seed_integrations()
    for key in ("connectors", "mappings", "integrationLogs", "outbox", "gis"):
        meta_key = "integrationLogs" if key == "integrationLogs" else key
        default_key = "logs" if key == "integrationLogs" else key
        state[key] = DB.get_meta(meta_key, integration_seed[default_key])
    return state


STATE = load_state()


def save_state():
    with LOCK:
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
        DB.set_meta("integrationLogs", STATE.get("integrationLogs", [])[-200:])
        DB.set_meta("outbox", STATE.get("outbox", [])[-100:])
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
        "idempotencyKey": external_id or f"{connector_id}:{action}:{ts()}",
    }
    STATE.setdefault("integrationLogs", []).insert(0, log)
    STATE["integrationLogs"] = STATE["integrationLogs"][-200:]

    if direction != "入站" and status not in ("待接入", "未配置"):
        message = {
            "id": uid("OUT"),
            "logId": log["id"],
            "ts": ts(),
            "connector": connector_id,
            "action": action,
            "summary": summary,
            "externalId": external_id,
            "idempotencyKey": log["idempotencyKey"],
            "attempts": 1,
            "status": "待重试" if simulated_failure else "已送达",
            "updatedAt": ts(),
        }
        STATE.setdefault("outbox", []).insert(0, message)
        STATE["outbox"] = STATE["outbox"][-100:]
    return log


def sync_connector(connector_id: str):
    if connector_id == "all":
        results = []
        for c in STATE.get("connectors", []):
            status = "未配置" if c["id"] == "robot" else "成功"
            results.append(integration_event(
                c["id"],
                "连通性检查",
                "适配器配置与鉴权信息检查完成（模拟）。" if status == "成功" else "现场 RCS 地址/凭据未配置，保留待接入状态。",
                direction="双向",
                status=status,
            ))
        add_event("集成中心执行全部通道连通性检查。", "integration")
        save_state()
        return results
    connector = find(STATE.get("connectors", []), connector_id)
    if not connector:
        raise ValueError("集成通道不存在")
    status = "未配置" if connector_id == "robot" else "成功"
    log = integration_event(
        connector_id,
        "手动同步",
        "手动触发元数据/最新业务状态同步（模拟）。" if status == "成功" else "该通道尚未配置真实 endpoint 或凭据。",
        direction="双向",
        status=status,
    )
    add_event(f"手动同步集成通道：{connector['name']}。", "integration")
    save_state()
    return log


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
        external_id=message.get("externalId", ""),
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


def target_string():
    return find(STATE["strings"], TARGET_STRING)


def same_mppt_strings(s: dict):
    return [
        x
        for x in STATE["strings"]
        if x["arrayId"] == s["arrayId"] and x["mppt"] == s["mppt"]
    ]


def recalc_electrical():
    w = STATE["station"]["weather"]
    g_factor = clamp(w["irradiance"] / 850.0, 0.25, 1.15)
    dust_arrays = {"A05", "A06"} if STATE["scenario"]["dust"] else set()
    for s in STATE["strings"]:
        base = s["baseCurrent"] * g_factor
        if STATE["scenario"]["fuse"] and s["id"] == TARGET_STRING:
            s["current"] = round(0.28 + RNG.random() * 0.18, 2)
            s["voltage"] = round(604 + RNG.random() * 8, 1)
            s["status"] = "fault"
            s["temperature"] = round(58 + RNG.random() * 5, 1)
        elif s["arrayId"] in dust_arrays:
            s["current"] = round(base * (0.66 + RNG.random() * 0.05), 2)
            s["voltage"] = round(608 + RNG.random() * 10, 1)
            s["status"] = "warning"
            s["temperature"] = round(51 + RNG.random() * 4, 1)
        else:
            noise = 1 + (RNG.random() - 0.5) * 0.025
            s["current"] = round(base * noise, 2)
            s["voltage"] = round(612 + RNG.random() * 14, 1)
            s["status"] = "normal"
            s["temperature"] = round(43 + RNG.random() * 5, 1)
        s["power"] = round(s["current"] * s["voltage"] / 1000, 2)

    # 方阵状态
    for a in STATE["arrays"]:
        ss = [x for x in STATE["strings"] if x["arrayId"] == a["id"]]
        if any(x["status"] == "fault" for x in ss):
            a["status"] = "fault"
        elif any(x["status"] == "warning" for x in ss):
            a["status"] = "warning"
        else:
            a["status"] = "normal"

    # KPI 动态估算
    loss = 0.0
    if STATE["scenario"]["fuse"]:
        loss += 23.6
    if STATE["scenario"]["dust"]:
        loss += 178.0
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


def trigger_scenario(kind: str, event_id: str = ""):
    with LOCK:
        if kind not in ("fuse", "dust"):
            raise ValueError("未知场景")

        if event_id:
            duplicated_event = next(
                (a for a in STATE["alarms"] if a.get("externalEventId") == event_id),
                None,
            )
            if duplicated_event:
                STATE["lastTrigger"] = {"idempotent": True, "alarmId": duplicated_event["id"]}
                return STATE, True

        existing = find_open_scenario_alarm(kind)
        if existing:
            STATE["lastTrigger"] = {"idempotent": True, "alarmId": existing["id"]}
            return STATE, True

        if kind == "fuse":
            STATE["scenario"]["fuse"] = True
            STATE["scenario"]["active"] = "fuse"
            alarm = {
                "id": uid("ALM"),
                "ts": ts(),
                "level": "紧急",
                "source": "组串电流诊断",
                "scenario": "fuse",
                "externalEventId": event_id,
                "title": "A03-S11 组串电流异常偏低，疑似熔断器熔断/连接器断路",
                "location": "A03 / INV-07 / MPPT02 / S11",
                "status": "活动",
                "detail": "同 MPPT 组串电流中位数约 8.1A，异常组串低于中位数 95%，持续多个采样周期。",
            }
            STATE["alarms"].insert(0, alarm)
            STATE.setdefault("scenarioEvents", {})["fuse"] = alarm["id"]
            add_event("注入故障：A03-S11 组串电流异常，等待无人机复核。", "alarm")
            integration_event("scada", "电气告警接入", "IEC 104/Modbus 模拟收到组串电流越限告警。", direction="入站", external_id=alarm["id"])
            integration_event("pms", "KKS 台账匹配", "A03 / INV-07 / MPPT02 / S11 已匹配设备编码 PVB-A03-INV07-MPPT02-S11。", external_id="PVB-A03-INV07-MPPT02-S11")
        else:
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
            STATE["alarms"].insert(0, alarm)
            STATE.setdefault("scenarioEvents", {})["dust"] = alarm["id"]
            add_event("注入场景：A05/A06 大面积积灰，等待无人机普查。", "alarm")
            integration_event("scada", "PR/气象数据接入", "模拟收到辐照、组串电流和 PR 异常下降信号。", direction="入站", external_id=alarm["id"])
            integration_event("gis", "积灰区域上图", "A05、A06 方阵积灰热力区已同步至 GIS 图层。", external_id="GIS-DUST-A05-A06")

        recalc_electrical()
        save_state()
        STATE["lastTrigger"] = {"idempotent": False, "alarmId": alarm["id"]}
        return STATE, False


def reset_state():
    global STATE
    with LOCK:
        if DB_PATH.exists():
            DB.conn.close()
            DB_PATH.unlink()
        DB.__init__(DB_PATH)  # type: ignore
        STATE = seed_state()
        integration_seed = seed_integrations()
        STATE["connectors"] = integration_seed["connectors"]
        STATE["mappings"] = integration_seed["mappings"]
        STATE["integrationLogs"] = integration_seed["logs"]
        STATE["outbox"] = integration_seed["outbox"]
        STATE["gis"] = integration_seed["gis"]
        recalc_electrical()
        save_state()
        add_event("系统已重置为初始演示状态。")
        save_state()
        return STATE


def infer_mission_scenario(payload: dict, target: str):
    explicit = payload.get("scenario")
    if explicit in ("fuse", "dust"):
        return explicit
    text = f"{target} {payload.get('workOrderId', '')} {payload.get('title', '')}".upper()
    if "A05" in text or "A06" in text or "DUST" in text or "积灰" in text:
        return "dust"
    if "A03" in text or "S11" in text or "FUSE" in text or "熔断" in text:
        return "fuse"
    active = [k for k in ("fuse", "dust") if STATE["scenario"].get(k)]
    return active[0] if len(active) == 1 else None


def create_mission(payload: dict):
    mtype = payload.get("type", "inspect")
    target = payload.get("target", TARGET_ARRAY)
    work_order_id = payload.get("workOrderId")
    duration = 9 if mtype == "verify" else 13
    mission = {
        "id": uid("MSN"),
        "ts": ts(),
        "type": mtype,
        "target": target,
        "scenario": infer_mission_scenario(payload, target) if mtype != "verify" else None,
        "simulateResult": payload.get("verifyOutcome", "pass"),
        "drone": payload.get("drone", "2号机巢 / 自动巡检无人机"),
        "status": "排队中",
        "progress": 0,
        "duration": duration,
        "result": "",
        "workOrderId": work_order_id,
    }
    STATE["missions"].insert(0, mission)
    add_event(f"创建任务：{mission['id']}，目标 {target}。", "mission")
    integration_event(
        "drone-cloud",
        "机巢任务下发",
        f"{mission['drone']} 已创建{ '复飞验证' if mtype == 'verify' else '巡检'}任务，目标 {target}。",
        external_id=mission["id"],
    )
    save_state()
    return mission


def create_defect_from_mission(mission: dict):
    if mission["type"] == "verify":
        wo_id = mission.get("workOrderId")
        wo = find(STATE["workOrders"], wo_id) if wo_id else None
        if wo:
            external_eam = (wo.get("externalIds") or {}).get("eam", "")
            if mission.get("simulateResult") == "fail":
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
    if scenario not in ("fuse", "dust"):
        if STATE["scenario"]["fuse"] and not STATE["scenario"]["dust"]:
            scenario = "fuse"
        elif STATE["scenario"]["dust"] and not STATE["scenario"]["fuse"]:
            scenario = "dust"
        elif STATE["scenario"]["fuse"]:
            scenario = "fuse"

    if scenario == "fuse":
        if any(d.get("stringId") == TARGET_STRING and d["status"] != "已关闭" for d in STATE["defects"]):
            return
        s = target_string()
        defect = {
            "id": uid("DEF"),
            "ts": ts(),
            "type": "组串断路/熔断器故障",
            "confidence": 96.8,
            "arrayId": TARGET_ARRAY,
            "stringId": TARGET_STRING,
            "location": "A03 / INV-07 / MPPT02 / S11 / M-018",
            "status": "待确认",
            "sourceMissionId": mission["id"],
            "summary": "红外局部高温、可见光连接器异常，结合电流近零与 IV 曲线低电流台阶，疑似熔断器熔断或 MC4 接触失效。",
            "recommendation": "断电验电后检查 MPPT02 对应熔断器、MC4 连接器和线缆绝缘，更换损坏器件并复测。",
            "lossKwhPerDay": 23.6,
            "thermalKind": "fuse",
            "ivCurve": iv_curve("fault"),
            "workOrderId": None,
        }
        STATE["defects"].insert(0, defect)
        for a in STATE["alarms"]:
            if a["status"] == "活动" and TARGET_STRING in a.get("title", ""):
                a["status"] = "处理中"
        add_event("无人机复核完成，AI 生成组串断路缺陷与定位结果。", "defect")
        integration_event("pms", "AI 缺陷归档", "缺陷类型、置信度、IV 曲线和影像附件已映射至 PMS 缺陷记录。", external_id=f"PMS-{defect['id']}")
        integration_event("gis", "缺陷坐标上图", "A03-S11 缺陷点、巡检轨迹和导航终点已发布到 GIS 数字孪生。", external_id=f"GIS-{defect['id']}")
    elif scenario == "dust":
        if any(d.get("type") == "大面积积灰" and d["status"] != "已关闭" for d in STATE["defects"]):
            return
        defect = {
            "id": uid("DEF"),
            "ts": ts(),
            "type": "大面积积灰/遮挡",
            "confidence": 93.2,
            "arrayId": "A05-A06",
            "stringId": "A05/A06",
            "location": "A05、A06 方阵组件表面",
            "status": "待确认",
            "sourceMissionId": mission["id"],
            "summary": "可见光识别组件表面沙尘覆盖，红外温差与 PR 下降一致，建议干式清扫并复查。",
            "recommendation": "安排干式清扫机器人/清洁班组按方阵清扫，优先处理损失高的组串，清扫后复飞对比。",
            "lossKwhPerDay": 178.0,
            "thermalKind": "dust",
            "ivCurve": iv_curve("dust"),
            "workOrderId": None,
        }
        STATE["defects"].insert(0, defect)
        for a in STATE["alarms"]:
            if a["status"] == "活动" and "积灰" in a.get("title", ""):
                a["status"] = "处理中"
        add_event("无人机普查完成，生成积灰清洁建议。", "defect")
        integration_event("pms", "清洁缺陷归档", "积灰范围、损失电量和清洁建议已同步至生产管理系统。", external_id=f"PMS-{defect['id']}")
        integration_event("robot", "清洁装备调度建议", "已生成 A05/A06 清洁任务建议；真实 RCS 通道待现场配置。", status="待接入", external_id=f"CLEAN-{defect['id']}")
    else:
        mission["result"] = "巡检完成，未发现新增紧急缺陷。"
    save_state()


def advance_missions():
    changed = False
    for m in STATE["missions"]:
        if m["status"] in ("排队中", "飞行中", "执行中"):
            m["status"] = "飞行中" if m["type"] != "robot" else "执行中"
            m["progress"] = min(100, m["progress"] + 100 / max(1, m["duration"]))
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
                    m["result"] = "巡检完成，已回传可见光/红外影像并完成 AI 分析。"
                create_defect_from_mission(m)
                add_event(f"任务 {m['id']} 完成：{m['result']}", "mission")
                changed = True
    if changed:
        save_state()


def create_work_order(payload: dict):
    defect_id = payload.get("defectId")
    defect = find(STATE["defects"], defect_id) if defect_id else None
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
        "defectId": defect["id"] if defect else None,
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
    STATE["workOrders"].insert(0, wo)
    if defect:
        defect["status"] = "已转工单"
        defect["workOrderId"] = wo["id"]
    add_event(f"生成工单 {wo['code']}：{wo['title']}", "order")
    integration_event("eam", "工单创建", f"工单主数据、位置、优先级、缺陷附件和处理建议已同步至 EAM。", external_id=wo["externalIds"]["eam"])
    integration_event("message", "待派单提醒", f"已向值班长推送 {wo['code']} 待派单提醒（模拟）。", external_id=f"MSG-{wo['id']}")
    save_state()
    return wo


def transition_work_order(wo_id: str, action: str, note: str = "", options: dict | None = None):
    wo = find(STATE["workOrders"], wo_id)
    if not wo:
        raise ValueError("工单不存在")
    options = options or {}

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

    if assignee:
        wo["assignee"] = assignee
    if action == "dispatch":
        is_clean_dispatch = "积灰" in wo["title"] or "清洁" in wo["title"]
        wo["spareParts"] = (
            ["干式清扫刷", "清洁机器人耗材包", "安全绳/测温仪"]
            if is_clean_dispatch
            else ["光伏熔断器 15A ×2", "MC4 连接器 ×1套", "绝缘胶带", "测温枪"]
        )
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
        is_clean = "积灰" in wo["title"] or "清洁" in wo["title"]
        verify_outcome = options.get("verifyOutcome", "pass")
        recovery_metrics = None
        if is_clean:
            recovery_metrics = {
                "method": "机器人+人工补扫",
                "normalizedCurrentBefore": 0.68,
                "normalizedCurrentAfter": 0.97 if verify_outcome == "pass" else 0.79,
                "prBefore": 61.4,
                "prAfter": 81.9 if verify_outcome == "pass" else 68.6,
                "recoveredKwhPerDay": wo.get("lossKwhPerDay", 178.0) if verify_outcome == "pass" else 0,
            }
            wo["cleaningEffect"] = recovery_metrics
        else:
            recovery_metrics = {
                "method": "更换熔断器/修复连接器",
                "currentBefore": 0.3,
                "currentAfter": 8.1 if verify_outcome == "pass" else 2.4,
                "temperatureBefore": 61.2,
                "temperatureAfter": 45.6 if verify_outcome == "pass" else 56.8,
                "recoveredKwhPerDay": wo.get("lossKwhPerDay", 23.6) if verify_outcome == "pass" else 0,
            }
        wo["recoveryMetrics"] = recovery_metrics
        wo["result"] = {
            "type": "cleaning" if is_clean else "fuse-replacement",
            "note": note or ("已更换熔断器并复测连接器，等待复飞确认。" if not is_clean else "已完成干式清扫，等待复飞对比清洁效果。"),
            "photo": "after",
            "metrics": recovery_metrics,
        }
        # 只有复飞预期通过时才恢复电气模拟；失败分支保留异常并由复飞任务退回返工。
        if verify_outcome == "pass":
            if is_clean:
                STATE["scenario"]["dust"] = False
                if "dust" not in STATE["scenario"].get("recovered", []):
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
            }
        )
        wo["events"].append({"ts": ts(), "action": "发起复飞验证", "note": f"{mission['id']} / 模拟结果={verify_outcome}"})
        integration_event("eam", "处理完成回写", f"现场处理结果、处理后照片和复飞申请已同步至工单 {wo['code']}。", external_id=external_eam)

    if action == "close":
        wo["closedAt"] = ts()
        defect = find(STATE["defects"], wo.get("defectId")) if wo.get("defectId") else None
        if defect:
            defect["status"] = "已关闭"
        for a in STATE["alarms"]:
            if a["status"] in ("活动", "处理中") and (
                wo.get("stringId") and wo["stringId"] in a.get("title", "")
                or ("积灰" in wo["title"] and "积灰" in a.get("title", ""))
            ):
                a["status"] = "已关闭"
        recovered = float(wo.get("lossKwhPerDay") or 0)
        STATE["kpi"]["recoveredKwh"] = round(STATE["kpi"].get("recoveredKwh", 0) + recovered, 1)
        add_event(f"工单 {wo['code']} 关闭，估算日恢复电量 {recovered} kWh。", "order")
        integration_event("pms", "缺陷验收关闭", f"{wo['code']} 已通过复飞验收，缺陷档案、检修记录和电量恢复结果归档。", external_id=(wo.get("externalIds") or {}).get("pms", ""))
        integration_event("message", "关闭通知", f"工单 {wo['code']} 已关闭，估算日恢复电量 {recovered} kWh。", external_id=f"CLOSE-{wo['id']}")

    recalc_electrical()
    save_state()
    return wo


def report_data():
    closed = [w for w in STATE["workOrders"] if w["status"] == "已关闭"]
    return {
        "generatedAt": ts(),
        "kpi": STATE["kpi"],
        "defectCount": len(STATE["defects"]),
        "workOrderCount": len(STATE["workOrders"]),
        "closedCount": len(closed),
        "missions": STATE["missions"],
        "workOrders": STATE["workOrders"],
        "defects": STATE["defects"],
        "connectors": STATE.get("connectors", []),
        "integrationLogs": STATE.get("integrationLogs", []),
        "conclusion": "演示闭环覆盖 SCADA 触发、GIS 定位、空中复核、AI诊断、EAM工单、移动处置、复飞验证和电量恢复。",
    }


def simulation_loop():
    tick = 0
    while True:
        time.sleep(1)
        try:
            with LOCK:
                tick += 1
                w = STATE["station"]["weather"]
                w["irradiance"] = round(clamp(w["irradiance"] + RNG.uniform(-2, 2), 815, 865), 1)
                w["temperature"] = round(clamp(w["temperature"] + RNG.uniform(-0.08, 0.08), 43, 49), 1)
                w["windSpeed"] = round(clamp(w["windSpeed"] + RNG.uniform(-0.08, 0.08), 1.8, 5.5), 1)
                w["ts"] = ts()
                if tick % 3 == 0:
                    recalc_electrical()
                    # 简化发电量累计：120MW × 辐照系数 × 3秒
                    STATE["kpi"]["todayGenerationMwh"] += 120 * (w["irradiance"] / 1000) * (3 / 3600)
                advance_missions()
                if tick % 15 == 0:
                    save_state()
        except Exception as exc:  # 演示服务不能因模拟线程异常退出
            DB.audit("simulation_error", repr(exc))


threading.Thread(target=simulation_loop, daemon=True).start()


# =========================
# HTTP 服务
# =========================
class Handler(BaseHTTPRequestHandler):
    server_version = "PVOMDemo/1.0"

    def log_message(self, fmt, *args):
        return

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path: Path, content_type: str):
        if not path.exists() or not path.is_file():
            self.send_error(404)
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path == "/api/state":
                with LOCK:
                    self._json({"code": 0, "data": STATE})
                return
            if path == "/api/report":
                with LOCK:
                    self._json({"code": 0, "data": report_data()})
                return
            if path in ("/", "/index.html"):
                self._file(FRONTEND_DIR / "index.html", "text/html; charset=utf-8")
                return
            if path == "/app.js":
                self._file(FRONTEND_DIR / "app.js", "application/javascript; charset=utf-8")
                return
            if path == "/styles.css":
                self._file(FRONTEND_DIR / "styles.css", "text/css; charset=utf-8")
                return
            self.send_error(404)
        except Exception as exc:
            self._json({"code": 500, "message": repr(exc)}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8") or "{}")
            with LOCK:
                if path == "/api/sim/trigger":
                    data, duplicated = trigger_scenario(
                        payload.get("scenario", "fuse"),
                        payload.get("eventId", ""),
                    )
                    DB.audit("trigger", f"{payload.get('scenario', 'fuse')} duplicate={duplicated}")
                    self._json({"code": 0, "data": data, "idempotent": duplicated})
                    return
                if path == "/api/sim/reset":
                    data = reset_state()
                    DB.audit("reset", "demo state")
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/missions":
                    data = create_mission(payload)
                    DB.audit("mission", data["id"])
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
                        defect["status"] = "已确认"
                        wo = create_work_order({"defectId": defect_id})
                    DB.audit("defect_confirm", f"{defect_id} wo={wo['id']}")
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
                    wo = transition_work_order(
                        wo_id,
                        action,
                        payload.get("note", ""),
                        payload,
                    )
                    DB.audit("work_order_transition", f"{wo_id}:{action}")
                    self._json({"code": 0, "data": wo})
                    return
                if path == "/api/integrations/sync-all":
                    data = sync_connector("all")
                    DB.audit("integration_sync_all", "manual")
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
                    DB.audit("integration_sync", connector_id)
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/gis/geojson":
                    data = save_geojson(payload)
                    DB.audit("gis_geojson_import", data.get("geoJsonName", ""))
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/webhooks/eam-callback":
                    verify_webhook_signature(self, raw)
                    data = receive_eam_callback(payload)
                    self._json({"code": 0, "data": data})
                    return
                if path == "/api/webhooks/scada-alarm":
                    verify_webhook_signature(self, raw)
                    scenario = payload.get("scenario") or payload.get("alarmType") or "fuse"
                    if scenario not in ("fuse", "dust"):
                        scenario = "fuse"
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


if __name__ == "__main__":
    recalc_electrical()
    save_state()
    host = os.environ.get("PVOM_HOST", "127.0.0.1")
    port = find_port(host)
    display_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    url = f"http://{display_host}:{port}"
    print("=" * 64)
    print("沙戈荒光伏基地 · 智能巡检闭环演示系统")
    print(f"本机地址：{url}")
    if host == "0.0.0.0":
        print("局域网模式已开启：请仅连接受信任的演示网络，并在演示后关闭服务。")
    print("按 Ctrl+C 停止服务")
    print("=" * 64)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    ThreadingHTTPServer((host, port), Handler).serve_forever()
