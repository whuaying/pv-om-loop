# -*- coding: utf-8 -*-
"""气象模块单元测试：临时 SQLite + 固定回放时刻，保证与运行时间无关。"""
import atexit
import json
import os
import shutil
import tempfile
import threading
import unittest
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="pvom-wx-"))
os.environ["PVOM_DB"] = str(_TMP_DIR / "test.db")
os.environ["PVOM_WEATHER_NOW"] = "2026-12-16T05:00:00Z"  # 冬季正午（地方太阳时约 12:16）

import server  # noqa: E402
import weather as wx  # noqa: E402
from teamkit.weather import provider as tk_weather  # noqa: E402


def _cleanup():
    try:
        server.DB.conn.close()
    finally:
        shutil.rmtree(_TMP_DIR, ignore_errors=True)


atexit.register(_cleanup)

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "ecmwf_sample.json").read_text(encoding="utf-8"))


def set_replay(value):
    if value is None:
        os.environ.pop("PVOM_WEATHER_NOW", None)
    else:
        os.environ["PVOM_WEATHER_NOW"] = value


class WeatherModelTest(unittest.TestCase):
    """模拟气象模型：昼夜、季节与确定性问题。"""

    def test_december_noon_daylight(self):
        obs = wx.observe()
        self.assertGreaterEqual(obs["irradiance"], 380)
        self.assertLessEqual(obs["irradiance"], 560)
        self.assertGreater(obs["moduleTempC"], obs["temperature"] - 2)
        self.assertTrue(wx.normalize(obs["irradiance"], obs["moduleTempC"])["ok"])

    def test_summer_noon(self):
        obs = wx.observe(wx.parse_utc("2026-07-15T06:00:00Z"))
        self.assertGreaterEqual(obs["irradiance"], 850)
        self.assertLessEqual(obs["irradiance"], 1050)

    def test_night_is_dark_and_not_flyable_restricted(self):
        obs = wx.observe(wx.parse_utc("2026-12-16T16:30:00Z"))
        self.assertLessEqual(obs["irradiance"], 5)
        nf = wx.normalize(obs["irradiance"], obs["moduleTempC"])
        self.assertFalse(nf["ok"])
        self.assertIn("辐照不足", nf["reason"])
        # 夜间不因低辐照触发作业暂缓
        self.assertIsNone(wx.hold_reason("inspect"))

    def test_deterministic(self):
        t = wx.parse_utc("2026-12-16T05:00:00Z")
        self.assertEqual(wx.observe(t), wx.observe(t))

    def test_generation_factor_bounds(self):
        self.assertEqual(wx.generation_factor({"irradiance": 0}), 0.25)
        self.assertEqual(wx.generation_factor({"irradiance": 2000}), 1.15)
        self.assertAlmostEqual(wx.generation_factor({"irradiance": 425}), 0.5)


class ContractWindowTest(unittest.TestCase):
    """TeamKit 合同窗口与预演版本稳定性。"""

    def setUp(self):
        wx.clear()

    def test_windows_shape_and_stability(self):
        fp = wx.forecast_payload()
        f = fp["forecast"]
        self.assertEqual(len(f["windows"]), 40)
        for w in f["windows"]:
            self.assertTrue(w["start"] < w["end"])
            self.assertIn(w["advisory"], ("normal", "review", "unknown"))
            if w["advisory"] == "normal":
                self.assertGreaterEqual(w["wind10mMs"], 0)
                self.assertGreaterEqual(w["rainMm"], 0)
        again = wx.forecast_payload()
        self.assertEqual(f["revision"], again["forecast"]["revision"])
        self.assertEqual(fp["asOf"], again["asOf"])

    def test_provider_registry_serves_snapshot(self):
        fp = wx.forecast_payload()
        wx._publish()
        self.assertEqual(tk_weather.as_of(), fp["asOf"])
        built = tk_weather.build(None)
        self.assertEqual(built["revision"], fp["forecast"]["revision"])
        self.assertEqual(len(built["windows"]), 40)
        # 独立脚手架（未注册快照）仍回退固定桩
        tk_weather.set_snapshot(None)
        self.assertIsNone(tk_weather.as_of())
        legacy = tk_weather.build(None)
        self.assertEqual(legacy["source"], "mock")
        self.assertEqual(len(legacy["windows"]), 1)
        wx._publish()

    def test_process_changes_revision(self):
        before = wx.forecast_payload()["forecast"]["revision"]
        wx.inject("gale", 2)
        after = wx.forecast_payload()["forecast"]["revision"]
        self.assertNotEqual(before, after)
        wx.clear()


class AlertAndHoldTest(unittest.TestCase):
    """预警幂等、任务暂缓与恢复。"""

    def setUp(self):
        server.reset_state()

    def tearDown(self):
        wx.clear()

    def test_gale_alert_hold_and_recovery(self):
        wx.clear()
        wx.inject("gale", 2)
        obs = wx.observe()
        self.assertGreater(obs["gustMs"], 12)
        self.assertTrue(any(a["key"] == "gale" for a in wx.alerts()))
        hold = wx.hold_reason("inspect")
        self.assertTrue(hold)
        server.apply_weather()
        server.recalc_electrical()
        live = [a for a in server.STATE["alarms"] if a.get("kind") == "weather" and a["status"] == "活动"]
        self.assertEqual(len(live), 1)
        # 同步幂等：重复 apply 不新增
        server.apply_weather()
        live2 = [a for a in server.STATE["alarms"] if a.get("kind") == "weather" and a["status"] == "活动"]
        self.assertEqual(len(live2), 1)
        self.assertEqual(live2[0]["id"], live[0]["id"])
        # 任务照常创建但气象暂缓、进度冻结
        m = server.create_mission({"type": "inspect", "target": "A01"})
        self.assertTrue(m.get("weatherHold"))
        for _ in range(3):
            server.advance_missions()
        self.assertEqual(m["status"], "排队中")
        self.assertEqual(m["progress"], 0)
        # 条件恢复：自动解除、继续执行、告警关闭
        wx.clear()
        server.apply_weather()
        server.advance_missions()
        self.assertNotIn("weatherHold", m)
        self.assertEqual(m["status"], "飞行中")
        self.assertFalse(any(a.get("kind") == "weather" and a.get("status") == "活动" for a in server.STATE["alarms"]))
        closed = next(a for a in server.STATE["alarms"] if a.get("kind") == "weather")
        self.assertEqual(closed["status"], "已关闭")

    def test_no_alert_in_default_climate(self):
        wx.clear()
        self.assertEqual(wx.alerts(), [])
        self.assertIsNone(wx.hold_reason("inspect"))
        self.assertIsNone(wx.hold_reason("clean"))

    def test_state_weather_carries_operational_and_alerts(self):
        """移动端从 /api/state 读作业窗口与预警：字段必须与 weather 模块口径一致。"""
        wx.clear()
        server.reset_state()
        wx.inject("gale", 2)
        server.apply_weather()
        w = server.STATE["station"]["weather"]
        self.assertEqual(w["operational"]["flight"]["hold"], bool(wx.hold_reason("inspect")))
        self.assertEqual(w["operational"]["flight"]["reasons"], wx.operational()["flight"]["reasons"])
        live = [(a["key"], a["level"]) for a in wx.alerts()]
        published = [(a["key"], a["level"]) for a in w["alerts"]]
        self.assertEqual(published, live)
        self.assertTrue(any(a["key"] == "gale" for a in w["alerts"]))
        wx.clear()
        server.apply_weather()
        self.assertEqual(server.STATE["station"]["weather"]["alerts"], [])
        self.assertFalse(server.STATE["station"]["weather"]["operational"]["flight"]["hold"])
        server.reset_state()


class OutlookTest(unittest.TestCase):
    """未来 120 小时预警展望与沙尘结束事件。"""

    def setUp(self):
        server.reset_state()

    def tearDown(self):
        wx.clear()
        self.assertEqual(wx.pop_events(), [])
        server.reset_state()

    def test_outlook_empty_by_default(self):
        wx.clear()
        self.assertEqual(wx.outlook(), [])

    def test_outlook_merges_gale_into_single_event(self):
        wx.clear()
        wx.inject("gale", 6)
        events = [e for e in wx.outlook() if e["key"] == "gale"]
        self.assertEqual(len(events), 1, "同一时段大风应合并为一个事件")
        ev = events[0]
        self.assertGreaterEqual(ev["hours"], 6)
        self.assertLessEqual(ev["hours"], 9)  # 前后 30 分钟过渡
        self.assertEqual(ev["title"], "大风蓝色预警（预计）")
        self.assertTrue(ev["start"] < ev["end"])

    def test_dust_end_event_fires_once_with_action(self):
        wx.clear()
        wx.inject("sandstorm", 1)
        t = wx.now_utc()
        # 人为把过程结束时刻拨到过去，模拟时间流逝
        for p in wx.STATE["processes"]:
            if p["kind"] == "sandstorm":
                p["end"] = wx.fmt_z(t - timedelta(hours=2))
        wx.tick()
        events = wx.pop_events()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["action"], "dust")
        self.assertIn("积灰", events[0]["text"])
        # 再次 tick 不重复发送
        wx.tick()
        self.assertEqual(wx.pop_events(), [])
        # reset 清空
        wx.inject("sandstorm", 1)
        for p in wx.STATE["processes"]:
            if p["kind"] == "sandstorm":
                p["end"] = wx.fmt_z(t - timedelta(hours=2))
        wx.tick()
        wx.reset()
        self.assertEqual(wx.pop_events(), [])

    def test_daily_includes_flyable_and_ghi(self):
        wx.clear()
        days = wx.daily(5)
        self.assertEqual(len(days), 5)
        for d in days:
            self.assertGreaterEqual(d["flyableHours"], 0)
            self.assertLessEqual(d["flyableHours"], 24)
            self.assertIsInstance(d["alertKinds"], list)
        # 白天样本应有辐照量
        self.assertGreater(sum(x["ghiKwhM2"] for x in days), 0)


class NightClosureTest(unittest.TestCase):
    """问题回归：夜间低辐照下熔断闭环仍能复飞通过并关单。"""

    def test_fuse_close_at_night(self):
        set_replay("2026-12-16T16:00:00Z")  # 地方太阳时约 23:16，夜间
        try:
            server.reset_state()
            wx.clear()
            server.apply_weather()
            server.trigger_scenario("fuse")
            server.create_mission({"type": "inspect", "target": "A03"})
            for _ in range(30):
                server.advance_missions()
                if server.STATE["defects"]:
                    break
            self.assertTrue(server.STATE["defects"], "夜间也应能生成熔断缺陷")
            wo = server.create_work_order({"defectId": server.STATE["defects"][0]["id"]})
            for action in ("dispatch", "accept", "arrive", "process", "complete"):
                wo = server.transition_work_order(wo["id"], action)
            done = False
            for _ in range(40):
                server.advance_missions()
                wo_now = server.find(server.STATE["workOrders"], wo["id"])
                if wo_now.get("verifyPassed"):
                    done = True
                    break
            self.assertTrue(done, "夜间低辐照下复飞验证应通过")
            wo = server.transition_work_order(wo["id"], "close")
            self.assertEqual(wo["status"], "已关闭")
        finally:
            set_replay("2026-12-16T05:00:00Z")
            server.reset_state()

    def test_dust_defect_at_night(self):
        set_replay("2026-12-16T16:00:00Z")
        try:
            server.reset_state()
            wx.clear()
            server.apply_weather()
            server.trigger_scenario("dust")
            server.create_mission({"type": "inspect", "target": "A05-A06", "scenario": "dust"})
            for _ in range(30):
                server.advance_missions()
                if server.STATE["defects"]:
                    break
            self.assertTrue(server.STATE["defects"], "夜间也应能生成积灰缺陷")
        finally:
            set_replay("2026-12-16T05:00:00Z")
            server.reset_state()


class EcFetchTest(unittest.TestCase):
    """EC 拉取：本地假 HTTP 服务覆盖成功 / 拒连 / 坏 JSON / 过期回退。"""

    class FakeHandler(BaseHTTPRequestHandler):
        mode = "ok"

        def do_GET(self):
            if self.mode == "ok":
                body = json.dumps(FIXTURE).encode("utf-8")
            else:
                body = b"{oops not json"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            pass

    @classmethod
    def setUpClass(cls):
        cls.handler = EcFetchTest.FakeHandler
        cls.http = ThreadingHTTPServer(("127.0.0.1", 0), cls.handler)
        threading.Thread(target=cls.http.serve_forever, daemon=True).start()
        server.admin.add_config_listener(wx.on_config_change)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()

    def setUp(self):
        wx.clear()
        server.reset_state()
        self._saved = wx.ec_status()
        self._prev_site = wx.site()
        self._prev_url = server.admin.setting("weather.ecUrl")

    def tearDown(self):
        wx.STATE["ec"] = {"status": "never", "error": "", "fetchedAt": "", "data": None}
        server.admin.save_configs([{"key": "weather.source", "value": "sim"},
            {"key":"weather.lat","value":self._prev_site[0]}, {"key":"weather.lon","value":self._prev_site[1]},
            {"key":"weather.ecUrl","value":self._prev_url}], {})
        server.reset_state()

    def _switch_ec(self, url):
        server.admin.save_configs([
            {"key": "weather.source", "value": "ec"},
            {"key": "weather.ecUrl", "value": url},
            {"key":"weather.lat", "value":40.0}, {"key":"weather.lon","value":109.0},
        ], {})

    def test_ec_success_and_live_view(self):
        self.handler.mode = "ok"
        self._switch_ec(f"http://127.0.0.1:{self.http.server_port}/v1/forecast")
        # 回放时刻落在样本覆盖期（2026-07-15），EC 窗口可计算
        set_replay("2026-07-15T06:10:00Z")
        try:
            st = wx.refresh_ec()
            self.assertEqual(st["status"], "ok")
            self.assertTrue(st["usable"])
            cur = wx.current()
            self.assertEqual(cur["source"], "ec")
            fp = wx.forecast_payload()
            self.assertEqual(fp["forecast"]["source"], "forecast")
            self.assertEqual(fp["forecast"]["provider"], "Open-Meteo")
            # 13:00Z 样本安排了 5.2mm 降雨 → 覆盖该时段的窗口 advisory=review
            rainy = [w for w in fp["forecast"]["windows"] if w["rainMm"] and w["rainMm"] >= 4]
            self.assertTrue(rainy and all(w["advisory"] == "review" for w in rainy))
            data = wx.series()
            self.assertEqual(data["source"], "ec")
            self.assertIn("ECMWF", data["attribution"])
        finally:
            set_replay("2026-12-16T05:00:00Z")

    def test_ec_bad_json_keeps_cache_then_falls_back(self):
        self.handler.mode = "bad"
        self._switch_ec(f"http://127.0.0.1:{self.http.server_port}/v1/forecast")
        set_replay("2026-07-15T06:10:00Z")
        try:
            st = wx.refresh_ec()  # 首次失败且无缓存
            self.assertEqual(st["status"], "error")
            data = wx.series()
            self.assertEqual(data["source"], "sim")
            self.assertEqual(data["status"], "fallback")
            self.assertIn("EC 不可用", data["note"])
            # 写入一份"新鲜"缓存后再次失败 → 继续用缓存（status=cache）
            from datetime import datetime, timezone as _tz
            wx.STATE["ec"] = {"status": "ok", "error": "", "fetchedAt": wx.fmt_z(datetime.now(_tz.utc) - timedelta(hours=1)), "data": dict(FIXTURE,pvomMeta={"requestKey":wx._ec_key()})}
            st2 = wx.refresh_ec()
            self.assertEqual(st2["status"], "cache")
            data2 = wx.series()
            self.assertEqual(data2["source"], "ec")
        finally:
            set_replay("2026-12-16T05:00:00Z")

    def test_ec_stale_falls_back_explicitly(self):
        self._switch_ec(f"http://127.0.0.1:{self.http.server_port}/v1/forecast")
        from datetime import datetime, timezone
        old = wx.fmt_z(datetime.now(timezone.utc) - timedelta(hours=13))
        wx.STATE["ec"] = {"status": "ok", "error": "", "fetchedAt": old, "data": dict(FIXTURE,pvomMeta={"requestKey":wx._ec_key()})}
        data = wx.series()
        self.assertEqual(data["source"], "sim")
        self.assertEqual(data["status"], "fallback")

    def test_sim_mode_blocks_inject(self):
        self._switch_ec(f"http://127.0.0.1:{self.http.server_port}/v1/forecast")
        with self.assertRaises(ValueError):
            wx.inject("gale", 2)


class ConfigAndPermissionTest(unittest.TestCase):
    """气象参数校验与操作权限。"""

    def test_select_and_string_validation(self):
        server.admin.save_configs([{"key": "weather.replayNow", "value": "2026-07-15T06:00Z"}], {})
        self.assertEqual(server.admin.setting("weather.replayNow"), "2026-07-15T06:00Z")
        server.admin.save_configs([{"key": "weather.replayNow", "value": ""}], {})
        with self.assertRaises(ValueError):
            server.admin.save_configs([{"key": "weather.model", "value": "gfs"}], {})
        with self.assertRaises(ValueError):
            server.admin.save_configs([{"key": "weather.ecUrl", "value": "x" * 301}], {})
        with self.assertRaises(ValueError):
            server.admin.save_configs([{"key": "weather.flightWind", "value": 99}], {})

    def test_sim_weather_route_permissions(self):
        self.assertTrue(server.admin.can_write("admin", "/api/sim/weather"))
        self.assertTrue(server.admin.can_write("local", "/api/sim/weather"))
        self.assertFalse(server.admin.can_write("operator", "/api/sim/weather"))
        self.assertFalse(server.admin.can_write("viewer", "/api/sim/weather"))


class PilotNormalizationTest(unittest.TestCase):
    """数据接入回放的辐照归一化。"""

    def test_without_weather_fields_unchanged(self):
        rows = [dict(ts=f"2026-12-15T10:00:0{i}", current=v, peers=[8, 8, 8]) for i, v in enumerate([.1, .1, .1, None])]
        result = server.pilot.diagnose({"samples": rows})["results"]
        self.assertEqual([x["label"] for x in result], ["疑似断路", "疑似断路", "疑似断路", "数据不足"])
        self.assertIsNone(result[0]["normFactor"])

    def test_low_irradiance_flagged(self):
        rows = [dict(ts=f"2026-12-15T10:00:0{i}", current=2.0, peers=[8, 8, 8], irradiance=180, moduleTemp=5) for i in range(3)]
        result = server.pilot.diagnose({"samples": rows})["results"]
        self.assertTrue(all(x["label"] == "辐照不足" for x in result))
        self.assertTrue(all(x["decision"] == "人工复核" for x in result))

    def test_normalized_fuse_detection(self):
        rows = [dict(ts=f"2026-12-15T10:00:0{i}", current=v, peers=[8, 8, 8], irradiance=850, moduleTemp=48)
                for i, v in enumerate([.4, .4, .4])]
        result = server.pilot.diagnose({"samples": rows})["results"]
        self.assertEqual(result[-1]["label"], "疑似断路")
        self.assertAlmostEqual(result[-1]["normFactor"], 1.1631, places=3)
        self.assertAlmostEqual(result[-1]["normCurrent"], 0.465, places=2)


class WeatherSeriesApiTest(unittest.TestCase):
    """/api/weather/series 与 /api/sim/weather 的 HTTP 行为。"""

    def test_series_and_inject_routes(self):
        h = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=h.serve_forever, daemon=True).start()
        try:
            import urllib.request
            base = "http://127.0.0.1:" + str(h.server_port)
            with urllib.request.urlopen(base + "/api/weather/series", timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["code"], 0)
            self.assertIn("windows", body["data"])
            self.assertEqual(len(body["data"]["windows"]), 40)
            req = urllib.request.Request(base + "/api/sim/weather",
                                         data=json.dumps({"action": "inject", "kind": "sandstorm", "hours": 2}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["code"], 0)
            self.assertEqual(body["data"][0]["kind"], "sandstorm")
            self.assertTrue(server.STATE["station"]["weather"]["visibilityKm"] < 10)
            req = urllib.request.Request(base + "/api/sim/weather",
                                         data=json.dumps({"action": "clear"}).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["code"], 0)
            self.assertEqual(body["data"], [])
        finally:
            h.shutdown()
            h.server_close()
            server.reset_state()


class SiteCoordinateTest(unittest.TestCase):
    """站点坐标可配置：默认取 007 估算场界中心，来源随参数设置返回。"""

    def test_default_site_is_007_estimated_center(self):
        lat, lon = wx.site()
        self.assertAlmostEqual(lat, 40.656908, places=6)
        self.assertAlmostEqual(lon, 107.677878, places=6)

    def test_settings_override_site_and_source(self):
        from unittest import mock
        values = {"weather.lat": 41.25, "weather.lon": 108.5, "weather.coordSource": "工程测绘坐标 C 类"}
        with mock.patch.object(wx, "_setting", side_effect=lambda key, default=None: values.get(key, default)):
            self.assertEqual(wx.site(), (41.25, 108.5))
            self.assertEqual(wx.coordinate_source(), "工程测绘坐标 C 类")

    def test_series_station_marks_unverified_source(self):
        st = wx.series()["station"]
        self.assertAlmostEqual(st["lat"], 40.656908, places=6)
        self.assertAlmostEqual(st["lon"], 107.677878, places=6)
        self.assertFalse(st["verified"])
        self.assertIn("未测绘", st["reference"])


class IrradianceComponentTest(unittest.TestCase):
    """辐照分量：Open-Meteo 请求包含 DNI/DHI/直射水平分量，模拟源与 EC 源均输出 dni/dhi。"""

    def test_sim_components_consistent(self):
        obs = wx.observe()
        self.assertGreater(obs["dhi"], 0)
        self.assertGreater(obs["dni"], 0)
        self.assertLess(obs["dhi"], obs["irradiance"])
        night = wx.observe(wx.parse_utc("2026-12-16T16:30:00Z"))
        self.assertEqual(night["dni"], 0.0)
        self.assertEqual(night["dhi"], 0.0)

    def test_open_meteo_request_includes_components(self):
        url, _ = wx._ec_url()
        for key in ("shortwave_radiation", "direct_normal_irradiance", "diffuse_radiation", "direct_radiation"):
            self.assertIn(key, url)

    def test_ec_live_exposes_dni_dhi(self):
        data = json.loads(json.dumps(FIXTURE))
        n = len(data["hourly"]["time"])
        data["hourly"]["direct_normal_irradiance"] = [500.0] * n
        data["hourly"]["diffuse_radiation"] = [80.0] * n
        data["hourly"]["direct_radiation"] = [420.0] * n
        old = wx.STATE["ec"]
        wx.STATE["ec"] = {"status": "ok", "error": "", "fetchedAt": wx.fmt_z(wx.parse_utc("2026-07-15T06:00:00Z")), "data": data}
        try:
            t = wx.parse_utc("2026-07-15T06:10:00Z")
            live = wx._ec_live(t)
            self.assertAlmostEqual(live["dni"], 500.0, places=1)
            self.assertAlmostEqual(live["dhi"], 80.0, places=1)
            point = wx._point(t, live)
            self.assertIn("dni", point)
            self.assertIn("dhi", point)
            series_point = wx.series()["hourly"][0]
            self.assertIn("dni", series_point)
            self.assertIn("dhi", series_point)
        finally:
            wx.STATE["ec"] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
