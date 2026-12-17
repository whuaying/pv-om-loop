"""B 组。GLB 由主站程序化生成（backend/tools/build_scene_glb.py）并同源托管；缺失时调用方回退二维。"""
def build(site):
    return dict(source="mock", revision="B2",
                modelUrl="/vendor/models/site.glb", droneUrl="/vendor/models/drone.glb",
                fallback="2d", frame="glTF-Y-up",
                nodes={x["id"]: "ARRAY_" + x["id"] for x in site["arrays"]},
                anchors=[dict(id=d["id"], enu=d["dock"]) for d in site["fleet"]])
