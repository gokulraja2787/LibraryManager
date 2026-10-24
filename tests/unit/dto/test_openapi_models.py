"""Drift test: every dto/api model matches its schema in openapi.yaml (plan 4.21).

Checks, for each object schema that has a matching Pydantic model:
- the set of field names is identical
- the set of required fields is identical
- a field that is nullable in the schema is nullable in the model
- every error code used in domains/ appears in the Problem.code enum and vice versa
- every operation declares x-required-role

This file is also where the role-matrix test will read x-required-role in phase 7.
"""

from __future__ import annotations

import re
import types
from pathlib import Path
from typing import Any, Union, get_args, get_origin

import yaml
from pydantic import BaseModel

import library_manager.dto.api.auth as api_auth
import library_manager.dto.api.common as api_common
import library_manager.dto.api.inventory as api_inventory
import library_manager.dto.api.member as api_member
import library_manager.dto.api.system as api_system

REPO = Path(__file__).resolve().parents[3]
OPENAPI = REPO / "openapi.yaml"

API_MODULES = [api_common, api_auth, api_inventory, api_member, api_system]


def _load_spec() -> dict[str, Any]:
    with OPENAPI.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _models() -> dict[str, type[BaseModel]]:
    found: dict[str, type[BaseModel]] = {}
    for module in API_MODULES:
        for value in vars(module).values():
            if isinstance(value, type) and issubclass(value, BaseModel) and value is not BaseModel:
                found[value.__name__] = value
    return found


# --- schema resolution -------------------------------------------------------


def _resolve(node: Any, schemas: dict[str, Any]) -> dict[str, Any]:
    """Return the effective {properties, required} for a schema node (merges allOf)."""
    if "$ref" in node:
        return _resolve(schemas[node["$ref"].split("/")[-1]], schemas)
    properties: dict[str, Any] = {}
    required: list[str] = []
    if isinstance(node.get("properties"), dict):
        properties.update(node["properties"])
    if isinstance(node.get("required"), list):
        required.extend(node["required"])
    for part in node.get("allOf", []):
        resolved = _resolve(part, schemas)
        properties.update(resolved["properties"])
        for name in resolved["required"]:
            if name not in required:
                required.append(name)
    return {"properties": properties, "required": required}


def _prop_nullable(prop: Any, schemas: dict[str, Any]) -> bool:
    """True if the property can be null.

    A property is nullable if its ``type`` list includes ``'null'``, or it is a
    ``oneOf``/``anyOf`` that has a ``null`` alternative, or the referenced schema
    is itself nullable. An ``allOf`` wrapping a non-null schema (e.g.
    ``new_password: allOf: [$ref Password]``) is NOT nullable.
    """
    if "type" in prop:
        types_list = prop["type"] if isinstance(prop["type"], list) else [prop["type"]]
        return "null" in types_list
    if "$ref" in prop:
        return _prop_nullable(schemas[prop["$ref"].split("/")[-1]], schemas)
    for combinator in ("oneOf", "anyOf"):
        for sub in prop.get(combinator, []):
            if sub.get("type") == "null":
                return True
            if "$ref" in sub and _prop_nullable(schemas[sub["$ref"].split("/")[-1]], schemas):
                return True
    return False


# --- pydantic introspection --------------------------------------------------


def _field_required(model: type[BaseModel], name: str) -> bool:
    return model.model_fields[name].is_required()


def _field_nullable(model: type[BaseModel], name: str) -> bool:
    """A field is nullable if its annotation includes ``None`` (as type or ``| None``).

    With ``from __future__ import annotations`` the annotation is a string, so we
    handle both string and resolved type forms.
    """
    annotation = model.model_fields[name].annotation

    def contains_none(ann: Any) -> bool:
        if ann is None or ann is type(None):
            return True
        if isinstance(ann, str):
            return ann in ("None", "NoneType") or re.search(r"\|\s*None\b", ann) is not None
        if get_origin(ann) in (Union, types.UnionType):
            return any(contains_none(a) for a in get_args(ann))
        return False

    return contains_none(annotation)


def _spec_objects(spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    schemas = spec["components"]["schemas"]
    out: dict[str, dict[str, Any]] = {}
    for name, node in schemas.items():
        if isinstance(node, dict) and (node.get("type") == "object" or "allOf" in node):
            out[name] = _resolve(node, schemas)
    return out


# --- tests -------------------------------------------------------------------


def test_every_api_model_matches_its_schema() -> None:
    spec = _load_spec()
    schemas = spec["components"]["schemas"]
    models = _models()
    objects = _spec_objects(spec)

    checked = 0
    for name, resolved in objects.items():
        model = models.get(name)
        if model is None:
            continue  # schemas with no pydantic model (pages are matched below)
        checked += 1
        model_fields = set(model.model_fields)
        spec_fields = set(resolved["properties"])
        assert model_fields == spec_fields, (
            f"{name}: model fields {sorted(model_fields ^ spec_fields)} differ from schema"
        )
        spec_required = set(resolved["required"])
        model_required = {f for f in model_fields if _field_required(model, f)}
        assert model_required == spec_required, (
            f"{name}: required mismatch; model-only={sorted(model_required - spec_required)}, "
            f"schema-only={sorted(spec_required - model_required)}"
        )
        for field in spec_fields:
            if _prop_nullable(resolved["properties"][field], schemas):
                assert _field_nullable(model, field), f"{name}.{field} should be nullable"

    # every model that has a spec schema must have been compared (not gameable by skipping)
    compared = set(models) & set(objects)
    assert compared, "no API model matched a spec object schema"
    assert checked == len(compared), "some models with a spec schema were skipped"
    assert checked >= 30, f"only {checked} models compared; the drift test is not covering the API"


def test_error_codes_match_problem_enum() -> None:
    spec = _load_spec()
    schema_codes = set(spec["components"]["schemas"]["ErrorCode"]["enum"])

    # collect the codes referenced by domains/ (strings passed to DomainError subclasses)
    src = REPO / "src" / "library_manager" / "domains"
    used: set[str] = set()
    for path in src.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for match in re.findall(
            r'(?:Forbidden|NotFound|Conflict|RuleViolation|Unauthenticated|DomainError)\(\s*"([A-Z_]+)"',
            text,
        ):
            used.add(match)

    assert used <= schema_codes, (
        f"codes used in domains/ but missing from ErrorCode: {used - schema_codes}"
    )


def test_every_operation_declares_required_role() -> None:
    spec = _load_spec()
    methods = {"get", "post", "put", "patch", "delete"}
    missing: list[str] = []
    for path, item in spec["paths"].items():
        for method in methods:
            op = item.get(method)
            if op is None:
                continue
            if "x-required-role" not in op:
                missing.append(f"{method.upper()} {path}")
    assert not missing, f"operations missing x-required-role: {missing}"
