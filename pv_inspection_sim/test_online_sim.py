import unittest
from .core import generate_scenario
from .online_sim import OnlineSimulation, multiwaypoint_coverage
from .environment.coverage import CameraModel

class OnlineSimTests(unittest.TestCase):
    def setUp(self):
        self.scenario=generate_scenario({"width_m":120,"height_m":100,"resolution_m":10,"array_rows":1,"array_cols":2,"uav_count":1,"seed":7})

    def test_event_replan_freezes_completed_mission(self):
        sim=OnlineSimulation(self.scenario); plan=sim.start()
        task=plan["missions"][0]["task_ids"][0]
        out=sim.apply_event({"type":"urgent_task","timestamp_s":10,"completed_task_ids":[task],"asset_id":self.scenario["assets"][0]["asset_id"],"task_id":"URGENT-1"})
        self.assertEqual(out["plan_version"],2); self.assertEqual(out["mode"],"online_sim")
        self.assertTrue(out["frozen_history"]); self.assertEqual(out["event_diff"]["change_reason"],"urgent_task")
        self.assertIsInstance(out["event_diff"]["energy_margin_wh"],float)
        self.assertIn("completed",out["event_diff"]["task_status"].values())
        self.assertTrue(out["event_diff"]["frozen_task_ids"])

    def test_extreme_energy_activates_safe_degradation(self):
        sim=OnlineSimulation(self.scenario); sim.start()
        out=sim.apply_event({"type":"energy_shortage","timestamp_s":5,"remaining_energy_wh":100,
                             "uav_id":self.scenario["uavs"][0]["uav_id"]})
        self.assertTrue(out["safe_degradation"]["active"])
        self.assertFalse(out["safe_degradation"]["fake_trajectory_rendered"])

    def test_road_closure_and_clock(self):
        sim=OnlineSimulation(self.scenario); sim.start()
        out=sim.apply_event({"type":"road_closure","timestamp_s":20,"completed_task_ids":[],"zone":{"type":"polygon","polygon_xy_m":[[0,0],[30,0],[30,30],[0,30]]}})
        self.assertEqual(sim.clock.timestamp_s,20); self.assertEqual(out["plan_version"],2)

    def test_multiwaypoint_outputs_overlap_and_reshoot(self):
        panel=[[-10,-10],[10,-10],[10,10],[-10,10]]
        waypoints=[{"x_m":-5,"y_m":0,"z_m":20},{"x_m":5,"y_m":0,"z_m":20}]
        result=multiwaypoint_coverage(panel,waypoints,CameraModel(60,45,1920,2))
        self.assertIn("overlap_rate",result); self.assertIn("re_shoot_tasks",result); self.assertGreater(result["geometric_coverage"],0)

    def test_completed_task_stays_frozen_after_later_event(self):
        sim=OnlineSimulation(self.scenario); initial=sim.start()
        completed=initial["missions"][0]["task_ids"][0]
        sim.apply_event({"type":"road_closure","timestamp_s":10,"completed_task_ids":[completed],
                         "zone":{"type":"polygon","polygon_xy_m":[[0,0],[30,0],[30,30],[0,30]]}})
        second=sim.apply_event({"type":"wind_shift","timestamp_s":20,"wind_speed_mps":4})
        assigned={task_id for mission in second["missions"] for task_id in mission["task_ids"]}
        self.assertNotIn(completed,assigned)
        self.assertEqual(second["completed_task_ids"],[completed])
        self.assertEqual(len(sim.frozen_missions),1)

    def test_rejects_duplicate_and_out_of_order_completion_events(self):
        sim=OnlineSimulation(self.scenario); plan=sim.start()
        completed=plan["missions"][0]["task_ids"][0]
        with self.assertRaisesRegex(ValueError,"duplicates"):
            sim.apply_event({"type":"wind_shift","timestamp_s":10,"wind_speed_mps":4,
                             "completed_task_ids":[completed,completed]})
        with self.assertRaisesRegex(ValueError,"backwards"):
            sim.apply_event({"type":"wind_shift","timestamp_s":-1,"wind_speed_mps":4})
        with self.assertRaisesRegex(ValueError,"unknown task"):
            sim.apply_event({"type":"wind_shift","timestamp_s":10,"wind_speed_mps":4,
                             "completed_task_ids":["UNKNOWN"]})
        self.assertEqual(sim.clock.timestamp_s,0)

if __name__ == '__main__': unittest.main()
