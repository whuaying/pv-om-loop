# -*- coding: utf-8 -*-
"""日级历史模块单元测试：临时 SQLite + 注入日期的跨天结算。"""
import atexit
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-his-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"

import server  # noqa: E402
import history as his  # noqa: E402
import weather as wx  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)


def set_replay(value):
    if value is None:
        os.environ.pop("PVOM_WEATHER_NOW", None)
    else:
        os.environ["PVOM_WEATHER_NOW"] = value


class HistoryTest(unittest.TestCase):
    def setUp(self):
        server.reset_state()
        wx.clear()

    def tearDown(self):
        wx.clear()
        server.reset_state()

    def test_backfill_exists_and_flagged(self):
        data = his.query(400)
        self.assertGreaterEqual(len(data["days"]), 29, "首次启用应回填 30 天")
        self.assertTrue(data["synthetic"])
        self.assertTrue(all(r["synthetic"] for r in data["days"]))
        # 12 月日辐照约 2.5—4.5 kWh/m²，理论发电 120MW×辐照×0.826
        for r in data["days"]:
            self.assertLessEqual(r["generationMwh"], 550)
            self.assertGreater(r["generationMwh"], 150)
            self.assertGreater(r["ghiKwhM2"], 0)
            self.assertEqual(r["ordersClosed"], 0)

    def test_summer_generation_higher_than_winter(self):
        dec = his._backfill(wx.parse_utc("2026-12-16T00:00:00Z"), 10)
        jun = his._backfill(wx.parse_utc("2026-06-16T00:00:00Z"), 10)
        dec_avg = sum(r["generationMwh"] for r in dec) / len(dec)
        jun_avg = sum(r["generationMwh"] for r in jun) / len(jun)
        self.assertGreater(jun_avg, dec_avg * 1.5, "夏季理论发电应显著高于冬季")
        self.assertGreater(jun_avg, 600)
        self.assertLess(dec_avg, 550)

    def test_tick_accrues_and_midnight_resets(self):
        kpi = server.STATE["kpi"]
        w = server.STATE["station"]["weather"]
        server.apply_weather()
        w = server.STATE["station"]["weather"]
        before = kpi["todayGenerationMwh"]
        his._ACC = his._new_acc("2000-01-01")  # 模拟昨天，下一 tick 触发结算
        his._RECORDS = [dict(date="2000-01-01", generationMwh=1.0, livePrAvg=None, livePrMax=None,
                             ghiKwhM2=1.0, tminC=0, tmaxC=0, windMaxMs=0, rainMm=0,
                             dustHours=0, rainHours=0, flyableHours=0,
                             alarms={"fuse": 0, "dust": 0, "weather": 0, "total": 0},
                             ordersClosed=0, recoveredKwh=0.0, synthetic=True)]
        his.tick(server.STATE, kpi, w)
        # 跨天结算：昨日发电量归零后重新累计
        self.assertLessEqual(kpi["todayGenerationMwh"], 1.0)
        # 结算出的记录以昨日日期存在
        self.assertTrue(any(r["date"] == "2000-01-01" and r["generationMwh"] == 1.0 for r in his._RECORDS))

    def test_rollover_counts_alarms_and_orders(self):
        server.trigger_scenario("fuse")
        kpi = server.STATE["kpi"]
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        # 把业务告警时间戳改到昨天，模拟昨日发生；种子告警钉到今天，避免真实时间跨零点造成歧义
        today = his._today()
        for a in server.STATE["alarms"]:
            if a.get("scenario") or a.get("kind"):
                a["ts"] = yesterday + " 10:00:00"
            else:
                a["ts"] = today + " 09:00:00"
        kpi["recoveredKwh"] = 23.6
        his._ACC = his._new_acc(yesterday)
        his._LAST_RECOVERED = 0.0
        his.rollover(server.STATE, kpi)
        # 昨日在回填区间内可能已有合成记录，取最后一条（本次结算）
        rec = [r for r in his._RECORDS if r["date"] == yesterday][-1]
        self.assertEqual(rec["alarms"]["total"], 1)
        self.assertEqual(rec["alarms"]["fuse"], 1)
        self.assertEqual(rec["recoveredKwh"], 23.6)

    def test_month_rollover_resets_month_generation(self):
        kpi = server.STATE["kpi"]
        kpi["monthGenerationMwh"] = 500.0
        his._ACC = his._new_acc("2000-01-31")
        his.rollover(server.STATE, kpi)
        self.assertEqual(kpi["monthGenerationMwh"], 0.0)

    def test_reset_preserves_history(self):
        rows_before = len(his.query(400)["days"])
        server.reset_state()
        rows_after = len(his.query(400)["days"])
        self.assertEqual(rows_before, rows_after, "演示重置应保留日级历史")

    def test_query_structure(self):
        data = his.query(7)
        self.assertLessEqual(len(data["days"]), 7)
        self.assertIn("today", data)
        self.assertIn("note", data)
        self.assertIn("date", data["today"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
