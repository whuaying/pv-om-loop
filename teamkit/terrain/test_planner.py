"""离线回归。运行 python -B -m unittest teamkit.terrain.test_planner。"""
from copy import deepcopy
from datetime import timedelta
import json
from math import dist, nan
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from teamkit.terrain import demo, planner, provider
from teamkit.terrain.inspection import ALTITUDE_M, HeightGrid, STRIP_SPACING_M


def fixture(name):
    return json.loads((demo.TEAMKIT / name).read_text(encoding="utf-8"))


class SiteTest(unittest.TestCase):
    def test_frozen_teamkit(self):
        c = fixture("examples/context.json")["data"]
        self.assertEqual(provider.build(c["site"]), c["terrain"])
        result = planner.preview(c, fixture("shared/request.json"))
        result.update(schemaVersion=1, siteId=c["siteId"], siteRevision=c["siteRevision"])
        self.assertEqual(result, fixture("examples/plan.json")["data"])

    def test_dunes_revision_and_anchors(self):
        c = demo.context()
        self.assertEqual(c, demo.context())
        self.assertNotEqual(c["siteRevision"], demo.context(7)["siteRevision"])
        self.assertEqual(c["siteRevision"], c["site"]["siteRevision"])
        self.assertFalse(c["site"]["verified"])
        self.assertEqual(c["terrain"]["source"], "mock")
        self.assertEqual(len(c["site"]["arrays"]), 6)
        self.assertEqual(len(c["site"]["fleet"]), 2)
        self.assertEqual(len(c["terrain"]["roads"]), 4)
        grid = HeightGrid(c["terrain"])
        anchors = {a["id"]: a["enu"] for a in c["scene"]["anchors"]}
        for d in c["site"]["fleet"]:
            self.assertEqual(d["dock"], anchors[d["id"]])
            self.assertEqual(d["dock"][2], grid.elevation(*d["dock"][:2]))
        for a in c["site"]["arrays"]:
            self.assertAlmostEqual(a["center"][2], grid.elevation(*a["center"][:2]))

    def test_bilinear_axes_and_limits(self):
        terrain = dict(originXY=[-5, 10], stepM=10, heightsM=[[0, 10], [20, 40]])
        grid = HeightGrid(terrain)
        self.assertEqual(grid.elevation(0, 15), 17.5)
        self.assertEqual(grid.elevation(5, 10), 10)
        self.assertEqual(grid.elevation(-5, 20), 20)
        self.assertEqual(grid.elevation(5, 20), 40)
        with self.assertRaises(ValueError):
            grid.elevation(-5.1, 15)
        for patch in (dict(stepM=0), dict(heightsM=[[1], [2, 3]]), dict(heightsM=[[1, nan], [2, 3]])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                HeightGrid(dict(terrain, **patch))

    def test_export_uses_one_site_revision(self):
        with tempfile.TemporaryDirectory() as folder, patch("builtins.print"):
            path = Path(folder)
            for seed in (42, 99):
                ctx = demo.context(seed)
                demo.export(path, ctx)
                self.assertEqual(len(list(path.iterdir())), 5)
                for file in path.glob("*.json"):
                    data = json.loads(file.read_text(encoding="utf-8"))
                    self.assertEqual(data.get("data", data)["siteRevision"], ctx["siteRevision"])

    def test_linear_replay_over_a_saddle(self):
        grid = HeightGrid(dict(originXY=[0, 0], stepM=100, heightsM=[[0, 32], [32, 0]]))
        points = [[0, 0, ALTITUDE_M], *grid.profile((0, 0), (100, 100))]
        self.assertGreater(len(points), 2)
        for a, b in zip(points, points[1:]):
            x, y, z = [(u + v) / 2 for u, v in zip(a, b)]
            self.assertAlmostEqual(z - grid.elevation(x, y), ALTITUDE_M, delta=0.250001)


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        self.ctx = demo.context()
        self.jobs = fixture("shared/request.json")["jobs"]
        self.jobs += [dict(id="survey-" + a, scenario="survey", arrayId=a)
                      for a in ("A01", "A02", "A04")]

    def plan(self, devices=("U01", "U02"), jobs=None):
        return planner.schedule(self.ctx, self.jobs if jobs is None else jobs, devices, self.ctx["asOf"])

    def set_limit(self, seconds):
        end = planner.instant(self.ctx["asOf"]) + timedelta(seconds=seconds)
        self.ctx["forecast"]["windows"][0]["end"] = end.strftime("%Y-%m-%dT%H:%M:%SZ")

    def test_serial_parallel_conservation_and_purity(self):
        inputs = deepcopy((self.ctx, self.jobs))
        dual = self.plan()
        self.assertEqual(dual, self.plan(["U02", "U01"]))
        self.assertEqual((self.ctx, self.jobs), inputs)
        self.assertEqual(dual["routes"][0]["arrayId"], "A03")
        self.assertEqual({r["droneId"] for r in dual["routes"] if r["startSec"] == 0}, {"U01", "U02"})
        for devices in (["U01", "U02"], ["U01"], ["U02"], []):
            p = self.plan(devices)
            self.assertCountEqual([r["jobId"] for r in p["routes"] + p["pending"]],
                                  [j["id"] for j in self.jobs])
            if not devices:
                self.assertEqual(p["routes"], [])
                self.assertEqual({r["reason"] for r in p["pending"]}, {"NO_DEVICE"})
                self.assertEqual(p["makespanSec"], 0)
                continue
            self.assertFalse(p["pending"])
            self.assertEqual({r["droneId"] for r in p["routes"]}, set(devices))
            if len(devices) == 1:
                self.assertLess(dual["makespanSec"], p["makespanSec"])
            free = dict.fromkeys(devices, 0)
            for r in p["routes"]:
                self.assertEqual(free[r["droneId"]], r["startSec"])
                free[r["droneId"]] = r["endSec"]
            self.assertEqual(max(free.values()), p["makespanSec"])

    def test_route_replay_and_strip_extent(self):
        grid = HeightGrid(self.ctx["terrain"])
        docks = {d["id"]: d["dock"] for d in self.ctx["site"]["fleet"]}
        arrays = {a["id"]: a for a in self.ctx["site"]["arrays"]}
        for route in self.plan()["routes"]:
            pts, area = route["points"], arrays[route["arrayId"]]
            self.assertEqual(pts[0], dict(tSec=0, enu=docks[route["droneId"]]))
            self.assertEqual(pts[-1]["enu"], pts[0]["enu"])
            self.assertEqual(pts[-1]["tSec"], route["endSec"] - route["startSec"])
            self.assertLessEqual(pts[-1]["tSec"], 960)
            x, y, _ = area["center"]
            w, h = area["sizeM"]
            edges = [set(), set()]
            length = 0
            holds = []
            for p, q in zip(pts, pts[1:]):
                dt = q["tSec"] - p["tSec"]
                self.assertGreater(dt, 0)
                a, b = p["enu"], q["enu"]
                length += dist(a, b)
                self.assertLessEqual(dist(a, b), 8 * dt + 1e-5)
                self.assertLessEqual(abs(a[2] - b[2]), 3 * dt + 1e-5)
                if a == b:
                    self.assertEqual(a[:2], [x, y])
                    holds.append(round(dt))
                for index, edge in enumerate((x - w / 2, x + w / 2)):
                    if a[0] == edge and y - h / 2 <= a[1] <= y + h / 2:
                        edges[index].add(a[1])
            self.assertAlmostEqual(route["lengthM"], length, delta=0.005001)
            self.assertEqual(holds, [45] if area["id"] == "A03" else [])
            rows = sorted(edges[0] & edges[1])
            self.assertGreaterEqual(len(rows), 4)
            self.assertLessEqual(rows[0] - (y - h / 2), STRIP_SPACING_M / 2)
            self.assertLessEqual(y + h / 2 - rows[-1], STRIP_SPACING_M / 2)
            self.assertTrue(all(b - a <= STRIP_SPACING_M for a, b in zip(rows, rows[1:])))
            for p, q in zip(pts[1:-2], pts[2:-1]):
                for k in (0, 0.25, 0.5, 0.75, 1):
                    e, n, u = [a + (b - a) * k for a, b in zip(p["enu"], q["enu"])]
                    self.assertAlmostEqual(u - grid.elevation(e, n), ALTITUDE_M, delta=0.250001)

    def test_priority_and_short_window(self):
        self.set_limit(530)
        dual = self.plan(jobs=self.jobs[::-1])
        self.assertEqual(len(dual["routes"]), 6)
        self.assertEqual(dual["routes"][0]["arrayId"], "A03")
        self.assertLessEqual(dual["makespanSec"], 530)
        single = self.plan(["U01"])
        self.assertTrue(single["pending"])
        self.assertEqual({p["reason"] for p in single["pending"]}, {"WINDOW_END"})
        self.assertEqual(single["routes"][0]["arrayId"], "A03")
        self.assertCountEqual([r["jobId"] for r in single["routes"] + single["pending"]],
                              [j["id"] for j in self.jobs])

    def test_window_boundary_and_conflicts(self):
        jobs = self.jobs[:1]
        duration = self.plan(jobs=jobs)["makespanSec"]
        self.set_limit(duration)
        self.assertFalse(self.plan(jobs=jobs)["pending"])
        self.set_limit(duration - 1)
        self.assertEqual(self.plan(jobs=jobs)["pending"][0]["reason"], "WINDOW_END")
        self.set_limit(900)
        windows = self.ctx["forecast"]["windows"]
        windows.append(dict(windows[0], start="2026-12-16T02:00:30Z"))
        self.assertEqual(self.plan(jobs=jobs)["pending"][0]["reason"], "WINDOW_END")
        windows[1]["start"] = self.ctx["asOf"]
        self.assertEqual(self.plan(jobs=jobs)["pending"][0]["reason"], "WEATHER_REVIEW")

    def test_weather_fails_closed(self):
        forecast = self.ctx["forecast"]
        w = forecast["windows"][0]
        cases = [dict(windows=[]), dict(fetchedAt="2026-12-16T03:00:00Z"),
                 dict(issuedAt="2026-12-16T02:00:00Z")]
        for patch in (dict(advisory="review"), dict(advisory="unknown"), dict(wind10mMs=None),
                      dict(wind10mMs=nan), dict(rainMm=-1), dict(end=self.ctx["asOf"])):
            cases.append(dict(windows=[dict(w, **patch)]))
        for change in cases:
            with self.subTest(change=change):
                self.ctx["forecast"] = dict(forecast, **change)
                p = self.plan()
                self.assertFalse(p["routes"])
                self.assertEqual([x["reason"] for x in p["pending"]], ["WEATHER_REVIEW"] * 6)

    def test_endurance_and_alternative_dock(self):
        self.ctx["terrain"] = dict(originXY=[0, 0], stepM=1000, heightsM=[[0] * 7] * 2)
        self.ctx["site"]["fleet"] = [dict(id="U01", dock=[0, 0, 0]), dict(id="U02", dock=[6000, 0, 0])]
        self.ctx["site"]["arrays"][2]["center"] = [5500, 100, 0]
        self.assertEqual(self.plan(["U01"], self.jobs[:1])["pending"][0]["reason"], "BATTERY")
        self.assertEqual(self.plan(jobs=self.jobs[:1])["routes"][0]["droneId"], "U02")

    def test_repeated_area_not_concurrent_and_bounded_batch(self):
        jobs = [dict(self.jobs[1], id=str(i)) for i in range(100)]
        p = self.plan(jobs=jobs)
        self.assertCountEqual([r["jobId"] for r in p["routes"] + p["pending"]], [j["id"] for j in jobs])
        self.assertTrue(p["pending"])
        for a, b in zip(p["routes"], p["routes"][1:]):
            self.assertLessEqual(a["endSec"], b["startSec"])

    def test_empty_and_invalid_inputs(self):
        self.assertEqual(self.plan(jobs=[])["routes"], [])
        for devices in (["U03"], ["U01", "U01"]):
            with self.assertRaises(ValueError):
                self.plan(devices)
        for jobs in (self.jobs * 2, [dict(self.jobs[0], arrayId="unknown")]):
            with self.assertRaises(ValueError):
                self.plan(jobs=jobs)
        self.ctx["site"]["fleet"][0]["dock"][2] += 1
        with self.assertRaises(ValueError):
            self.plan()

    def test_whole_array_must_fit_grid(self):
        self.ctx["site"]["arrays"][2]["center"][1] = 49
        with self.assertRaises(ValueError):
            self.plan()


if __name__ == "__main__":
    unittest.main()
