"""Stress and integrity tests specific to the larger southern scan."""

from __future__ import annotations

import unittest

from .__main__ import evaluate_as_flown
from .dispatch import Dispatch, summary
from .flight import Weather
from .layers import Policy
from .site import Roads, Site, config


class South(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site("008", config())
        cls.engine = Dispatch(cls.site)

    def test_fixed_budget_can_be_overoptimistic(self):
        task = next(t for t in self.site.tasks if t["type"] == "routine_coverage")
        w = Weather(**self.site.cfg["stress"])
        naive = self.engine.plan("fixed", "calm", w, tasks=[task])
        served = self.engine.plan("fixed", "directional", w, tasks=[task])
        self.assertEqual(summary(served)["planned"], 1)
        self.assertGreater(summary(served)["sorties"], summary(naive)["sorties"])
        self.assertGreater(summary(served)["min_margin_wh"], 0)
        self.assertFalse(evaluate_as_flown(self.engine, naive)["audit_directional_ok"])
        self.assertTrue(evaluate_as_flown(self.engine, served)["audit_directional_ok"])
        capped = Dispatch(self.site, 8).plan("fixed", "directional", w, tasks=[task])
        self.assertEqual(summary(capped)["planned"], 0)
        self.assertIn("return_reserve", capped["unserved"][0]["reason"])
        self.assertFalse(capped["visits"])

    def test_risk_distance_tradeoff(self):
        low, high = [
            summary(self.engine.plan("nearest", roads=Roads(self.site, policy=Policy(self.site, x))))
            for x in (0.0, 0.6)
        ]
        self.assertEqual(low["contract"], high["contract"])
        self.assertEqual(low["planned"], high["planned"])
        self.assertGreater(low["low_confidence_m"], high["low_confidence_m"])
        self.assertLess(low["vehicle_m"], high["vehicle_m"])
