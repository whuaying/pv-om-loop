"""D 组。默认固定历史回放；主站接入 EC 后经 set_snapshot 注入在线预报快照。绝不读取主站模拟实况作为 EC 预报。"""
import copy as _copy

_SNAPSHOT = None


def set_snapshot(snapshot):
    """主站预报刷新后调用：{"asOf": UTC Z 时刻, "forecast": {source, model, issuedAt, fetchedAt, revision, windows[]}}。"""
    global _SNAPSHOT
    _SNAPSHOT = _copy.deepcopy(snapshot) if snapshot else None


def as_of():
    """在线模式返回当前预报快照时刻；独立脚手架未注入时返回 None（调用方回退 request.asOf）。"""
    return _SNAPSHOT.get("asOf") if isinstance(_SNAPSHOT, dict) else None


def build(site):
    if isinstance(_SNAPSHOT, dict) and _SNAPSHOT.get("forecast"):
        return _copy.deepcopy(_SNAPSHOT["forecast"])
    return dict(source="mock", model="fixture", issuedAt="2026-12-16T00:00:00Z",
                fetchedAt="2026-12-16T01:00:00Z", revision="W1",
                windows=[dict(start="2026-12-16T01:00:00Z", end="2026-12-16T04:00:00Z",
                              wind10mMs=4.2, gustMs=None, rainMm=0, temp2mC=-6.0,
                              advisory="normal", reason="固定模拟窗口")])
