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
        self._assert_gltf_valid(gltf, self.site_bin)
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
        self._assert_gltf_valid(self.drone_gltf, self.drone_bin)
        self.assertLess(len(self.drone_bin), 100_000)

    def _assert_gltf_valid(self, gltf, bin_data):
        """按 glTF 2.0 约束校验访问器与节点，防止浏览器端 loader 解析失败。"""
        comp_size = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
        type_count = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}
        for acc in gltf["accessors"]:
            view = gltf["bufferViews"][acc["bufferView"]]
            elem = comp_size[acc["componentType"]] * type_count[acc["type"]]
            self.assertEqual(acc["count"] * elem, view["byteLength"],
                             f"accessor {acc} 与 bufferView 字节数不一致")
        for mesh in gltf["meshes"]:
            for prim in mesh["primitives"]:
                index_acc = gltf["accessors"][prim["indices"]]
                self.assertEqual(index_acc["type"], "SCALAR", "索引访问器必须为 SCALAR")
                self.assertIn(index_acc["componentType"], (5123, 5125))
                pos_acc = gltf["accessors"][prim["attributes"]["POSITION"]]
                self.assertLessEqual(index_acc["count"], pos_acc["count"] * 6)
        for node in gltf["nodes"]:
            if "mesh" in node:
                self.assertTrue(0 <= node["mesh"] < len(gltf["meshes"]), "节点引用了不存在的 mesh")
        for mat in gltf.get("materials", []):
            self.assertIn("pbrMetallicRoughness", mat, "材质需使用标准 pbrMetallicRoughness")

    def test_deterministic_output(self):
        site_again = builder.build_site()
        self.assertEqual(site_again, (ROOT / "web/public/vendor/models/site.glb").read_bytes(),
                         "同参数生成必须字节一致")


if __name__ == "__main__":
    unittest.main(verbosity=2)
