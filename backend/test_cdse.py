# -*- coding: utf-8 -*-
"""CDSE 可选适配器测试：凭据识别、token 缓存、STAC 归一化与离线降级。"""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import cdse
import server


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class CdseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="pvom-cdse-"))
        self.old_cache = cdse.CACHE_FILE
        cdse.CACHE_FILE = self.tmp / "token.json"
        cdse.reset_runtime()
        self.env = {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "",
            "PVOM_CDSE_OAUTH_SECRET": "",
            "PVOM_CDSE_S3_ACCESS_KEY": "",
            "PVOM_CDSE_S3_SECRET_KEY": "",
        }
        self.patch = mock.patch.dict(os.environ, self.env, clear=False)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        cdse.CACHE_FILE = self.old_cache
        cdse.reset_runtime()

    def test_not_configured_by_default(self):
        self.assertFalse(cdse.oauth_configured())
        self.assertFalse(cdse.s3_configured())
        summary = cdse.summary()
        self.assertFalse(summary["oauthConfigured"])
        self.assertFalse(summary["s3Configured"])
        self.assertEqual(summary["tokenSource"], "none")

    def test_token_request_and_cache_reuse(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            captured = {}

            def fake_urlopen(req, timeout=15):
                captured["data"] = req.data.decode("utf-8")
                captured["auth"] = req.headers.get("Authorization")
                return FakeResponse({"access_token": "tok-123", "expires_in": 1800})

            with mock.patch.object(cdse.urllib.request, "urlopen", side_effect=fake_urlopen):
                self.assertEqual(cdse.access_token(), "tok-123")
                self.assertEqual(cdse.access_token(), "tok-123")

            self.assertIn("grant_type=client_credentials", captured["data"])
            self.assertIn("client_id=client", captured["data"])
            self.assertIn("client_secret=secret", captured["data"])
            cached = json.loads(cdse.CACHE_FILE.read_text(encoding="utf-8"))
            self.assertEqual(cached["access_token"], "tok-123")

    def test_expired_cache_forces_refresh(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            cdse._save_token_cache({"access_token": "old", "expiresAt": 1000.0, "expiresIn": 1800})
            calls = []

            def fake_urlopen(req, timeout=15):
                calls.append(1)
                return FakeResponse({"access_token": "new", "expires_in": 1800})

            with mock.patch.object(cdse.urllib.request, "urlopen", side_effect=fake_urlopen):
                self.assertEqual(cdse.access_token(), "new")
            self.assertEqual(len(calls), 1)

    def test_search_scenes_normalizes_cdse_assets(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            response = {"features": [{
                "id": "S2A_TEST",
                "bbox": [107.66, 40.65, 107.68, 40.67],
                "properties": {"datetime": "2026-12-10T03:46:58Z", "eo:cloud_cover": 12.5},
                "assets": {
                    "B04": {"href": "https://example/B04.tif"},
                    "B08": {"href": "https://example/B08.tif"},
                    "SCL": {"href": "https://example/SCL.tif"},
                },
            }]}
            captured = {}

            def fake_urlopen(req, timeout=15):
                captured["headers"] = req.headers
                captured["url"] = req.full_url
                if req.full_url == cdse.TOKEN_URL:
                    return FakeResponse({"access_token": "tok-123", "expires_in": 1800})
                return FakeResponse(response)

            with mock.patch.object(cdse.urllib.request, "urlopen", side_effect=fake_urlopen):
                scenes = cdse.search_scenes([107.66, 40.65, 107.68, 40.67])

            self.assertEqual(scenes[0]["red"], "https://example/B04.tif")
            self.assertEqual(scenes[0]["nir"], "https://example/B08.tif")
            self.assertEqual(scenes[0]["scl"], "https://example/SCL.tif")
            self.assertEqual(scenes[0]["source"], "cdse")
            self.assertIn("Bearer", captured["headers"]["Authorization"])
            self.assertEqual(captured["url"], cdse.STAC_URL)

    def test_search_scene_rejects_missing_band(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            response = {"features": [{"id": "S2A_TEST", "properties": {}, "assets": {}}]}
            with mock.patch.object(cdse.urllib.request, "urlopen", return_value=FakeResponse(response)):
                with self.assertRaises(ValueError):
                    cdse.search_scenes([107.66, 40.65, 107.68, 40.67])

    def test_search_scenes_matches_resolution_suffix_assets(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            response = {"features": [{
                "id": "S2C_SUFFIX",
                "bbox": [107.66, 40.65, 107.68, 40.67],
                "properties": {"datetime": "2026-12-16T03:41:51Z", "eo:cloud_cover": 21.18},
                "assets": {
                    "B04_10m": {"href": "https://example/B04_10m.jp2"},
                    "B08_10m": {"href": "https://example/B08_10m.jp2"},
                    "SCL_20m": {"href": "https://example/SCL_20m.jp2"},
                },
            }]}

            def fake_urlopen(req, timeout=15):
                if req.full_url == cdse.TOKEN_URL:
                    return FakeResponse({"access_token": "tok-123", "expires_in": 1800})
                return FakeResponse(response)

            with mock.patch.object(cdse.urllib.request, "urlopen", side_effect=fake_urlopen):
                scenes = cdse.search_scenes([107.66, 40.65, 107.68, 40.67])
            self.assertEqual(scenes[0]["red"], "https://example/B04_10m.jp2")
            self.assertEqual(scenes[0]["nir"], "https://example/B08_10m.jp2")
            self.assertEqual(scenes[0]["scl"], "https://example/SCL_20m.jp2")

    def test_summary_records_failure_without_exposing_secret(self):
        with mock.patch.dict(os.environ, {
            "PVOM_CDSE_OAUTH_CLIENT_ID": "client", "PVOM_CDSE_OAUTH_SECRET": "secret",
        }):
            def fake_urlopen(req, timeout=15):
                raise RuntimeError("identity timeout")

            with mock.patch.object(cdse.urllib.request, "urlopen", side_effect=fake_urlopen):
                summary = cdse.summary(check=True)
            self.assertFalse(summary["tokenReady"])
            self.assertEqual(summary["tokenSource"], "error")
            self.assertIn("identity timeout", summary["error"])
            self.assertNotIn("secret", json.dumps(summary))


class CdseApiTest(unittest.TestCase):
    def setUp(self):
        for k in ("PVOM_CDSE_OAUTH_CLIENT_ID", "PVOM_CDSE_OAUTH_SECRET", "PVOM_CDSE_S3_ACCESS_KEY", "PVOM_CDSE_S3_SECRET_KEY"):
            os.environ.pop(k, None)
        cdse.reset_runtime()
        self.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = "http://127.0.0.1:" + str(self.httpd.server_port)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        cdse.reset_runtime()

    def test_health_route_and_state_without_secret_echo(self):
        with urllib.request.urlopen(self.base + "/api/cdse/health", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        self.assertEqual(body["code"], 0)
        self.assertFalse(body["data"]["oauthConfigured"])
        self.assertFalse(body["data"]["s3Configured"])
        self.assertNotIn("clientSecret", body["data"])
        self.assertNotIn("secretKey", body["data"])

        with urllib.request.urlopen(self.base + "/api/state", timeout=5) as resp:
            state = json.loads(resp.read().decode("utf-8"))
        self.assertIn("cdse", state["data"]["station"])
        self.assertFalse(state["data"]["station"]["cdse"]["oauthConfigured"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
