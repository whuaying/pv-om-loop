# -*- coding: utf-8 -*-
"""程序化 GLB 生成器回归：结构合法、节点命名符合 TeamKit B 组合同、体积可控。"""
import importlib.util
import json
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("build_scene_glb", ROOT / "backend" / "tools" / "build_scene_glb.py")
builder = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(builder)


def parse_glb(path: Path):
    data = path.read_bytes()
    magic, version, total = struct.unpack("<III", data[:12])
    assert magic == 0x46546C67 and version == 2 and total == len(data)
    jlen, jtype = struct.unpack("<II", data[12:20])
    gltf = json.loads(data[20:20 + jlen].decode("utf-8"))
    blen, btype = struct.unpack("<II", data[20 + jlen:28 + jlen])
    bin_data = data[28 + jlen:28 + jlen + blen]
    return gltf, bin_data


class SceneGlbTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site_gltf, cls.site_bin = parse_glb(ROOT / "web/public/vendor/models/site.glb")
        cls.drone_gltf, cls.drone_bin = parse_glb(ROOT / "web/public/vendor/models/drone.glb")

    def test_site_nodes_named_by_contract(self):
        names = {n.get("name") for n in self.site_gltf["nodes"]}
        for array in ("A01", "A02", "A03", "A04", "A05", "A06"):
            self.assertIn(f"ARRAY_{array}", names)
        self.assertIn("DOCK_U01", names)
        self.assertIn("DOCK_U02", names)

    def test_site_structures_consistent(self):
        gltf = self.site_gltf
        for mesh in gltf["meshes"]:
            for prim in mesh["primitives"]:
                pa = gltf["accessors"][prim["attributes"]["POSITION"]]
                self.assertTrue(0 <= pa["bufferView"] < len(gltf["bufferViews"]))
                view = gltf["bufferViews"][pa["bufferView"]]
                end = view["byteOffset"] + view["byteLength"]
                self.assertLessEqual(end, len(self.site_bin))
                self.assertTrue(pa["min"] and pa["max"], "POSITION 需带 min/max")
        # 场地尺寸：E 覆盖约 [-50, 700] 米
        self.assertLess(self.site_bin.__len__(), 500_000, "场地 GLB 应小于 500KB")

    def test_drone_node_and_size(self):
        names = {n.get("name") for n in self.drone_gltf["nodes"]}
        self.assertIn("DRONE", names)
        self.assertLess(len(self.drone_bin), 100_000)

    def test_deterministic_output(self):
        site_again = builder.build_site()
        self.assertEqual(site_again, (ROOT / "web/public/vendor/models/site.glb").read_bytes(),
                         "同参数生成必须字节一致")


if __name__ == "__main__":
    unittest.main(verbosity=2)
