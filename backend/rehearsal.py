# -*- coding: utf-8 -*-
"""一键闭环演练会话。

在主站同一进程内为「光伏电站值班长的五分钟应急处置」创建：
- 独立演练数据库（runs/loop-*.db），不改动原演示库与已有记录；
- 固定从 2026-12-16 11:00（北京时间）起步的虚拟时钟；
- 早班已闭环一单 + 午班两起新告警的预设现场；
- 演练期间的大风暂缓、原航线续飞与模拟组串回传钩子。

停止演练时恢复原数据库、原状态与真实时钟，原有功能不受影响。
"""
from __future__ import annotations

import copy
import os
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
_LOCK = threading.RLock()
_STATE = {
    "active": False,
    "run": "",
    "path": "",
    "clock": None,
    "start": None,
    "injected": False,
    "saved": None,
}
_ENV_KEYS = ("PVOM_AQ_MODE", "PVOM_POWER_MODE", "PVOM_CN_MODE")


def _now_local():
    clock = _STATE["clock"]
    if clock is None:
        return None
    start = _STATE["start"]
    return clock if start is None else clock + timedelta(seconds=time.monotonic() - start)


def clock_local():
    """返回虚拟北京时间（naive）或 None。"""
    with _LOCK:
        if not _STATE["active"]:
            return None
        return _now_local()


def clock_utc():
    """返回虚拟 aware UTC。"""
    local = clock_local() or _now_local()
    return local.replace(tzinfo=TZ).astimezone(timezone.utc)


def active():
    return bool(_STATE["active"])


def status():
    with _LOCK:
        on = bool(_STATE["active"])
        cur = _now_local() if on else None
        return {
            "active": on,
            "run": _STATE["run"] if on else "",
            "clock": cur.strftime("%Y-%m-%d %H:%M:%S") if cur else "",
            "injected": bool(_STATE["injected"]) if on else False,
            "demoDate": "2026-12-16 午班",
            "boundary": "闭环演练 · 独立演练库 · 虚拟时钟 · 模拟气象与回执",
        }


def _advance(seconds):
    _STATE["clock"] = _STATE["clock"] + timedelta(seconds=seconds)


def _refresh(s):
    s.apply_weather()
    s.recalc_electrical()
    s.weather_mod._publish()


def _prepare(s):
    """准备午班开局：早班已闭环一单，午班仅保留 A03 断路与 A05/A06 积灰两起新事件。"""
    _refresh(s)
    s.trigger_scenario("fuse")
    _advance(60)
    s.create_mission({"type": "inspect", "target": "A03"})
    for _ in range(18):
        _advance(8)
        s.advance_missions()
    defect = next((d for d in s.STATE["defects"] if d.get("arrayId") == "A03"), s.STATE["defects"][0])
    defect["status"] = "已确认"
    wo = s.create_work_order({"defectId": defect["id"]})
    for action in ("dispatch", "accept", "arrive", "process", "complete"):
        _advance(180)
        s.transition_work_order(wo["id"], action, "模拟前序班次 · " + action)
    for _ in range(18):
        _advance(8)
        s.advance_missions()
    if not wo.get("verifyPassed"):
        raise RuntimeError("闭环演练准备失败：前序复飞未通过")
    s.transition_work_order(wo["id"], "close", "模拟前序班次 · 复核通过")
    _STATE["clock"] = datetime(2026, 12, 16, 12, 57)
    trail = {"todayGenerationMwh": [], "estimatedLossKwh": []}
    for i in range(60):
        if i == 18:
            s.trigger_scenario("fuse")
        if i == 37:
            s.trigger_scenario("dust")
        if i == 0:
            _refresh(s)
        else:
            s.recalc_electrical()
        for key in trail:
            trail[key].append(s.STATE["kpi"][key])
        _advance(3)
    s.STATE["station"]["rehearsalTrail"] = trail
    _refresh(s)
    s.add_event("独立演练 · 12月16日午班，早班已有一单复核关闭。当前为两起新事件。", "system")
    s.save_state()


def _restore(s, saved):
    """恢复演练前的数据库、模块引用、气象状态、随机种子与环境变量。"""
    s.weather_mod.set_clock_override(None)
    s.history_mod.set_clock_override(None)
    try:
        if s.DB is not saved["db"]:
            s.DB.conn.close()
    except Exception:
        pass
    s.DB = saved["db"]
    s.DB_PATH = saved["db_path"]
    s.admin.init(saved["db"])
    s.admin.sync_env_accounts(s.ROLES)
    s.history_mod.init(saved["db"])
    s.reference_data_mod.init(saved["db"])
    s.PLANNER = saved["planner"]
    s.STATE = saved["state"]
    s.weather_mod.STATE = saved["weather_state"]
    s.RNG.setstate(saved["rng"])
    s.PREVIEWS.clear()
    s.PREVIEWS.update(saved["previews"])
    for key, value in saved["env"].items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        s.weather_mod._publish()
    except Exception:
        pass


def start():
    """开启一场新的闭环演练，返回会话状态。"""
    import server as s

    with _LOCK:
        if _STATE["active"]:
            return status()
        run = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8]
        path = s.BASE_DIR / "runs" / ("loop-" + run + ".db")
        path.parent.mkdir(parents=True, exist_ok=True)
        env_backup = {k: os.environ.get(k) for k in _ENV_KEYS}
        os.environ.update(PVOM_AQ_MODE="sample", PVOM_POWER_MODE="sample", PVOM_CN_MODE="sample")
        with s.LOCK:
            saved = {
                "db": s.DB,
                "db_path": s.DB_PATH,
                "state": s.STATE,
                "weather_state": copy.deepcopy(s.weather_mod.STATE),
                "env": env_backup,
                "planner": s.PLANNER,
                "previews": dict(s.PREVIEWS),
                "rng": s.RNG.getstate(),
            }
            _STATE.update({
                "active": True,
                "run": run,
                "path": str(path),
                "clock": datetime(2026, 12, 16, 11, 0),
                "start": None,
                "injected": False,
                "saved": saved,
            })
            try:
                s.RNG.seed(20261215)
                new_db = s.Database(path)
                s.DB = new_db
                s.DB_PATH = path
                s.admin.init(new_db)
                s.admin.sync_env_accounts(s.ROLES)
                s.reference_data_mod.init(new_db)
                s.history_mod.set_clock_override(clock_utc)
                s.history_mod.init(new_db)
                s.weather_mod.set_clock_override(clock_utc)
                s.weather_mod.reset()
                s.STATE = s.load_state()
                s.STATE["station"]["rehearsal"] = run
                s.PLANNER = None
                s.PREVIEWS.clear()
                _prepare(s)
                _STATE["start"] = time.monotonic()
            except Exception:
                _STATE.update({"active": False, "run": "", "path": "", "clock": None, "start": None, "injected": False})
                _restore(s, saved)
                _STATE["saved"] = None
                raise
        return status()


def stop():
    """结束演练并恢复演练前的系统状态。"""
    import server as s

    with _LOCK:
        if not _STATE["active"]:
            return status()
        saved = _STATE["saved"]
        run = _STATE["run"]
        _STATE.update({"active": False, "run": "", "path": "", "clock": None, "start": None, "injected": False})
        if saved:
            with s.LOCK:
                _restore(s, saved)
                try:
                    s.apply_weather()
                    s.recalc_electrical()
                    s.save_state()
                except Exception:
                    pass
        _STATE["saved"] = None
        return {"active": False, "run": "", "stoppedRun": run}


def before_advance(s):
    """主循环推进任务前调用：在已派发任务飞到约 1/3 时注入一次模拟大风。"""
    with _LOCK:
        if not _STATE["active"] or _STATE["injected"]:
            return False
        hit = any(m.get("planId") and 32 <= (m.get("progress") or 0) < 100 for m in s.STATE.get("missions", []))
        if not hit:
            return False
        s.weather_mod.inject("gale", 2)
        s.apply_weather()
        s.recalc_electrical()
        s.add_event("演练注入大风 · 观察已派发任务的气象暂缓与原航线续飞。", "mission")
        _STATE["injected"] = True
        return True


def after_advance(s):
    """主循环推进任务后调用：为本场计划任务附加模拟组串回传。"""
    if not _STATE["active"]:
        return
    changed = False
    for m in s.STATE.get("missions", []):
        if m.get("planId") and m.get("status") == "completed" and "replaySample" not in m:
            m["replaySample"] = {
                "ts": s.ts(),
                "source": "模拟组串遥测，非航摄影像",
                "rows": [
                    {k: item[k] for k in ("id", "current", "temperature", "status")}
                    for item in s.STATE.get("strings", []) if item.get("arrayId") == m.get("target")
                ],
            }
            changed = True
    if changed:
        s.save_state()