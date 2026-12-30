"""Exercise the real read-only HTTP client with a synthetic Tuya transport."""

import base64
from time import time
from unittest.mock import AsyncMock, MagicMock, patch

import tinytuya

from custom_components.furdear_europa.cloud import PlanError, _headers, async_fetch_plan
from custom_components.furdear_europa.meal_plan import decode_meal_plan


def schedule(tray=3):
    return base64.b64encode(bytes([127, 8, 15, tray, 45, 1, 25, 1, 0])).decode()


def success(result):
    return {"success": True, "result": result}


def transport(*responses):
    session = MagicMock()
    responses = iter(responses)

    def get(url, **kwargs):
        assert url.startswith("https://openapi.tuyacn.com/")
        assert kwargs["allow_redirects"] is False and kwargs["timeout"] <= 10
        assert "secret" not in kwargs["headers"]
        assert "synthetic-secret" not in str(kwargs)
        reply = MagicMock()
        reply.status = 200
        value = next(responses)
        if isinstance(value, Exception):
            raise value
        reply.json = AsyncMock(return_value=value)
        context = MagicMock()
        context.__aenter__.return_value = reply
        return context

    session.get.side_effect = get
    return session


def compare_requests():
    """Compare the GETs with TinyTuya's client, using synthetic data only."""
    with patch("requests.get") as request:
        request.return_value.status_code = 200
        request.return_value.text = '{"success":true,"result":{"access_token":"dummy"}}'
        request.return_value.content = request.return_value.text.encode()
        reference = tinytuya.Cloud(apiRegion="cn", apiKey="client", apiSecret="example")
        reference.cloudrequest("/v2.0/cloud/thing/sample/shadow/properties",
                               query={"codes": "meal_plan"})
        reference.cloudrequest("/v2.1/cloud/thing/sample/report-logs",
                               query={"size": 20, "codes": "meal_plan", "end_time": 5000,
                                      "start_time": 1000})
        assert request.call_count == 3
        for call in request.call_args_list:
            ref = call.kwargs["headers"]
            target = "/" + call.args[0].split("/", 3)[3]
            ours = _headers("client", "example", target, ref.get("access_token", ""), ref["t"])
            assert ours["sign"] == ref["sign"] and "secret" not in ours


async def exercise_http():
    compare_requests()
    now = int(time() * 1000)
    token = success({"access_token": "test-token"})
    report = {"code": "meal_plan", "time": now, "dp_id": 223, "value": schedule()}
    shadow = success({"properties": [report]})
    missing = success({"properties": []})
    logs = success({"deviceId": "sample", "logs": [
        {"code": "meal_plan", "eventTime": now - 3000, "value": schedule(1)},
        {"code": "meal_plan", "eventTime": now - 500, "value": schedule(4)},
        {"code": "other", "eventTime": now, "value": schedule(5)},
    ]})

    async def fetch(session):
        return await async_fetch_plan(session, "sample", "client", "synthetic-secret")

    session = transport(token, shadow)
    result = await fetch(session)
    assert result["source"] == "shadow" and result["payload"] == schedule()
    auth, query = session.get.call_args_list
    assert auth.args[0].endswith("/v1.0/token?grant_type=1")
    assert "access_token" not in auth.kwargs["headers"]
    assert query.args[0].endswith("/v2.0/cloud/thing/sample/shadow/properties?codes=meal_plan")
    assert query.kwargs["headers"]["access_token"] == "test-token"
    assert "test-token" not in str(result)

    session = transport(token, missing, logs)
    found = await fetch(session)
    assert found["source"] == "history"
    assert decode_meal_plan(found["payload"])[0]["tray"] == 4
    assert "/v2.1/cloud/thing/sample/report-logs?codes=meal_plan&" in session.get.call_args.args[0]

    for expected, replies in [
        ("cloud_auth", [{"success": False, "msg": "synthetic-secret"}]),
        ("cloud_unavailable", [TimeoutError("synthetic-secret")]),
        ("cloud_query", [token, {"success": False}]),
        ("cloud_query", [token, missing, success({"deviceId": "different", "logs": []})]),
        ("no_plan", [token, missing, success({"logs": []})]),
        ("no_plan", [token, missing, success({"logs": [
            {"code": "meal_plan", "eventTime": now - 90_000_000, "value": schedule()},
        ]})]),
        ("invalid_plan", [token, success({"properties": [{**report, "value": ""}]})]),
        ("invalid_plan", [token, missing, success({"logs": [
            {"code": "meal_plan", "eventTime": now, "value": "bad"},
            {"code": "meal_plan", "eventTime": now - 1000, "value": schedule()},
        ]})]),
    ]:
        try:
            await fetch(transport(*replies))
        except PlanError as err:
            assert str(err) == expected, err
        else:
            raise AssertionError(expected)
    print("PASS shadow, v2.1 log fallback, selection, no redirects and safe errors")
