"""Translate high-level filter specs into MBQL filter clauses.

A filter spec is a dict with shape:
    {"column": <name>, "op": <operator>, "value": <value>}

`value` shape depends on `op`:
    - scalar for =, !=, >, >=, <, <=, contains, starts-with, ends-with
    - [start, end]  for between
    - list of scalars for in
    - omitted (or any) for is-null, not-null

Multiple filters in a list are combined with AND.

`column` matches Metabase field `name` first (snake_case),
then falls back to `display_name` if no name match.
"""
from __future__ import annotations

from typing import Any


class FilterError(Exception):
    pass


_SCALAR_OPS = {"=", "!=", ">", ">=", "<", "<=", "contains", "starts-with", "ends-with"}
_NULL_OPS = {"is-null", "not-null"}
_LIST_OPS = {"in", "between"}
_ALL_OPS = _SCALAR_OPS | _NULL_OPS | _LIST_OPS


def _resolve_field_id(column: str, field_map: dict[str, int], display_map: dict[str, int]) -> int:
    if column in field_map:
        return field_map[column]
    if column in display_map:
        return display_map[column]
    # Case-insensitive fallback
    lower = column.lower()
    for n, fid in field_map.items():
        if n.lower() == lower:
            return fid
    for n, fid in display_map.items():
        if n.lower() == lower:
            return fid
    available = sorted(set(field_map.keys()))
    raise FilterError(
        f"column '{column}' not found in table. "
        f"Available columns: {available}"
    )


def _field_ref(field_id: int) -> list:
    return ["field", field_id, None]


def _translate_one(spec: dict[str, Any], field_map: dict[str, int], display_map: dict[str, int]) -> list:
    if not isinstance(spec, dict):
        raise FilterError(f"filter must be a dict, got: {type(spec).__name__}")
    column = spec.get("column")
    op = spec.get("op")
    if not column:
        raise FilterError(f"filter missing 'column': {spec}")
    if not op:
        raise FilterError(f"filter missing 'op': {spec}")
    if op not in _ALL_OPS:
        raise FilterError(
            f"unknown op '{op}'. Supported: {sorted(_ALL_OPS)}"
        )

    field_id = _resolve_field_id(column, field_map, display_map)
    ref = _field_ref(field_id)

    if op in _NULL_OPS:
        return [op, ref]

    if "value" not in spec:
        raise FilterError(f"filter missing 'value' for op '{op}': {spec}")
    value = spec["value"]

    if op in _SCALAR_OPS:
        return [op, ref, value]

    if op == "between":
        if not (isinstance(value, (list, tuple)) and len(value) == 2):
            raise FilterError(
                f"'between' value must be a 2-element list [start, end], got: {value!r}"
            )
        return ["between", ref, value[0], value[1]]

    if op == "in":
        if not isinstance(value, (list, tuple)) or not value:
            raise FilterError(
                f"'in' value must be a non-empty list, got: {value!r}"
            )
        # MBQL '=' is variadic: ["=", field, v1, v2, ...] matches any of v1..vN
        return ["=", ref, *value]

    raise FilterError(f"unhandled op: {op}")  # unreachable


def translate(
    filters: list[dict[str, Any]] | None,
    field_map: dict[str, int],
    display_map: dict[str, int] | None = None,
) -> list | None:
    """Translate a list of filter specs into an MBQL filter clause (or None if empty).

    Multiple filters are combined with 'and'.
    """
    if not filters:
        return None
    display_map = display_map or {}
    clauses = [_translate_one(f, field_map, display_map) for f in filters]
    if len(clauses) == 1:
        return clauses[0]
    return ["and", *clauses]
