# -*- coding: utf-8 -*-
"""
程序化生成演示场地 GLB（纯标准库，无 Blender / numpy）。

- 场地 site.glb：沙丘地面（terrain.provider 高程网格双线性细分 + 确定性沙纹）、
  6 个倾斜方阵（节点名 ARRAY_A01…A06）、2 个机巢（DOCK_U01/U02）、检修道路带。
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
TILT_DEG = -20.0              # 方阵面倾角（朝南，视觉示意）

MATERIALS = [
    {"name": "sand",   "baseColorFactor": [0.85, 0.76, 0.58, 1.0], "roughnessFactor": 1.0},
    {"name": "panel",  "baseColorFactor": [0.16, 0.35, 0.62, 1.0], "roughnessFactor": 0.4, "metallicFactor": 0.2},
    {"name": "frame",  "baseColorFactor": [0.35, 0.40, 0.45, 1.0], "roughnessFactor": 0.8},
    {"name": "road",   "baseColorFactor": [0.62, 0.57, 0.47, 1.0], "roughnessFactor": 1.0},
    {"name": "dock",   "baseColorFactor": [0.13, 0.62, 0.58, 1.0], "roughnessFactor": 0.6},
    {"name": "drone",  "baseColorFactor": [0.15, 0.18, 0.22, 1.0], "roughnessFactor": 0.5},
    {"name": "rotor",  "baseColorFactor": [0.85, 0.70, 0.20, 1.0], "roughnessFactor": 0.5},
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
    h += 1.4 * math.sin(e / 37.0) * math.cos(n / 41.0) + 0.6 * math.sin((e + n) / 23.0)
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
            for m in MATERIALS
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
    b.add_grid(SAND, origin, step, heights)
    specs = []
    for (name, cx, cy) in ARRAYS:
        w, h = ARRAY_SIZE
        ground = terrain_height(cx, cy, heights, origin, step)
        # 倾斜方阵板：中心架在 ground + 2.2 m
        b.add_box(PANEL, (cx, ground + 2.2, -cy), (w, 1.0, h), rx_deg=TILT_DEG)
        specs.append((f"ARRAY_{name}", 0, (0.0, 0.0, 0.0)))
    for (name, dx, dy) in DOCKS:
        ground = terrain_height(dx, dy, heights, origin, step)
        b.add_box(DOCK, (dx, ground + 1.5, -dy), (14.0, 3.0, 10.0))
        specs.append((f"DOCK_{name}", 0, (0.0, 0.0, 0.0)))
    # 检修道路带：沿 RD1（[0,0]→[600,0]）
    b.add_box(ROAD, (300.0, 0.15, 0.0), (640.0, 0.3, 8.0))
    specs.append(("ROAD_MAIN", 0, (0.0, 0.0, 0.0)))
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
