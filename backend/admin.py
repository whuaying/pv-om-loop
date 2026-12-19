# -*- coding: utf-8 -*-
"""
平台管理适配器（零第三方依赖）：会话鉴权、用户、通知公告、参数设置与操作日志。

server.py 只负责路由接入与静态托管。用户、公告、参数存放在 meta 表的 platform:* 键里，
演示重置不会清除它们。写接口的最终权限判断在 Handler.allowed / can_write，本模块的写函数
默认已被其放行。密码使用 PBKDF2-HMAC-SHA256 加盐存储；会话令牌只保存在内存，服务重启后需重新登录。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import random
import re
import secrets
import time
from datetime import datetime

ROLE_NAMES = {"admin": "管理员", "operator": "操作员", "viewer": "只读用户", "local": "本机演示"}
MANAGE_ROLES = ("admin", "local")

# 各角色的权限标识：admin 与 local 拥有全部权限
WRITE_PERMISSIONS = (
    "mission:create", "defect:confirm", "order:transition", "integration:sync",
    "gis:import", "plans:commit", "photo:upload", "pilot:replay",
)
PERMISSIONS = {
    "admin": ["*:*:*"],
    "local": ["*:*:*"],
    "operator": list(WRITE_PERMISSIONS),
    "viewer": [],
}

# 角色权限矩阵：供“角色权限”页面展示，与 can_write 的判定保持一致
SCOPES = (
    ("overview.view", "查看总览、监测与报表", ("admin", "operator", "viewer", "local")),
    ("mission.create", "创建巡检任务与协同排程", ("admin", "operator", "local")),
    ("order.handle", "确认缺陷与流转工单", ("admin", "operator", "local")),
    ("integration.sync", "集成通道同步与消息重试", ("admin", "operator", "local")),
    ("gis.import", "导入 GIS 图层与上传现场照片", ("admin", "operator", "local")),
    ("sim.control", "异常注入、气象过程与自动巡演", ("admin", "local")),
    ("assets.edit", "修改设备台账映射", ("admin", "local")),
    ("integration.failure", "模拟集成通道故障", ("admin", "local")),
    ("system.manage", "用户、公告、参数与操作日志", ("admin", "local")),
    ("pilot.replay", "数据诊断回放与 AI 证据研判", ("admin", "operator", "local")),
)
ROLE_DESC = {
    "admin": "全部权限，包括平台账号、参数与演示数据重置。",
    "operator": "执行巡检与工单闭环，不能重置演示、修改台账或管理平台。",
    "viewer": "只读，只能查看运行状态与报表。",
    "local": "本机回环免登录的演示身份，权限等同管理员。",
}

# 可修改参数。server.py 通过 setting(key) 读取，默认值写在这里
CONFIG_SPECS = (
    {"key": "sim.inspectDuration", "name": "巡检任务时长（秒）", "value": 13, "type": "number", "group": "模拟节奏",
     "remark": "巡检 / 清洁 / 机器人任务从排队到完成的模拟时长，只影响演示速度。", "min": 3, "max": 120, "step": 1},
    {"key": "sim.verifyDuration", "name": "复飞任务时长（秒）", "value": 9, "type": "number", "group": "模拟节奏",
     "remark": "复飞验证任务的模拟时长；过短会来不及切换页面观察。", "min": 3, "max": 120, "step": 1},
    {"key": "rule.lowCurrentPercent", "name": "断路电流判据（%）", "value": 20, "type": "number", "group": "诊断判据",
     "remark": "组串电流低于同组中位数的该比例时，判为疑似断路；影响采样证据与复核结论。", "min": 5, "max": 60, "step": 1},
    {"key": "weather.source", "name": "气象数据源", "value": "sim", "type": "select", "group": "气象",
     "options": ("sim", "ec"), "optionNames": {"sim": "模拟气象站", "ec": "ECMWF IFS（EC）"},
     "remark": "EC 需服务器可访问公网接口；获取失败或数据过期时显式回退模拟预报并在页面标注。"},
    {"key": "weather.lat", "name": "站点纬度（°N）", "value": 40.656908, "type": "number", "group": "气象",
     "min": 30, "max": 50, "step": 0.001,
     "remark": "默认取 007 公开遥感估算场界中心（未测绘校准）；获得测绘坐标后在参数设置中修改，EC 按新格点重新拉取。"},
    {"key": "weather.lon", "name": "站点经度（°E）", "value": 107.677878, "type": "number", "group": "气象",
     "min": 95, "max": 125, "step": 0.001,
     "remark": "默认取 007 公开遥感估算场界中心（未测绘校准）；同时决定模拟气象的地方太阳时。"},
    {"key": "weather.coordSource", "name": "站点坐标来源说明", "value": "007 公开遥感估算场界中心（未测绘校准）", "type": "string", "group": "气象",
     "remark": "随气象序列 station.reference 返回并在页面标注；取得工程测绘坐标后同步更新。"},
    {"key": "weather.ecUrl", "name": "EC 接口地址", "value": "https://api.open-meteo.com/v1/forecast", "type": "string", "group": "气象",
     "remark": "Open-Meteo 兼容的预报接口（返回 JSON）；替换为企业网关时保持同构参数。"},
    {"key": "weather.model", "name": "ECMWF 模式", "value": "ecmwf_ifs", "type": "select", "group": "气象",
     "options": ("ecmwf_ifs", "ecmwf_ifs025"), "optionNames": {"ecmwf_ifs": "ECMWF IFS 9km", "ecmwf_ifs025": "ECMWF IFS 0.25°"},
     "remark": "均为 ECMWF 开放数据（CC BY 4.0），经 Open-Meteo 转发，逐小时分辨率。"},
    {"key": "weather.replayNow", "name": "固定回放时刻（UTC）", "value": "", "type": "string", "group": "气象",
     "remark": "如 2026-07-15T06:00Z；留空跟随真实时间。夜间路演可固定为白天时刻，EC 模式下忽略。"},
    {"key": "weather.flightWind", "name": "无人机平均风速上限（m/s）", "value": 8, "type": "number", "group": "气象判据",
     "min": 2, "max": 25, "step": 0.5,
     "remark": "超过后新建无人机与复飞任务进入气象暂缓，已有任务冻结进度，条件恢复自动继续。"},
    {"key": "weather.flightGust", "name": "无人机阵风上限（m/s）", "value": 12, "type": "number", "group": "气象判据",
     "min": 4, "max": 35, "step": 0.5, "remark": "阵风超限同样触发气象暂缓。"},
    {"key": "weather.flightRain", "name": "无人机小时降水上限（mm）", "value": 0.1, "type": "number", "group": "气象判据",
     "min": 0, "max": 10, "step": 0.1, "remark": "降水超限触发气象暂缓。"},
    {"key": "weather.flightVis", "name": "无人机能见度下限（km）", "value": 1, "type": "number", "group": "气象判据",
     "min": 0.1, "max": 30, "step": 0.1, "remark": "沙尘、雾等低能见度天气触发气象暂缓。"},
    {"key": "weather.autoDust", "name": "沙尘结束后自动注入积灰场景", "value": False, "type": "boolean", "group": "气象判据",
     "remark": "开启后，注入的沙尘过程结束时自动触发 A05/A06 积灰演示场景，形成“沙尘—积灰—清洗”无人值守路演链路。"},
)

ACTION_TITLES = {
    "request": "接口请求", "trigger": "异常注入", "reset": "演示重置", "mission": "创建任务",
    "defect_confirm": "缺陷确认", "work_order_transition": "工单流转", "integration_sync": "通道同步",
    "integration_sync_all": "全部通道检查", "gis_geojson_import": "GIS 图层导入", "asset_change": "台账变更",
    "asset_repair": "台账修复", "user": "用户管理", "config": "参数修改", "notice": "通知公告",
    "login": "登录", "logout": "退出", "password": "修改密码", "api_error": "接口异常",
    "simulation_error": "模拟线程异常", "webhook_unauthorized": "Webhook 鉴权失败",
    "weather_inject": "气象过程", "log_clear": "清空操作日志",
    "reference_review": "官方资料复核", "evidence_dataset_import": "诊断数据集导入",
    "planner_environment": "规划环境校验",
    "evidence_dataset_error": "诊断数据集处理异常",
    "planner_plan": "规划方案提交", "planner_replan": "规划方案重算", "planner_error": "规划接口异常",
}
ERROR_ACTIONS = {"api_error", "simulation_error", "webhook_unauthorized", "planner_error", "evidence_dataset_error"}

USERS_KEY = "platform:users"
NOTICES_KEY = "platform:notices"
SETTINGS_KEY = "platform:settings"
PLATFORM_PREFIX = "platform:"

# 免登录可访问的接口；MANAGED_* 仅 admin / local 可用
PUBLIC_GET = ("/api/auth/info", "/api/auth/captcha", "/api/sim/online-south/session",
              "/api/evidence-datasets")
PUBLIC_POST = ("/api/auth/login", "/api/sim/online-south/session")
MANAGED_GET = ("/api/system/users", "/api/system/roles", "/api/system/logs", "/api/system/configs")
MANAGED_POST = ("/api/system/users", "/api/system/logs/clear", "/api/system/configs")

SESSION_TTL = 12 * 3600
PBKDF2_ROUNDS = 200_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{2,20}$")
CAPTCHA_TTL = 120
MAX_FAILURES = 5
LOCK_SECONDS = 300

_DB = None
_SESSIONS = {}
_CAPTCHAS = {}
_FAILURES = {}
_SETTINGS = None
_LISTENERS = []


def add_config_listener(fn):
    """注册参数变更回调（server.py 用它通知气象模块）；回调签名 fn(changed_keys)。"""
    _LISTENERS.append(fn)


def init(db):
    """由 server.py 在创建数据库后调用。"""
    global _DB, _SETTINGS
    _DB = db
    _SETTINGS = None


def now_text():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _new_id(prefix):
    return prefix + secrets.token_hex(5)


def _load(key):
    value = _DB.get_meta(key)
    return value if isinstance(value, list) else []


def _set_meta(key, value):
    with _DB.conn:
        _DB.set_meta(key, value)


def audit(action, detail="", actor=None):
    """写操作日志。actor 为 identity() 给出的操作者信息。"""
    payload = {"detail": detail, **(actor or {})}
    _DB.audit(action, json.dumps(payload, ensure_ascii=False))


# =========================
# 密码
# =========================
def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ROUNDS)
    return "pbkdf2_sha256$%d$%s$%s" % (PBKDF2_ROUNDS, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


def verify_password(password, stored):
    try:
        _, rounds, salt, digest = stored.split("$")
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), base64.b64decode(salt), int(rounds))
        return hmac.compare_digest(candidate, base64.b64decode(digest))
    except (ValueError, TypeError, AttributeError):
        return False


def valid_password(password):
    return (isinstance(password, str) and 8 <= len(password) <= 32
            and any(c.isalpha() for c in password) and any(c.isdigit() for c in password))


# =========================
# 用户
# =========================
def users():
    return _load(USERS_KEY)


def public_user(user):
    return {k: v for k, v in user.items() if k != "password"}


def _find_user(items, user_id):
    return next((u for u in items if u["id"] == user_id), None)


def sync_env_accounts(accounts):
    """把环境变量账号同步进用户表：这些账号的密码以启动环境为准，其余账号保持不变。"""
    items = users()
    changed = False
    for username, password in accounts.items():
        if not password or username not in ("admin", "operator", "viewer"):
            continue
        found = next((u for u in items if u["username"] == username), None)
        if found is None:
            items.append({
                "id": _new_id("u-"), "username": username, "name": ROLE_NAMES[username], "role": username,
                "status": "0", "source": "env", "password": hash_password(password),
                "createdAt": now_text(), "updatedAt": now_text(), "lastLoginAt": "",
            })
            changed = True
        elif found.get("source") == "env" and not verify_password(password, found.get("password", "")):
            found.update(password=hash_password(password), role=username, updatedAt=now_text())
            changed = True
    if changed:
        _set_meta(USERS_KEY, items)
    return changed


def authenticate(username, password):
    """返回 (user, error)。连续失败会临时锁定该账号。"""
    key = (username or "").strip().lower()
    locked_until = _FAILURES.get(key, {}).get("locked_until", 0)
    if locked_until > time.monotonic():
        return None, "失败次数过多，请 %d 分钟后再试" % max(1, round((locked_until - time.monotonic()) / 60))
    user = next((u for u in users() if u["username"].lower() == key), None)
    if not user or not verify_password(password or "", user.get("password", "")):
        state = _FAILURES.setdefault(key, {"count": 0, "locked_until": 0})
        state["count"] += 1
        if state["count"] >= MAX_FAILURES:
            state["locked_until"] = time.monotonic() + LOCK_SECONDS
            state["count"] = 0
        return None, "账号或密码错误"
    if user.get("status") != "0":
        return None, "账号已停用，请联系管理员"
    _FAILURES.pop(key, None)
    return user, ""


def list_users(query):
    keyword = str(query.get("keyword", "") or "").strip().lower()
    role = str(query.get("role", "") or "")
    status = str(query.get("status", "") or "")
    rows = [public_user(u) for u in users()]
    if keyword:
        rows = [u for u in rows if keyword in u["username"].lower() or keyword in u["name"].lower()]
    if role:
        rows = [u for u in rows if u["role"] == role]
    if status in ("0", "1"):
        rows = [u for u in rows if u["status"] == status]
    rows.sort(key=lambda u: u["username"])
    return {"total": len(rows), "rows": rows}


def save_user(payload, actor):
    """action: create | update | delete | resetPassword | changeStatus"""
    action = payload.get("action")
    items = users()
    if action in ("create", "update"):
        form = payload.get("user") or {}
        username = str(form.get("username", "")).strip()
        name = str(form.get("name", "")).strip()
        role = form.get("role")
        status = "1" if str(form.get("status")) == "1" else "0"
        if not USERNAME_RE.match(username):
            raise ValueError("用户名需为 2—20 位字母、数字或下划线")
        if not name or len(name) > 30:
            raise ValueError("姓名长度需为 1—30 个字符")
        if role not in ("admin", "operator", "viewer"):
            raise ValueError("角色无效")
        if action == "create":
            if any(u["username"].lower() == username.lower() for u in items):
                raise ValueError("用户名已存在")
            if not valid_password(form.get("password")):
                raise ValueError("密码需为 8—32 位且同时包含字母和数字")
            item = {
                "id": _new_id("u-"), "username": username, "name": name, "role": role, "status": status,
                "source": "db", "password": hash_password(form["password"]),
                "createdAt": now_text(), "updatedAt": now_text(), "lastLoginAt": "",
            }
            items.append(item)
            detail = "新增用户 %s（%s）" % (username, ROLE_NAMES[role])
        else:
            item = _find_user(items, payload.get("userId"))
            if not item:
                raise ValueError("用户不存在")
            if item["username"] != username:
                raise ValueError("用户名不可修改")
            if item["source"] == "env" and role != item["role"]:
                raise ValueError("环境变量账号的角色由启动环境决定")
            if item["username"] == "admin" and (role != "admin" or status != "0"):
                raise ValueError("内置管理员必须保持管理员角色且启用")
            if item["id"] == actor.get("userId") and status == "1":
                raise ValueError("不能停用当前登录账号")
            item.update(name=name, role=role, status=status, updatedAt=now_text())
            detail = "修改用户 %s（%s）" % (username, ROLE_NAMES[role])
            if status == "1":
                session_drop_user(item["id"])
        _set_meta(USERS_KEY, items)
        audit("user", detail, actor)
        return public_user(item)

    item = _find_user(items, payload.get("userId"))
    if not item:
        raise ValueError("用户不存在")
    if action == "delete":
        if item["username"] == "admin":
            raise ValueError("不能删除内置管理员")
        if item["id"] == actor.get("userId"):
            raise ValueError("不能删除当前登录账号")
        items.remove(item)
        _set_meta(USERS_KEY, items)
        session_drop_user(item["id"])
        audit("user", "删除用户 %s" % item["username"], actor)
        return True
    if action == "resetPassword":
        if item["source"] == "env":
            raise ValueError("环境变量账号的密码以启动环境为准")
        if not valid_password(payload.get("password")):
            raise ValueError("密码需为 8—32 位且同时包含字母和数字")
        item.update(password=hash_password(payload["password"]), updatedAt=now_text())
        _set_meta(USERS_KEY, items)
        session_drop_user(item["id"])   # 管理员重置密码后，该账号已登录的会话立即失效
        audit("user", "重置 %s 的密码" % item["username"], actor)
        return True
    if action == "changeStatus":
        status = "1" if str(payload.get("status")) == "1" else "0"
        if item["username"] == "admin" and status == "1":
            raise ValueError("内置管理员必须保持启用")
        if item["id"] == actor.get("userId") and status == "1":
            raise ValueError("不能停用当前登录账号")
        item.update(status=status, updatedAt=now_text())
        _set_meta(USERS_KEY, items)
        if status == "1":
            session_drop_user(item["id"])
        audit("user", "%s用户 %s" % ("停用" if status == "1" else "启用", item["username"]), actor)
        return public_user(item)
    raise ValueError("不支持的用户操作")


# =========================
# 会话
# =========================
def session_create(user, ip):
    session_gc()
    token = secrets.token_urlsafe(32)
    _SESSIONS[token] = {
        "userId": user["id"], "username": user["username"], "name": user["name"], "role": user["role"],
        "source": user["source"], "ip": ip, "createdAt": now_text(), "lastSeen": time.monotonic(),
    }
    return token


def session_get(token):
    session = _SESSIONS.get(token)
    if not session:
        return None
    if time.monotonic() - session["lastSeen"] > SESSION_TTL:
        _SESSIONS.pop(token, None)
        return None
    if session.get("source") == "db":
        # 每次请求按库里的账号刷新角色与姓名：改角色、停用或删除后立即生效，不必等会话过期
        user = _find_user(users(), session["userId"])
        if not user or user.get("status") == "1":
            _SESSIONS.pop(token, None)
            return None
        session["role"] = user["role"]
        session["name"] = user["name"]
    session["lastSeen"] = time.monotonic()
    return session


def session_destroy(token):
    _SESSIONS.pop(token, None)


def session_drop_user(user_id, keep=None):
    """清掉该用户的全部会话；keep 传入当前令牌时保留当前会话。"""
    for token in [t for t, s in _SESSIONS.items() if s["userId"] == user_id and t != keep]:
        _SESSIONS.pop(token, None)


def session_gc():
    cutoff = time.monotonic() - SESSION_TTL
    for token in [t for t, s in _SESSIONS.items() if s["lastSeen"] < cutoff]:
        _SESSIONS.pop(token, None)


def local_identity():
    return {"userId": "local", "username": "local", "name": "本机演示", "role": "local", "source": "local",
            "ip": "", "createdAt": "", "lastSeen": 0}


def identity(session):
    """写日志用的操作者信息。"""
    return {"user": session["name"] or session["username"], "role": session["role"],
            "userId": session.get("userId", ""), "ip": session.get("ip", "")}


def basic_identity(role):
    return {"user": ROLE_NAMES.get(role, role), "role": role, "userId": "", "ip": ""}


def info(session, login_required):
    user = None
    if session:
        record = _find_user(users(), session["userId"]) if session.get("source") in ("db", "env") else None
        user = {
            "id": session.get("userId", ""), "username": session["username"], "name": session["name"],
            "role": session["role"], "roleName": ROLE_NAMES.get(session["role"], session["role"]),
            "source": session.get("source", ""), "lastLoginAt": record.get("lastLoginAt", "") if record else "",
        }
    return {
        "product": "pv-om-demo", "loginRequired": bool(login_required), "captchaEnabled": captcha_enabled(),
        "user": user, "roles": [user["role"]] if user else [],
        "permissions": PERMISSIONS.get(user["role"], []) if user else [],
    }


# =========================
# 验证码与登录
# =========================
def captcha_enabled():
    import os
    return os.environ.get("PVOM_CAPTCHA", "") == "1"


def captcha_svg(code):
    """内联 SVG 验证码：四位字符随机基线、旋转与颜色，外加干扰线和噪点。"""
    rng = random.SystemRandom()
    chars = "".join(
        '<text x="%d" y="%d" transform="rotate(%d %d %d)" fill="hsl(%d, 70%%, 36%%)" font-size="30" font-weight="700" '
        'font-family="Verdana,Arial,sans-serif">%s</text>'
        % (18 + i * 26 + rng.randint(-2, 2), 28 + rng.randint(-5, 5), rng.randint(-22, 22),
           18 + i * 26, 28, rng.randint(0, 359), ch)
        for i, ch in enumerate(code))
    lines = "".join('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="hsl(%d, 65%%, 58%%)" stroke-width="1.2"/>'
                    % (rng.randint(0, 110), rng.randint(0, 40), rng.randint(0, 110), rng.randint(0, 40), rng.randint(0, 359))
                    for _ in range(3))
    dots = "".join('<circle cx="%d" cy="%d" r="1.2" fill="hsl(%d, 60%%, 52%%)"/>'
                   % (rng.randint(0, 116), rng.randint(0, 40), rng.randint(0, 359)) for _ in range(18))
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="120" height="40" viewBox="0 0 120 40">'
            '<rect width="120" height="40" rx="4" fill="#f1f5f9"/>%s%s%s</svg>' % (lines, dots, chars))


def captcha_issue():
    alphabet = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
    code = "".join(random.SystemRandom().choice(alphabet) for _ in range(4))
    key = _new_id("c-")
    if len(_CAPTCHAS) > 200:
        for stale in [k for k, v in _CAPTCHAS.items() if v[1] < time.monotonic()]:
            _CAPTCHAS.pop(stale, None)
        _CAPTCHAS.pop(next(iter(_CAPTCHAS)))
    _CAPTCHAS[key] = (code.lower(), time.monotonic() + CAPTCHA_TTL)
    return {"uuid": key, "svg": captcha_svg(code)}


def captcha_check(key, code):
    entry = _CAPTCHAS.pop(str(key or ""), None)
    return bool(entry and entry[1] > time.monotonic() and str(code or "").strip().lower() == entry[0])


def login(payload, ip):
    username = str(payload.get("username", "")).strip()
    if captcha_enabled() and not captcha_check(payload.get("uuid"), payload.get("code")):
        audit("login", "验证码错误", {"user": username or "-", "role": "anonymous", "ip": ip})
        raise ValueError("验证码错误或已过期")
    user, error = authenticate(username, str(payload.get("password", "")))
    if error:
        audit("login", error, {"user": username or "-", "role": "anonymous", "ip": ip})
        raise ValueError(error)
    items = users()
    for item in items:
        if item["id"] == user["id"]:
            item["lastLoginAt"] = now_text()
    _set_meta(USERS_KEY, items)
    session = {
        "userId": user["id"], "username": user["username"], "name": user["name"], "role": user["role"],
        "source": user["source"], "ip": ip, "createdAt": now_text(), "lastSeen": time.monotonic(),
    }
    audit("login", "登录成功", identity(session))
    return {"token": session_create(user, ip), "user": public_user(user)}


def change_password(session, old_password, new_password, token=None):
    user = _find_user(users(), session.get("userId"))
    if not user or user.get("source") != "db":
        raise ValueError("当前账号的密码由启动环境管理，请在环境中修改后重启服务")
    if not verify_password(str(old_password or ""), user.get("password", "")):
        raise ValueError("旧密码错误")
    if not valid_password(new_password):
        raise ValueError("新密码需为 8—32 位且同时包含字母和数字")
    if old_password == new_password:
        raise ValueError("新密码不能与旧密码相同")
    items = users()
    _find_user(items, user["id"])["password"] = hash_password(new_password)
    _set_meta(USERS_KEY, items)
    audit("password", "修改本人密码", identity(session))
    # 改密后其他设备上的旧会话立即失效，当前会话保留
    session_drop_user(user["id"], keep=token)
    return True


# =========================
# 角色矩阵、操作日志
# =========================
# 所有已登录角色都可调用的自助写接口，包括退出本人的当前会话。
SELF_SERVICE_POST = ("/api/auth/logout", "/api/auth/password", "/api/v1/fusion/preview")
PILOT_REPLAY_POST = (
    "/api/evidence-datasets/prepare", "/api/evidence-datasets/normalize",
    "/api/evidence-datasets/replay", "/api/evidence-datasets/evaluate-pilot",
    "/api/tokendance/chat", "/api/tokendance/payment/session", "/api/tokendance/payment/status",
    "/api/tokendance/chat/retry",
)
MANAGE_ONLY_POST = ("/api/tokendance/auth-url", "/api/tokendance/forget", "/api/tokendance/redeem")
PILOT_DATASET_POST = ("/api/evidence-datasets/prepare", "/api/evidence-datasets/normalize",
                      "/api/evidence-datasets/replay", "/api/evidence-datasets/evaluate-pilot")


def can_write(role, path):
    """写接口的角色校验：viewer 只读；operator 不能重置演示、改台账、注入通道故障或管理平台。"""
    if path in SELF_SERVICE_POST:
        return True
    if path in PILOT_REPLAY_POST:
        return role in MANAGE_ROLES or (role == "operator" and "pilot:replay" in PERMISSIONS.get(role, []))
    if path in MANAGE_ONLY_POST:
        return role in MANAGE_ROLES
    if path in PILOT_DATASET_POST:
        return role in MANAGE_ROLES or (role == "operator" and "pilot:replay" in PERMISSIONS.get(role, []))
    if role in MANAGE_ROLES:
        return True
    if role == "viewer":
        return False
    return not (path.startswith("/api/sim/") or path == "/api/assets" or path.endswith("/failure")
                or path.startswith("/api/system/"))


def list_roles():
    counts = {}
    for user in users():
        counts[user["role"]] = counts.get(user["role"], 0) + 1
    return [{
        "key": role, "name": ROLE_NAMES[role], "desc": ROLE_DESC[role], "builtin": True,
        "users": counts.get(role, 0),
        "scopes": [{"key": key, "name": name, "allowed": role in roles} for key, name, roles in SCOPES],
    } for role in ("admin", "operator", "viewer", "local")]


def _parse_log(row):
    action = row["action"]
    detail = row["detail"] or ""
    record = {
        "id": row["id"], "ts": row["ts"], "action": action, "title": ACTION_TITLES.get(action, action),
        "user": "", "role": "", "ip": "", "method": "", "path": "", "detail": detail,
        "status": "异常" if action in ERROR_ACTIONS else "成功",
    }
    try:
        data = json.loads(detail)
    except (ValueError, TypeError):
        data = None
    if isinstance(data, dict):
        record.update(user=data.get("user", ""), role=data.get("role", ""), ip=data.get("ip", ""),
                      method=data.get("method", ""), path=data.get("path", ""), detail=data.get("detail", ""))
    elif action == "request" and " " in detail:
        # 升级前的旧行：detail 形如 "{role} {path}"
        record["role"], record["path"] = detail.split(" ", 1)
    return record


def list_logs(query):
    try:
        page = max(1, int(query.get("page") or 1))
        size = min(200, max(1, int(query.get("size") or 20)))
    except ValueError:
        raise ValueError("分页参数无效")
    role = str(query.get("role") or "").strip()
    keyword = str(query.get("keyword") or "").strip().lower()
    sql, args = "SELECT id, ts, action, detail FROM audit", []
    clauses = []
    if query.get("action"):
        clauses.append("action=?")
        args.append(query["action"])
    if query.get("beginTime"):
        clauses.append("ts>=?")
        args.append(query["beginTime"])
    if query.get("endTime"):
        clauses.append("ts<=?")
        args.append(query["endTime"])
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    rows = [_parse_log(r) for r in _DB.conn.execute(sql + " ORDER BY id DESC LIMIT 5000", args).fetchall()]
    if role:
        rows = [r for r in rows if r["role"] == role]
    if keyword:
        rows = [r for r in rows if keyword in ("%s %s %s %s" % (r["user"], r["path"], r["detail"], r["action"])).lower()]
    start = (page - 1) * size
    return {"total": len(rows), "rows": rows[start:start + size]}


def clear_logs():
    with _DB.conn:
        _DB.conn.execute("DELETE FROM audit")


# =========================
# 通知公告
# =========================
def list_notices(role):
    items = sorted(_load(NOTICES_KEY), key=lambda n: n.get("updatedAt", ""), reverse=True)
    if role in MANAGE_ROLES:
        return items
    return [n for n in items if n.get("status") == "0"]


def save_notice(payload, actor):
    action = payload.get("action")
    items = _load(NOTICES_KEY)
    if action in ("create", "update"):
        form = payload.get("notice") or {}
        title = str(form.get("title", "")).strip()
        content = str(form.get("content", "")).strip()
        kind = form.get("type")
        status = "1" if str(form.get("status")) == "1" else "0"
        if not title or len(title) > 100:
            raise ValueError("标题长度需为 1—100 个字符")
        if not content or len(content) > 2000:
            raise ValueError("内容长度需为 1—2000 个字符")
        if kind not in ("通知", "公告"):
            raise ValueError("类型需为通知或公告")
        if action == "create":
            item = {"id": _new_id("n-"), "title": title, "type": kind, "content": content, "status": status,
                    "createdBy": actor.get("user", ""), "createdAt": now_text(), "updatedAt": now_text()}
            items.append(item)
            verb = "发布"
        else:
            item = next((n for n in items if n["id"] in (payload.get("id"), form.get("id"))), None)
            if not item:
                raise ValueError("公告不存在")
            item.update(title=title, type=kind, content=content, status=status, updatedAt=now_text())
            verb = "修改"
        _set_meta(NOTICES_KEY, items)
        audit("notice", "%s%s《%s》" % (verb, item["type"], title), actor)
        return item
    if action == "delete":
        item = next((n for n in items if n["id"] == payload.get("id")), None)
        if not item:
            raise ValueError("公告不存在")
        items.remove(item)
        _set_meta(NOTICES_KEY, items)
        audit("notice", "删除%s《%s》" % (item["type"], item["title"]), actor)
        return True
    raise ValueError("不支持的公告操作")


# =========================
# 参数设置
# =========================
def configs():
    stored = _settings()
    return [dict(spec, value=stored.get(spec["key"], spec["value"])) for spec in CONFIG_SPECS]


def save_configs(items, actor):
    stored = dict(_settings())
    specs = {spec["key"]: spec for spec in CONFIG_SPECS}
    changed, changed_keys = [], []
    for item in items or []:
        spec = specs.get(item.get("key") if isinstance(item, dict) else None)
        if not spec:
            continue
        value = item.get("value")
        if spec["type"] == "number":
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError("%s 需要填写数字" % spec["name"])
            if not math.isfinite(value) or not spec["min"] <= value <= spec["max"]:
                raise ValueError("%s 需在 %s—%s 之间" % (spec["name"], spec["min"], spec["max"]))
            if spec["step"] == 1:
                value = int(round(value))
        elif spec["type"] == "select":
            value = str(value or "").strip()
            if value not in tuple(spec.get("options") or ()):
                raise ValueError("%s 的取值无效" % spec["name"])
        elif spec["type"] == "boolean":
            value = bool(value)
        else:
            value = "" if value is None else str(value).strip()
            if len(value) > 300:
                raise ValueError("%s 内容过长" % spec["name"])
        if stored.get(spec["key"], spec["value"]) != value:
            changed.append("%s=%s" % (spec["name"], value))
            changed_keys.append(spec["key"])
        stored[spec["key"]] = value
    global _SETTINGS
    _SETTINGS = stored
    _set_meta(SETTINGS_KEY, stored)
    if changed:
        audit("config", "；".join(changed), actor)
        for fn in _LISTENERS:
            try:
                fn(changed_keys)
            except Exception:
                pass
    return configs()


def _settings():
    global _SETTINGS
    if _SETTINGS is None:
        stored = _DB.get_meta(SETTINGS_KEY)
        _SETTINGS = dict(stored) if isinstance(stored, dict) else {}
    return _SETTINGS


def setting(key):
    """读取参数当前值；未修改过时返回默认值。"""
    stored = _settings()
    if key in stored:
        return stored[key]
    return next((spec["value"] for spec in CONFIG_SPECS if spec["key"] == key))
