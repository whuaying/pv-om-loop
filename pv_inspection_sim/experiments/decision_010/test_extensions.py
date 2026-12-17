"""Auditable gates, degradation and fault-injection checks for EXP-19 to EXP-22."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from .__main__ import main
from .active import active_runs, draft, optics
from .business import Business, business_runs, thresholds
from .dispatch import Dispatch, Roads, summary
from .layers import Policy, hypothetical_zone, layers
from .rolling import replan, rolling_runs
from .site import Site, config, digest


def clone(site, **flags):
    result = copy.copy(site)
    result.cfg = copy.deepcopy(site.cfg)
    result.cfg["switches"].update(flags)
    return result


class NorthExtensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = Site("007", config())
        cls.engine = Dispatch(cls.site)

    def test_evidence_and_unknowns(self):
        data = layers(self.site)
        self.assertEqual(data["enterprise_confirmed_count"], 0)
        self.assertEqual(len(data["Asset"]), 11)
        self.assertEqual(data["Terrain"]["grid"]["resolution_m"], 30)
        self.assertTrue(all(x["component_id"] is None for a in data["Asset"] for x in a["mappings"]))
        for x in data["Traversability"]["objects"] + data["Asset"] + data["Geometry"]["obstacles"]:
            self.assertTrue(
                {"source_kind", "source", "source_time", "resolution_m", "verification", "confidence"}
                <= x.keys()
            )

    def test_gsd_and_repair_gate(self):
        s = clone(self.site)
        args = s.cfg["observation"]
        self.assertFalse(optics(s, dict(args["stages"][2], defect_m=0.001))["allowed"])
        args["repair_ticket_closed"] = False
        result = [row for row, _ in active_runs(Dispatch(s))]
        self.assertEqual(result[-1]["status"], "awaiting_verified_repair")
        self.assertEqual(result[-1]["sorties"], 0)
        self.assertLess(result[2]["max_spacing_m"], result[0]["max_spacing_m"])
        self.assertLess(result[2]["area_m2"], result[1]["area_m2"])
        self.assertTrue(all(r["gsd_cm_px"] <= r["limit_cm_px"] for r in result))
        s.cfg["switches"]["active"] = False
        self.assertEqual(len(list(active_runs(Dispatch(s)))), 1)

    def test_work_order_is_never_a_command(self):
        jobs = [
            draft(self.site, "BLK-CM", k, v, closed=done)
            for k, v, done in [
                ("hotspot", 0.99, False),
                ("soiling", 0.8, False),
                ("unknown", 0.1, False),
                ("hotspot", 0.99, True),
            ]
        ]
        self.assertEqual(
            {j["channel"] for j in jobs},
            {"repair_order", "area_cleaning_advice", "human_review", "post_repair_check"},
        )
        self.assertTrue(all(not j["dispatchable"] for j in jobs))

    def test_no_unknown_edges_or_forged_permission(self):
        s = clone(self.site, confidence=False)
        road = next(iter(s.roads))
        s.cfg["map"]["overrides"]["007"][road] = None
        p = Policy(s, scale=2)
        self.assertEqual(p.scale, 0)
        self.assertFalse(p.allowed("road", road))
        self.assertFalse(p.allowed("road", "unmapped"))
        self.assertNotIn(road, {edge[1] for edge in Roads(s, policy=p).lookup.values()})
        p = Policy(s, verified_only=True)
        self.assertFalse(any(Roads(s, policy=p).pad_ok(stop) for stop in s.pads.values()))

    def test_closed_polygon_excludes_crossing_segments(self):
        s = self.site
        policy = Policy(s, zone=True)
        graph = Roads(s, policy=policy)
        self.assertLess(len(graph.lookup), len(Roads(s).lookup))
        self.assertTrue(policy.excluded(list(hypothetical_zone(s).centroid.coords)[0]))
        for a, b in graph.lookup:
            self.assertFalse(policy.excluded(s.nodes[a], s.nodes[b]))

    def test_time_does_not_include_penalty(self):
        s = self.site
        r = Roads(s, policy=Policy(s, 2))
        a, b = next(iter(r.lookup))
        x = r.route(a, b)
        self.assertGreater(x["risk_penalty_s"], 0)
        # Risk can change the selected path, so integrate the actual chosen edges.
        physical_s = 0.0
        for src, dst, rid in zip(x["node_ids"], x["node_ids"][1:], x["road_ids"]):
            _, length, limit, _, profile = next(edge for edge in s.edges[rid][src] if edge[0] == dst)
            physical_s += length * profile["derate_time_factor"] / min(limit, r.speed)
        self.assertAlmostEqual(x["travel_s"], physical_s, places=5)

    def test_roll_forward_and_noop(self):
        cases = list(rolling_runs(self.engine))
        self.assertGreaterEqual(len(cases), 7)
        self.assertTrue(all(r["unchanged"] for r, _ in cases))
        for r, d in cases:
            p = d["plan"]
            if r["event"] == "new_alarm":
                self.assertTrue(d["active_preserved"])
                self.assertTrue(p["visits"][d["preserved"]]["task_id"].startswith("SYN-L1"))
            elif r["event"] == "return_interrupted":
                self.assertIsNone(p["finish_s"])
                self.assertFalse(p["interruption"]["return_confirmed"])
                self.assertNotIn(p["interruption"]["task_id"], {v["task_id"] for v in p["visits"]})
            elif r["event"] == "road_closed":
                for v in p["visits"][d["preserved"] :]:
                    self.assertNotIn(r["road"], v["road"]["road_ids"])
                if p["home"]:
                    self.assertNotIn(r["road"], p["home"]["road_ids"])
            elif r["event"] == "weather_changed":
                self.assertGreaterEqual(p["visits"][d["preserved"]]["start_s"], d["event"]["cleared_s"])
            elif r["event"] == "energy_shortage":
                self.assertTrue(p["unserved"])
        self.assertTrue(any(r["effect"] == "no_route_impact" for r, _ in cases))
        self.assertTrue(any(r["status"] == "return_blocked" for r, _ in cases))

    def test_multiple_events_keep_urgent_alert(self):
        p = self.engine.plan("nearest")
        at = p["visits"][0]["sorties"][0]["launch_s"] + 1
        alert = dict(self.site.tasks[0], task_id="sequential-L1", release_time_s=at, deadline_s=at + 7200)
        first = replan(self.engine, p, {"type": "new_alarm", "task": alert, "at_s": at})["plan"]
        again = replan(
            self.engine,
            first,
            {"type": "weather_changed", "at_s": first["visits"][0]["ready_s"], "update": {"wind_mps": 4}},
        )["plan"]
        self.assertEqual(again["version"], 3)
        self.assertEqual(again["visits"][1]["task_id"], alert["task_id"])
        self.assertEqual(again["visits"][0], p["visits"][0])
        with self.assertRaises(ValueError):
            replan(self.engine, again, {"type": "weather_changed", "at_s": at, "update": {"wind_mps": 0}})

    def test_inflight_weather_fails_closed(self):
        p = self.engine.plan("fixed")
        first = p["visits"][0]["sorties"][0]
        event = {"type": "weather_changed", "at_s": first["launch_s"] + 5, "update": {"wind_mps": 18}}
        before = digest(p)
        result = replan(self.engine, p, event)
        self.assertEqual(result["effect"], "weather_emergency")
        self.assertEqual(result["plan"]["state"], "manual_hold")
        self.assertEqual(digest(p), before)
        with self.assertRaises(ValueError):
            replan(self.engine, p, dict(event, at_s=-1))
        d = Dispatch(clone(self.site, rolling=False))
        self.assertEqual(replan(d, p, event)["effect"], "disabled")

    def test_costs_and_equivalence(self):
        pairs = list(business_runs(self.engine))
        self.assertEqual(len({(r["contract"], r["weather_hash"]) for r, _ in pairs}), 1)
        manual = pairs[0][0]
        self.assertFalse(manual["service_matched"])
        self.assertIsNone(manual["lcc_cny"])
        self.assertLess(manual["on_time"], manual["required"])
        self.assertEqual(len(list(thresholds([p for _, p in pairs], self.site.cfg))), 6)
        for a, p in pairs[1:]:
            self.assertTrue(a["service_matched"])
            self.assertGreater(a["lcc_cny"], a["capex_cny"])
            self.assertEqual(p["plan"]["visits"][0]["level"], "L1")
        b = Business(self.site)
        self.assertGreater(b.life(100, 10, 1, 0, 1, 120), b.life(100, 10, 1, 0, 1, 60))

    def test_no_economic_override(self):
        s = clone(self.site)
        s.cfg["business"]["loss_kw"]["L2"] = 10**9
        b = Business(s)
        plan = Dispatch(s).plan(business=b)
        self.assertEqual(plan["visits"][0]["level"], "L1")
        self.assertEqual(summary(plan)["l1_unserved"], 0)

    def test_no_flight_returns_an_explicit_record(self):
        s = clone(self.site)
        s.cfg["weather"]["condition"] = "sandstorm"
        record, detail = next(rolling_runs(Dispatch(s)))
        self.assertEqual(record["planned"], 0)
        self.assertEqual(detail["effect"], "insufficient_baseline")
        self.assertEqual(detail["plan"]["visits"], [])

    def test_opt_out_is_no_write(self):
        import json

        cfg = config()
        cfg["experiments"]["17"] = False
        with tempfile.TemporaryDirectory() as root:
            f = Path(root) / "test.json"
            f.write_text(json.dumps(cfg), encoding="utf-8")
            out = Path(root) / "off"
            main(["--run", "17", "--config", str(f), "--out", str(out)])
            self.assertFalse(out.exists())
