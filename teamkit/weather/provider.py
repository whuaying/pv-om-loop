"""D 组。固定历史回放。绝不读取主站模拟实况作为 EC 预报。"""
def build(site):
    return dict(source="mock", model="fixture", issuedAt="2026-12-16T00:00:00Z",
                fetchedAt="2026-12-16T01:00:00Z", revision="W1",
                windows=[dict(start="2026-12-16T01:00:00Z", end="2026-12-16T04:00:00Z",
                              wind10mMs=4.2, gustMs=None, rainMm=0, temp2mC=-6.0,
                              advisory="normal", reason="固定模拟窗口")])
