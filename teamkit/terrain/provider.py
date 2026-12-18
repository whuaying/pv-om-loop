"""A 组。保留 sim-01 合同，单独生成版本化沙丘场景。"""
import math
import random


def build(site):
    return dict(source="mock", originXY=[0, 0], stepM=100,
                heightsM=[[0, 0, 0, 0, 0, 0, 0],
                          [0, 0, 1, 2, 1, 0, 0],
                          [0, 2, 3, 1, 0, 1, 0],
                          [0, 1, 1, 0, 1, 1, 0],
                          [0, 0, 0, 0, 0, 0, 0]],
                blockedRoadIds=[], roads=[dict(id="RD1", xy=[[0,0],[600,0]])])


def dunes(seed=42):
    """TMUCI 合成沙丘模型，适用于 KQ-SIM 六方阵布局。无实测高程。"""
    rng = random.Random(seed)
    phase_x, phase_y = rng.uniform(0, math.tau), rng.uniform(0, math.tau)
    step = 25
    heights = []
    for y in range(0, 401, step):
        heights.append([
            round(4 * math.sin(x / 48 + phase_x) * math.cos(y / 58 + phase_y)
                  + rng.uniform(-0.22, 0.22), 3)
            for x in range(0, 601, step)
        ])
    # 南侧机巢主路、方阵间两条纵路和北侧绕行路，仅用于场景几何。
    roads = [dict(id="RD1", xy=[[0, 0], [600, 0]]),
             dict(id="RD2", xy=[[200, 0], [200, 350]]),
             dict(id="RD3", xy=[[400, 0], [400, 350]]),
             dict(id="RD4", xy=[[0, 350], [600, 350]])]
    return dict(source="mock", originXY=[0, 0], stepM=step, heightsM=heights,
                roads=roads, blockedRoadIds=[])
