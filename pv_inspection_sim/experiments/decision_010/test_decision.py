"""Independent checks for the opt-in experiments and frozen inputs."""

from __future__ import annotations

import copy
import unittest

import numpy as np

from .dispatch import Dispatch, Roads, summary
from .flight import Geometry, Rejected, Weather, segment_times
from .site import Site, config, digest


class Physics(unittest.TestCase):
    def setUp(self):
        self.u = dict(
            cruise_speed_mps=10,
            max_climb_mps=2,
            max_descent_mps=4,
            max_wind_mps=15,
            battery_wh=100,
            reserve_wh=20,
            hover_power_w=360,
            cruise_power_w=360,
            climb_wh_per_m=1,
            takeoff_land_wh=3,
        )
        self.w = Weather(6, 90, 20, 1)
        self.c = config()["flight"]

    def test_head_tail_cross_and_vertical(self):
        dt = segment_times(
            [[160, 0, 0], [-160, 0, 0], [0, 160, 0], [0, 0, 40], [0, 0, -40]],
            self.u,
            self.w,
            "directional",
            0.5,
        )
        np.testing.assert_allclose(dt, [10, 40, 20, 20, 10])

    def test_no_wind_equivalence(self):
        v = [[33, 44, 3], [0, 0, -4]]
        w = Weather(0, 300, 20, 1)
        for model in ("calm", "fixed_factor", "directional"):
            np.testing.assert_allclose(segment_times(v, self.u, w, model, 0.5), [5.5, 1])

    def test_reserve_return_and_hover(self):
        g = Geometry(np.array([[0, 0, 0], [160, 0, 0], [0, 0, 0]]), 1, 1, 1, 38, 20)
        leg = g.estimate(self.u, self.w, "directional", self.c)
        self.assertAlmostEqual(leg["flight_wh"], 10)
        self.assertAlmostEqual(leg["return_leg_wh"], 4)
        self.assertAlmostEqual(leg["margin_wh"], 70)
        with self.assertRaisesRegex(Rejected, "return_reserve"):
            g.estimate(self.u, Weather(6, 90, 20, 0.29), "directional", self.c)

    def test_climate_and_soc(self):
        self.assertLess(Weather(6, 90, -10, 0.9).usable(self.u, self.c, "directional"), 70)
        self.assertAlmostEqual(self.w.usable(self.u, self.c, "fixed_factor"), 65)
        with self.assertRaises(ValueError):
            Weather(float("nan"), 90, 20, 0.9)
        with self.assertRaises(ValueError):
            Weather(4, 90, 20, 1.5)

    def test_crosswind_and_gates(self):
        with self.assertRaises(Rejected):
            segment_times([[0, 100, 0]], self.u, Weather(11, 90, 20, 1), "directional", 0.5)
        for w in (Weather(16, 0, 20, 1), Weather(0, 0, 20, 1, "sandstorm")):
            for mode in ("calm", "fixed_factor", "directional"):
                with self.assertRaisesRegex(Rejected, "weather_gate"):
                    w.usable(self.u, self.c, mode)


class North(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site("007", config())
        cls.engine = Dispatch(cls.site)

    def test_same_contract_and_feasibility(self):
        jobs = self.site.tasks
        before = digest(jobs)
        for strategy in ("fixed", "nearest", "joint"):
            p = self.engine.plan(strategy)
            self.assertEqual(before, p["contract"])
            self.assertEqual(p["visits"][0]["level"], "L1")
            self.assertEqual(len(p["visits"]), len(jobs))
            self.assertEqual(p["home"]["node_ids"][-1], self.site.home)
            if strategy == "fixed":
                self.assertEqual(summary(p)["vehicle_m"], 0)
            t = 0.0
            for v in p["visits"]:
                self.assertGreaterEqual(v["start_s"], t)
                self.assertLessEqual(v["end_s"], v["deadline_s"])
                self.assertTrue(self.site.parking_ok(self.site.pads[v["stop"]]))
                self.assertGreaterEqual(v["min_margin_wh"], 0)
                self.assertLessEqual(v["road"]["peak_deg"], 10)
                if strategy == "joint":
                    self.assertAlmostEqual(sum(v["components"].values()), v["score"])
                    self.assertTrue(all(c["score"] >= v["score"] for c in v["alternatives"]))
                t = v["ready_s"]
        self.assertEqual(digest(jobs), before)

    def test_deadline_no_solo_l3(self):
        t = self.site.tasks[0]
        jobs = [dict(t, deadline_s=1), dict(t, task_id="L3-only", alarm_level="L3")]
        p = self.engine.plan(tasks=jobs)
        self.assertEqual(p["visits"], [])
        self.assertEqual(p["unserved"][1]["reason"], "rideshare_only")
        self.assertEqual(summary(p)["l1_unserved"], 1)

    def test_hard_road_exclusion(self):
        roads = Roads(self.site, blocked=self.site.roads)
        p = self.engine.plan("nearest", roads=roads)
        self.assertEqual(summary(p)["vehicle_m"], 0)
        self.assertIsNone(roads.route(self.site.home, "missing"))
        self.assertFalse(roads.pad_ok(dict(self.site.depot, parking_slope_deg=4.01)))
        with self.assertRaises(ValueError):
            Roads(self.site, blocked=["not-a-road"])

    def test_thermal_split_and_rollback(self):
        original = self.site.tasks
        task = next(t for t in original if t["type"] == "routine_coverage")
        p = self.engine.plan("fixed", weather=Weather(**self.site.cfg["stress"]), tasks=[task])
        self.assertGreater(summary(p)["sorties"], 1)
        self.assertEqual(summary(p)["planned"], 1)
        site = copy.copy(self.site)
        site.cfg = copy.deepcopy(site.cfg)
        site.cfg["switches"].update(joint=False, wind=False, split=False)
        p = Dispatch(site).plan(tasks=[task])
        self.assertEqual((p["strategy"], p["mode"]), ("nearest", "calm"))
        self.assertTrue(self.site.cfg["switches"]["split"])

    def test_duplicate_ids_and_storm(self):
        with self.assertRaises(ValueError):
            self.engine.plan(tasks=self.site.tasks * 2)
        p = self.engine.plan(weather=Weather(5, 0, 0, 0.8, "hail"))
        self.assertFalse(p["visits"])
        self.assertEqual({x["reason"] for x in p["unserved"]}, {"weather_gate"})
