# -*- coding: utf-8 -*-
"""电价与碳因子官方资料表（可审计、带边界）。

设计目标：
- 把“官方来源链接 + 生效期 + 文件哈希 + 人工复核状态 + 适用边界”落成可查询的数据，
  避免把演示假设（如碳减排 11200 t、电价 0.35 元/kWh）当成真实工程口径。
- 碳因子只在来源页面正文经核验后标记 verified=True；电价表登记来源、生效月份与
  电压等级档位，但分电压等级数值必须由人工下载原表后录入并复核，未复核前
  priceCnyPerKwh 保持 None，不得用于结算/清洗收益计算。
- 数据存于 SQLite meta 的 referenceData 键，演示重置时保留（平台资料，不是模拟场景）。

不 import server；通过 init(db) 注入 Database 实例。
"""
from __future__ import annotations

from datetime import datetime, timezone

_KEY = "referenceData"
_DB = None


def _verified_at():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _defaults():
    retrieved = _verified_at()
    return {
        "schemaVersion": 1,
        "carbonFactors": [{
            "id": "cf-mee-2024-national-average",
            "name": "2024年全国电力平均碳足迹因子",
            "region": "全国",
            "grid": "全国电力平均",
            "year": 2024,
            "value": 0.5777,
            "unit": "kgCO2e/kWh",
            "effectiveFrom": "2024-01-01",
            "effectiveTo": "2024-12-31",
            "publishedAt": "2025-10-24",
            "sourceTitle": "生态环境部：2024年全国电力平均碳足迹因子答记者问",
            "sourceUrl": "https://www.mee.gov.cn/ywdt/zbft/202510/t20251024_1130763.shtml",
            "sourceSha256": "d3519070973ee777cc19e4e75bba21c5ee44d58491c70415a801037812916f7d",
            "hashNote": "SHA-256 为 2026-12-17 抓取来源页面 HTML 字节所得；页面改版或更新后哈希会变化，应重新抓取核对",
            "retrievedAt": retrieved,
            "verified": True,
            "reviewStatus": "已核验",
            "verifiedBy": "assistant@2026-12-17",
            "verifiedNote": "来源页面正文明确写明：2024年全国电力平均碳足迹因子为 0.5777 千克二氧化碳当量每千瓦时（2023年为 0.6205，下降 6.9%）",
            "scope": "全国电力平均（电网平均口径）；不是省级/区域电网因子，不是单个光伏项目的实测碳足迹",
            "boundary": "仅用于全国平均口径的发电减排量估算；正式披露或核证应改用项目所在区域电网因子、绿电交易与项目实测证据",
            "reviewHistory": [{
                "ts": retrieved, "actor": "assistant", "verified": True,
                "note": "登记来源链接、页面哈希与正文数值",
            }],
        }],
        "tariffs": [{
            "id": "tariff-impc-2026-12",
            "name": "内蒙古电力（集团）有限责任公司代理购电工商业用户电价表（执行时间：2026年12月）",
            "region": "内蒙古（蒙西电网）",
            "gridCompany": "内蒙古电力（集团）有限责任公司",
            "effectiveMonth": "2026-12",
            "voltageLevels": ["不满1千伏", "1~10(20)千伏", "35千伏", "110千伏", "220千伏及以上"],
            "usageTypes": ["工商业用电（单一制）", "工商业用电（两部制）"],
            "priceCnyPerKwh": None,
            "unit": "元/kWh",
            "sourceTitle": "代理购电工商业用户电价表（执行时间：2026年12月）",
            "sourceUrl": "https://www.impc.com.cn/attachment/2026-11/28/0dccd6be-b0d2-4576-98b8-0eefc86e0706.pdf",
            "sourceSha256": None,
            "hashNote": "2026-12-17 自动抓取返回 1 字节（站点 TLS/反爬限制），未取得 PDF 正文与文件哈希；需人工下载后补充哈希",
            "retrievedAt": retrieved,
            "verified": False,
            "reviewStatus": "待人工复核",
            "verifiedBy": "",
            "verifiedNote": "来源链接与生效月份已登记；分电压等级数值尚未人工下载原表核对，未录入价格，不得用于结算",
            "scope": "电网企业代理购电工商业用户目录电价（购电侧）；代理购电价格不等于光伏上网电价或清洗收益结算电价",
            "boundary": "不得直接作为光伏发电收益/清洗结算单价；当前页面测算默认仍为演示假设 0.35 元/kWh，正式测算须由合同电价或结算单确认",
            "reviewHistory": [{
                "ts": retrieved, "actor": "assistant", "verified": False,
                "note": "登记官方来源与生效月份；自动下载失败，等待人工复核",
            }],
        }],
        "note": "官方资料表只登记可追溯来源与复核状态；未复核条目不得进入经营测算，也不替换当前演示模型的假设参数。",
    }


def init(db):
    global _DB
    _DB = db
    stored = db.get_meta(_KEY, None)
    if not isinstance(stored, dict) or not stored.get("carbonFactors") or not stored.get("tariffs"):
        stored = _defaults()
        with db.conn:
            db.set_meta(_KEY, stored)


def _load():
    if _DB is None:
        return _defaults()
    stored = _DB.get_meta(_KEY, None)
    return stored if isinstance(stored, dict) else _defaults()


def _save(data):
    if _DB is not None:
        with _DB.conn:
            _DB.set_meta(_KEY, data)


def list_all():
    data = _load()
    return {
        "carbonFactors": data.get("carbonFactors", []),
        "tariffs": data.get("tariffs", []),
        "note": data.get("note", ""),
    }


def active_carbon():
    """最近一个已核验的碳因子；无已核验记录时返回 None。"""
    verified = [x for x in _load().get("carbonFactors", []) if x.get("verified") is True]
    if not verified:
        return None
    verified.sort(key=lambda x: (x.get("year") or 0, x.get("publishedAt") or ""), reverse=True)
    return verified[0]


def active_tariff():
    """最近一个已复核电价记录；无已复核记录时返回 None。"""
    verified = [x for x in _load().get("tariffs", []) if x.get("verified") is True and x.get("priceCnyPerKwh")]
    verified.sort(key=lambda x: (x.get("effectiveMonth") or ""), reverse=True)
    return verified[0] if verified else None


def kpi_fields():
    """给总览 KPI 使用的可追溯碳因子字段；不再写死演示碳减排量。"""
    carbon = active_carbon()
    return {
        "carbonFactorKgPerKwh": carbon["value"] if carbon else None,
        "carbonFactorId": carbon["id"] if carbon else None,
        "carbonFactorVerified": bool(carbon),
        # 旧版演示常量 11200 t 无核证电量基线，不再沿用；如需展示须用核证电量 × 有效碳因子计算
        "carbonReductionT": None,
    }


def summary():
    carbon = active_carbon()
    tariff = active_tariff()
    data = list_all()
    return {
        **data,
        "activeCarbon": carbon,
        "activeTariff": tariff,
        "computed": {
            "carbonFactorKgPerKwh": carbon["value"] if carbon else None,
            "carbonFactorVerified": bool(carbon),
            "tariffCnyPerKwh": tariff["priceCnyPerKwh"] if tariff else None,
            "tariffVerified": bool(tariff),
        },
        "boundary": "资料表仅登记官方来源与人工复核状态；未复核电价不进入测算，碳因子为全国平均口径，不等同项目核证减排量。",
    }


def review(kind, record_id, payload, actor="admin"):
    """人工复核/更正资料条目（仅管理员接口调用）。"""
    kind = {"carbon": "carbonFactors", "carbonFactor": "carbonFactors",
            "tariff": "tariffs"}.get(kind)
    if not kind:
        raise ValueError("资料类型无效")
    if not isinstance(payload, dict):
        raise ValueError("需要 JSON 对象")
    data = _load()
    record = next((x for x in data.get(kind, []) if x.get("id") == record_id), None)
    if not record:
        raise ValueError("资料条目不存在")
    verified = payload.get("verified")
    if not isinstance(verified, bool):
        raise ValueError("verified 必须为布尔值")
    note = payload.get("note", record.get("verifiedNote", ""))
    if not isinstance(note, str) or len(note) > 500:
        raise ValueError("复核说明无效")
    if kind == "carbonFactors":
        value = payload.get("value")
        if value is not None:
            if type(value) not in (int, float) or not 0 < value < 10:
                raise ValueError("碳因子数值无效")
            record["value"] = round(float(value), 4)
        if "sourceSha256" in payload:
            sha = payload.get("sourceSha256")
            if sha is not None and (not isinstance(sha, str) or len(sha) != 64):
                raise ValueError("文件哈希应为 64 位 SHA-256 十六进制")
            record["sourceSha256"] = sha
    else:
        price = payload.get("priceCnyPerKwh")
        if price is not None:
            if type(price) not in (int, float) or not 0 < price < 10:
                raise ValueError("电价数值无效")
            record["priceCnyPerKwh"] = round(float(price), 6)
        if "voltageLevels" in payload:
            levels = payload.get("voltageLevels")
            if not isinstance(levels, list) or any(not isinstance(x, str) for x in levels):
                raise ValueError("电压等级格式无效")
            record["voltageLevels"] = levels
        if "sourceSha256" in payload:
            sha = payload.get("sourceSha256")
            if sha is not None and (not isinstance(sha, str) or len(sha) != 64):
                raise ValueError("文件哈希应为 64 位 SHA-256 十六进制")
            record["sourceSha256"] = sha
        if verified and not record.get("priceCnyPerKwh"):
            raise ValueError("复核通过前需先录入电价")
    record["verified"] = verified
    record["verifiedNote"] = note
    record["verifiedBy"] = actor
    record["reviewStatus"] = "已核验" if verified else "待人工复核"
    record.setdefault("reviewHistory", []).append({
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "actor": actor, "verified": verified, "note": note,
    })
    _save(data)
    return summary()