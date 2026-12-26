"""Check a JSON value against a JSON Schema, with messages a model can act on.

The part of draft 2020-12 DemoCut's own schemas use, no more: a keyword this
module does not know is an error in the schema, never something to skip.
"""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

_ANNOTATIONS = {"$schema", "$id", "$defs", "$comment", "title", "description", "default",
                "examples", "format", "deprecated", "readOnly", "writeOnly"}
_CHECKED = {"$ref", "type", "enum", "const", "properties", "required", "additionalProperties",
            "propertyNames", "minProperties", "maxProperties", "items", "prefixItems",
            "minItems", "maxItems", "uniqueItems", "minLength", "maxLength", "pattern",
            "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "allOf", "anyOf",
            "oneOf", "not", "if", "then", "else"}

_TYPES = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "boolean": lambda value: isinstance(value, bool),
    "null": lambda value: value is None,
    "number": lambda value: (not isinstance(value, bool) and (isinstance(value, int)
                             or isinstance(value, float) and math.isfinite(value))),
    "integer": lambda value: (not isinstance(value, bool) and (
        isinstance(value, int) or isinstance(value, float) and value.is_integer())),
}


class SchemaError(ValueError):
    """The schema itself is wrong. A bug in DemoCut, not in the value."""


def problems(value: Any, schema: Any, name: str = "", root: Any = None) -> List[str]:
    """Every mismatch, as ``scenes[2].voice: expected a string``."""
    found = []  # type: List[str]
    _check(value, schema, name, root if root is not None else schema, found)
    return found


def _named(name: str, text: str) -> str:
    return "%s: %s" % (name or "value", text)


def _quoted(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 80 else text[:77] + "..."


def _resolve(reference: str, root: Any) -> Any:
    if not reference.startswith("#"):
        raise SchemaError("only local references are supported: %s" % reference)
    target = root
    for part in reference[1:].split("/")[1:]:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(target, dict) or part not in target:
            raise SchemaError("no such definition: %s" % reference)
        target = target[part]
    return target


def _same(left: Any, right: Any) -> bool:
    """JSON equality: ``True`` is not ``1``, ``1.0`` is."""
    if isinstance(left, bool) or isinstance(right, bool):
        return left is right
    return left == right


def _check(value: Any, schema: Any, name: str, root: Any, found: List[str]) -> None:
    if schema is True:
        return
    if schema is False:
        found.append(_named(name, "not allowed here"))
        return
    unknown = set(schema) - _ANNOTATIONS - _CHECKED
    if unknown:
        raise SchemaError("unknown keyword %s" % ", ".join(sorted(unknown)))
    if "$ref" in schema:
        _check(value, _resolve(schema["$ref"], root), name, root, found)

    wanted = schema.get("type")
    if wanted is not None:
        kinds = [wanted] if isinstance(wanted, str) else wanted
        if not any(_TYPES[kind](value) for kind in kinds):
            found.append(_named(name, "expected %s, got %s" % (" or ".join(kinds),
                                                              _quoted(value))))
            return      # the other keywords would only repeat it
    if "enum" in schema and not any(_same(value, item) for item in schema["enum"]):
        found.append(_named(name, "expected one of %s, got %s" % (
            ", ".join(str(item) for item in schema["enum"]), _quoted(value))))
    if "const" in schema and not _same(value, schema["const"]):
        found.append(_named(name, "expected %r, got %s" % (schema["const"], _quoted(value))))

    if isinstance(value, dict):
        _check_object(value, schema, name, root, found)
    elif isinstance(value, list):
        _check_array(value, schema, name, root, found)
    elif isinstance(value, str):
        _check_string(value, schema, name, found)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        _check_number(value, schema, name, found)
    _check_combined(value, schema, name, root, found)


def _check_object(value: Dict, schema: Dict, name: str, root: Any, found: List[str]) -> None:
    prefix = name + "." if name else ""
    declared = schema.get("properties", {})
    for key in schema.get("required", []):
        if key not in value:
            found.append(_named(prefix + key, "required"))
    for key, item in value.items():
        if key in declared:
            _check(item, declared[key], prefix + str(key), root, found)
        elif schema.get("additionalProperties", True) is False:
            found.append(_named(prefix + str(key), "unknown field (expected %s)"
                                % ", ".join(sorted(declared)) if declared
                                else "unknown field"))
        else:
            _check(item, schema.get("additionalProperties", True), prefix + str(key), root,
                   found)
        if "propertyNames" in schema:
            _check(key, schema["propertyNames"], prefix + str(key), root, found)
    if len(value) < schema.get("minProperties", 0):
        found.append(_named(name, "expected at least %d fields" % schema["minProperties"]))
    if len(value) > schema.get("maxProperties", len(value)):
        found.append(_named(name, "expected at most %d fields" % schema["maxProperties"]))


def _check_array(value: List, schema: Dict, name: str, root: Any, found: List[str]) -> None:
    low, high = schema.get("minItems", 0), schema.get("maxItems", len(value))
    if not low <= len(value) <= high:
        wanted = ("exactly %d" % low if low == high else
                  "at least %d" % low if len(value) < low else "at most %d" % high)
        found.append(_named(name, "expected %s items, got %d" % (wanted, len(value))))
    first = schema.get("prefixItems", [])
    for index, item in enumerate(value):
        rule = first[index] if index < len(first) else schema.get("items", True)
        _check(item, rule, "%s[%d]" % (name, index), root, found)
    if schema.get("uniqueItems"):
        for index, item in enumerate(value):
            if any(_same(item, other) for other in value[:index]):
                found.append(_named("%s[%d]" % (name, index), "repeated"))


def _check_string(value: str, schema: Dict, name: str, found: List[str]) -> None:
    if len(value) < schema.get("minLength", 0):
        found.append(_named(name, "expected some text" if schema["minLength"] == 1 else
                            "expected at least %d characters" % schema["minLength"]))
    if len(value) > schema.get("maxLength", len(value)):
        found.append(_named(name, "%d characters, the limit is %d"
                            % (len(value), schema["maxLength"])))
    if "pattern" in schema and not re.search(schema["pattern"], value):
        found.append(_named(name, "%s does not match %s" % (_quoted(value),
                                                           schema["pattern"])))


def _check_number(value: float, schema: Dict, name: str, found: List[str]) -> None:
    low, high = schema.get("minimum"), schema.get("maximum")
    if (low is not None and value < low) or (high is not None and value > high):
        wanted = ("%g to %g" % (low, high) if None not in (low, high) else
                  "%g or more" % low if high is None else "%g or less" % high)
        found.append(_named(name, "expected %s, got %s" % (wanted, _quoted(value))))
    if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
        found.append(_named(name, "expected more than %g" % schema["exclusiveMinimum"]))
    if "exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]:
        found.append(_named(name, "expected less than %g" % schema["exclusiveMaximum"]))


def _closest(value: Any, options: List, name: str, root: Any) -> List[str]:
    """The complaints of the alternative the value was most likely meant for.

    One whose type fits comes first, then the one with the least to correct.
    """
    def cost(option: Any):
        rule = option
        while isinstance(rule, dict) and "$ref" in rule:
            rule = _resolve(rule["$ref"], root)
        kinds = rule.get("type") if isinstance(rule, dict) else None
        kinds = [kinds] if isinstance(kinds, str) else kinds or list(_TYPES)
        complaints = problems(value, option, name, root)
        return (not any(_TYPES[kind](value) for kind in kinds), len(complaints)), complaints

    return min((cost(option) for option in options), key=lambda pair: pair[0])[1]


def _check_combined(value: Any, schema: Dict, name: str, root: Any,
                    found: List[str]) -> None:
    for option in schema.get("allOf", []):
        _check(value, option, name, root, found)
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            matching = [option for option in schema[keyword]
                        if not problems(value, option, name, root)]
            if not matching:
                found.extend(_closest(value, schema[keyword], name, root))
            elif keyword == "oneOf" and len(matching) > 1:
                found.append(_named(name, "matches %d alternatives, expected one"
                                    % len(matching)))
    if "not" in schema and not problems(value, schema["not"], name, root):
        found.append(_named(name, "not allowed here"))
    if "if" in schema:
        branch = "else" if problems(value, schema["if"], name, root) else "then"
        if branch in schema:
            _check(value, schema[branch], name, root, found)


def check_schema(schema: Any, root: Optional[Any] = None, path: str = "#") -> None:
    """Raise :class:`SchemaError` on a keyword or a reference that does not exist."""
    root = schema if root is None else root
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise SchemaError("%s: a schema is an object or a boolean" % path)
    unknown = set(schema) - _ANNOTATIONS - _CHECKED
    if unknown:
        raise SchemaError("%s: unknown keyword %s" % (path, ", ".join(sorted(unknown))))
    kinds = schema.get("type", [])
    for kind in [kinds] if isinstance(kinds, str) else kinds:
        if kind not in _TYPES:
            raise SchemaError("%s: unknown type %r" % (path, kind))
    if "$ref" in schema:
        _resolve(schema["$ref"], root)
    for key in ("properties", "$defs"):
        for name, item in schema.get(key, {}).items():
            check_schema(item, root, "%s/%s/%s" % (path, key, name))
    for key in ("items", "additionalProperties", "propertyNames", "not", "if", "then", "else"):
        if key in schema:
            check_schema(schema[key], root, "%s/%s" % (path, key))
    for key in ("allOf", "anyOf", "oneOf", "prefixItems"):
        for index, item in enumerate(schema.get(key, [])):
            check_schema(item, root, "%s/%s/%d" % (path, key, index))
