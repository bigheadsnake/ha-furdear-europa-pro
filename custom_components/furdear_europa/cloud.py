"""Read one Tuya Cloud schedule. No write, streaming or LAN credentials."""

from datetime import datetime, timezone
import hashlib
import hmac
from time import time
from urllib.parse import quote, urlencode

from aiohttp import ClientError

from .meal_plan import decode_meal_plan

BASE_URL = "https://openapi.tuyacn.com"
EMPTY_HASH = hashlib.sha256(b"").hexdigest()
DAY_MS = 86_400_000


class PlanError(Exception):
    """Safe error code for display. Never attach the HTTP body or credentials."""


def _headers(client_id, secret, target, token, timestamp):
    """Sign an empty-body GET with the exact query sent over HTTPS."""
    message = f"{client_id}{token}{timestamp}GET\n{EMPTY_HASH}\n\n{target}"
    signature = hmac.digest(secret.encode(), message.encode(), "sha256").hex().upper()
    headers = {
        "client_id": client_id,
        "t": timestamp,
        "sign_method": "HMAC-SHA256",
        "sign": signature,
    }
    if token:
        headers["access_token"] = token
    return headers


def _report(item, source, now_ms):
    if not isinstance(item, dict) or item.get("code") != "meal_plan":
        return None
    if source == "shadow" and str(item.get("dp_id", 223)) != "223":
        return None
    timestamp = item.get("time" if source == "shadow" else "eventTime")
    if not isinstance(timestamp, int) or not 10**12 <= timestamp <= now_ms + 300_000:
        return None
    if source == "history" and timestamp < now_ms - DAY_MS:
        return None
    return {
        "source": source,
        "payload": item.get("value"),
        "received_at": datetime.fromtimestamp(timestamp / 1000, timezone.utc).isoformat(),
    }


def _validated(report):
    # An empty or newer unknown packet might mean that the schedule was cleared.
    # Do not silently replace it with an old schedule from the logs.
    if decode_meal_plan(report["payload"]) is None:
        raise PlanError("invalid_plan")
    return report


async def async_fetch_plan(session, device_id, client_id, secret):
    """Use the project's own credentials and read only this device's meal_plan."""

    async def get(path, token="", **params):
        target = path + "?" + urlencode(sorted(params.items()))
        headers = _headers(client_id, secret, target, token, str(int(time() * 1000)))
        async with session.get(
            BASE_URL + target, headers=headers, allow_redirects=False, timeout=10
        ) as response:
            if response.status in (401, 403):
                raise PlanError("cloud_auth")
            if response.status != 200:
                raise PlanError("cloud_unavailable")
            body = await response.json()
        if not isinstance(body, dict) or body.get("success") is not True:
            raise PlanError("cloud_auth" if not token else "cloud_query")
        result = body.get("result")
        if not isinstance(result, dict):
            raise PlanError("cloud_query")
        return result

    try:
        auth = await get("/v1.0/token", grant_type=1)
        token = auth.get("access_token")
        if not isinstance(token, str) or not token:
            raise PlanError("cloud_auth")
        device = quote(device_id, safe="")
        state = await get(
            f"/v2.0/cloud/thing/{device}/shadow/properties", token, codes="meal_plan"
        )
        now = int(time() * 1000)
        properties = state.get("properties")
        if not isinstance(properties, list):
            raise PlanError("cloud_query")
        for item in properties:
            if report := _report(item, "shadow", now):
                return _validated(report)
        history = await get(
            f"/v2.1/cloud/thing/{device}/report-logs", token,
            codes="meal_plan", start_time=now - DAY_MS, end_time=now, size=20,
        )
        if history.get("deviceId", device_id) != device_id:
            raise PlanError("cloud_query")
        logs = history.get("logs")
        if not isinstance(logs, list):
            raise PlanError("cloud_query")
        latest = max(
            (r for item in logs if (r := _report(item, "history", now))),
            key=lambda r: r["received_at"], default=None,
        )
        if latest:
            return _validated(latest)
        raise PlanError("no_plan")
    except (ClientError, TimeoutError, ValueError, OSError):
        raise PlanError("cloud_unavailable") from None
