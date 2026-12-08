"""schema — 场景配置校验（JSON Schema draft-07 的实用子集，零第三方依赖）。

为什么不用 jsonschema 库: 核心要能在任意 python3 环境直接跑（不引入安装依赖），
而本 schema 只用到 type/required/properties/items/enum/const/pattern/min-max/$ref 等
基础关键字，实现一个子集校验器即可；需要完整校验时可用官方 jsonschema 库对同一份
schema 文件复核（见 core/tests/test_core.py 的对拍用例）。
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List

SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "schema", "scenario.schema.json")

_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "number": (int, float),
    "integer": int,
    "null": type(None),
}


class SchemaError(Exception):
    """schema 本身不合法（不是实例不合法）。"""


def load_schema(path: str | None = None) -> Dict[str, Any]:
    with open(path or SCHEMA_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _type_ok(value: Any, t: str) -> bool:
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if t == "boolean":
        return isinstance(value, bool)
    return isinstance(value, _TYPES[t])


def _resolve_ref(ref: str, root: Dict[str, Any]) -> Dict[str, Any]:
    if not ref.startswith("#/"):
        raise SchemaError(f"仅支持本地 $ref，收到 {ref}")
    node: Any = root
    for part in ref[2:].split("/"):
        node = node[part]
    return node


def validate(instance: Any, schema: Dict[str, Any], root: Dict[str, Any] | None = None,
             path: str = "$") -> List[str]:
    """返回错误列表（空 = 通过）。不抛异常，便于一次列出全部问题。"""
    root = root if root is not None else schema
    errs: List[str] = []

    if "$ref" in schema:
        return validate(instance, _resolve_ref(schema["$ref"], root), root, path)

    if "const" in schema and instance != schema["const"]:
        errs.append(f"{path}: 须等于 {schema['const']!r}，实际 {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errs.append(f"{path}: 须属于 {schema['enum']}，实际 {instance!r}")

    if "type" in schema:
        types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_type_ok(instance, t) for t in types):
            errs.append(f"{path}: 类型须为 {types}，实际 {type(instance).__name__} ({instance!r})")
            return errs  # 类型不对时后续关键字无意义

    if isinstance(instance, str):
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errs.append(f"{path}: 不匹配 pattern {schema['pattern']!r}，实际 {instance!r}")

    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if "minimum" in schema and instance < schema["minimum"]:
            errs.append(f"{path}: 小于 minimum {schema['minimum']}，实际 {instance}")
        if "maximum" in schema and instance > schema["maximum"]:
            errs.append(f"{path}: 大于 maximum {schema['maximum']}，实际 {instance}")

    if isinstance(instance, list):
        if "minItems" in schema and len(instance) < schema["minItems"]:
            errs.append(f"{path}: 元素数 {len(instance)} < minItems {schema['minItems']}")
        if "maxItems" in schema and len(instance) > schema["maxItems"]:
            errs.append(f"{path}: 元素数 {len(instance)} > maxItems {schema['maxItems']}")
        if "items" in schema:
            for i, item in enumerate(instance):
                errs += validate(item, schema["items"], root, f"{path}[{i}]")

    if isinstance(instance, dict):
        for key in schema.get("required", []):
            if key not in instance:
                errs.append(f"{path}: 缺少必填字段 {key!r}")
        props = schema.get("properties", {})
        addl = schema.get("additionalProperties", True)
        for key, val in instance.items():
            if key in props:
                errs += validate(val, props[key], root, f"{path}.{key}")
            elif addl is False:
                errs.append(f"{path}: 出现未声明字段 {key!r}（additionalProperties=false）")
            elif isinstance(addl, dict):
                errs += validate(val, addl, root, f"{path}.{key}")

    for key in ("anyOf", "oneOf"):
        if key in schema:
            subs = [validate(instance, s, root, path) for s in schema[key]]
            if key == "anyOf" and all(subs):
                errs.append(f"{path}: 不满足 anyOf 任一分支: {subs}")
            if key == "oneOf" and sum(1 for s in subs if not s) != 1:
                errs.append(f"{path}: 须恰好满足 oneOf 一个分支")

    return errs


def validate_scenario_dict(data: Dict[str, Any], schema: Dict[str, Any] | None = None) -> List[str]:
    return validate(data, schema or load_schema())
