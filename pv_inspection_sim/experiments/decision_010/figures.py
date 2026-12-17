"""Standalone SVG figures and local evidence page, rebuilt from numeric artifacts."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
from html import escape

import numpy as np
from PIL import Image

from .flight import Flights
from .layers import Policy, hypothetical_zone

INK = "#102f40"
MUTED = "#486174"
TEAL = "#006c67"
BLUE = "#185abd"
ORANGE = "#b44619"
NAMES = {"007": "北区", "008": "南区"}
TITLES = {"fixed": "固定机巢", "nearest": "普通移动", "joint": "联合移动", "manual": "人工推算"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def table(path):
    with path.open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def label(x, y, value, size=16, color=INK, weight=400, align="start"):
    return (
        f'<text x="{x}" y="{y}" text-anchor="{align}" fill="{color}" '
        f'font-size="{size}" font-weight="{weight}">{escape(str(value))}</text>'
    )


def line(points, color, width=1, dash="", fill="none"):
    coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    style = f' stroke-dasharray="{dash}"' if dash else ""
    return (
        f'<polyline points="{coords}" fill="{fill}" stroke="{color}" stroke-width="{width}" '
        f'stroke-linejoin="round" stroke-linecap="round"{style}/>'
    )


def dot(x, y, r, fill, stroke="white", sw=1.5):
    return f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'


def rect(x, y, w, h, color, radius=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{color}" rx="{radius}"/>'


def svg(title, height, content):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1440 {height}" role="img" '
        f'font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif"><title>{escape(title)}</title>'
        + rect(0, 0, 1440, height, "#fff")
        + "".join(content)
        + "</svg>\n"
    )


def raster(grid, breaks, colors):
    """One RGB pixel per DSM grid point, north up. No spatial resampling."""
    index = np.digitize(grid[::-1], breaks)
    rgb = np.array([list(bytes.fromhex(c)) for c in colors], dtype=np.uint8)[index]
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def profile(site, plan):
    """Longest horizontal/vertical 3D distance in the joint baseline; include ground endpoints."""
    leg, visit = max(((a, v) for v in plan["visits"] for a in v["sorties"]), key=lambda pair: pair[0]["air_m"])
    task = next(t for t in site.tasks if t["task_id"] == visit["task_id"])
    flights = Flights(site)
    part = flights.pieces(task, leg["split_grid"])[leg["piece"] - 1]
    geom = flights.trace(site.pads[visit["stop"]], part, leg["altitude_m"])
    lengths = np.linalg.norm(np.diff(geom.xyz, axis=0), axis=1)
    if abs(float(lengths.sum()) - leg["air_m"]) > 0.01:
        raise ValueError("flight geometry changed, regenerate experiments")
    rows = []
    for idx, ((x, y, z), distance) in enumerate(zip(geom.xyz, np.cumsum(np.r_[0, lengths]))):
        ground = site.terrain_z(x, y)
        rows.append(
            {
                "site": site.key,
                "task": task["task_id"],
                "part": leg["piece"],
                "pad": visit["stop"],
                "wp": idx,
                "distance_m": float(distance),
                "x_m": float(x),
                "y_m": float(y),
                "dsm_m": float(ground),
                "z_m": float(z),
                "agl_m": float(z - ground),
            }
        )
    return rows


def maps(site, data, zone_plan, trace):
    key = site.key
    grid = np.array(site.s["terrain"]["elevation_m"])
    res = site.s["terrain"]["resolution_m"]
    gy, gx = np.gradient(grid, res)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    width, height = (grid.shape[1] - 1) * res, (grid.shape[0] - 1) * res
    factor = min(302 / width, 338 / height)
    head = f"{key}   {NAMES[key]}    /    地形、道路与仿地航迹"
    out = [
        label(36, 50, head, 29, INK, 700),
        label(1400, 48, "010   ·   遥感参考区   /   待核界", 17, TEAL, 700, "end"),
        label(
            36, 84, "局部 ENU 米制  ·  北向上  ·  底图按站区独立缩放  ·  道路与停靠点均未获现场核验", 17, MUTED
        ),
    ]
    policy = Policy(site)
    mid = hypothetical_zone(site)
    fields = (
        ("A   地表坡度", "坡度分档，单位为度"),
        ("B   路段坡度风险", "峰值纵坡 >5° 路段加粗"),
        ("C   道路与候选停靠点", "圆点为候选，方块为基地"),
        ("D   封控绕行试验", "叉号定位合成禁区，非企业红线"),
    )
    for i, (title, subtitle) in enumerate(fields):
        left = 32 + i * 350
        ox, oy = left + (326 - width * factor) / 2, 176 + (338 - height * factor) / 2

        def xy(p):
            return ox + p[0] * factor, oy + (height - p[1]) * factor

        out.extend(
            [
                rect(left, 104, 326, 472, "#f0f5f7", 12),
                label(left + 13, 136, title, 19, INK, 700),
                label(left + 13, 160, subtitle, 14, MUTED),
            ]
        )
        if i in (0, 1):
            palette = (
                ["fff9e8", "ffe5a7", "f7b958", "dd7531", "9d3b30", "541f3b"]
                if not i
                else ["e7efed", "c9deda", "aec3c6", "a39891", "986358", "733532"]
            )
            href = raster(slope, [1, 3, 5, 8, 10], palette)
            out.append(
                f'<image x="{ox-factor*res/2}" y="{oy-factor*res/2}" width="{(width+res)*factor}" '
                f'height="{(height+res)*factor}" preserveAspectRatio="none" style="image-rendering:pixelated" href="{href}"/>'
            )
        else:
            out.append(rect(ox, oy, width * factor, height * factor, "#e4eceb"))
            for a in data["Asset"]:
                rings = [a["polygon_xy_m"], *a["holes"]]
                path = " ".join("M" + " L".join("%.1f,%.1f" % xy(pt) for pt in ring) + " Z" for ring in rings)
                out.append(f'<path fill="#afc6cc" fill-rule="evenodd" d="{path}"/>')
        if i != 0:
            for rid, pairs in site.s["road_edges"].items():
                for a, b in pairs:
                    points = [xy(site.nodes[node]) for node in (a, b)]
                    low = policy.low(rid)
                    out.append(
                        line(
                            points,
                            INK if i != 3 else "#768b97",
                            1.7 if i != 3 else 1.1,
                            "4 4" if i == 2 and low else "",
                        )
                    )
                    if i == 1:
                        meta = next(
                            (edge[-1] for edge in site.edges.get(rid, {}).get(a, []) if edge[0] == b), None
                        )
                        if not meta or meta["peak_slope_deg"] > 5:
                            out.append(line(points, "#fdf6f0", 5))
                            out.append(line(points, "#ad270b", 3, "4 3" if not meta else ""))
            if i == 2:
                for p in site.pads.values():
                    x, y = xy(p["position_m"])
                    out.append(dot(x, y, 4.4, TEAL) if p != site.depot else rect(x - 5, y - 5, 10, 10, ORANGE))
            if i == 3:
                routes = [v["road"] for v in zone_plan["visits"]]
                if zone_plan["home"]:
                    routes.append(zone_plan["home"])
                for r in routes:
                    out.append(line([xy(site.nodes[n]) for n in r["node_ids"]], BLUE, 3.2))
                x, y = xy(mid.centroid.coords[0])
                out.append(line([xy(pt) for pt in mid.exterior.coords], ORANGE, 1.5, fill=ORANGE))
                for side in (-1, 1):
                    out.append(line([(x - 6, y - 6 * side), (x + 6, y + 6 * side)], "#fff", 5))
                    out.append(line([(x - 6, y - 6 * side), (x + 6, y + 6 * side)], "#a32a0b", 3))
            if site.s.get("pond_polygon_xy_m"):
                out.append(line([xy(p) for p in site.s["pond_polygon_xy_m"]], "#133d64", 1.2, fill="#67bdd3"))
        else:
            for ring in data["Geometry"]["rings_xy_m"]:
                out.append(line([xy(p) for p in ring], "#263e4e", 1.2, "5 4"))
        out.extend(
            [
                line([(left + 14, 532), (left + 14 + 1000 * factor, 532)], INK, 3),
                label(left + 22 + 1000 * factor, 537, "1 km", 13),
                label(left + 312, 537, "N ↑", 14, INK, 700, "end"),
            ]
        )
        if i <= 1:
            for j, (color, value) in enumerate(zip(palette, ["<1", "1–3", "3–5", "5–8", "8–10", "≥10"])):
                xx = left + 12 + j * 51
                out.extend([rect(xx, 552, 10, 12, "#" + color), label(xx + 13, 563, value, 12)])
        else:
            out.append(
                label(
                    left + 13,
                    562,
                    "虚线为低可信道路，底色为估计方阵" if i == 2 else "蓝线为 EXP-20 最近邻方案行车路径",
                    14,
                    MUTED,
                )
            )
    if not trace:
        out.append(
            label(36, 639, "当前配置未排入可行架次，无仿地剖面。请检查能源、气象与通行门禁。", 19, ORANGE)
        )
        return svg(head, 700, out)
    first = trace[0]
    out.extend(
        [
            label(36, 618, "E   仿地剖面    /    联合方案中里程最长的一架次", 20, INK, 700),
            label(
                1400,
                618,
                f'{first["task"]}   ·   第 {first["part"]} 片   ·   {first["pad"]}',
                15,
                MUTED,
                500,
                "end",
            ),
        ]
    )
    lo = math.floor(min(t["dsm_m"] for t in trace) / 10) * 10
    hi = math.ceil(max(t["z_m"] for t in trace) / 10) * 10
    km = trace[-1]["distance_m"] / 1000

    def yval(z):
        return 808 - (z - lo) * 140 / (hi - lo)

    for h in (lo, (lo + hi) / 2, hi):
        yy = yval(h)
        out += [line([(90, yy), (1377, yy)], "#cbd7dc"), label(76, yy + 5, f"{h:.0f}", 14, MUTED, 400, "end")]
    for j in range(6):
        out.append(label(90 + 1287 * j / 5, 832, f"{km*j/5:.1f}", 14, MUTED, 400, "middle"))
    for field, color, dash in (("dsm_m", "#895530", "6 3"), ("z_m", BLUE, "")):
        out.append(
            line([(90 + 1287 * t["distance_m"] / (km * 1000), yval(t[field])) for t in trace], color, 2.4, dash)
        )
    out.extend(
        [
            label(36, 650, "高程 (m)  ·  EGM2008", 14, MUTED),
            label(1080, 650, "━  规划海拔", 15, BLUE, 700),
            label(1220, 650, "┄  DSM 地表", 15, "#895530", 700),
            label(730, 858, "累计三维航程 (km)", 15, MUTED, 400, "middle"),
            label(
                36,
                894,
                "数据来自站区配置与 Copernicus GLO-30 施工前地表模型。坡度按 30 m 网格差分，剖面为插值仿真，不能据此认定道路可通行或实机净空。",
                15,
                MUTED,
            ),
        ]
    )
    return svg(head, 920, out)
