"""B 组。GLB 未提供时保留二维视图。"""
def build(site):
    return dict(source="mock", revision="B1", modelUrl=None, fallback="2d",
                frame="glTF-Y-up", nodes={x["id"]:"ARRAY_"+x["id"] for x in site["arrays"]},
                anchors=[dict(id=d["id"], enu=d["dock"]) for d in site["fleet"]])
