"""Bounded, deterministic tool execution for generated agents."""

from __future__ import annotations

import ast
import csv
import io
import operator
from datetime import date
from typing import Any
from urllib.parse import urlencode

import requests

from ..generator.tool_registry import TOOLS

_ALLOWED_HOST = "api.open-meteo.com"
_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def tool_descriptions(names: list[str]) -> list[dict[str, str]]:
    known = {tool.name: tool.description for tool in TOOLS}
    return [{"name": name, "description": known.get(name, "unknown tool")} for name in names]


def _safe_calculate(expression: str) -> str:
    def evaluate(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
            return _BINOPS[type(node.op)](evaluate(node.left), evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = evaluate(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        raise ValueError("only numeric arithmetic is permitted")

    tree = ast.parse(expression, mode="eval")
    return f"{evaluate(tree.body):.4f}"


def _csv_lookup(query: str, documents: list[dict[str, Any]]) -> str:
    for doc in documents:
        if doc.get("kind") != "csv":
            continue
        rows = list(csv.reader(io.StringIO(doc.get("raw_csv") or doc["text"])))
        if not rows:
            continue
        header, body = rows[0], rows[1:]
        terms = [term.lower() for term in query.split() if len(term) > 2]
        matches = []
        for row in body:
            line = "; ".join(f"{name}: {value}" for name, value in zip(header, row))
            if any(term in line.lower() for term in terms):
                matches.append(line)
        if matches:
            return " | ".join(matches[:3])
    return "No matching CSV row found."


def _http_weather(arguments: dict[str, Any]) -> str:
    params = {
        "latitude": arguments.get("latitude", 0),
        "longitude": arguments.get("longitude", 0),
        "current": "temperature_2m,relative_humidity_2m",
    }
    url = f"https://{_ALLOWED_HOST}/v1/forecast?{urlencode(params)}"
    response = requests.get(url, timeout=8)
    response.raise_for_status()
    return str(response.json().get("current", {}))[:500]


def execute_tool(name: str, arguments: dict[str, Any], documents: list[dict[str, Any]]) -> str:
    """Execute an approved tool with strict timeouts and bounded output."""
    if name == "csv_lookup":
        return _csv_lookup(str(arguments.get("query", "")), documents)[:1000]
    if name == "calculator":
        return _safe_calculate(str(arguments.get("expression", "")))[:200]
    if name == "current_date":
        return date.today().isoformat()
    if name == "public_http":
        return _http_weather(arguments)[:600]
    raise ValueError(f"Tool not registered: {name}")
