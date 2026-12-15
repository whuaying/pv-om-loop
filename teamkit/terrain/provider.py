"""A 组。固定网格仅供接口联调，地形高度相对演示原点。"""
def build(site):
    return dict(source="mock", originXY=[0, 0], stepM=100,
                heightsM=[[0, 0, 0, 0, 0, 0, 0],
                          [0, 0, 1, 2, 1, 0, 0],
                          [0, 2, 3, 1, 0, 1, 0],
                          [0, 1, 1, 0, 1, 1, 0],
                          [0, 0, 0, 0, 0, 0, 0]],
                blockedRoadIds=[], roads=[dict(id="RD1", xy=[[0,0],[600,0]])])
