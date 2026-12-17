"""Build portable offline evidence for the full two-site demonstration."""

from __future__ import annotations

import argparse
from html import escape
from math import floor
from pathlib import Path

from .figures import (
    BLUE,
    INK,
    MUTED,
    NAMES,
    ORANGE,
    TEAL,
    TITLES,
    dot,
    label,
    line,
    maps,
    profile,
    read,
    rect,
    svg,
    table,
)
from .site import Site, digest


def comparison(out, cfg):
    result = table(out / "exp22.csv")
    breaks = table(out / "break_even.csv")
    rows = [r for r in result if r["method"] != "manual"]
    units = cfg["business"]
    n = units["campaigns"][len(units["campaigns"]) // 2]
    price = units["tracked_chassis_cny"][len(units["tracked_chassis_cny"]) // 2] / 10000
    title = "同一批任务，哪种部署更适合？"
    chart = [
        label(40, 56, title, 31, INK, 700),
        label(1398, 51, "EXP-22   /   仿真对照", 19, TEAL, 700, "end"),
        label(
            40,
            94,
            f'每区独立计算   ·   每年 {n} 轮   ·   底盘假设 {price:g} 万元   ·   {units["years"]} 年折现   ·   结果仅供情景比较',
            17,
            MUTED,
        ),
    ]
    markers = {"joint": TEAL, "nearest": ORANGE, "fixed": BLUE}
    fields = [
        (206, "finish_h", "单轮用时 (h)", 1),
        (596, "input_kwh", "单轮输入电量 (kWh)", 1),
        (985, "lcc_cny", "生命周期成本现值 (万元)", 10000),
    ]
    chart.extend([rect(32, 125, 1376, 42, "#e9f1f4", 6), label(49, 153, "部署", 16, INK, 700)])
    for x, field, name, scale in fields:
        chart.append(label(x, 153, name, 16, INK, 700))
        peak = max((float(v[field]) / scale for v in rows if v[field]), default=1.0) or 1.0
        for i, v in enumerate(rows):
            y = 205 + 50 * i + (26 if i > 2 else 0)
            if x == fields[0][0]:
                chart.append(label(50, y + 6, NAMES[v["site"]] + "  " + TITLES[v["method"]], 17, INK, 600))
            if v[field]:
                val = float(v[field]) / scale
                chart.extend(
                    [
                        rect(x, y - 8, 285 * val / peak, 16, markers[v["method"]], 3),
                        label(x + 296 * val / peak + 6, y + 6, f"{val:.2f}", 16, INK, 600),
                    ]
                )
            else:
                chart.append(label(x, y + 6, "不满足比较条件", 16, ORANGE))
    chart.extend(
        [
            line([(40, 343), (1398, 343)], "#b9ccd3"),
            label(
                40,
                537,
                "人工组缺少同等成像质量的证据，未进入成本排序。普通移动按最近可行点停靠，联合移动按边际代价选点。",
                16,
                MUTED,
            ),
            label(40, 594, "联合移动与单固定基地等成本时的底盘价格", 23, INK, 700),
            label(1400, 592, "底盘假设低于临界值时，模型偏向联合方案", 16, MUTED, 500, "end"),
        ]
    )
    samples = [v for v in breaks if v["method"] == "joint" and v["equal_cost_chassis_cny"]]
    vals = [float(v["equal_cost_chassis_cny"]) / 10000 for v in samples]
    low = min(0, floor(min(vals + [price]) / 5) * 5)
    hi = max(5, floor(max(vals + [price]) / 5 + 1) * 5)
    yval = lambda v: 802 - 154 * (v - low) / (hi - low)
    chart.append(label(49, 635, "万元", 15, MUTED))
    for value in (low, (low + hi) / 2, hi):
        y = yval(value)
        chart += [line([(112, y), (1380, y)], "#cedce1"), label(98, y + 6, f"{value:g}", 14, MUTED, 400, "end")]
    for j, key in enumerate(("007", "008")):
        cells = [v for v in samples if v["site"] == key]
        if not cells:
            continue
        lo_x, hi_x = min(units["campaigns"]), max(units["campaigns"])
        xpos = lambda n: 238 + j * 668 + (n - lo_x) / max(hi_x - lo_x, 1) * 418
        coords = [
            (xpos(int(v["campaigns_y"])), yval(float(v["equal_cost_chassis_cny"]) / 10000)) for v in cells
        ]
        chart += [
            label(134 + j * 668, 678, NAMES[key], 18, INK, 700),
            line(coords, TEAL, 3),
            line([(221 + j * 668, yval(price)), (676 + j * 668, yval(price))], ORANGE, 2, "7 5"),
        ]
        for v, (x, y) in zip(cells, coords):
            chart.extend(
                [
                    dot(x, y, 6, TEAL),
                    label(
                        x, y - 13, f'{float(v["equal_cost_chassis_cny"])/10000:.2f}', 16, TEAL, 700, "middle"
                    ),
                    label(x, 832, f'{v["campaigns_y"]} 轮/年', 15, MUTED, 500, "middle"),
                ]
            )
    chart.append(
        label(
            40,
            881,
            f"虚线为底盘假设 {price:g} 万元。按单机、单起降资源计算。真实场站部署数量、道路成本、工价与设备报价均待确认。",
            16,
            MUTED,
        )
    )
    return svg(title, 914, chart)


def html_table(columns, rows):
    def cell(v):
        return escape(str(v)) if v is not None and v != "" else "—"

    return (
        '<div class="table"><table><thead><tr>'
        + "".join("<th>" + cell(k) + "</th>" for k in columns)
        + "</tr></thead><tbody>"
        + "".join("<tr>" + "".join("<td>" + cell(x) + "</td>" for x in row) + "</tr>" for row in rows)
        + "</tbody></table></div>"
    )


def site_summary(out, key):
    def fetch(i):
        return [r for r in table(out / f"exp{i}.csv") if r["site"] == key]

    def num(row, field, multiplier=1):
        return f"{float(row[field])*multiplier:.2f}" if row[field] else None

    out_html = [
        "<h2>停靠与航程 <small>EXP-17</small></h2>",
        html_table(
            ["部署", "按期排入", "架次", "车程 km", "航程 km", "总时长 h", "最小余量 Wh"],
            [
                [
                    TITLES[r["strategy"]],
                    r["planned"] + "/" + r["requested"],
                    r["sorties"],
                    num(r, "vehicle_m", 0.001),
                    num(r, "air_m", 0.001),
                    num(r, "finish_s", 1 / 3600),
                    num(r, "min_margin_wh"),
                ]
                for r in fetch(17)
            ],
        ),
        "<h2>用同一方向风模型复算返航 <small>EXP-18</small></h2>",
        "<p>负值代表预计会侵入返航储备。未排入的父任务不计入余量样本，请同时查看任务分母。</p>",
    ]
    cases = {"weather": "常规", "stress": "低温逆风", "stress_capped": "低温逆风 · 限片"}
    names = {"calm": "无风", "fixed_factor": "固定折减", "directional": "方向风"}
    out_html += [
        html_table(
            ["情景", "模型", "排入", "架次", "预测余量 Wh", "复算余量 Wh", "低于储备架次"],
            [
                [
                    cases[r["condition"]],
                    names[r["model"]],
                    r["planned"] + "/" + r["requested"],
                    r["sorties"],
                    num(r, "min_margin_wh"),
                    num(r, "audit_min_margin_wh"),
                    r["audit_negative_legs"],
                ]
                for r in fetch(18)
            ],
        )
    ]
    stages = {"survey": "普扫", "review": "异常复核", "detail": "局部精检", "post_repair": "消缺复检"}
    out_html += [
        "<h2>合成异常的四阶段观测 <small>EXP-19</small></h2>",
        html_table(
            ["阶段", "目标 ha", "规划高度 m", "GSD cm/px", "航带距上限 m", "架次", "状态"],
            [
                [
                    stages[r["name"]],
                    num(r, "area_m2", 0.0001),
                    num(r, "altitude_m"),
                    num(r, "gsd_cm_px"),
                    num(r, "max_spacing_m"),
                    r["sorties"],
                    "已排入" if r["status"] == "planned" else r["status"],
                ]
                for r in fetch(19)
            ],
        ),
    ]
    cases = {
        "soft": "可信度加权",
        "unknown": "未知路段",
        "synthetic_zone": "模拟禁区",
        "verified_only": "仅限已核验",
    }
    out_html += [
        "<h2>低可信路段与绕行 <small>EXP-20</small></h2>",
        html_table(
            ["条件", "部署", "权重 s/m", "可用点", "排入", "低可信 km", "车程 km"],
            [
                [
                    cases[r["case"]],
                    TITLES[r["strategy"]],
                    r["penalty_s_m"],
                    r["eligible_pads"],
                    r["planned"] + "/" + r["requested"],
                    num(r, "low_confidence_m", 0.001),
                    num(r, "vehicle_m", 0.001),
                ]
                for r in fetch(20)
            ],
        ),
    ]
    events = {
        "new_alarm": "新增告警",
        "weather_changed": "天气变化",
        "return_interrupted": "返航中断",
        "energy_shortage": "能源不足",
        "road_closed": "道路封闭",
    }
    states = {
        "planned": "已排入",
        "manual_hold": "转人工",
        "partial": "部分排入",
        "return_blocked": "车辆回场受阻",
    }
    out_html += [
        "<h2>事件重排 <small>EXP-21</small></h2>",
        html_table(
            ["独立事件", "道路", "保留任务数", "排入", "高危未服务", "状态"],
            [
                [
                    events.get(r["event"], r["event"]),
                    r.get("road"),
                    r.get("prefix"),
                    r.get("planned", "—") + "/" + r.get("requested", "—"),
                    r.get("l1_unserved"),
                    states.get(r.get("status"), r["effect"]),
                ]
                for r in fetch(21)
            ],
        ),
    ]
    return "".join(out_html)


def render(out):
    from .__main__ import write_table

    cfg = read(out / "run.json")["config"]
    if set(cfg["sites"]) != set(NAMES) or set(read(out / "run.json")["experiments"]) != set(range(17, 23)):
        raise ValueError("the roadshow report requires both sites and EXP-17 through 22")
    runs = {}
    for num in range(17, 23):
        obj = read(out / f"exp{num}.json")
        if obj["config_hash"] != digest(cfg):
            raise ValueError("mixed experiment runs")
        runs[num] = obj["runs"]
    charts = {"cost": comparison(out, cfg)}
    for key in NAMES:
        site = Site(key, cfg)
        plan = next(
            d["plan"] for d in runs[17] if d["plan"]["site"] == key and d["requested_strategy"] == "joint"
        )
        zone = next(d["plan"] for d in runs[20] if d["plan"]["site"] == key and d["case"] == "synthetic_zone")
        layer = read(out / f"layers_{key}.json")
        if layer["Mission"]["contract"] != digest(site.tasks) or layer["Terrain"]["grid_hash"] != digest(
            site.s["terrain"]["elevation_m"]
        ):
            raise ValueError("input scene no longer matches")
        trace = profile(site, plan) if plan["visits"] else []
        if trace:
            write_table(out / f"profile_{key}.csv", trace)
        charts[key] = maps(site, layer, zone, trace)
    for name, graphic in charts.items():
        (out / f"fig_{name}.svg").write_text(graphic, encoding="utf-8", newline="\n")
    cost_rows = table(out / "exp22.csv")
    cost_table = html_table(
        [
            "分区",
            "方案",
            "按期排入",
            "人时",
            "投入 万元",
            f'{cfg["business"]["years"]} 年成本 万元',
            f'{cfg["business"]["daylight_h"]} h 内',
        ],
        [
            [
                NAMES[v["site"]],
                TITLES[v["method"]],
                v["on_time"] + "/" + v["required"],
                f'{float(v["staff_h"]):.2f}',
                f'{float(v["capex_cny"])/10000:.2f}',
                f'{float(v["lcc_cny"])/10000:.2f}' if v["lcc_cny"] else "不可比",
                "是" if v["within_daylight"] == "True" else "否",
            ]
            for v in cost_rows
        ],
    )
    page = Path(__file__).with_name("evidence.html").read_text(encoding="utf-8")
    page = page.replace("8 小时是附加情景", f'{cfg["business"]["daylight_h"]} 小时是附加情景')
    for key, graphic in charts.items():
        page = page.replace("{{" + key + "}}", graphic).replace(
            "{{table_" + key + "}}", cost_table if key == "cost" else site_summary(out, key)
        )
    (out / "index.html").write_text(page, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("out", type=Path)
    render(p.parse_args().out)
