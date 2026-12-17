#!/usr/bin/env python3
"""Generate the public API reference directly from source annotations."""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path
from typing import Iterable, Optional

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs" / "api-reference.md"

PUBLIC_CLASSES = (
    ("pyflumeng/auth.py", ("PersonalAuth", "PortalAuth")),
    ("pyflumeng/client.py", ("FlumeClient",)),
    ("pyflumeng/rate_limit.py", ("RateLimitState",)),
)

SEMANTIC_ENUMS = (
    "NotificationPreference",
    "DoNotAlertWeekday",
    "BudgetPeriod",
)

SEMANTIC_FUNCTIONS = (
    "unknown_notification_preference_bits",
    "set_notification_preference_bit",
    "build_usage_alert_rule_payload",
    "build_smart_leak_rule_payload",
    "build_do_not_alert_schedule_payload",
    "build_budget_payload",
    "build_emergency_contact_payload",
)


def _expr(node: Optional[ast.expr]) -> str:
    return ast.unparse(node) if node is not None else ""


def _arg(arg: ast.arg, default: Optional[ast.expr] = None) -> str:
    text = arg.arg
    if arg.annotation is not None:
        text += ": " + _expr(arg.annotation)
    if default is not None:
        text += " = " + _expr(default)
    return text


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = node.args
    positional = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    pairs = [
        (arg, default)
        for arg, default in zip(positional, defaults)
        if arg.arg not in {"self", "cls"}
    ]

    parts: list[str] = []
    posonly_count = sum(1 for arg, _ in pairs if arg in args.posonlyargs)
    for index, (arg, default) in enumerate(pairs, start=1):
        parts.append(_arg(arg, default))
        if posonly_count and index == posonly_count:
            parts.append("/")

    if args.vararg is not None:
        value = "*" + args.vararg.arg
        if args.vararg.annotation is not None:
            value += ": " + _expr(args.vararg.annotation)
        parts.append(value)
    elif args.kwonlyargs:
        parts.append("*")

    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        parts.append(_arg(arg, default))

    if args.kwarg is not None:
        value = "**" + args.kwarg.arg
        if args.kwarg.annotation is not None:
            value += ": " + _expr(args.kwarg.annotation)
        parts.append(value)

    returns = ""
    if node.returns is not None:
        returns = " -> " + _expr(node.returns)
    return "(" + ", ".join(parts) + ")" + returns


def _class_nodes(path: Path) -> dict[str, ast.ClassDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}


def _first_line(node: ast.AST) -> str:
    doc = ast.get_docstring(node, clean=True) or ""
    return doc.splitlines()[0] if doc else ""


def _public_methods(
    node: ast.ClassDef,
) -> Iterable[ast.FunctionDef | ast.AsyncFunctionDef]:
    methods = [
        item
        for item in node.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and (item.name == "__init__" or not item.name.startswith("_"))
    ]
    overloaded = {
        item.name
        for item in methods
        if any(_expr(decorator) == "overload" for decorator in item.decorator_list)
    }
    for item in methods:
        if item.name in overloaded and not any(
            _expr(decorator) == "overload" for decorator in item.decorator_list
        ):
            continue
        yield item


def _render_class(name: str, node: ast.ClassDef) -> list[str]:
    lines = [f"### `{name}`", ""]
    if _first_line(node):
        lines.extend([_first_line(node), ""])
    methods = list(_public_methods(node))
    if not methods:
        lines.extend(["No public methods are declared on this class.", ""])
        return lines
    for method in methods:
        if any(_expr(decorator) == "property" for decorator in method.decorator_list):
            annotation = _expr(method.returns) or "Any"
            lines.append(f"- `{method.name}: {annotation}` (property)")
            if _first_line(method):
                lines.append(f"  {_first_line(method)}")
            continue
        display_name = name if method.name == "__init__" else method.name
        lines.extend([f"- `{display_name}{_signature(method)}`"])
        if _first_line(method):
            lines.append(f"  {_first_line(method)}")
    lines.append("")
    return lines


def _model_fields(node: ast.ClassDef) -> list[tuple[str, str]]:
    fields: list[tuple[str, str]] = []
    for item in node.body:
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
            fields.append((item.target.id, _expr(item.annotation)))
    return fields


def _enum_values(node: ast.ClassDef) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for item in node.body:
        if (
            isinstance(item, ast.Assign)
            and len(item.targets) == 1
            and isinstance(item.targets[0], ast.Name)
            and not item.targets[0].id.startswith("_")
        ):
            values.append((item.targets[0].id, _expr(item.value)))
    return values


def _function_nodes(path: Path) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def generate() -> str:
    lines = [
        "# API reference",
        "",
        "This file is generated from the public signatures and model annotations in the source tree.",
        "Run `python scripts/generate_api_reference.py` after changing public APIs, or use `--check` to verify it is current.",
        "",
        "## Public classes",
        "",
    ]

    for relative_path, names in PUBLIC_CLASSES:
        classes = _class_nodes(ROOT / relative_path)
        for name in names:
            lines.extend(_render_class(name, classes[name]))

    lines.extend(
        [
            "## Request options and filters",
            "",
            "All keys are optional. Inherited options are listed under their base types.",
            "",
        ]
    )
    for name, node in _class_nodes(ROOT / "pyflumeng" / "types.py").items():
        if not name.endswith(("Options", "Params", "Includes")):
            continue
        lines.extend([f"### `{name}`", ""])
        parents = [
            f"`{_expr(base)}`" for base in node.bases if _expr(base) != "TypedDict"
        ]
        if parents:
            lines.extend(["Includes " + " and ".join(parents) + ".", ""])
        for key, annotation in _model_fields(node):
            lines.append(f"- `{key}: {annotation}`")
        lines.append("")

    lines.extend(["## Portal semantic helpers", ""])
    semantics_path = ROOT / "pyflumeng" / "semantics.py"
    semantic_classes = _class_nodes(semantics_path)
    for name in SEMANTIC_ENUMS:
        node = semantic_classes[name]
        lines.extend([f"### `{name}`", ""])
        if _first_line(node):
            lines.extend([_first_line(node), ""])
        lines.extend(["| Name | Value |", "| --- | --- |"])
        for member, value in _enum_values(node):
            lines.append(f"| `{member}` | `{value}` |")
        lines.append("")

    semantic_functions = _function_nodes(semantics_path)
    lines.extend(["### Payload and bitmask helpers", ""])
    for name in SEMANTIC_FUNCTIONS:
        node = semantic_functions[name]
        lines.append(f"- `{name}{_signature(node)}`")
        if _first_line(node):
            lines.append(f"  {_first_line(node)}")
    lines.append("")

    lines.extend(
        [
            "## Resource models",
            "",
            "All resource models inherit `FlumeModel`. API fields are preserved as mapping keys (`model['field']`) and by `to_dict()`. Attribute access (`model.field`) also works unless the name conflicts with a model method or property. For example, `budget.target` is a computed property, while `budget['target']` accesses the original API field, if present.",
            "",
            "Assigning a writable property as an attribute invokes its setter (for example, `rule.duration_hour_min = {'hour': 2, 'min': 5}` updates `rule.duration`). Mapping assignment to a colliding key only changes the stored API field.",
            "",
        ]
    )
    model_classes = _class_nodes(ROOT / "pyflumeng" / "models.py")
    for name, node in model_classes.items():
        if name == "FlumeModel":
            continue
        bases = {_expr(base).split("[")[0] for base in node.bases}
        if "FlumeModel" not in bases and name != "FlumeResponse":
            continue
        lines.extend([f"### `{name}`", ""])
        if _first_line(node):
            lines.extend([_first_line(node), ""])
        fields = _model_fields(node)
        if fields:
            lines.extend(["| Field | Type |", "| --- | --- |"])
            for field, annotation in fields:
                lines.append(f"| `{field}` | `{annotation}` |")
            lines.append("")
        else:
            lines.extend(
                [
                    "Flume does not publish a stable field schema for this resource. The model intentionally remains open and preserves every key returned by the API.",
                    "",
                ]
            )

    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    rendered = generate()
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != rendered:
            print(f"{OUTPUT.relative_to(ROOT)} is out of date", file=sys.stderr)
            return 1
        return 0
    OUTPUT.write_text(rendered, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
