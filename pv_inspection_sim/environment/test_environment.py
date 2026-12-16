import json
import tempfile
import unittest
from pathlib import Path

from .coordinate_transform import pixel_to_local_enu
from .dem_loader import bilinear
from .geodata_loader import load_kml, load_vector
from .polygon_extractor import simplify_ring
from .real_reference_environment import build_image_reference_environment, write_reference_outputs
from ..integration.api import PlannerAPI
from ..integration.economics import evaluate_cost,pareto_frontier
from ..experiments.run_stage3 import make_layout
from .real_site import build_real_site


class ReferenceEnvironmentTest(unittest.TestCase):
    def test_geojson_and_kml_import_without_geospatial_dependencies(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            gj=root/'x.geojson'
            gj.write_text(json.dumps({"type":"Feature","properties":{},"geometry":{"type":"Point","coordinates":[108,40]}}),encoding='utf-8')
            self.assertEqual(len(load_vector(gj)["features"]),1)
            km=root/'x.kml'
            km.write_text('<kml><Placemark><name>a</name><Polygon><outerBoundaryIs><LinearRing><coordinates>1,2 3,2 3,4 1,2</coordinates></LinearRing></outerBoundaryIs><innerBoundaryIs><LinearRing><coordinates>1.5,2.5 2,2.5 2,3 1.5,2.5</coordinates></LinearRing></innerBoundaryIs></Polygon></Placemark></kml>',encoding='utf-8')
            geom=load_kml(km)["features"][0]["geometry"]
            self.assertEqual(geom["type"],"Polygon")
            self.assertEqual(len(geom["coordinates"]),2)

    def test_pixel_coordinates_remain_non_geographic_and_synthetic(self):
        self.assertEqual(pixel_to_local_enu((20,30),(10,40),2),[20,20])
        s=build_image_reference_environment([{"outer":[[20,20],[80,20],[80,60],[20,60]],"holes":[[[40,30],[50,30],[50,40],[40,40]]]}],
                                            image_size_px=(100,80),metres_per_pixel=.5)
        self.assertEqual(s["data_source"],"image_reference_synthetic")
        self.assertFalse(s["reference_metadata"]["georeferenced"])
        self.assertEqual(len(s["assets"]),1)
        self.assertEqual(len(s["no_fly_zones"]),1)
        self.assertIsNone(s["coordinate_system"]["origin"])

    def test_bilinear_dem_sample_and_nodata_rejection(self):
        self.assertEqual(bilinear([[0,10],[20,30]],.5,.5),15)
        with self.assertRaises(ValueError): bilinear([[0,None],[20,30]],.5,.5)

    def test_ring_simplification_keeps_closed_ring(self):
        ring=simplify_ring([[0,0],[1,.01],[2,0],[2,2],[0,2],[0,0]],.1)
        self.assertEqual(ring[0],ring[-1])
        self.assertGreaterEqual(len(ring),4)

    def test_local_mock_api_health_environment_and_plan(self):
        api=PlannerAPI()
        self.assertEqual(api.dispatch("GET","/api/planner/health")[0],200)
        s=build_image_reference_environment([{"outer":[[20,20],[80,20],[80,60],[20,60]]}],image_size_px=(100,80),metres_per_pixel=.5)
        status,stored=api.dispatch("POST","/api/planner/environment",s)
        self.assertEqual(status,201)
        status,plan=api.dispatch("POST","/api/planner/plan",{"environment_id":stored["environment_id"],"strategy":"S2"})
        self.assertEqual(status,200)
        self.assertEqual(plan["scenario_id"],s["scenario_id"])
        self.assertEqual(plan["environment_id"],s["environment_id"])
        self.assertEqual(api.dispatch("GET",f"/api/planner/result/{plan['plan_id']}")[0],200)
        status,fleet=api.dispatch("POST","/api/planner/optimize-fleet",{"environment_id":stored["environment_id"],"counts":[1,2]})
        self.assertEqual(status,200);self.assertEqual(len(fleet["candidates"]),2)

    def test_reference_outputs_write_only_requested_files(self):
        s=build_image_reference_environment([{"outer":[[20,20],[80,20],[80,60],[20,60]]}],image_size_px=(100,80),metres_per_pixel=.5)
        with tempfile.TemporaryDirectory() as td:
            write_reference_outputs(s,None,td)
            self.assertTrue((Path(td)/"environment.json").exists())
            self.assertTrue((Path(td)/"array_polygons.json").exists())

    def test_economics_requires_inputs_and_returns_pareto_candidates(self):
        plan={"metrics":{"makespan_s":3600,"effective_coverage":.95,"recharge_count":1}}
        self.assertEqual(evaluate_cost(plan,2,1,{})["status"],"cost_parameters_missing")
        params={"uav_purchase_cost":100,"base_facility_cost":50,"staff_hour_cost":10,
                "battery_replacement_cost":5,"maintenance_cost_per_year":20,"depreciation_years":5,
                "annual_missions":100}
        a=evaluate_cost(plan,2,1,params);b={**a,"estimated_annual_cost":a["estimated_annual_cost"]+10,"makespan_s":100}
        rows=[{**a,"plan_status":"feasible"},{**b,"plan_status":"feasible"}]
        self.assertEqual(pareto_frontier(rows),rows)

    def test_stage3_layout_has_no_40_task_cap_and_capacity_is_explicit(self):
        s=make_layout(50,seed=77,capacity_mw=50,uavs=4)
        self.assertEqual(len(s["tasks"]),50)
        self.assertEqual(s["assumptions"]["capacity_mw"],50)
        self.assertIn("independent of capacity label",s["assumptions"]["site_geometry_assumption"])

    def test_economic_energy_cost_uses_plan_energy_once(self):
        plan={"missions":[],"metrics":{"makespan_s":3600,"estimated_energy_wh":1000,"sorties":2}}
        params={"uav_purchase_cost":100,"base_facility_cost":50,"staff_hour_cost":10,
                "battery_replacement_cost":500,"maintenance_cost_per_year":20,"depreciation_years":5,
                "annual_missions":10,"energy_cost_per_kwh":.2,"battery_cycles_per_sortie":1,
                "battery_life_cycles":500}
        result=evaluate_cost(plan,2,1,params)
        self.assertEqual(result["estimated_energy_kwh"],1)
        self.assertEqual(result["energy_cost_per_mission"],.2)

    def test_real_site_builder_uses_georeferenced_image_dem_and_candidate_tasks(self):
        data=Path(__file__).resolve().parents[1]/"data"
        with tempfile.TemporaryDirectory() as td:
            scenario,report=build_real_site(data,td)
            self.assertEqual(scenario["environment_id"],"KUBUQI-ENV-20261128-01")
            self.assertEqual(scenario["terrain"]["resolution_m"],30)
            self.assertEqual(scenario["terrain"]["vertical_datum"],"EGM2008")
            self.assertEqual(len(scenario["assets"]),len(scenario["tasks"]))
            self.assertGreater(len(scenario["tasks"]),40)
            self.assertEqual(report["dem_valid_fraction"],1.0)
            self.assertTrue(all(a["candidate_status"]=="unverified_satellite_candidate" for a in scenario["assets"]))


if __name__=="__main__": unittest.main()
