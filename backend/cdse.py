# -*- coding: utf-8 -*-
"""Copernicus Data Space Ecosystem（CDSE）可选适配器。

定位：为 Sentinel-2 L2A 检索/后续影像下载提供受 OAuth 保护的通道。
- OAuth：`client_credentials` 客户端凭据，换取短时 access token；
- STAC：`https://stac.dataspace.copernicus.eu/v1/search`；
- S3：`https://eodata.dataspace.copernicus.eu/`，桶名 `eodata`；
- 未配置 Key、断网或响应坏报文时，上层仍可继续使用现有 Element84/AWS 公开 COG 链路。

密钥只从进程环境或被 Git 忽略的 `.env.local` 读取；模块不把密钥写入响应、日志或缓存。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import local_env

ROOT = Path(__file__).resolve().parents[1]
CACHE_FILE = ROOT / "data" / "cdse-token.json"

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
STAC_URL = "https://stac.dataspace.copernicus.eu/v1/search"
S3_ENDPOINT = "https://eodata.dataspace.copernicus.eu/"
S3_BUCKET = "eodata"
PROCESS_URL = "https://sh.dataspace.copernicus.eu/api/v1/process"

TOKEN_EXPIRY_GUARD_SEC = 60
TIMEOUT_SEC = 15
_LOCK = threading.RLock()
_STATE = {"lastFetchTry": 0.0, "error": ""}

ASSET_ALIASES = {
    "red": ("B04_10m", "B04_20m", "B04_60m", "B04", "red", "visual_red"),
    "nir": ("B08_10m", "B8A_20m", "B08", "nir", "visual_nir"),
    "scl": ("SCL_20m", "SCL_60m", "SCL", "scl", "mask"),
}


def _env(key: str) -> str:
    return os.environ.get(key, "").strip()


def oauth_configured() -> bool:
    return bool(_env("PVOM_CDSE_OAUTH_CLIENT_ID") and _env("PVOM_CDSE_OAUTH_SECRET"))


def s3_configured() -> bool:
    return bool(_env("PVOM_CDSE_S3_ACCESS_KEY") and _env("PVOM_CDSE_S3_SECRET_KEY"))


def _read_token_cache() -> dict:
    try:
        data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and data.get("access_token") else {}
    except Exception:
        return {}


def _save_token_cache(data: dict) -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CACHE_FILE)
    except OSError:
        pass


def _token_expired(cache: dict) -> bool:
    expires_at = cache.get("expiresAt")
    if not isinstance(expires_at, (int, float)):
        return True
    return time.time() >= expires_at - TOKEN_EXPIRY_GUARD_SEC


def _post_form(url: str, form: dict) -> dict:
    body = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
        return json.loads(resp.read().decode("utf-8"))


def access_token(force: bool = False) -> str:
    """返回可用 CDSE access token；未配置或鉴权失败时抛出异常。"""
    local_env.load()
    if not oauth_configured():
        raise ValueError("未配置 CDSE OAuth 客户端 ID 或密钥")
    with _LOCK:
        cached = _read_token_cache()
        if cached and not force and not _token_expired(cached):
            return cached["access_token"]
        try:
            token_payload = _post_form(TOKEN_URL, {
                "grant_type": "client_credentials",
                "client_id": _env("PVOM_CDSE_OAUTH_CLIENT_ID"),
                "client_secret": _env("PVOM_CDSE_OAUTH_SECRET"),
            })
            token = token_payload.get("access_token")
            if not isinstance(token, str) or not token:
                raise ValueError("CDSE 令牌响应缺少 access_token")
            expires_in = token_payload.get("expires_in")
            expires_in = int(expires_in) if isinstance(expires_in, (int, float)) else 1800
            data = {
                "access_token": token,
                "expiresAt": time.time() + expires_in,
                "expiresIn": expires_in,
                "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            }
            _save_token_cache(data)
            _STATE["error"] = ""
            _STATE["lastFetchTry"] = time.time()
            return token
        except Exception as exc:
            _STATE["error"] = str(exc)
            _STATE["lastFetchTry"] = time.time()
            raise


def auth_headers(force: bool = False) -> dict:
    """可用于 STAC/Process 请求的 Bearer 头；未配置时返回空对象。"""
    if not oauth_configured():
        return {}
    token = access_token(force=force)
    return {"Authorization": f"Bearer {token}"}


def _asset_href(assets: dict, key: str) -> str | None:
    aliases = ASSET_ALIASES[key]
    for alias in aliases:
        item = assets.get(alias)
        if isinstance(item, dict) and item.get("href"):
            return str(item["href"])
    # CDSE STAC 当前常用 `B04_10m` / `B08_10m` / `SCL_20m` 这类带分辨率后缀的键名。
    for band_prefix in {alias.split("_")[0] for alias in aliases if alias[0].isalpha()}:
        matches = [name for name in assets if name.startswith(band_prefix + "_")]
        for suffix in ("_10m", "_20m", "_60m"):
            for name in matches:
                item = assets.get(name)
                if name.endswith(suffix) and isinstance(item, dict) and item.get("href"):
                    return str(item["href"])
    return None


def search_scenes(bbox, days: int = 90, max_cloud: int = 30, limit: int = 6, force: bool = False) -> list[dict]:
    """在 CDSE STAC 检索 Sentinel-2 L2A；未配置凭据时不发起匿名请求。"""
    if not oauth_configured():
        raise ValueError("未配置 CDSE OAuth，无法请求 CDSE STAC")
    from datetime import datetime, timedelta, timezone

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    payload = {
        "collections": ["sentinel-2-l2a"],
        "bbox": [round(float(x), 4) for x in bbox],
        "datetime": f"{start.strftime('%Y-%m-%dT%H:%M:%SZ')}/{end.strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "limit": limit,
        "query": {"eo:cloud_cover": {"lt": max_cloud}},
        "sortby": [{"field": "properties.datetime", "direction": "desc"}],
    }
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        STAC_URL, data=body,
        headers={**auth_headers(force=force), "Content-Type": "application/json", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=TIMEOUT_SEC) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    features = data.get("features") or []
    out: list[dict] = []
    for best in sorted(features, key=lambda f: f.get("properties", {}).get("eo:cloud_cover", 100.0))[:limit]:
        assets = best.get("assets") or {}
        hrefs = {k: _asset_href(assets, k) for k in ASSET_ALIASES}
        if not all(hrefs.values()):
            continue
        props = best.get("properties") or {}
        out.append({
            "sceneId": best.get("id", ""),
            "datetime": str(props.get("datetime", ""))[:19] + "Z",
            "cloudCover": round(float(props.get("eo:cloud_cover", -1)), 2),
            "red": hrefs["red"],
            "nir": hrefs["nir"],
            "scl": hrefs["scl"],
            "bbox": best.get("bbox"),
            "source": "cdse",
        })
    if not out:
        raise ValueError("CDSE STAC 候选场景缺少红/近红外/SCL 波段资产")
    return out


def summary(check: bool = False) -> dict:
    """健康状态；check=True 时才尝试换取/校验 token，默认只读本地缓存状态。"""
    local_env.load()
    token_ready = False
    token_source = "none"
    try:
        if check:
            access_token(force=True)
            token_ready = True
            token_source = "online"
        else:
            cached = _read_token_cache()
            token_ready = bool(cached and not _token_expired(cached))
            token_source = "cached" if token_ready else "none"
    except Exception as exc:
        token_ready = False
        token_source = "error"
        _STATE["error"] = str(exc)
    return {
        "oauthConfigured": oauth_configured(),
        "s3Configured": s3_configured(),
        "tokenReady": token_ready,
        "tokenSource": token_source,
        "s3Endpoint": S3_ENDPOINT,
        "s3Bucket": S3_BUCKET,
        "stacUrl": STAC_URL,
        "lastFetchTry": _STATE.get("lastFetchTry") or None,
        "error": _STATE.get("error") or "",
        "boundary": "CDSE 为可选遥感通道；未配置凭据时现有 Element84/AWS 公开 COG 链路不受影响。",
    }


def reset_runtime() -> None:
    with _LOCK:
        _STATE["lastFetchTry"] = 0.0
        _STATE["error"] = ""
