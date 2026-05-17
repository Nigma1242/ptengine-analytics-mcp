from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx


class MetabaseError(Exception):
    pass


class MetabaseClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 180.0,
    ):
        self.base_url = (base_url or os.environ.get("METABASE_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("METABASE_API_KEY", "")
        if not self.base_url:
            raise MetabaseError("METABASE_BASE_URL not set (env var or constructor arg).")
        if not self.api_key:
            raise MetabaseError("METABASE_API_KEY not set (env var or constructor arg).")
        self._client = httpx.Client(
            base_url=self.base_url,
            headers={"x-api-key": self.api_key},
            timeout=timeout,
        )
        # Cache of table_id -> {"name": {name: field_id}, "display": {display_name: field_id}}
        self._field_id_cache: dict[int, dict[str, dict[str, int]]] = {}

    def _fetch_raw_metadata(self, table_id: int) -> dict[str, Any]:
        r = self._client.get(f"/api/table/{table_id}/query_metadata")
        if r.status_code not in (200, 202):
            raise MetabaseError(
                f"GET /api/table/{table_id}/query_metadata failed: "
                f"{r.status_code} {r.text[:300]}"
            )
        return r.json()

    def get_table_metadata(self, table_id: int) -> dict[str, Any]:
        data = self._fetch_raw_metadata(table_id)
        # Populate field_id cache opportunistically
        self._populate_field_cache(table_id, data)
        columns = [
            {
                "name": f.get("name"),
                "display_name": f.get("display_name"),
                "base_type": f.get("base_type"),
                "semantic_type": f.get("semantic_type"),
                "description": f.get("description"),
            }
            for f in data.get("fields", [])
        ]
        return {
            "table_id": table_id,
            "table_name": data.get("display_name") or data.get("name"),
            "schema": data.get("schema"),
            "description": data.get("description"),
            "columns": columns,
        }

    def _populate_field_cache(self, table_id: int, raw_meta: dict[str, Any]) -> None:
        name_map: dict[str, int] = {}
        display_map: dict[str, int] = {}
        for f in raw_meta.get("fields", []):
            fid = f.get("id")
            if fid is None:
                continue
            if f.get("name"):
                name_map[f["name"]] = fid
            if f.get("display_name"):
                display_map[f["display_name"]] = fid
        self._field_id_cache[table_id] = {"name": name_map, "display": display_map}

    def get_field_maps(self, table_id: int) -> tuple[dict[str, int], dict[str, int]]:
        """Returns (name_map, display_name_map) for use by the filter translator."""
        if table_id not in self._field_id_cache:
            self._populate_field_cache(table_id, self._fetch_raw_metadata(table_id))
        cached = self._field_id_cache[table_id]
        return cached["name"], cached["display"]

    def _build_query(
        self,
        database_id: int,
        table_id: int,
        filter_clause: list | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        inner: dict[str, Any] = {"source-table": table_id}
        if filter_clause is not None:
            inner["filter"] = filter_clause
        if limit is not None:
            inner["limit"] = limit
        return {"database": database_id, "type": "query", "query": inner}

    def export_table_csv(
        self,
        database_id: int,
        table_id: int,
        output_path: Path,
        filter_clause: list | None = None,
    ) -> int:
        """Stream the (optionally filtered) table to a CSV file. Returns bytes written."""
        query = self._build_query(database_id, table_id, filter_clause=filter_clause)
        form_data = {"query": json.dumps(query)}
        output_path.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with self._client.stream("POST", "/api/dataset/csv", data=form_data) as r:
            if r.status_code not in (200, 202):
                body = r.read().decode("utf-8", errors="replace")
                raise MetabaseError(
                    f"POST /api/dataset/csv failed: {r.status_code} {body[:500]}"
                )
            with output_path.open("wb") as fh:
                for chunk in r.iter_bytes():
                    fh.write(chunk)
                    size += len(chunk)
        return size

    def preview_table(
        self,
        database_id: int,
        table_id: int,
        rows: int = 10,
        filter_clause: list | None = None,
    ) -> dict[str, Any]:
        query = self._build_query(
            database_id, table_id, filter_clause=filter_clause, limit=rows
        )
        r = self._client.post("/api/dataset", json=query)
        if r.status_code not in (200, 202):
            raise MetabaseError(
                f"POST /api/dataset failed: {r.status_code} {r.text[:500]}"
            )
        result = r.json()
        data_block = result.get("data", {}) or {}
        cols = [
            c.get("display_name") or c.get("name")
            for c in data_block.get("cols", [])
        ]
        return {"columns": cols, "rows": data_block.get("rows", [])}

    def close(self) -> None:
        self._client.close()
