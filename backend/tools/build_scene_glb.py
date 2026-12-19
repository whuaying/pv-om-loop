# -*- coding: utf-8 -*-
"""
程序化生成演示场地 GLB（纯标准库，无 Blender / numpy）。

- 场地 site.glb：沙丘地面（terrain.provider 高程网格双线性细分 + 确定性沙纹）、
  6 个分排倾斜方阵（节点名 ARRAY_A01…A06）、2 个机巢（DOCK_U01/U02）、检修道路带。
- 无人机 drone.glb：机身 + 四臂 + 旋翼十字（节点 DRONE）。
- 坐标系：glTF Y-up，xyz = [E, U, -N]（teamkit 02-合同网页三维约定）。
- 确定性输出：同参数生成字节一致，便于回归测试。

用法：python -B backend/tools/build_scene_glb.py [--out web/public/vendor/models]
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from teamkit.terrain.provider import build as terrain_build  # noqa: E402

ORIGIN = [0.0, 0.0]           # terrain originXY
STEP = 100.0                  # terrain stepM
SUBDIV = 8                    # 每格细分
ARRAYS = [("A01", 100, 100), ("A02", 300, 100), ("A03", 500, 100),
          ("A04", 100, 260), ("A05", 300, 260), ("A06", 500, 260)]
ARRAY_SIZE = (150.0, 100.0)
DOCKS = [("U01", 0.0, 0.0), ("U02", 600.0, 0.0)]
TILT_DEG = 27.0              # 方阵面倾角（朝南，视觉示意）

MATERIALS = [
    {"name": "sand",   "baseColorFactor": [0.85, 0.76, 0.58, 1.0], "roughnessFactor": 1.0},
    {"name": "panel",  "baseColorFactor": [0.16, 0.35, 0.62, 1.0], "roughnessFactor": 0.4, "metallicFactor": 0.2},
    {"name": "frame",  "baseColorFactor": [0.35, 0.40, 0.45, 1.0], "roughnessFactor": 0.8},
    {"name": "road",   "baseColorFactor": [0.62, 0.57, 0.47, 1.0], "roughnessFactor": 1.0},
    {"name": "dock",   "baseColorFactor": [0.13, 0.62, 0.58, 1.0], "roughnessFactor": 0.6},
    {"name": "drone",  "baseColorFactor": [0.15, 0.18, 0.22, 1.0], "roughnessFactor": 0.5},
    {"name": "rotor", "baseColorFactor": [0.85, 0.70, 0.20, 1.0]},
    {"name": "enamel", "baseColorFactor": [0.73, 0.76, 0.72, 1.0], "roughnessFactor": 0.5},
    {"name": "yard-pad", "baseColorFactor": [0.49,0.48,0.44,1]},
    {"name": "yard-steel", "baseColorFactor": [0.102,0.13,0.16,1]},
    {"name": "yard-wall", "baseColorFactor": [0.81,0.82,0.8,1]},
    {"name": "yard-blue", "baseColorFactor": [0.02,0.13,0.42,1]},
]


# ---------------- 地形高度 ----------------
def terrain_height(e: float, n: float, heights, origin, step) -> float:
    """高程网格双线性插值 + 确定性沙纹。"""
    rows, cols = len(heights), len(heights[0])
    gx = max(0.0, min(cols - 1.0 - 1e-6, (e - origin[0]) / step))
    gy = max(0.0, min(rows - 1.0 - 1e-6, (n - origin[1]) / step))
    x0, y0 = int(gx), int(gy)
    fx, fy = gx - x0, gy - y0
    h00, h10 = heights[y0][x0], heights[y0][x0 + 1]
    h01, h11 = heights[y0 + 1][x0], heights[y0 + 1][x0 + 1]
    h = (h00 * (1 - fx) * (1 - fy) + h10 * fx * (1 - fy) + h01 * (1 - fx) * fy + h11 * fx * fy)
    # Level the service yard, preserve the planning grid and add low peripheral dunes.
    edge = max(0, abs(e - 300) - 330, abs(n - 180) - 210)
    ramp = min(1, edge / 175)
    undulation = math.sin(e / 37) * math.cos(n / 41) + 0.42 * math.sin((e + n) / 23)
    h += (0.36 + 6.5 * ramp) * undulation
    h *= min(1, max(0, (n - 10) / 30))
    if 210 <= e <= 430 and 340 <= n <= 470:
        h = 0
    return h


# ---------------- 网格装配 ----------------
class MeshBuilder:
    """收集多个几何体到一个 glTF mesh（按材质分组为 primitives）。"""

    def __init__(self):
        self.material_verts = {}   # mat_idx -> list[(x,y,z,nx,ny,nz)]
        self.material_tris = {}    # mat_idx -> list[(a,b,c)]

    def add_box(self, mat, center, size, rx_deg=0.0, rz_deg=0.0):
        """轴对齐盒：center 中心、size 全长；rx 绕 X、rz 绕 Z（度），先 rx 后 rz。"""
        cx, cy, cz = center
        sx, sy, sz = (s / 2 for s in size)
        corners = [(x, y, z) for x in (-sx, sx) for y in (-sy, sy) for z in (-sz, sz)]
        # 六个面：每面 4 顶点索引（corners 下标）+ 外法线
        faces = [
            ((0, 1, 3, 2), (0.0, 1.0, 0.0)),    # +Y
            ((5, 4, 6, 7), (0.0, -1.0, 0.0)),   # -Y
            ((4, 0, 2, 6), (0.0, 0.0, 1.0)),    # +Z? 由 rx/rz 旋转统一处理，符号按面定义
            ((1, 5, 7, 3), (0.0, 0.0, -1.0)),
            ((2, 3, 7, 6), (1.0, 0.0, 0.0)),
            ((4, 5, 1, 0), (-1.0, 0.0, 0.0)),
        ]
        rx, rz = math.radians(rx_deg), math.radians(rz_deg)

        def rot(v):
            x, y, z = v
            # 绕 X：y' = y cos − z sin；z' = y sin + z cos
            y1 = y * math.cos(rx) - z * math.sin(rx)
            z1 = y * math.sin(rx) + z * math.cos(rx)
            # 绕 Z：x' = x cos − y sin；y' = x sin + y cos
            x2 = x * math.cos(rz) - y1 * math.sin(rz)
            y2 = x * math.sin(rz) + y1 * math.cos(rz)
            return (x2, y2, z1)

        for idxs, _normal in faces:
            base = len(self.material_verts[mat])
            p0, p1, p2 = rot(corners[idxs[0]]), rot(corners[idxs[1]]), rot(corners[idxs[2]])
            ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
            vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
            nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
            ln = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            normal = (nx / ln, ny / ln, nz / ln)
            for i in idxs:
                p = rot(corners[i])
                self.material_verts[mat].append((p[0] + cx, p[1] + cy, p[2] + cz, *normal))
            a, b, c, d = idxs
            self.material_tris[mat].extend([
                (base, base + 1, base + 2), (base, base + 2, base + 3)
            ])

    def add_grid(self, mat, origin, step, heights, subdiv=SUBDIV, extent=(700.0, 500.0)):
        """沙丘地面：高程网格细分网格，xyz=[E,U,-N]。"""
        rows, cols = len(heights), len(heights[0])
        ex = extent[0]
        ny = extent[1]
        nx_count = int(ex / step * (cols - 1) / (cols - 1))  # 保持与网格同覆盖：cols 格
        cols_n = (cols - 1) * subdiv + 1
        rows_n = (rows - 1) * subdiv + 1
        base = len(self.material_verts[mat])
        for j in range(rows_n):
            for i in range(cols_n):
                e = origin[0] + i * step / subdiv
                n = origin[1] + j * step / subdiv
                if e > ex + step:
                    continue
                if n > ny + step:
                    continue
                h = terrain_height(e, n, heights, origin, step)
                self.material_verts[mat].append((e, h, -n))
        def vid(i, j):
            return base + j * cols_n + i
        for j in range(rows_n - 1):
            for i in range(cols_n - 1):
                e = origin[0] + i * step / subdiv
                n = origin[1] + j * step / subdiv
                if e + step / subdiv > ex + step or n + step / subdiv > ny + step:
                    continue
                a, b, c, d = vid(i, j), vid(i + 1, j), vid(i + 1, j + 1), vid(i, j + 1)
                self.material_tris[mat].extend([(a, b, c), (a, c, d)])
        _compute_normals(self.material_verts[mat], self.material_tris[mat], base)


def _compute_normals(verts, tris, base):
    for i in range(base, len(verts)):
        verts[i] = (verts[i][0], verts[i][1], verts[i][2], 0.0, 1.0, 0.0)
    acc = {}
    for (a, b, c) in tris:
        va, vb, vc = verts[a], verts[b], verts[c]
        ux, uy, uz = vb[0] - va[0], vb[1] - va[1], vb[2] - va[2]
        wx, wy, wz = vc[0] - va[0], vc[1] - va[1], vc[2] - va[2]
        nx, ny, nz = uy * wz - uz * wy, uz * wx - ux * wz, ux * wy - uy * wx
        for idx in (a, b, c):
            px, py, pz = acc.get(idx, (0.0, 0.0, 0.0))
            acc[idx] = (px + nx, py + ny, pz + nz)
    for idx, (nx, ny, nz) in acc.items():
        length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
        x, y, z = verts[idx][:3]
        verts[idx] = (x, y, z, nx / length, ny / length, nz / length)


# ---------------- glTF 写出 ----------------
def build_glb(builder: MeshBuilder, node_specs) -> bytes:
    """node_specs: [(name, mesh_idx, translation)]；mesh 由 builder 全量生成。"""
    positions, normals, indices, views, accessors, prims_by_mesh = [], [], [], [], [], []
    bin = bytearray()

    def add_view(data, target):
        off = len(bin)
        bin.extend(data)
        while len(bin) % 4:
            bin.append(0)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), "target": target})
        return len(views) - 1

    def add_accessor(view_idx, comptype, count, minmax=None, kind="VEC3"):
        acc = {"bufferView": view_idx, "componentType": comptype, "count": count, "type": kind}
        if minmax is not None:
            acc["min"], acc["max"] = minmax
        accessors.append(acc)
        return len(accessors) - 1

    mesh_prims = []
    for mat in sorted(builder.material_verts):
        verts = builder.material_verts[mat]
        tris = builder.material_tris[mat]
        if not tris:
            continue
        pos = b"".join(struct.pack("<3f", *v[:3]) for v in verts)
        nor = b"".join(struct.pack("<3f", *v[3:]) for v in verts)
        idx = b"".join(struct.pack("<3H", *t) for t in tris)
        pv = add_view(pos, 34962)
        nv = add_view(nor, 34962)
        iv = add_view(idx, 34963)
        xs = [v[0] for v in verts]; ys = [v[1] for v in verts]; zs = [v[2] for v in verts]
        pa = add_accessor(pv, 5126, len(verts), ([min(xs), min(ys), min(zs)], [max(xs), max(ys), max(zs)]))
        na = add_accessor(nv, 5126, len(verts))
        # 索引必须为 SCALAR / UNSIGNED_SHORT（与上方 "<3H" 打包一致）
        ia = add_accessor(iv, 5123, len(tris) * 3, kind="SCALAR")
        mesh_prims.append({"mat": mat, "pa": pa, "na": na, "ia": ia})

    # 所有材质分组进入同一个 mesh 的多个 primitive，避免节点引用不存在的 mesh 下标
    prims = []
    for p in mesh_prims:
        prims.append({"attributes": {"POSITION": p["pa"], "NORMAL": p["na"]},
                      "indices": p["ia"], "material": p["mat"]})
    meshes = [{"primitives": prims}]

    nodes = []
    for i, (name, _mesh_idx_unused, translation) in enumerate(node_specs):
        node = {"name": name, "translation": [round(t, 3) for t in translation]}
        if i == 0:
            node["mesh"] = 0
        nodes.append(node)

    gltf = {
        "asset": {"version": "2.0", "generator": "pv-om-loop procedural builder"},
        "scene": 0,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": [
            {
                "name": m["name"],
                "pbrMetallicRoughness": {
                    "baseColorFactor": m["baseColorFactor"],
                    "roughnessFactor": m.get("roughnessFactor", 1.0),
                    "metallicFactor": m.get("metallicFactor", 0.0),
                },
            }
            for m in MATERIALS[:max(8, 1+max(p["mat"] for p in mesh_prims))]
        ],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(bin)}],
    }
    return _glb_container(gltf, bytes(bin))


def _glb_container(gltf: dict, bin: bytes) -> bytes:
    json_data = json.dumps(gltf, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    while len(json_data) % 4:
        json_data += b" "
    while len(bin) % 4:
        bin += b"\x00"
    total = 12 + 8 + len(json_data) + 8 + len(bin)
    out = struct.pack("<III", 0x46546C67, 2, total)
    out += struct.pack("<II", len(json_data), 0x4E4F534A) + json_data
    out += struct.pack("<II", len(bin), 0x004E4942) + bin
    return out


# ---------------- 场地与无人机 ----------------
def build_site() -> bytes:
    terrain = terrain_build(None)
    heights, origin, step = terrain["heightsM"], terrain["originXY"], terrain["stepM"]
    b = MeshBuilder()
    for m in range(len(MATERIALS)):
        b.material_verts[m] = []
        b.material_tris[m] = []
    SAND, PANEL, ROAD, DOCK = 0, 1, 3, 4
    def y(x, n):
        return terrain_height(x, n, heights, origin, step)

    # The centre has 10 m spacing for support foot placement. Coarsen at the horizon.
    def axis(length):
        return [-3000, -1500, -800, -500, -300, -175, -100, -75] + list(
            range(-50, length+51, 10)) + [length+k for k in (75, 100, 175, 300, 500, 800, 1500, 3000)]

    east, north = axis(600), axis(400)
    verts, tris = b.material_verts[SAND], b.material_tris[SAND]
    for j, n in enumerate(north):
        for i, x in enumerate(east):
            a = len(verts)
            verts.append((x, y(x, n), -n))
            if i and j:
                c = a - len(east)
                tris.extend([(c-1, c, a), (c-1, a, a-1)])
    _compute_normals(verts, tris, 0)
    specs = [("Terrain", 0, (0, 0, 0))]
    for name, cx, cy in ARRAYS:
        specs.append((f"ARRAY_{name}", 0, (cx, y(cx, cy), -cy)))
        # Lightweight rows for standalone GLB consumers. The viewer replaces them with racks.
        for j in range(10):
            n = cy + (j-4.5)*10
            for i in (-1, 1):
                x = cx + i*37
                b.add_box(PANEL, (x, y(x, n)+2.2, -n), (72, .055, 4.58), rx_deg=TILT_DEG)
        for x in (cx-42, cx, cx+42):
            n = cy-54
            pad = y(x,n)
            b.add_box(2, (x,pad+.1,-n), (6,.46,2.6))
            b.add_box(7, (x,pad+1.45,-n), (5.4,2.28,2.15))
            b.add_box(5, (x,pad+2.65,-n), (5.65,.13,2.32))
            for i in range(5):
                b.add_box(2, (x-1.4,pad+1.12+.19*i,-n+1.09), (1.58,.115,.04))
            b.add_box(5, (x+1,pad+1.45,-n+1.096), (.027,2.17,.05))
    for name, dx, dy in DOCKS:
        b.add_box(DOCK, (dx,.35,-dy), (2.1,.7,1.85))
        specs.append((f"DOCK_{name}", 0, (dx,0,-dy)))
    specs.append(("ROAD_MAIN", 0, (300,0,0)))
    b.add_box(ROAD, (300,-.04,0), (640,.12,7))
    # Simplified standalone representation of industrial.glb, on the north service road.
    # The viewer hides this material group after loading the detailed compound.
    x0,n0 = 320,404
    specs.append(("IndustrialYard", 0, (x0,0,-n0)))
    def block(m,x,n,z,w,d,h):
        b.add_box(m,(x0+x,z,-n0-n),(w,h,d))
    block(8,0,0,-.36,184,112,.72)
    block(9,0,0,.025,10,112,.05)
    block(9,0,1,.035,174,7,.07)
    for x,n,w,d,h in [(-40,-16,45,16,11),(-72,-22,15,28,7.65),
                      (-11,-51,7,5,3.4),(-62,31,36,24,8.4),(-24,33,28,19,6.8),(46,39,67,12,6.6)]:
        block(10,x,n,h/2,w,d,h)
        block(11 if x in (-40,-24,-11) else 8,x,n,h+.25,w+1,d+1,.5)
        for row in range(3 if x==-40 else 2 if x==-72 else 1):
            block(9,x,n-d/2,2.4+row*3.55,w*.87,.22,1.45)
    for n in (9,17,25):
        for i in range(8):
            x=15+i*8.7
            block(10,x,n,1.8,6.3,2.7,3.6)
            block(9,x-2,n,3.65,1.8,1.2,.14)
    for x in (15,29,43):
        block(9,x,-15,2.6,8,6,5.2)
        for t in (-2,0,2):
            block(9,x+t,-16,6,.52,.52,2.3)
    for n in (-25,-39):
        for x in (12,29,46,63,80):
            block(9,x,n,5.5,.66,.66,11)
        block(9,46,n,11.4,69,.57,.9)
    for x in range(16,80,5):
        block(9,x,-32,2.62,.69,1.6,5.24)
    return build_glb(b, specs)


def build_drone() -> bytes:
    b = MeshBuilder()
    for m in range(len(MATERIALS)):
        b.material_verts[m] = []
        b.material_tris[m] = []
    BODY, ROTOR = 5, 6
    b.add_box(BODY, (0.0, 0.0, 0.0), (1.8, 0.6, 1.4))
    for sx in (-1.0, 1.0):
        for sz in (-1.0, 1.0):
            b.add_box(BODY, (sx * 0.7, -0.1, sz * 0.55), (0.9, 0.18, 0.18))
            b.add_box(ROTOR, (sx * 1.1, 0.35, sz * 0.9), (1.5, 0.08, 0.22), rz_deg=0.0)
    specs = [("DRONE", 0, (0.0, 0.0, 0.0))]
    return build_glb(b, specs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "web" / "public" / "vendor" / "models"))
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    site = build_site()
    drone = build_drone()
    (out / "site.glb").write_bytes(site)
    (out / "drone.glb").write_bytes(drone)
    print(f"site.glb  {len(site):,} bytes")
    print(f"drone.glb {len(drone):,} bytes")
    print(f"输出目录：{out}")


if __name__ == "__main__":
    main()
