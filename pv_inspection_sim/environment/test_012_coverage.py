import unittest

from .asset_registry import SpatialAsset, SpatialAssetRegistry, enu_to_utm, utm_to_enu
from .coverage import CameraModel, CameraPose, evaluate_coverage
from ..online_sim import multiwaypoint_coverage


class RegistryAndCoverageTests(unittest.TestCase):
    def test_coordinate_roundtrip_and_provenance_guard(self):
        origin = [723000.0, 4500000.0]
        self.assertEqual(enu_to_utm(utm_to_enu([723012, 450034], origin), origin), [723012.0, 450034.0])
        with self.assertRaises(ValueError):
            SpatialAsset("A", "array", "synthetic_business_demo", "ENU-m", [[0, 0], [1, 0], [1, 1]], "S", electrical_mapping={"string": "real"})

    def test_registry_allows_verified_ledger_replacement(self):
        reg = SpatialAssetRegistry(station_id="S", enu_origin_utm_m=[723000, 4500000])
        reg.register(SpatialAsset("IMG-A", "array", "remote_sensing_estimated", "ENU-m", [[0, 0], [10, 0], [10, 10]], "S", source_ref="image.tif"))
        updated = reg.replace_from_enterprise_ledger("IMG-A", {"inverter": "INV-1", "string": "STR-1"}, verified=True)
        self.assertEqual(updated.provenance, "enterprise_verified")
        self.assertEqual(updated.electrical_mapping["inverter"], "INV-1")

    def test_nadir_frustum_reports_geometric_and_effective_coverage(self):
        panel = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
        camera = CameraModel(90, 60, 1920, 2.0)
        result = evaluate_coverage(panel, camera, CameraPose(0, 0, 20))
        self.assertGreater(result["geometric_coverage"], 0.9)
        self.assertAlmostEqual(result["effective_observation_coverage"], result["geometric_coverage"])
        self.assertTrue(result["simulation_assumption"])

    def test_low_quality_creates_missed_zone(self):
        panel = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
        result = evaluate_coverage(panel, CameraModel(90, 60, 1920, 2.0, max_view_angle_deg=20), CameraPose(0, 0, 20, pitch_from_nadir_deg=30), occluded_fraction=.25)
        self.assertGreater(result["missed_or_low_quality_zones"], 0.25)
        self.assertLess(result["effective_observation_coverage"], result["geometric_coverage"])

    def test_coverage_rejects_invalid_inputs_and_reports_low_quality_misses(self):
        panel = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
        camera = CameraModel(90, 60, 1920, 2.0)
        pose = CameraPose(0, 0, 20)
        for grid, limit in ((0, 12), (40, -1), (40, 1.5)):
            with self.assertRaises(ValueError):
                multiwaypoint_coverage(panel, [{"x_m": 0, "y_m": 0, "z_m": 20}], camera,
                                       grid=grid, max_reshoot_tasks=limit)
        with self.assertRaises(ValueError):
            evaluate_coverage([[0, 0], [1, 1], [2, 2]], camera, pose)
        with self.assertRaises(ValueError):
            evaluate_coverage(panel, CameraModel(180, 60, 1920, 2.0), pose)
        result = multiwaypoint_coverage(panel, [{"x_m": 0, "y_m": 0, "z_m": 20}], camera,
                                        occluded_fraction=0.5)
        self.assertLess(result["effective_observation_coverage"], 0.98)
        self.assertGreater(result["missed_or_low_quality_zones"], 0)
        self.assertTrue(result["re_shoot_tasks"])

    def test_empty_sample_grid_is_rejected(self):
        with self.assertRaises(ValueError):
            multiwaypoint_coverage([[0, 0], [1, 0], [0, 1]],
                                   [{"x_m": 0, "y_m": 0, "z_m": 10}],
                                   CameraModel(60, 45, 1000, 2), grid=1)

    def test_multiwaypoint_respects_camera_quality_and_empty_reshoot_limit(self):
        panel = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
        waypoints = [{"x_m": 0, "y_m": 0, "z_m": 20}]
        low_quality = multiwaypoint_coverage(panel, waypoints, CameraModel(90, 60, 1920, 20))
        self.assertEqual(low_quality["effective_observation_coverage"], 0)
        self.assertEqual(low_quality["missed_or_low_quality_zones"], 1)
        self.assertTrue(low_quality["re_shoot_tasks"])
        no_reshoot = multiwaypoint_coverage(panel, [], CameraModel(90, 60, 1920, 2), max_reshoot_tasks=0)
        self.assertEqual(no_reshoot["re_shoot_tasks"], [])


if __name__ == "__main__":
    unittest.main()
