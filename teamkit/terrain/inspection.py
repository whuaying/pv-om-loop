"""六方阵矩形场地的任务级仿真，坐标为局部 ENU 米，时间为架次内秒。

从 TMUCI 的 Planner.elevation、coverage_path、_waypoints 提取并适配。
仅支持 TeamKit 的规则地形和矩形方阵，不输出飞控指令。
"""
from math import ceil, dist, floor, isfinite, radians, tan


# 演示参数与主站决策页保持一致。视场、旁向重叠和升降速度是模拟假设。
SPEED_MPS = 8
VERTICAL_MPS = 3
ALTITUDE_M = 30
ENDURANCE_SEC = 20 * 60
RESERVE = 0.20
STRIP_SPACING_M = 2 * ALTITUDE_M * tan(radians(70 / 2)) * (1 - 0.25)
RECHECK_SEC = 45


def _finite(values):
    return all(type(x) in (int, float) and isfinite(x) for x in values)


class HeightGrid:
    """从西南角开始，列向东、行向北。超出网格不能用边缘高程代替。"""

    def __init__(self, terrain):
        self.x0, self.y0 = terrain["originXY"]
        self.step = terrain["stepM"]
        self.rows = terrain["heightsM"]
        if (not _finite([self.x0, self.y0, self.step]) or self.step <= 0
                or len(self.rows) < 2 or len(self.rows[0]) < 2
                or any(len(r) != len(self.rows[0]) or not _finite(r) for r in self.rows)):
            raise ValueError("无效高程网格")
        self.nx = len(self.rows[0]) - 1
        self.ny = len(self.rows) - 1

    def elevation(self, x, y):
        u, v = (x - self.x0) / self.step, (y - self.y0) / self.step
        if not (0 <= u <= self.nx and 0 <= v <= self.ny):
            raise ValueError("机巢或方阵超出高程网格")
        i, j = min(floor(u), self.nx - 1), min(floor(v), self.ny - 1)
        fx, fy = u - i, v - j
        south, north = self.rows[j], self.rows[j + 1]
        return ((1 - fy) * ((1 - fx) * south[i] + fx * south[i + 1])
                + fy * ((1 - fx) * north[i] + fx * north[i + 1]))

    def profile(self, a, b):
        """在网格交界处拆段，每段用地表曲线的弦高控制线性回放误差。"""
        cuts = {0.0, 1.0}
        for start, end, origin in zip(a, b, (self.x0, self.y0)):
            lo, hi = sorted(((start - origin) / self.step, (end - origin) / self.step))
            for i in range(floor(lo) + 1, ceil(hi)):
                cuts.add((origin + i * self.step - start) / (end - start))

        def point(t):
            x, y = (p + (q - p) * t for p, q in zip(a, b))
            return [x, y, self.elevation(x, y) + ALTITUDE_M]

        # 单格内双线性插值沿线段是二次函数，最大弦高出现在中点。
        # 等分 n 段可把误差缩小到原来的 1/n²，保留端点以复原每条扫线。
        cuts = sorted(cuts)
        for start, end in zip(cuts, cuts[1:]):
            z0, z1 = point(start)[2], point(end)[2]
            error = abs(point((start + end) / 2)[2] - (z0 + z1) / 2)
            count = max(1, ceil((error / 0.25) ** 0.5))
            if count > 100:
                raise ValueError("局部高程变化超出模拟范围")
            for i in range(1, count):
                yield point(start + (end - start) * i / count)
            yield point(end)


def _sweep(grid, array, dock):
    """把矩形均分为平行航带，按最近端点选择蛇形扫查的起始角。"""
    x, y, _ = array["center"]
    w, h = array["sizeM"]
    if not _finite((x, y, w, h)) or min(w, h) <= 0:
        raise ValueError("方阵几何数据无效")
    # 端部扫线位于边界内侧，须额外确认整个矩形都落在网格内。
    grid.elevation(x - w / 2, y - h / 2)
    grid.elevation(x + w / 2, y + h / 2)
    # 沿长边扫查，转向次数更少。首末条带离边界半个实际间距。
    vertical = h > w
    if vertical:
        x, y, w, h = y, x, h, w
    count = ceil(h / STRIP_SPACING_M)
    if not 1 <= count <= 100:
        raise ValueError("方阵尺寸超出模拟范围")
    dx, dy = (dock[1], dock[0]) if vertical else dock[:2]
    direction = 1 if dx <= x else -1
    for i in range(count):
        offset = (i + 0.5) * h / count - h / 2
        row = y + offset if dy <= y else y - offset
        for col in (x - direction * w / 2, x + direction * w / 2):
            yield (row, col) if vertical else (col, row)
        direction *= -1


def sortie(grid, dock, array, scenario):
    """飞过目标区并回到原机巢。停留时间在目标区内计入轨迹。"""
    if len(dock) != 3 or not _finite(dock):
        raise ValueError("无效机巢坐标")
    home = tuple(dock[:2])
    ground = grid.elevation(*home)
    if abs(ground - dock[2]) > 0.01:
        raise ValueError("机巢高度与地形基准不一致")
    targets = list(_sweep(grid, array, home))
    # 未提供组串几何。低电流复核在方阵中心做模拟停留，不推断组串经纬度。
    if scenario == "fuse":
        targets.append(tuple(array["center"][:2]))
    targets.append(home)
    points = [dict(tSec=0, enu=list(dock))]
    elapsed = length = 0.0

    def move(enu):
        nonlocal elapsed, length
        prev = points[-1]["enu"]
        distance = dist(prev, enu)
        if distance < 1e-7:
            return
        length += distance
        elapsed += max(distance / SPEED_MPS, abs(enu[2] - prev[2]) / VERTICAL_MPS)
        points.append(dict(tSec=elapsed, enu=enu))

    move([*home, ground + ALTITUDE_M])
    current = home
    for index, target in enumerate(targets):
        for p in grid.profile(current, target):
            move(p)
        if scenario == "fuse" and index == len(targets) - 2:
            elapsed += RECHECK_SEC
            points.append(dict(tSec=elapsed, enu=points[-1]["enu"].copy()))
        current = target
    move(list(dock))
    # 主站以整数秒排队，把不足一秒的余量放在降落段。其余时刻仍为架次内时间。
    for p in points[1:-1]:
        p["tSec"] = round(p["tSec"], 6)
    points[-1]["tSec"] = ceil(elapsed)
    if any(a["tSec"] >= b["tSec"] for a, b in zip(points, points[1:])):
        raise ValueError("航点时间未严格递增")
    return dict(points=points, lengthM=round(length, 2))
