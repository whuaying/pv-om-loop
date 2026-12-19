"""Server-side TokenDance OAuth/PKCE, attributed gateway, and payment recovery."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

APP_URL_EXE = "app://pvom-desktop"
APP_URL_WEB = ""
BASE = "https://tokendance.space"
GATEWAY = "https://tokendance.space/gateway/v1"
STATE_TTL = 600
REQUEST_TTL = 1800
MAX_MESSAGES = 40
MAX_TEXT = 12000


class TokenDanceError(Exception):
    def __init__(self, message, status=502, recovery_action=None):
        super().__init__(message)
        self.status = status
        self.recovery_action = recovery_action


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _app_url(override=None):
    value = override or os.environ.get("PVOM_TOKENDANCE_APP_URL") or (APP_URL_EXE if getattr(sys, "frozen", False) else APP_URL_WEB)
    parsed = urllib.parse.urlsplit(value)
    if value == APP_URL_EXE:
        return value
    if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
        raise ValueError("PVOM_TOKENDANCE_APP_URL must be a stable HTTPS URL or app://pvom-desktop")
    return value


def app_url_for_origin(origin=None):
    """Resolve one of the installation's fixed attribution URLs."""
    configured = os.environ.get("PVOM_TOKENDANCE_APP_URL", "")
    if getattr(sys, "frozen", False):
        return APP_URL_EXE
    if origin:
        parsed = urllib.parse.urlsplit(origin)
        if parsed.scheme == "https" and parsed.netloc:
            candidates = [configured] if configured else [APP_URL_WEB]
            for candidate in candidates:
                p = urllib.parse.urlsplit(candidate)
                if p.scheme == "https" and p.netloc.lower() == parsed.netloc.lower():
                    return _app_url(candidate)
            raise ValueError("request origin is not the configured TokenDance web App URL")
    if configured:
        return _app_url(configured)
    raise ValueError("configure PVOM_TOKENDANCE_APP_URL with the stable production HTTPS URL before Web authorization")


def _callback_url():
    override = os.environ.get("PVOM_TOKENDANCE_CALLBACK_URL", "")
    if override:
        value = override
    elif getattr(sys, "frozen", False):
        value = "http://127.0.0.1:8765/api/tokendance/callback"
    else:
        raise ValueError("configure PVOM_TOKENDANCE_CALLBACK_URL with an HTTPS callback")
    p = urllib.parse.urlsplit(value)
    if p.fragment or p.query or p.username or p.password:
        raise ValueError("callback_url cannot contain query, fragment or credentials")
    if p.scheme == "https" and p.netloc:
        return value
    if p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost", "::1") and p.port:
        return value
    raise ValueError("configure an HTTPS or localhost callback URL")


def _payment_url(value, *, allow_empty=False, allow_alipay=False):
    if allow_empty and not value:
        return ""
    value = str(value)
    p = urllib.parse.urlsplit(value)
    if allow_alipay and p.scheme == "alipays" and p.netloc:
        return value
    if p.scheme != "https" or p.hostname not in ("tokendance.space",) or p.username or p.password:
        raise TokenDanceError("provider returned an unsafe payment URL")
    return value


def _status_url(value, base):
    absolute = urllib.parse.urljoin(base.rstrip("/") + "/", str(value))
    parsed = urllib.parse.urlsplit(absolute)
    if parsed.scheme != "https" or parsed.hostname != urllib.parse.urlsplit(base).hostname or parsed.username or parsed.password:
        raise TokenDanceError("provider returned an unsafe payment status URL")
    return absolute


def _http_json(url, method="GET", body=None, headers=None, timeout=30):
    payload = json.dumps(body, ensure_ascii=False, allow_nan=False).encode() if body is not None else None
    req = urllib.request.Request(url, data=payload, method=method, headers={
        "Accept": "application/json", **({"Content-Type": "application/json"} if payload else {}), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(2_000_001).decode() or "{}")
            return resp.status, dict(resp.headers.items()), data
    except urllib.error.HTTPError as exc:
        try: data = json.loads(exc.read(2_000_001).decode() or "{}")
        except Exception: data = {}
        return exc.code, dict(exc.headers.items()), data
    except (OSError, urllib.error.URLError, TimeoutError) as exc:
        raise TokenDanceError("TokenDance connection failed", 503) from exc


def _recovery(headers, body):
    action = next((v for k, v in headers.items() if k.casefold() == "tokendance-recovery-action"), None)
    if action in ("top_up_balance", "reauthorize_api_key", "api_key_quota"):
        return action
    text = json.dumps(body, ensure_ascii=False).casefold()
    if "balance" in text and any(x in text for x in ("insufficient", "low", "不足")): return "top_up_balance"
    if "quota" in text: return "api_key_quota"
    if "api key" in text or "api_key" in text or "invalid key" in text or "key expired" in text: return "reauthorize_api_key"
    return None


def _content(data):
    try:
        value = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise TokenDanceError("gateway response is not OpenAI compatible") from exc
    if not isinstance(value, str):
        raise TokenDanceError("gateway response content is invalid")
    return value[:100000]


class TokenDanceService:
    def __init__(self, db, *, transport=None, keyring_module=None, now=None):
        self.db = db
        self.transport = transport or _http_json
        self.keyring = keyring_module
        self.now = now or time.time
        self.base = os.environ.get("PVOM_TOKENDANCE_BASE", BASE).rstrip("/")
        self.gateway = os.environ.get("PVOM_TOKENDANCE_GATEWAY_BASE", GATEWAY).rstrip("/")

    def _get(self, key, default=None): return self.db.get_meta("tokendance:" + key, default)
    def _set(self, key, value):
        with self.db.conn: self.db.set_meta("tokendance:" + key, value)

    # 历史命名别名，避免同一套元数据读写出现两份实现。
    _load = _get
    _save = _set

    def _keyring(self):
        """返回可用的系统钥匙串后端；不可用时返回 None，并缓存导入结果。"""
        if self.keyring is not None:
            return self.keyring
        try:
            import keyring as kr
        except ImportError:
            self.keyring = False
            return None
        self.keyring = kr
        return kr

    def auth_url(self, key_name="PV-OM 巡检助手", app_url=None):
        callback = _callback_url()
        configured = os.environ.get("PVOM_TOKENDANCE_APP_URL", "")
        selected = _app_url(app_url)
        if configured and selected != _app_url(configured):
            raise ValueError("authorization App URL must equal the server-configured fixed URL")
        app_url = selected
        verifier = _b64(secrets.token_bytes(32))
        challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
        state = secrets.token_urlsafe(32)
        states = self._get("oauth_states", {})
        now = self.now()
        states = {k:v for k,v in states.items() if now-float(v["created_at"]) <= STATE_TTL}
        states[state] = {"verifier":verifier,"callback_url":callback,"app_url":app_url,
                         "key_name":str(key_name)[:80],"created_at":now}
        self._set("oauth_states", states)
        query = urllib.parse.urlencode({"callback_url":callback,"code_challenge":challenge,
            "code_challenge_method":"S256","app_url":app_url,"key_name":str(key_name)[:80],"state":state})
        return {"authorization_url":self.base+"/auth?"+query,"state":state,
                "expires_at":int(now+STATE_TTL),"app_url":app_url}

    def callback_url_for_handler(self, query):
        result = self.callback(query)
        title = "TokenDance authorization complete" if result.get("status") == "authorized" else "Authorization cancelled"
        detail = "You may close this window and return to PV-OM."
        return "<!doctype html><meta charset=utf-8><title>TokenDance OAuth</title>" + f"<h1>{title}</h1><p>{detail}</p>"

    def callback_html(self, query):
        result = self.callback(query)
        title = "授权已完成" if result.get("status") == "authorized" else "用户取消授权"
        detail = "可以关闭此窗口并返回 PV-OM。" if result.get("status") == "authorized" else "未保存或更改 API Key。"
        return ("<!doctype html><meta charset=utf-8><title>TokenDance OAuth</title>"
                "<main style='font:16px sans-serif;max-width:560px;margin:12vh auto;padding:24px'>"
                f"<h1>{title}</h1><p>{detail}</p></main>").encode("utf-8")

    def _store_key(self, key):
        kr = self._keyring()
        if kr is not None:
            kr.set_password("pv-om-loop/tokendance","api-key",key)
            self._set("key_storage","keyring")
            return
        master=os.environ.get("PVOM_TOKENDANCE_ENCRYPTION_KEY","")
        if len(master)<32: raise TokenDanceError("Secure key storage unavailable; configure keyring or encryption key",503)
        try:
            from cryptography.fernet import Fernet
        except ImportError as exc: raise TokenDanceError("cryptography is required for encrypted server key storage",503) from exc
        f=Fernet(base64.urlsafe_b64encode(hashlib.sha256(master.encode()).digest()))
        self._set("encrypted_key",f.encrypt(key.encode()).decode("ascii")); self._set("key_storage","fernet")

    def _key(self):
        kind=self._get("key_storage","")
        if kind=="keyring":
            kr=self._keyring()
            if kr is None: return None
            return kr.get_password("pv-om-loop/tokendance","api-key")
        if kind=="fernet":
            master=os.environ.get("PVOM_TOKENDANCE_ENCRYPTION_KEY","")
            if len(master)<32: return None
            from cryptography.fernet import Fernet
            try: return Fernet(base64.urlsafe_b64encode(hashlib.sha256(master.encode()).digest())).decrypt(self._get("encrypted_key","").encode()).decode()
            except Exception: return None
        return None

    def key_status(self):
        try: app_url=self._get("app_url",_app_url())
        except ValueError: app_url=""
        return {"authorized":bool(self._key()),"app_url":app_url,
                "key_name":self._get("key_name",""),"storage":self._get("key_storage","none")}

    def callback(self, query):
        state=str(query.get("state", "")); states=self._get("oauth_states",{}); record=states.pop(state,None); self._set("oauth_states",states)
        if not record or self.now()-float(record["created_at"])>STATE_TTL: raise TokenDanceError("OAuth state invalid or expired",400)
        callback = _callback_url()
        if record.get("callback_url") != callback:
            raise TokenDanceError("OAuth callback URL changed after authorization began",400)
        if query.get("error")=="access_denied": return {"status":"access_denied"}
        if query.get("error"): raise TokenDanceError("OAuth authorization failed",400)
        code=str(query.get("code", ""))
        if not code or len(code)>2048: raise TokenDanceError("OAuth code missing",400)
        status,headers,data=self.transport(self.base+"/portal/api/v1/auth/keys",method="POST",
            body={"code":code,"code_verifier":record["verifier"],"code_challenge_method":"S256"})
        if status<200 or status>=300: raise TokenDanceError("Authorization code exchange failed",502,_recovery(headers,data))
        key=data.get("key") if isinstance(data,dict) else None
        if not isinstance(key,str) or not key.strip() or len(key)>4096: raise TokenDanceError("Provider returned invalid key")
        self._store_key(key.strip()); self._set("app_url",record["app_url"]); self._set("key_name",record["key_name"])
        return {"status":"authorized","app_url":record["app_url"],"key_name":record["key_name"]}

    def callback_url(self, query):
        result = self.callback(query)
        if result.get("status") == "authorized":
            title, detail = "TokenDance authorization complete", "You may close this window and return to PV-OM."
        else:
            title, detail = "Authorization cancelled", "No key was stored. You may close this window."
        return "<!doctype html><meta charset=utf-8><title>TokenDance OAuth</title>" + f"<h1>{title}</h1><p>{detail}</p>"

    def status(self):
        pending=self._get("pending_requests",{})
        return {**self.key_status(),"pending_requests":[{"request_id":k,"status":v["status"],"created_at":v["created_at"]} for k,v in pending.items()]}

    def forget(self):
        kr = self._keyring()
        if self._get("key_storage")=="keyring" and kr is not None:
            try: kr.delete_password("pv-om-loop/tokendance","api-key")
            except Exception: pass
        for key in ("encrypted_key","key_storage","app_url","key_name","pending_requests","payment_sessions","oauth_states"):
            self._set(key,{} if key.endswith(("requests","sessions","states")) else "")
        return {"forgotten":True}

    def chat(self,payload,app_url=None,_paid_retry=False,evidence_snapshot_sha256=None,evidence_kind=None):
        key=self._key()
        if not key: raise TokenDanceError("Authorize TokenDance first",401,"reauthorize_api_key")
        request_id=str(payload.get("request_id") or uuid.uuid4())
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}",request_id): raise ValueError("invalid request_id")
        messages=payload.get("messages")
        if not isinstance(messages,list) or not 1<=len(messages)<=MAX_MESSAGES: raise ValueError("messages must have 1..40 entries")
        clean=[]
        for m in messages:
            if not isinstance(m,dict) or m.get("role") not in ("system","user","assistant") or not isinstance(m.get("content"),str) or len(m["content"])>MAX_TEXT: raise ValueError("invalid chat message")
            clean.append({"role":m["role"],"content":m["content"]})
        if payload.get("stream") is True: raise ValueError("streaming is disabled for payment recovery")
        model=str(payload.get("model","deepseek-v3.2"))
        if not re.fullmatch(r"[A-Za-z0-9._:-]{1,80}",model): raise ValueError("invalid model")
        temperature=payload.get("temperature",0.2)
        if isinstance(temperature,bool) or not isinstance(temperature,(int,float)) or not 0<=temperature<=2: raise ValueError("invalid temperature")
        app_url=_app_url(app_url); body={"model":model,"messages":clean,"temperature":float(temperature),"stream":False}
        pending=self._load("pending_requests",{}); existing=pending.get(request_id)
        if existing and not _paid_retry:
            if existing.get("status")=="retrying": raise ValueError("request is already being replayed")
            if existing.get("status")=="waiting_payment":
                if self.now()-float(existing.get("created_at",0))<=REQUEST_TTL:
                    raise ValueError("request is waiting for payment; duplicate model submission blocked")
                pending.pop(request_id,None); self._set("pending_requests",pending)
        status,headers,data=self.transport(self.gateway+"/chat/completions",method="POST",body=body,
            headers={"Authorization":"Bearer "+key,"X-App-URL":app_url,"Idempotency-Key":request_id},timeout=60)
        recovery=_recovery(headers,data)
        if status<200 or status>=300:
            if recovery=="top_up_balance":
                pending=self._get("pending_requests",{}); pending[request_id]={"request":body,"app_url":app_url,"created_at":self.now(),"retry_count":0,"status":"waiting_payment","evidence_snapshot_sha256":evidence_snapshot_sha256,"evidence_kind":evidence_kind}; self._set("pending_requests",pending)
                return {"status":"payment_required","request_id":request_id,"recovery_action":recovery,"can_resume":True}
            raise TokenDanceError("Model request failed",402 if recovery else 502,recovery)
        pending=self._get("pending_requests",{}); pending.pop(request_id,None); self._set("pending_requests",pending)
        return {"status":"completed","request_id":request_id,"model":model,"app_url":app_url,
                "content":_content(data),"cost":data.get("cost"),"reference_cost":data.get("reference_cost")}

    def create_payment(self,request_id,amount):
        amount=int(amount)
        if not 1<=amount<=100000: raise ValueError("amount must be 1..100000 yuan")
        pending=self._get("pending_requests",{}); req=pending.get(request_id)
        if not req or req.get("status")!="waiting_payment": raise ValueError("no pending request")
        if self.now()-req["created_at"]>REQUEST_TTL: pending.pop(request_id,None); self._set("pending_requests",pending); raise ValueError("pending request expired")
        key=self._key()
        if not key: raise TokenDanceError("Reauthorize TokenDance",401,"reauthorize_api_key")
        status,headers,data=self.transport(self.base+"/portal/api/v1/payment/sessions",method="POST",body={"amount":amount},headers={"Authorization":"Bearer "+key})
        if status<200 or status>=300: raise TokenDanceError("Payment session failed",502,_recovery(headers,data))
        session=data.get("session",data); token=str(session.get("id") or session.get("session_id") or uuid.uuid4())
        row={"request_id":request_id,"status_url":_status_url(session.get("status_url",self.base+"/portal/api/v1/payment/sessions/"+token),self.base),
             "payment_url":_payment_url(session.get("payment_url",""),allow_empty=False),
             "alipay_url":_payment_url(session.get("alipay_url",""),allow_empty=True,allow_alipay=True),
             "expired_at":float(session.get("expired_at",0)),"status":"pending"}
        if row["expired_at"]<=self.now(): raise TokenDanceError("Provider returned expired payment session")
        sessions=self._get("payment_sessions",{}); sessions[token]=row; self._set("payment_sessions",sessions)
        return {"payment_session_id":token,"request_id":request_id,"payment_url":row["payment_url"],"alipay_url":row["alipay_url"],"expired_at":row["expired_at"],"poll_interval_s":3,"status":"pending"}

    def payment_status(self,payment_id):
        sessions=self._get("payment_sessions",{}); row=sessions.get(payment_id)
        if not row: raise ValueError("unknown payment session")
        if self.now()>=row["expired_at"]: row["status"]="expired"; sessions[payment_id]=row; self._set("payment_sessions",sessions); return {"payment_session_id":payment_id,"status":"expired","expired_at":row["expired_at"]}
        key=self._key()
        status,headers,data=self.transport(row["status_url"],headers={"Authorization":"Bearer "+str(key or "")})
        if status<200 or status>=300: raise TokenDanceError("Payment status check failed",502,_recovery(headers,data))
        state=data.get("status") or (data.get("session") or {}).get("status")
        if state not in ("pending","paid","failed","closed","refunded"): raise TokenDanceError("Invalid payment status")
        row["status"]=state; sessions[payment_id]=row; self._set("payment_sessions",sessions)
        return {"payment_session_id":payment_id,"request_id":row["request_id"],"status":state,"expired_at":row["expired_at"]}

    def retry_paid(self,payment_id):
        sessions=self._get("payment_sessions",{}); session=sessions.get(payment_id)
        if not session or session.get("status")!="paid": raise ValueError("Payment is not confirmed paid")
        if session.get("replay_consumed"): raise ValueError("replay already used for this payment session")
        pending=self._get("pending_requests",{}); rid=session["request_id"]; item=pending.get(rid)
        if not item: raise ValueError("cached request missing")
        if item.get("status")=="completed": raise ValueError("request already completed")
        if self.now()-item["created_at"]>REQUEST_TTL: pending.pop(rid,None); self._set("pending_requests",pending); raise ValueError("cached request expired")
        # 标记在途，但在收到平台终态响应前不消耗重试名额：传输异常/5xx 时允许用同一幂等键安全重试。
        item["status"]="retrying"; pending[rid]=item; self._set("pending_requests",pending)
        try:
            result=self.chat({**item["request"],"request_id":rid}, app_url=item["app_url"], _paid_retry=True,
                evidence_snapshot_sha256=item.get("evidence_snapshot_sha256"), evidence_kind=item.get("evidence_kind"))
        except Exception:
            pending=self._get("pending_requests",{})
            if rid in pending and pending[rid].get("status")=="retrying":
                pending[rid]["status"]="paid_retry_available"
                self._set("pending_requests",pending)
            raise
        # 已收到平台终态响应（完成或仍需再次充值），该支付会话的一次重放名额消耗完毕。
        sessions=self._get("payment_sessions",{})
        if payment_id in sessions:
            sessions[payment_id]["replay_consumed"]=True
            self._set("payment_sessions",sessions)
        if result.get("status")=="completed":
            pending=self._get("pending_requests",{}); pending.pop(rid,None); self._set("pending_requests",pending)
        # payment_required 时 chat 已写入新的 waiting_payment 记录（新的充值周期），保持其状态与计数。
        result["evidence_snapshot_sha256"] = item.get("evidence_snapshot_sha256")
        result["evidence_kind"] = item.get("evidence_kind")
        return result

    def balance(self):
        key=self._key()
        if not key: raise TokenDanceError("Authorize TokenDance first",401,"reauthorize_api_key")
        status,headers,data=self.transport(self.base+"/portal/api/v1/user/balance",headers={"Authorization":"Bearer "+key})
        if status<200 or status>=300: raise TokenDanceError("Balance lookup failed",502,_recovery(headers,data))
        node=data.get("balance") if isinstance(data,dict) else None
        # 官方响应为 {"balance": {"credits", "credits_used", "balance"}}；兼容扁平形态。
        if isinstance(node,dict):
            value=node.get("balance")
            credits=node.get("credits")
            credits_used=node.get("credits_used")
        else:
            value=node if node is not None else (data.get("data") or {}).get("balance")
            credits=credits_used=None
        result={"balance_microunits":value,
                "balance_yuan":float(value)/1e6 if isinstance(value,(int,float)) and not isinstance(value,bool) else None}
        if credits is not None: result["credits_microunits"]=credits
        if credits_used is not None: result["credits_used_microunits"]=credits_used
        return result

    def redeem(self,code):
        if not isinstance(code,str) or not 1<=len(code.strip())<=256: raise ValueError("invalid redemption code")
        key=self._key(); status,headers,data=self.transport(self.base+"/portal/api/v1/redemption/redeem",method="POST",body={"code":code.strip()},headers={"Authorization":"Bearer "+str(key or "")})
        if status<200 or status>=300: raise TokenDanceError("Redemption failed",502,_recovery(headers,data))
        return data
