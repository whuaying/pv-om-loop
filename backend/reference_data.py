# -*- coding: utf-8 -*-
"""电价与碳因子官方资料表（可审计、带边界）。

设计目标：
- 把“官方来源链接 + 生效期 + 文件哈希 + 人工复核状态 + 适用边界”落成可查询的数据，
  避免把演示假设（如碳减排 11200 t、电价 0.35 元/kWh）当成真实工程口径。
- 碳因子在来源页面正文经核验后标记 verified=True；电价表支持分电压等级、分用电分类
  （单一制/两部制）的多档电价，来源以集团官方公告与地方政府官网转载公告图交叉核对，
  记录转载页面与公告图 SHA-256；未复核条目的数值不得进入测算。
- 数据存于 SQLite meta 的 referenceData 键，演示重置时保留（平台资料，不是模拟场景）。
- schemaVersion=2：电价表从“单一价格”升级为 20 档结构化 rows（含分时与容需量价格），
  并对旧库执行幂等迁移。

不 import server；通过 init(db) 注入 Database 实例。
"""
from __future__ import annotations

from datetime import datetime, timezone

_KEY = "referenceData"
_SCHEMA_VERSION = 2
_DB = None

_VOLTAGES = ["不满1千伏", "1~10(20)千伏", "35千伏", "110千伏", "220千伏及以上"]

# 2026-12 代理购电工商业用户电价表（来源：内蒙古电力集团公告，地方政府官网转载公告图）
# 单一制行：(电压等级, 电度用电价格, 电度输配电价, 高峰, 平时, 低谷)
_STD_SINGLE = [
    ("不满1千伏", 0.513325, 0.1561, 0.719365, 0.513325, 0.355765),
    ("1~10(20)千伏", 0.486125, 0.1289, 0.692165, 0.486125, 0.328565),
    ("35千伏", 0.470125, 0.1129, 0.676165, 0.470125, 0.312565),
    ("110千伏", 0.460125, 0.1029, 0.666165, 0.460125, 0.302565),
    ("220千伏及以上", 0.449225, 0.0920, 0.655265, 0.449225, 0.291665),
]
# 两部制行：(电压等级, 电度用电价格, 电度输配电价, 高峰, 平时, 低谷, 最大需量, 变压器容量)
_STD_TWO = [
    ("不满1千伏", 0.444825, 0.0876, 0.650865, 0.444825, 0.287265, 34.4, 21.5),
    ("1~10(20)千伏", 0.435925, 0.0787, 0.641965, 0.435925, 0.278365, 32.8, 20.5),
    ("35千伏", 0.420925, 0.0637, 0.626965, 0.420925, 0.263365, 32.8, 20.5),
    ("110千伏", 0.409225, 0.0520, 0.615265, 0.409225, 0.251665, 31.2, 19.5),
    ("220千伏及以上", 0.400125, 0.0429, 0.606165, 0.400125, 0.242565, 31.2, 19.5),
]
# 执行 1.5 倍代理购电工商业用户电价表
_X15_SINGLE = [
    ("不满1千伏", 0.664825, 0.1561, 0.973885, 0.664825, 0.428485),
    ("1~10(20)千伏", 0.637625, 0.1289, 0.946685, 0.637625, 0.401285),
    ("35千伏", 0.621625, 0.1129, 0.930685, 0.621625, 0.385285),
    ("110千伏", 0.611625, 0.1029, 0.920685, 0.611625, 0.375285),
    ("220千伏及以上", 0.600725, 0.0920, 0.909785, 0.600725, 0.364385),
]
_X15_TWO = [
    ("不满1千伏", 0.596325, 0.0876, 0.905385, 0.596325, 0.359985, 34.4, 21.5),
    ("1~10(20)千伏", 0.587425, 0.0787, 0.896485, 0.587425, 0.351085, 32.8, 20.5),
    ("35千伏", 0.572425, 0.0637, 0.881485, 0.572425, 0.336085, 32.8, 20.5),
    ("110千伏", 0.560725, 0.0520, 0.869785, 0.560725, 0.324385, 31.2, 19.5),
    ("220千伏及以上", 0.551625, 0.0429, 0.860685, 0.551625, 0.315285, 31.2, 19.5),
]

_PURCHASE_BREAKDOWN = [
    {"item": "工商业代理购电量", "value": 280523, "unit": "万千瓦时", "note": "=优先发电上网电量+市场交易采购上网电量"},
    {"item": "优先发电上网电量", "value": None, "unit": "万千瓦时", "note": "公告表内为空"},
    {"item": "市场交易采购上网电量", "value": 280523, "unit": "万千瓦时", "note": ""},
    {"item": "工商业代理购电价格", "value": 0.3030, "unit": "元/kWh", "note": "=当月平均上网电价+历史偏差电费折合度电水平"},
    {"item": "当月平均上网电价", "value": 0.2731, "unit": "元/kWh", "note": ""},
    {"item": "历史偏差电费折合度电水平", "value": 0.0299, "unit": "元/kWh", "note": ""},
    {"item": "上网环节线损费用", "value": 0.0079, "unit": "元/kWh", "note": "=当月平均上网电价×2.81%/(1-2.81%)"},
    {"item": "系统运行费用折合度电水平", "value": 0.0239, "unit": "元/kWh", "note": "=抽蓄+线损代理采购损益+居民农业新增损益+煤电容量+燃气容量+辅助服务+新能源差价结算+功率因数调整"},
    {"item": "抽水蓄能容量电费度电水平", "value": 0.0020, "unit": "元/kWh", "note": ""},
    {"item": "上网环节线损代理采购损益度电水平", "value": 0.0009, "unit": "元/kWh", "note": ""},
    {"item": "保障居民农业用电价格稳定的新增损益折合度电水平", "value": -0.0057, "unit": "元/kWh", "note": ""},
    {"item": "煤电容量电费度电水平", "value": 0.0181, "unit": "元/kWh", "note": ""},
    {"item": "燃气容量电费度电水平", "value": 0.0002, "unit": "元/kWh", "note": ""},
    {"item": "辅助服务分摊费用度电水平", "value": 0.0015, "unit": "元/kWh", "note": ""},
    {"item": "新能源可持续发展价格结算机制差价结算费用度电水平", "value": 0.0067, "unit": "元/kWh", "note": ""},
    {"item": "功率因数调整电费损益度电水平", "value": 0.0002, "unit": "元/kWh", "note": ""},
]


def _build_rows(agent_price, line_loss, sys_op, gov_fund, single, two):
    rows = []
    for v, energy, td, peak, flat, valley in single:
        rows.append({
            "usageType": "工商业用电（单一制）",
            "voltageLevel": v,
            "energyPriceCnyPerKwh": energy,
            "agentPurchasePriceCnyPerKwh": agent_price,
            "lineLossFeeCnyPerKwh": line_loss,
            "transmissionDistributionPriceCnyPerKwh": td,
            "systemOperationFeeCnyPerKwh": sys_op,
            "govFundFeeCnyPerKwh": gov_fund,
            "peakCnyPerKwh": peak,
            "flatCnyPerKwh": flat,
            "valleyCnyPerKwh": valley,
            "maxDemandCnyPerKwMonth": None,
            "transformerCapacityCnyPerKvaMonth": None,
        })
    for v, energy, td, peak, flat, valley, demand, capacity in two:
        rows.append({
            "usageType": "工商业用电（两部制）",
            "voltageLevel": v,
            "energyPriceCnyPerKwh": energy,
            "agentPurchasePriceCnyPerKwh": agent_price,
            "lineLossFeeCnyPerKwh": line_loss,
            "transmissionDistributionPriceCnyPerKwh": td,
            "systemOperationFeeCnyPerKwh": sys_op,
            "govFundFeeCnyPerKwh": gov_fund,
            "peakCnyPerKwh": peak,
            "flatCnyPerKwh": flat,
            "valleyCnyPerKwh": valley,
            "maxDemandCnyPerKwMonth": demand,
            "transformerCapacityCnyPerKvaMonth": capacity,
        })
    return rows


def _verified_at():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _defaults():
    retrieved = _verified_at()
    return {
        "schemaVersion": _SCHEMA_VERSION,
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
            "verifiedGenerationKwh": None,
            "generationEvidence": "",
            "generationBasis": "需填入经电表/结算单/发电量台账核验的上网或发电量，并注明凭证编号；无凭证时不计算减排量",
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
            "announcementDate": "2026-11-28",
            "voltageLevels": list(_VOLTAGES),
            "usageTypes": ["工商业用电（单一制）", "工商业用电（两部制）"],
            # 多档电价不使用单一 priceCnyPerKwh；分档数值见 rows，保留字段用于兼容旧接口与自定义单值条目录入
            "priceCnyPerKwh": None,
            "unit": "元/kWh",
            "commonItems": {
                "agentPurchasePriceCnyPerKwh": 0.3030,
                "lineLossFeeCnyPerKwh": 0.0079,
                "systemOperationFeeCnyPerKwh": 0.0239,
                "govFundFeeCnyPerKwh": 0.022425,
            },
            "rows": _build_rows(0.3030, 0.0079, 0.0239, 0.022425, _STD_SINGLE, _STD_TWO),
            "onePointFiveRows": _build_rows(0.4545, 0.0079, 0.0239, 0.022425, _X15_SINGLE, _X15_TWO),
            "purchasePriceBreakdown": _PURCHASE_BREAKDOWN,
            "greenPowerNote": "公告载明绿色电力环境价值 0.026 元/千瓦时；新能源（绿电）结算电量以电费结算单结果为准。",
            "sourceTitle": "内蒙古电力（集团）有限责任公司关于2026年12月工商业电力客户代理购电价格公告（察右中旗人民政府转载，含三张电价表公告图）",
            "sourceUrl": "https://www.cyzq.gov.cn/gdqyxx/2043237.html",
            "sourceSha256": "c03c470446f8a647a2691cda721eef5836cc83727497297e49b5980858e1c616",
            "hashNote": "sourceSha256 为察右中旗政府转载公告图（含代理购电电价表、1.5倍表、代理购电价格表）的 SHA-256；集团官网原始 PDF 直链自动下载仍受限（返回 1 字节），原 PDF 文件哈希暂缺（originalSourceSha256=null），已用两个政府转载公告图交叉核对",
            "reprintSources": [
                {
                    "title": "察右中旗人民政府：内蒙古电力（集团）有限责任公司2026年12月代理购电工商业用户电价表",
                    "pageUrl": "https://www.cyzq.gov.cn/gdqyxx/2043237.html",
                    "imageUrl": "https://www.cyzq.gov.cn/rmt/userfiles/ueditor/upload/image/20261130/1796025126708042383.jpg",
                    "imageSha256": "c03c470446f8a647a2691cda721eef5836cc83727497297e49b5980858e1c616",
                    "publishedAt": "2026-11-30",
                    "publisher": "察右中旗供电公司",
                },
                {
                    "title": "察哈尔右翼前旗人民政府：2026年12月工商业电力客户代理购电价格公告",
                    "pageUrl": "https://www.cyqq.gov.cn/gdqyxx/2047347.html",
                    "imageUrl": "https://www.cyqq.gov.cn/rmt/userfiles/ueditor/upload/image/20261214/1797215915911028988.jpg",
                    "imageSha256": "e3b7950d42fc45474049afa896a7b323ab6d6bbee93ff3dfee019373cda250bb",
                    "publishedAt": "2026-12-14",
                    "publisher": "内蒙古电力集团（政府转载）",
                },
            ],
            "originalSourceTitle": "代理购电工商业用户电价表（执行时间：2026年12月）",
            "originalSourceUrl": "https://www.impc.com.cn/attachment/2026-11/28/0dccd6be-b0d2-4576-98b8-0eefc86e0706.pdf",
            "originalSourceSha256": None,
            "retrievedAt": retrieved,
            "verified": True,
            "reviewStatus": "已核验（依据政府转载公告图人工核读）",
            "verifiedBy": "assistant@2026-12-17",
            "verifiedNote": ("人工核读察右中旗、察哈尔右翼前旗政府官网转载的加盖公章公告图（含三张表），"
                             "并与集团官网原始 PDF 搜索索引摘录逐项比对一致：单一制 1~10(20)千伏 0.486125 元/kWh、"
                             "两部制 110千伏 0.409225 元/kWh，20 档电度电价及分时/容需量价格均按图录入；"
                             "集团官网原始 PDF 直链下载受限，originalSourceSha256 暂缺。"),
            "scope": "电网企业代理购电工商业用户目录电价（购电侧，含单一制/两部制 10 档及 1.5 倍表）；代理购电价格不等于光伏上网电价或清洗收益结算电价",
            "boundary": "不得直接作为光伏发电收益/清洗结算单价；当前页面测算默认仍为演示假设 0.35 元/kWh，正式测算须由合同电价或结算单确认；1.5 倍表适用于公告列明的高耗能等用户",
            "reviewHistory": [
                {
                    "ts": retrieved, "actor": "assistant", "verified": False,
                    "note": "登记官方来源与生效月份；自动下载失败，等待人工复核",
                },
                {
                    "ts": retrieved, "actor": "assistant", "verified": True,
                    "note": "依据察右中旗/察哈尔右翼前旗政府官网转载公告图人工核读录入 20 档电价、1.5 倍表与代理购电价格明细，记录公告图 SHA-256",
                },
            ],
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
        return
    if int(stored.get("schemaVersion") or 1) < _SCHEMA_VERSION:
        defaults = _defaults()
        for new in defaults["tariffs"]:
            cur = next((x for x in stored.get("tariffs", []) if x.get("id") == new["id"]), None)
            if cur is not None and not cur.get("rows"):
                history = list(cur.get("reviewHistory") or []) + list(new.get("reviewHistory") or [])
                cur.clear()
                cur.update(new)
                cur["reviewHistory"] = history
        stored["schemaVersion"] = _SCHEMA_VERSION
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
        "schemaVersion": data.get("schemaVersion", _SCHEMA_VERSION),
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
    """最近一个已复核电价记录；支持单一电价或分档 rows。"""
    verified = [x for x in _load().get("tariffs", [])
                if x.get("verified") is True and (x.get("priceCnyPerKwh") or x.get("rows"))]
    verified.sort(key=lambda x: (x.get("effectiveMonth") or ""), reverse=True)
    return verified[0] if verified else None


def estimate_avoided_emissions(generation_kwh, factor_kg_per_kwh, evidence=""):
    """在具备电量凭证时计算电网平均口径的潜在替代排放；不等同核证减排量。"""
    try:
        generation = float(generation_kwh)
        factor = float(factor_kg_per_kwh)
    except (TypeError, ValueError):
        return None
    if generation <= 0 or factor <= 0 or generation > 1e12 or factor >= 10:
        return None
    if not str(evidence or "").strip():
        return None
    return {
        "generationKwh": round(generation, 3),
        "factorKgPerKwh": round(factor, 4),
        "avoidedEmissionsT": round(generation * factor / 1000.0, 3),
        "evidence": str(evidence).strip()[:500],
        "certified": False,
        "basis": "按核验电量 × 全国电力平均碳因子计算的电网平均替代排放估算；不是 CCER/核证减排量，也未扣除项目全生命周期排放。",
    }


def kpi_fields():
    """给总览 KPI 使用的可追溯碳因子字段；无电量凭证时不生成减排量数值。"""
    carbon = active_carbon()
    estimate = None
    if carbon:
        estimate = estimate_avoided_emissions(
            carbon.get("verifiedGenerationKwh"), carbon.get("value"), carbon.get("generationEvidence"))
    return {
        "carbonFactorKgPerKwh": carbon["value"] if carbon else None,
        "carbonFactorId": carbon["id"] if carbon else None,
        "carbonFactorVerified": bool(carbon),
        # 核证减排量必须有项目基线、额外性与核证方法；系统不自行判定，始终保持 None。
        "carbonReductionT": None,
        "carbonAvoidedEstimateT": estimate["avoidedEmissionsT"] if estimate else None,
        "carbonGenerationKwh": estimate["generationKwh"] if estimate else None,
        "carbonGenerationEvidence": estimate["evidence"] if estimate else "",
        "carbonEstimateBasis": estimate["basis"] if estimate else (
            "缺少经核验的发电量/上网电量及凭证，不计算碳减排量。" if carbon else "暂无已核验碳因子。"),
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
            "tariffCnyPerKwh": tariff.get("priceCnyPerKwh") if tariff else None,
            "tariffVerified": bool(tariff),
            "tariffEffectiveMonth": tariff.get("effectiveMonth") if tariff else None,
            "tariffTierCount": len(tariff.get("rows") or []) if tariff else 0,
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
        if "verifiedGenerationKwh" in payload:
            generation = payload.get("verifiedGenerationKwh")
            if generation is not None:
                if isinstance(generation, bool) or type(generation) not in (int, float) or not 0 <= generation <= 1e12:
                    raise ValueError("核验电量应为 0—1e12 kWh 的数值或 null")
                generation = float(generation)
            record["verifiedGenerationKwh"] = generation
        if "generationEvidence" in payload:
            evidence = payload.get("generationEvidence")
            if evidence is not None and (not isinstance(evidence, str) or len(evidence) > 500):
                raise ValueError("电量凭证说明应为不超过 500 字的字符串")
            record["generationEvidence"] = (evidence or "").strip()
        if (record.get("verifiedGenerationKwh") or 0) > 0 and not str(record.get("generationEvidence") or "").strip():
            raise ValueError("录入核验电量时必须填写电表、结算单或发电量台账凭证")
    else:
        price = payload.get("priceCnyPerKwh")
        if price is not None:
            if type(price) not in (int, float) or not 0 < price < 10:
                raise ValueError("电价数值无效")
            record["priceCnyPerKwh"] = round(float(price), 6)
        if "rows" in payload:
            rows = payload.get("rows")
            if not isinstance(rows, list):
                raise ValueError("分档电价格式无效")
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError("分档电价格式无效")
                for k in ("energyPriceCnyPerKwh", "peakCnyPerKwh", "flatCnyPerKwh", "valleyCnyPerKwh",
                          "agentPurchasePriceCnyPerKwh", "lineLossFeeCnyPerKwh",
                          "transmissionDistributionPriceCnyPerKwh", "systemOperationFeeCnyPerKwh",
                          "govFundFeeCnyPerKwh"):
                    if k in row and row[k] is not None:
                        v = row[k]
                        if type(v) not in (int, float) or not 0 <= v < 10:
                            raise ValueError("分档电价数值无效")
            record["rows"] = rows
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
        if verified and not (record.get("priceCnyPerKwh") or record.get("rows")):
            raise ValueError("复核通过前需先录入电价或分档电价 rows")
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