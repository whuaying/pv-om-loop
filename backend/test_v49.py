"""Isolation checks for the presentation environment and server clock."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

_tmp = tempfile.TemporaryDirectory()
os.environ["PVOM_DB"] = str(Path(_tmp.name) / "v49.db")
import server
import command_center as command
import weather
import remote_sensing


class TestV49(unittest.TestCase):
    def test_station_isolation(self):
        with patch.object(weather, "site", return_value=(40.0,109.0)):
            env=command.snapshot()
        self.assertFalse(env["siteMatch"])
        for k in ("current","observed","air"):
            self.assertIsNone(env[k])
        self.assertEqual(env["windows"],[])
        self.assertEqual(env["advisory"],"待核")

    def test_no_implicit_network(self):
        with patch.object(command.air_quality,"_fetch",side_effect=AssertionError("network")) as fetch:
            snap=command.snapshot()
            fetch.assert_not_called()
            self.assertEqual(snap["sceneId"],"007")
            self.assertNotIn("apiKey",json.dumps(snap))

    def test_remote_requires_verified_mapping(self):
        f=Path(_tmp.name)/"remote.json"
        data=dict(siteId="KQ-SIM",bbox=[107,40,108,41],datetime=datetime.now(timezone.utc).isoformat())
        with patch.object(remote_sensing,"CACHE_FILE",f),patch.object(weather,"site",return_value=command.REFERENCE):
            for flag,box,expected in [(False,[107,40,108,41],False),(True,[109,40,110,41],False),(True,[107,40,108,41],True)]:
                f.write_text(json.dumps(dict(data,bbox=box,assetMappingVerified=flag)))
                self.assertEqual(remote_sensing.load_cache()["overlayAllowed"],expected)

    def test_ec_model_site_and_time(self):
        t=datetime(2026,12,16,5,tzinfo=timezone.utc)
        obs=dict(latitude=40.65,longitude=107.68,hourly=dict(time=["2026-12-16T05:00Z"],temperature_2m=[4],wind_speed_10m=[3],shortwave_radiation=[300]))
        with patch.object(weather,"now_utc",return_value=t),patch.object(weather,"site",return_value=command.REFERENCE):
            self.assertFalse(weather._ec_guard(obs))
            for change in [dict(longitude=109),dict(utc_offset_seconds=28800),dict(pvomMeta={"requestKey":"old"}),dict(hourly={**obs["hourly"],"time":["2026-07-01T05:00Z"]})]:
                self.assertTrue(weather._ec_guard({**obs,**change}))

    def test_weather_freezes_flight_and_queue(self):
        m=dict(status="飞行中",progress=25,duration=10,type="inspect",id="M",drone="U01")
        queue=dict(m,status="排队中",progress=0,id="Q")
        with patch.dict(server.STATE,missions=[queue,m]),patch.object(server,"add_event"),patch.object(weather,"hold_reason",return_value="风") as hold:
            server.advance_missions()
            self.assertEqual((m["progress"],queue["progress"]),(25,0))
            self.assertEqual(m["weatherHold"],"风")
            hold.return_value=None
            server.advance_missions()
            self.assertEqual((m["progress"],queue["progress"]),(35,0))
            self.assertNotIn("weatherHold",m)

