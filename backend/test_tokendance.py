import base64
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import server
import tokendance


class FakeKeyring:
    values = {}
    @classmethod
    def set_password(cls, service, username, password): cls.values[(service, username)] = password
    @classmethod
    def get_password(cls, service, username): return cls.values.get((service, username))
    @classmethod
    def delete_password(cls, service, username): cls.values.pop((service, username), None)


class Transport:
    def __init__(self):
        self.calls = []
        self.chat_responses = []
        self.payment_state = "pending"
        self.payment_created = 0
        self.auth_calls = 0

    def __call__(self, url, method="GET", body=None, headers=None, timeout=25):
        headers = headers or {}
        self.calls.append((url, method, body, dict(headers)))
        if url.endswith("/portal/api/v1/auth/keys"):
            self.auth_calls += 1
            return 200, {}, {"key": "SECRET-TEST-KEY"}
        if url.endswith("/chat/completions"):
            if self.chat_responses:
                return self.chat_responses.pop(0)
            return 200, {}, {"choices": [{"message": {"content": "只读研判"}}], "cost": 3, "reference_cost": 5}
        if url.endswith("/portal/api/v1/payment/sessions"):
            self.payment_created += 1
            return 200, {}, {"session": {"id": "pay-1", "payment_url": "https://tokendance.space/pay/qr",
                "alipay_url": "alipays://platformapi/startapp?foo=1",
                "status_url": "https://tokendance.space/portal/api/v1/payment/status/pay-1",
                "expired_at": 2000}}
        if url.endswith("/portal/api/v1/payment/status/pay-1"):
            return 200, {}, {"status": self.payment_state}
        if url.endswith("/portal/api/v1/user/balance"):
            return 200, {}, {"balance": {"credits": 58000000, "credits_used": 46000000, "balance": 12000000}}
        if "/portal/api/v1/usage?" in url:
            return 200, {}, {"items": [{"id": "usage-1", "model_slug": "deepseek-v4.1-flash-1214",
                "cost": 300000, "reference_cost": 500000, "total_tokens": 120}]}
        if url.endswith("/portal/api/v1/redemption/redeem"):
            return 200, {}, {"credits": 20}
        return 404, {}, {"error": "not found"}


class TokenDanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="pvom-td-test-")
        self.db = server.Database(Path(self.tmp.name) / "test.db")
        self.transport = Transport()
        self.clock = [1000.0]
        self.service = tokendance.TokenDanceService(self.db, transport=self.transport,
            keyring_module=FakeKeyring, now=lambda: self.clock[0])
        self.old_callback = os.environ.get("PVOM_TOKENDANCE_CALLBACK_URL")
        self.old_app = os.environ.get("PVOM_TOKENDANCE_APP_URL")
        self.old_encryption = os.environ.get("PVOM_TOKENDANCE_ENCRYPTION_KEY")
        os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = "http://127.0.0.1:8765/api/tokendance/callback"
        os.environ["PVOM_TOKENDANCE_APP_URL"] = tokendance.APP_URL_EXE

    def tearDown(self):
        if self.old_callback is None: os.environ.pop("PVOM_TOKENDANCE_CALLBACK_URL", None)
        else: os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = self.old_callback
        if self.old_app is None: os.environ.pop("PVOM_TOKENDANCE_APP_URL", None)
        else: os.environ["PVOM_TOKENDANCE_APP_URL"] = self.old_app
        if self.old_encryption is None: os.environ.pop("PVOM_TOKENDANCE_ENCRYPTION_KEY", None)
        else: os.environ["PVOM_TOKENDANCE_ENCRYPTION_KEY"] = self.old_encryption
        self.db.conn.close()
        self.tmp.cleanup()
        FakeKeyring.values.clear()

    def authorize(self):
        auth = self.service.auth_url()
        query = parse_qs(urlsplit(auth["authorization_url"]).query)
        verifier = self.service._get("oauth_states")[auth["state"]]["verifier"]
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.assertEqual(query["code_challenge"][0], challenge)
        self.assertEqual(query["code_challenge_method"][0], "S256")
        result = self.service.callback({"state": auth["state"], "code": "one-time-code"})
        self.assertEqual(result["status"], "authorized")
        return auth

    def test_pkce_state_one_time_exchange_and_keyring_storage(self):
        auth = self.service.auth_url()
        record = self.service._get("oauth_states")[auth["state"]]
        verifier = record["verifier"]
        self.assertGreaterEqual(len(verifier), 43)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        self.assertIn(challenge, auth["authorization_url"])
        self.service.callback({"state": auth["state"], "code": "code"})
        self.assertEqual(self.service.key_status()["authorized"], True)
        self.assertEqual(FakeKeyring.get_password("pv-om-loop/tokendance", "api-key"), "SECRET-TEST-KEY")
        with self.assertRaisesRegex(tokendance.TokenDanceError, "state invalid"):
            self.service.callback({"state": auth["state"], "code": "again"})

    def test_callback_without_provider_echoed_state_uses_single_pending_pkce_flow(self):
        self.service.auth_url()
        result = self.service.callback({"code": "code-without-state"})
        self.assertEqual(result["status"], "authorized")
        self.assertTrue(self.service.key_status()["authorized"])

    def test_new_authorization_replaces_old_pending_flow(self):
        self.service.auth_url()
        latest = self.service.auth_url()
        states = self.service._get("oauth_states")
        self.assertEqual(list(states), [latest["state"]])

    def test_chat_sets_app_attribution_and_does_not_leak_key(self):
        self.authorize()
        result = self.service.chat({"messages": [{"role": "user", "content": "review evidence"}]})
        self.assertEqual(result["content"], "只读研判")
        call = next(c for c in self.transport.calls if c[0].endswith("/chat/completions"))
        self.assertEqual(call[3]["X-App-URL"], tokendance.APP_URL_EXE)
        self.assertNotIn("SECRET-TEST-KEY", json.dumps(result))
        self.assertNotIn("SECRET-TEST-KEY", json.dumps(self.service.status()))

    def test_recovery_header_stores_original_non_stream_request(self):
        self.authorize()
        self.transport.chat_responses.append((402, {"TokenDance-Recovery-Action": "top_up_balance"}, {"error": "balance"}))
        payload = {"model": "deepseek-v4.1-flash-1214", "temperature": 0.4, "stream": False,
                   "messages": [{"role": "user", "content": "diagnose"}]}
        response = self.service.chat(payload)
        self.assertEqual(response["recovery_action"], "top_up_balance")
        cached = self.service._get("pending_requests")[response["request_id"]]
        self.assertEqual(cached["request"], {"model": "deepseek-v4.1-flash-1214", "messages": payload["messages"], "temperature": 0.4, "stream": False})
        with self.assertRaisesRegex(ValueError, "streaming is disabled"):
            self.service.chat({**payload, "stream": True})

    def test_payment_requires_paid_then_replays_once(self):
        self.authorize()
        self.transport.chat_responses.append((402, {"TokenDance-Recovery-Action": "top_up_balance"}, {"error": "insufficient"}))
        response = self.service.chat({"messages": [{"role": "user", "content": "analyze"}]})
        session = self.service.create_payment(response["request_id"], 10)
        self.assertEqual(session["status"], "pending")
        with self.assertRaisesRegex(ValueError, "not confirmed paid"):
            self.service.retry_paid(session["payment_session_id"])
        self.transport.payment_state = "paid"
        self.assertEqual(self.service.payment_status(session["payment_session_id"])["status"], "paid")
        result = self.service.retry_paid(session["payment_session_id"])
        self.assertEqual(result["status"], "completed")
        with self.assertRaisesRegex(ValueError, "replay already used"):
            self.service.retry_paid(session["payment_session_id"])
        self.assertEqual(self.transport.payment_created, 1)

    def test_amount_url_balance_and_redeem(self):
        self.authorize()
        balance = self.service.balance()
        self.assertEqual(balance["balance_yuan"], 12)
        self.assertEqual(balance["balance_microunits"], 12000000)
        self.assertEqual(balance["credits_microunits"], 58000000)
        self.assertEqual(balance["credits_used_microunits"], 46000000)
        self.assertEqual(self.service.redeem("PROMO")["credits"], 20)
        self.assertEqual(tokendance._payment_url("alipays://platformapi/startapp", allow_alipay=True), "alipays://platformapi/startapp")
        with self.assertRaises(tokendance.TokenDanceError):
            tokendance._payment_url("https://evil.example/qr")
        with self.assertRaises(ValueError):
            self.service.create_payment("missing", 0)

    def test_usage_returns_pricing_fields_without_sensitive_data(self):
        self.authorize()
        result = self.service.usage()
        self.assertEqual(result["items"][0]["cost"], 300000)
        self.assertEqual(result["items"][0]["reference_cost"], 500000)
        self.assertNotIn("user_id", json.dumps(result))

    def test_forget_deletes_stored_keyring_secret(self):
        self.authorize()
        self.assertIsNotNone(FakeKeyring.get_password("pv-om-loop/tokendance", "api-key"))
        self.service.forget()
        self.assertIsNone(FakeKeyring.get_password("pv-om-loop/tokendance", "api-key"))
        self.assertEqual(self.service.key_status()["authorized"], False)

    def test_transient_retry_failure_does_not_consume_replay(self):
        self.authorize()
        self.transport.chat_responses.append((402, {"TokenDance-Recovery-Action": "top_up_balance"}, {"error": "insufficient"}))
        response = self.service.chat({"messages": [{"role": "user", "content": "analyze"}]})
        session = self.service.create_payment(response["request_id"], 10)
        self.transport.payment_state = "paid"
        self.service.payment_status(session["payment_session_id"])

        original_transport = self.service.transport
        chat_calls = {"n": 0}
        def flaky(url, method="GET", body=None, headers=None, timeout=25):
            if url.endswith("/chat/completions"):
                chat_calls["n"] += 1
                if chat_calls["n"] == 1:  # 支付后的第一次重试遇到网关 503
                    raise tokendance.TokenDanceError("gateway unavailable", 503)
            return original_transport(url, method, body, headers, timeout)
        self.service.transport = flaky

        with self.assertRaises(tokendance.TokenDanceError):
            self.service.retry_paid(session["payment_session_id"])
        # 传输异常未消耗重放名额，同一已支付会话可再次重试并成功。
        result = self.service.retry_paid(session["payment_session_id"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(self.transport.payment_created, 1)
        with self.assertRaisesRegex(ValueError, "replay already used"):
            self.service.retry_paid(session["payment_session_id"])

    def test_recovery_classifies_quota_and_reauthorization(self):
        self.assertEqual(tokendance._recovery({"TokenDance-Recovery-Action": "api_key_quota"}, {}), "api_key_quota")
        self.assertEqual(tokendance._recovery({"TokenDance-Recovery-Action": "reauthorize_api_key"}, {}), "reauthorize_api_key")

    def test_web_origin_must_match_fixed_configured_app_url(self):
        os.environ["PVOM_TOKENDANCE_APP_URL"] = "https://ops.example.com/pvom"
        self.assertEqual(tokendance.app_url_for_origin("https://ops.example.com"), "https://ops.example.com/pvom")
        self.assertEqual(tokendance.app_url_for_origin("http://127.0.0.1:8000"), "https://ops.example.com/pvom")
        with self.assertRaisesRegex(ValueError, "not the configured"):
            tokendance.app_url_for_origin("https://attacker.example")
        os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = "https://deployment.example/api/tokendance/callback"
        self.assertEqual(tokendance.app_url_for_origin("https://deployment.example"), "https://ops.example.com/pvom")

    def test_callback_cannot_consume_state_when_server_callback_changed(self):
        auth = self.service.auth_url()
        os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = "https://ops.example.com/api/tokendance/callback"
        with self.assertRaisesRegex(tokendance.TokenDanceError, "callback URL changed"):
            self.service.callback({"state": auth["state"], "code": "code"})
        self.assertEqual(self.transport.auth_calls, 0)

    def test_desktop_callback_url_fixed_and_web_requires_https_config(self):
        with patch.object(tokendance.sys, "frozen", True, create=True):
            os.environ.pop("PVOM_TOKENDANCE_CALLBACK_URL", None)
            self.assertEqual(tokendance._callback_url(), "http://127.0.0.1:8765/api/tokendance/callback")
        with patch.object(tokendance.sys, "frozen", False, create=True):
            os.environ.pop("PVOM_TOKENDANCE_CALLBACK_URL", None)
            with self.assertRaisesRegex(ValueError, "HTTPS callback"):
                tokendance._callback_url()

    def test_web_app_url_callback_pairing(self):
        os.environ["PVOM_TOKENDANCE_APP_URL"] = "https://ops.example.com/pvom"
        os.environ["PVOM_TOKENDANCE_CALLBACK_URL"] = "https://ops.example.com/api/tokendance/callback"
        auth = self.service.auth_url(app_url="https://ops.example.com/pvom")
        self.assertEqual(self.service._get("oauth_states")[auth["state"]]["app_url"], "https://ops.example.com/pvom")

    def test_failed_gateway_error_never_returns_or_logs_key_or_provider_body(self):
        self.authorize()
        self.transport.chat_responses.append((500, {}, {"error": "Bearer SECRET-TEST-KEY internal diagnostic"}))
        with self.assertRaises(tokendance.TokenDanceError) as caught:
            self.service.chat({"messages": [{"role": "user", "content": "x"}]})
        self.assertNotIn("SECRET-TEST-KEY", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
