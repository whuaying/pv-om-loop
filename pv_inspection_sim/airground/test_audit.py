"""Regression cases found while auditing the mobile-nest demonstration."""
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path

from . import (build_scenario, cost_drivers, replan_closed_loop, render_replay_html,
               run_closed_loop, screen_alarms)
from .airground import _elevation
from .closure import grade_plan
from .console import render_inspection_console


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.site = build_scenario()
        cls.d = run_closed_loop(cls.site, screened=True)

    def test_reject_keeps_history_and_does_not_double_credit(self):
        first = self.d['sorties'][0]
        tid = first['task_ids'][0]
        before = copy.deepcopy(self.d)
        p = replan_closed_loop(self.site, self.d, dict(type='evidence_rejected',
                               timestamp_s=first['end_s'] + 1, task_id=tid))
        ev = [e for e in p['evidence'] if e['task_id'] == tid]
        self.assertEqual([(e['attempt'], e['accepted']) for e in ev], [(1, False), (2, True)])
        self.assertIn('reviewer_rejected_evidence', ev[0]['reasons'])
        self.assertEqual(len(p['sorties']), sum(e['event'] == 'takeoff' for e in p['events']))
        self.assertEqual(p['events'], sorted(p['events'], key=lambda x: x['timestamp_s']))
        self.assertEqual(before, self.d)
        again = replan_closed_loop(self.site, p, dict(type='evidence_rejected',
                                 timestamp_s=p['metrics']['makespan_s']+1, task_id=tid))
        self.assertEqual([(e['attempt'], e['accepted']) for e in again['evidence']
                          if e['task_id']==tid], [(1, False), (2, False), (3, True)])
        self.assertEqual(again['metrics']['accepted_task_count'], len(self.d['tasks']))

    def test_console_embeds_offline_assets_and_camera_wall_controls(self):
        png = bytes.fromhex(
            '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489'
            '0000000b49444154789c636000020000050001a5f645400000000049454e44ae426082')
        with tempfile.TemporaryDirectory() as tmp:
            satellite = Path(tmp) / 'satellite.png'
            preview = Path(tmp) / 'preview.png'
            oblique = Path(tmp) / 'oblique.png'
            for image in (satellite, preview, oblique):
                image.write_bytes(png)
            page = render_inspection_console(self.site, self.d, satellite, preview, oblique)
        self.assertIn('id="map"', page)
        self.assertIn('id="camGrid"', page)
        self.assertIn('function openModal', page)
        self.assertIn('function esc(value)', page)
        self.assertIn("${esc(e.target_asset_id", page)
        self.assertIn('拖动主时间轴同步视角', page)
        self.assertRegex(page, r"data:image/(webp|png);base64,")
        self.assertNotIn('__DATA__', page)
        self.assertNotIn('__OBLIQUE__', page)

    def test_early_fleet_loss_cannot_inherit_future_flights(self):
        p = self.d
        for index, vid in enumerate(('V01','V02'), 1):
            p = replan_closed_loop(self.site, p, dict(type='vehicle_unavailable',
                                      timestamp_s=index, vehicle_id=vid))
        self.assertEqual(p['closed_loop']['executed_tasks'], 0)
        self.assertEqual(p['closed_loop']['accepted_evidence_tasks'], 0)
        self.assertEqual(p['evidence'], [])
        self.assertFalse(any(e['event']=='takeoff' for e in p['events']))
        self.assertEqual(p['planning_assumptions']['unavailable_vehicles'], ['V01','V02'])
        self.assertEqual(p['closed_loop']['closure_status'], 'needs_review')
        self.assertEqual(p['metrics']['makespan_s'], 2)

    def test_restoring_road_completes_only_outstanding_ground_work(self):
        p = replan_closed_loop(self.site, self.d, dict(type='road_blocked',
                               timestamp_s=400, road_id='RD-H2'))
        missing = set(p['metrics']['ground_unassigned_task_ids'])
        self.assertEqual(missing, {'GROUND-A05-CABLE', 'GROUND-A05-COMBINER',
                                   'GROUND-A08-CABLE', 'GROUND-A08-COMBINER'})
        r = replan_closed_loop(self.site, p, dict(type='road_restored',
                              timestamp_s=p['metrics']['makespan_s']+1, road_id='RD-H2'))
        self.assertFalse(r['metrics']['ground_unassigned_task_ids'])
        self.assertEqual(r['closed_loop']['closure_status'], 'ready_for_review')
        self.assertEqual(r['sorties'], p['sorties'])
        self.assertEqual({g['task_id'] for g in r['ground_tasks']
                          if g['start_s'] >= r['replan_event']['timestamp_s']}, missing)

    def test_ground_work_frozen_per_check(self):
        end = min(g['end_s'] for g in self.d['ground_tasks'])
        p = replan_closed_loop(self.site, self.d, dict(type='uav_unavailable',
                               timestamp_s=end, uav_id='V02-U02'))
        self.assertEqual(len(p['frozen_ground_task_ids']), 1)
        self.assertEqual(p['metrics']['ground_task_completed_count'], 16)
        self.assertFalse(p['metrics']['ground_unassigned_task_ids'])

    def test_stable_ids_timing_and_resource_capacity(self):
        for mode in ['fixed', 'mobile']:
            p = run_closed_loop(self.site, launch_mode=mode, screened=False)
            self.assertEqual(len(p['sorties']),len({m['mission_id'] for m in p['sorties']}))
            self.assertEqual(len(p['sorties']),sum(e['event']=='landed' for e in p['events']))
            self.assertGreaterEqual(p['metrics']['makespan_s'], p['events'][-1]['timestamp_s'])
            for m in p['sorties']:
                pts = m['waypoints']
                self.assertAlmostEqual(m['end_s'],pts[-1]['timestamp_s'],places=2)
                self.assertTrue(all(b['timestamp_s'] > a['timestamp_s'] for a,b in zip(pts,pts[1:])))
                if m['service_s']:
                    self.assertTrue(any(a['x_m']==b['x_m'] and a['y_m']==b['y_m']
                                    and a['z_m']==b['z_m'] and
                                    abs(b['timestamp_s']-a['timestamp_s']-m['service_s']) < .002
                                    for a,b in zip(pts,pts[1:])))
                active = [s for s in p['sorties'] if s['start_time_s'] <= m['start_time_s'] < s['end_s']
                          and s['carrier_id']==m['carrier_id']]
                self.assertLessEqual(len(active), 1 if mode == 'mobile' else 2)

    def test_other_carrier_can_take_over(self):
        p = run_closed_loop(self.site, screened=True, unavailable_uavs=['V01-U01','V01-U02'])
        self.assertEqual(p['closed_loop']['accepted_evidence_tasks'], 8)
        self.assertEqual({s['carrier_id'] for s in p['sorties']}, {'V02'})
        p = run_closed_loop(self.site, screened=True,
                            unavailable_uavs=[u['uav_id'] for u in self.site['uavs']])
        self.assertEqual(len(p['unassigned_tasks']),len(p['tasks']))
        self.assertEqual(len({u['task_id'] for u in p['unassigned_tasks']}),len(p['tasks']))

    def test_no_future_credit_when_execution_incomplete(self):
        p=copy.deepcopy(self.d)
        p['sorties'][0]['executed']=False
        p=grade_plan(self.site,p)
        self.assertEqual(p['closed_loop']['accepted_evidence_tasks'],7)
        self.assertEqual(p['closed_loop']['closure_status'],'needs_review')

    def test_alarm_persistence_by_kind_and_missing_mppt(self):
        snapshots = copy.deepcopy(self.site['telemetry']['series'][:2])
        first,last = [s['observed']['A01']['strings'] for s in snapshots]
        first['A01-S01']['current_a']=0
        last['A01-S01']['voltage_v']=450
        for strings in [first,last]:
            for ix in range(5,9):
                strings[f'A01-S{ix:02d}']['current_a']=None
        s=screen_alarms({'series':snapshots})
        self.assertFalse(any(a['string_id']=='A01-S01' for a in s['alarms']))
        self.assertEqual(sum(a['kind']=='missing_data' for a in s['alarms']),4)

    def test_no_stale_assets_or_bases(self):
        ids = {a['asset_id'] for a in self.site['assets']}
        self.assertTrue(all(set(t['asset_ids'])<=ids for t in self.site['tasks']))
        self.assertEqual([b['base_id'] for b in self.site['bases']],['FIXED-01'])
        for stop in self.site['stops']:
            x,y,z=stop['position_m']
            self.assertAlmostEqual(z,_elevation(self.site,x,y),places=3)

    def test_new_alarm_survives_another_event(self):
        aid = 'A01'
        snaps = copy.deepcopy(self.site['telemetry']['series'][-2:])
        for i,snap in enumerate(snaps):
            snap['timestamp_s']=40+i
            snap['observed'][aid]['strings'][aid+'-S01']['current_a']=0
        p=replan_closed_loop(self.site,self.d,dict(type='new_alarm',timestamp_s=42,
                            asset_id=aid,telemetry_snapshots=snaps))
        q=replan_closed_loop(self.site,p,dict(type='uav_unavailable',timestamp_s=43,
                            uav_id='V01-U02'))
        for r in (p,q):
            self.assertIn('RECHECK-A01', r['closed_loop']['accepted_task_ids'])
            self.assertIn(aid, r['screening']['stats']['affected_asset_ids'])
            self.assertNotIn(aid, [f['asset_id'] for f in r['deferred_tasks']])
            self.assertEqual(r['metrics']['ground_task_completed_count'],18)
            self.assertEqual(r['metrics']['planned_task_count'],9)
        with self.assertRaises(ValueError):
            replan_closed_loop(self.site,q,dict(type='road_restored',timestamp_s=39,road_id='RD-H2'))

    def test_polygon_area_uses_entire_ring(self):
        s=copy.deepcopy(self.site)
        s['assets'][0]['polygon_xy_m']=[[0,0],[12,0],[12,8],[6,8],[0,4],[0,0]]
        self.assertAlmostEqual(cost_drivers(self.d,s)['service_area_m2'],11*15000+84)

    def test_asset_text_cannot_end_script(self):
        plan=copy.deepcopy(self.d)
        plan['plan_id']='A</script><i>test-asset</i>'
        self.assertNotIn('</script><i>test-asset',render_replay_html(self.site,plan))

    def test_no_sortie_cli(self):
        from pv_inspection_sim.__main__ import main
        with tempfile.TemporaryDirectory() as tmp:
            code=main(['airground','--output-dir',tmp,'--unavailable-vehicle','V01',
                       '--unavailable-vehicle','V02'])
            self.assertEqual(code,0)
            d=json.loads((Path(tmp)/'plan_D.json').read_text(encoding='utf-8'))
            self.assertEqual(d['closed_loop']['executed_tasks'],0)
            self.assertTrue((Path(tmp)/'replay.html').is_file())
            self.assertFalse((Path(tmp)/'plan_D_evidence_rework.json').exists())
