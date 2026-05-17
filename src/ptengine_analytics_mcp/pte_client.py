"""Ptengine data-query HTTP client（事件流 API）。

从 data-query/scripts/data_query.py 提取，保留 process / path 两个路由。
"""
from __future__ import annotations
import os
import json
import ssl
import urllib.request
import urllib.error


class PteClient:
    def __init__(self, base_url: str | None = None, auth_token: str | None = None,
                 fixed_uid: str | None = None):
        self.base_url = base_url or os.getenv(
            "PTE_API_BASE_URL", "https://xbackend.ptengine.com")
        self.auth_token = auth_token or os.getenv("PTE_AUTH_TOKEN")
        self.fixed_uid = fixed_uid or os.getenv(
            "PTE_FIXED_UID", "7b71d2aa-dc0d-4179-96c0-27330587fb50")
        if not self.auth_token:
            raise ValueError("PTE_AUTH_TOKEN not set")
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        self._ssl_ctx = ctx

    def query(self, body: dict, route: str = "process") -> dict:
        if route not in ("process", "path"):
            raise ValueError("route must be 'process' or 'path'")
        sid = body.get("profileId")
        if not sid:
            raise ValueError("body must contain profileId")

        url = f"{self.base_url}/schema-query/{route}"
        headers = {
            "Content-Type": "application/json",
            "sid": sid,
            "uid": self.fixed_uid,
            "Authorization": f"Bearer {self.auth_token}",
        }
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60, context=self._ssl_ctx) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def _graphql(self, payload: dict) -> dict:
        url = f"{self.base_url}/graphql"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.auth_token}",
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60, context=self._ssl_ctx) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def list_events(self, sid: str, timezone: str = "Asia/Tokyo",
                    property_limit: int = 5000) -> dict:
        """返回 sid 的全部 custom events + user properties 字典。

        实现 = data-query/scripts/get_events_and_user_properties_list.py 的两个 GraphQL query。
        """
        # 1. user properties via dictData
        prop_query = {
            "operationName": "dictData",
            "query": "\n            query dictData($where:DictDataWhereUniqueInput!){\n            dictData(where:$where)\n        }",
            "variables": {
                "where": {
                    "sid": sid,
                    "funName": "userPropertyName",
                    "propertyKey": "",
                    "timeZone": timezone,
                    "limit": property_limit,
                }
            },
        }
        prop_resp = self._graphql(prop_query)
        user_properties = (prop_resp.get("data") or {}).get("dictData") or []

        # 2. events + event properties
        ev_query = {
            "operationName": "getEventsWithProperties",
            "query": "\n            query getEventsWithProperties($sid:String!){\n                getEventsWithProperties(sid:$sid){\n                    key\n                    eventProperties{\n                        key\n                        type\n                    }\n                }\n            }\n        ",
            "variables": {"sid": sid},
        }
        ev_resp = self._graphql(ev_query)
        events = (ev_resp.get("data") or {}).get("getEventsWithProperties") or []

        return {
            "sid": sid,
            "events": [
                {
                    "key": e.get("key"),
                    "event_properties": [
                        {"key": p.get("key"), "type": p.get("type")}
                        for p in (e.get("eventProperties") or [])
                    ],
                }
                for e in events
            ],
            "event_count": len(events),
            "user_properties": [
                {
                    "key": p.get("key"),
                    "type": p.get("type"),
                    "source": p.get("source"),
                }
                for p in user_properties
            ],
            "user_property_count": len(user_properties),
        }
