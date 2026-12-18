import unittest

from .run_012a_p1 import p11, p12, p13, p14, wind_energy


class P1AlgorithmTests(unittest.TestCase):
    def test_p11_compares_three_deployments_on_same_targets(self):
        rows=p11()
        self.assertEqual({r["deployment"] for r in rows},{"fixed","mobile","hybrid"})
        self.assertEqual({r["target_count"] for r in rows},{6})
        self.assertTrue(all(r["uav_count"]==2 for r in rows))

    def test_p12_wind_direction_changes_energy_and_return_margin(self):
        head=wind_energy(1000,0,[(0,300,-4,0)])
        tail=wind_energy(1000,0,[(0,300,4,0)])
        self.assertGreater(head["estimated_energy_wh"],tail["estimated_energy_wh"])
        self.assertIsInstance(head["return_margin_wh"],float)

    def test_p13_milp_and_independent_alns_are_feasible(self):
        result=p13()
        self.assertEqual(len(result["milp"]["assignment"]),8)
        self.assertEqual(len(result["alns"]["assignment"]),8)
        self.assertGreaterEqual(result["optimality_gap_pct"],0)
        self.assertLessEqual(result["optimality_gap_pct"],100)

    def test_p14_uses_at_least_30_reproducible_trials_and_reshoot(self):
        rows,summary=p14()
        self.assertGreaterEqual(summary["trial_count"],30)
        self.assertEqual(len({r["seed"] for r in rows}),len(rows))
        self.assertGreaterEqual(summary["statistics"]["effective_coverage_after_reshoot"]["mean"],
                                summary["statistics"]["effective_coverage_before_reshoot"]["mean"])
        self.assertTrue(all("wind_profile_mps" in r for r in rows))


if __name__=="__main__": unittest.main()
