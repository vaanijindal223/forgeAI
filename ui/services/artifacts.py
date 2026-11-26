"""Read-only access to real ForgeAI run artifacts.

The UI never invents run state: every summary, status and metric here is derived
from files written by the existing factory. Values that could contain secrets
are redacted before they reach a Streamlit widget.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[2]

REQUIRED_COMPLETED = (
    "requirements.json",
    "agent.json",
    "eval_set.json",
    "scorecard.json",
    "budget.json",
    "report.md",
    "events.jsonl",
)
REQUIRED_BLOCKED = ("requirements.json", "budget.json", "report.md", "events.jsonl")
KNOWN_ARTIFACTS = (
    "report.md",
    "requirements.json",
    "agent.json",
    "eval_set.json",
    "eval_cases.jsonl",
    "scorecard.json",
    "budget.json",
    "iterations.jsonl",
    "events.jsonl",
    "ui_error.txt",
)

_SECRET_KEYS = ("api_key", "token", "secret", "password")
_REDACTED = "***"


def read_json(path: Path | str) -> Any | None:
    """Return parsed JSON, or ``None`` when the artifact is missing or invalid."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def read_jsonl(path: Path | str) -> list[dict[str, Any]]:
    """Return JSONL records, skipping malformed lines without fabricating data."""
    records: list[dict[str, Any]] = []
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return records
    for line in lines:
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def redact(value: Any) -> Any:
    """Recursively redact credential-like keys and inline API-key assignments."""
    if isinstance(value, dict):
        return {
            str(key): (_REDACTED if any(part in str(key).lower() for part in _SECRET_KEYS) else redact(item))
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        redacted = re.sub(
            r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[^\s,'\"}]+",
            r"\1: ***",
            value,
        )
        return redacted
    return value


def read_text_safe(path: Path | str) -> str:
    """Read text artifacts with credential-like assignments redacted."""
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return str(redact(raw))


def run_key(path: Path) -> str:
    """Stable selector value for a run directory."""
    return str(path.resolve())


def _demo_label(path: Path, root: Path) -> str:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return path.name
    return relative.as_posix().replace("/run", " / run")


def is_run_dir(path: Path) -> bool:
    return path.is_dir() and any((path / name).exists() for name in KNOWN_ARTIFACTS[:-1])


def discover_runs(root: Path | str | None = None) -> list[Path]:
    """Discover real runs under ``runs/`` and ``demos/*/run``."""
    base = Path(root) if root is not None else ROOT
    candidates: list[Path] = []

    runs_root = base / "runs"
    if runs_root.is_dir():
        candidates.extend(
            path
            for path in runs_root.iterdir()
            if path.is_dir() and not path.name.startswith((".", "_"))
        )

    demos_root = base / "demos"
    if demos_root.is_dir():
        candidates.extend(path / "run" for path in demos_root.iterdir() if (path / "run").is_dir())

    unique: dict[Path, None] = {}
    for path in candidates:
        resolved = path.resolve()
        if not str(resolved).startswith(str(base.resolve())):
            continue
        unique[resolved] = None
    return sorted(unique, key=lambda path: str(path).lower())


def is_demo_run(path: Path, root: Path | str | None = None) -> bool:
    base = Path(root) if root is not None else ROOT
    try:
        path.resolve().relative_to((base / "demos").resolve())
        return True
    except ValueError:
        return False


def run_label(path: Path, root: Path | str | None = None) -> str:
    base = Path(root) if root is not None else ROOT
    if is_demo_run(path, base):
        return f"Demo · {_demo_label(path, base)}"
    return path.name


def docs_dir_for_run(run_dir: Path) -> Path | None:
    """Find a co-located document directory; never guess from run contents."""
    for candidate in (run_dir / "docs", run_dir.parent / "docs"):
        if candidate.is_dir():
            return candidate
    return None


def _report_status(report: str) -> str | None:
    match = re.search(r"(?im)^- Status:\s*\*{0,2}([a-z_]+)", report)
    return match.group(1).lower() if match else None


def derive_status(run_dir: Path) -> str:
    """Classify status from events, report text and failure artifacts."""
    events = read_jsonl(run_dir / "events.jsonl")
    stages = {str(event.get("stage", "")) for event in events}
    report = read_text_safe(run_dir / "report.md")
    report_status = _report_status(report)

    if (run_dir / "ui_error.txt").is_file() or report_status == "failed":
        return "failed"
    if "blocked" in stages or report_status == "blocked":
        return "blocked"
    if "done" in stages or report_status == "completed":
        return "completed"
    if events:
        return "incomplete"
    return "unknown"


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def artifact_inventory(run_dir: Path) -> list[dict[str, Any]]:
    """List artifacts that actually exist, with size and modification time."""
    rows: list[dict[str, Any]] = []
    for name in KNOWN_ARTIFACTS:
        path = run_dir / name
        if not path.is_file():
            continue
        stat = path.stat()
        rows.append(
            {
                "name": name,
                "path": path,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )
    for path in sorted(run_dir.glob("scorecard_iteration_*.json")):
        stat = path.stat()
        rows.append(
            {
                "name": path.name,
                "path": path,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )
    for path in sorted(run_dir.glob("answers_iteration_*.jsonl")):
        stat = path.stat()
        rows.append(
            {
                "name": path.name,
                "path": path,
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            }
        )
    return sorted(rows, key=lambda row: row["name"])


def artifact_issues(run_dir: Path) -> list[str]:
    """Report missing or malformed artifacts, preserving an honest failure view."""
    status = derive_status(run_dir)
    required = REQUIRED_BLOCKED if status == "blocked" else REQUIRED_COMPLETED
    if status in {"failed", "unknown"}:
        required = ("events.jsonl",)

    issues: list[str] = []
    for name in required:
        path = run_dir / name
        if not path.is_file():
            issues.append(f"missing {name}")
            continue
        if name.endswith(".json") and read_json(path) is None:
            issues.append(f"invalid {name}")
    if status == "completed" and not list(run_dir.glob("answers_iteration_*.jsonl")):
        issues.append("missing answers_iteration_*.jsonl")
    return issues


def last_activity(run_dir: Path) -> datetime | None:
    paths = [path for path in run_dir.iterdir() if path.is_file()] if run_dir.is_dir() else []
    if not paths:
        return None
    return datetime.fromtimestamp(max(_size(path) * 0 + path.stat().st_mtime for path in paths))


def summarize_run(run_dir: Path | str, root: Path | str | None = None) -> dict[str, Any]:
    """Build a UI view model entirely from persisted artifacts."""
    path = Path(run_dir)
    base = Path(root) if root is not None else ROOT
    events = redact(read_jsonl(path / "events.jsonl"))
    requirements = read_json(path / "requirements.json")
    agent = read_json(path / "agent.json")
    scorecard = read_json(path / "scorecard.json")
    budget = read_json(path / "budget.json")
    iterations = read_jsonl(path / "iterations.jsonl")
    report = read_text_safe(path / "report.md")
    failure_text = read_text_safe(path / "ui_error.txt")
    status = derive_status(path)

    start = next((event for event in events if event.get("stage") == "start"), {})
    done = next((event for event in events if event.get("stage") == "done"), {})
    config = start.get("config") if isinstance(start.get("config"), dict) else {}
    backend = str(start.get("backend") or config.get("backend") or "unknown")
    if agent and isinstance(agent.get("generation"), dict):
        backend = str(agent["generation"].get("model") or backend)

    groundability = requirements.get("groundability", {}) if isinstance(requirements, dict) else {}
    gaps = groundability.get("gaps", []) if isinstance(groundability.get("gaps"), list) else []
    tools = agent.get("tools", []) if isinstance(agent, dict) else []
    if not isinstance(tools, list):
        tools = []

    score = scorecard.get("overall") if isinstance(scorecard, dict) else None
    if not isinstance(score, (int, float)):
        score = done.get("final_score") if isinstance(done.get("final_score"), (int, float)) else None

    accepted_patches = sum(1 for record in iterations if record.get("accepted") is True)

    return {
        "key": run_key(path),
        "path": path,
        "name": run_label(path, base),
        "status": status,
        "score": float(score) if score is not None else None,
        "passed": scorecard.get("passed") if isinstance(scorecard, dict) else None,
        "total": scorecard.get("total") if isinstance(scorecard, dict) else None,
        "agent_version": agent.get("version") if isinstance(agent, dict) else None,
        "backend": backend,
        "tool_names": [str(tool.get("name")) for tool in tools if isinstance(tool, dict)],
        "tool_count": len([tool for tool in tools if isinstance(tool, dict)]),
        "gap_count": len(gaps),
        "groundability": str(groundability.get("status", "not recorded")),
        "iterations": len(read_iteration_scorecards(path)),
        "accepted_patches": accepted_patches,
        "budget_exceeded": bool(budget.get("exceeded")) if isinstance(budget, dict) else None,
        "is_demo": is_demo_run(path, base),
        "docs_dir": docs_dir_for_run(path),
        "artifacts": artifact_inventory(path),
        "issues": artifact_issues(path),
        "events": events,
        "report": report,
        "failure_text": failure_text,
        "requirements": requirements,
        "agent": agent,
        "scorecard": scorecard,
        "budget": budget,
        "activity": last_activity(path),
    }


def read_iteration_scorecards(run_dir: Path | str) -> list[dict[str, Any]]:
    """Load real per-iteration scorecards in iteration order."""
    cards: list[tuple[int, dict[str, Any]]] = []
    for path in Path(run_dir).glob("scorecard_iteration_*.json"):
        card = read_json(path)
        if not isinstance(card, dict):
            continue
        iteration = card.get("iteration", 0)
        if not isinstance(iteration, int):
            continue
        cards.append((iteration, card))
    cards.sort(key=lambda item: item[0])
    return [card for _, card in cards]


def summarize_overview(runs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate only artifact-derived values for the Overview page."""
    rows = list(runs)
    statuses = {"completed": 0, "blocked": 0, "failed": 0, "incomplete": 0, "unknown": 0}
    for row in rows:
        status = str(row.get("status", "unknown"))
        statuses[status] = statuses.get(status, 0) + 1

    scores = [float(row["score"]) for row in rows if isinstance(row.get("score"), (int, float))]
    demo_agents = [row for row in rows if row.get("is_demo") and isinstance(row.get("agent"), dict)]
    recent: list[dict[str, Any]] = []
    for row in rows:
        for event in row.get("events", []):
            recent.append(
                {
                    "run": str(row.get("name", "")),
                    "stage": str(event.get("stage", "")),
                    "ts": float(event.get("ts", 0.0)),
                    "key": str(row.get("key", "")),
                }
            )
    recent.sort(key=lambda item: item["ts"], reverse=True)

    return {
        "runs": len(rows),
        "statuses": statuses,
        "average_score": sum(scores) / len(scores) if scores else None,
        "scored_runs": len(scores),
        "demo_agents": len(demo_agents),
        "latest_status": rows[0].get("status", "unknown") if rows else "unknown",
        "recent_activity": recent[:8],
    }
