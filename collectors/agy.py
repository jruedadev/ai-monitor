"""Collector de uso de Antigravity CLI (agy), en solo lectura desde ~/.gemini/antigravity-cli/.

Fuente de tokens: brain/<id>/.system_generated/logs/transcript.jsonl, filas
`type == "PLANNER_RESPONSE"` con input_tokens, cache_read_tokens, output_tokens y model.
Proyecto: conversation_summaries.workspace_uris; si falta, la última línea de
history.jsonl con ese conversationId; si tampoco, "unknown".
"""
import json
import os
import sqlite3
import urllib.parse
from collections import defaultdict

from collectors.pricing import cost_of

DEFAULT_BASE = "~/.gemini/antigravity-cli"

# Ids de API con tarifa oficial (spec §4.4). Se comparan por igualdad exacta: pricing.cost_of
# busca por subcadena, y "gemini-4-hydrogen-tiered" no debe cobrarse con la tarifa de hydrogen.
PRICED_MODELS = ("gemini-helium", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon")
EFFORT_SUFFIXES = ("-xhigh", "-high", "-medium", "-low")


def _base_model(model):
    if not model:
        return None
    for suffix in EFFORT_SUFFIXES:
        if model.endswith(suffix):
            return model[: -len(suffix)]
    return model


def _ro_connect(path):
    return sqlite3.connect("file:%s?mode=ro" % path, uri=True)


def _load_summaries(base_dir):
    """{conversation_id: {"title": str, "workspace": str | None}}. Vacío si no se puede leer."""
    path = os.path.join(base_dir, "conversation_summaries.db")
    out = {}
    try:
        con = _ro_connect(path)
        try:
            rows = con.execute(
                "SELECT conversation_id, title, workspace_uris FROM conversation_summaries"
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error:
        return out
    for conv_id, title, uris in rows:
        workspace = None
        try:
            for uri in json.loads(uris or "[]"):
                if isinstance(uri, str) and uri.startswith("file://"):
                    workspace = urllib.parse.unquote(urllib.parse.urlparse(uri).path)
                    break
        except (TypeError, ValueError):
            workspace = None
        out[conv_id] = {"title": title or "", "workspace": workspace}
    return out


def _load_history_workspaces(base_dir):
    """{conversationId: workspace} con la última entrada de history.jsonl por conversación."""
    path = os.path.join(base_dir, "history.jsonl")
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                conv_id = entry.get("conversationId")
                workspace = entry.get("workspace")
                if conv_id and workspace:
                    out[conv_id] = workspace
    except (OSError, ValueError):
        return out
    return out


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _read_planner_rows(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or row.get("type") != "PLANNER_RESPONSE":
                    continue
                if not (_is_int(row.get("input_tokens")) and _is_int(row.get("output_tokens"))):
                    continue
                rows.append(row)
    except (OSError, ValueError):
        return []
    return rows


def _new_project():
    return {
        "input": 0, "output": 0, "cache_read": 0,
        "cost": 0.0, "cost_incomplete": False, "messages": 0, "session_count": 0,
        "by_day": defaultdict(lambda: {"tokens": 0, "cost": 0.0}),
        "sessions_detail": [],
    }


def _add_conversation(project, conv_id, title, cwd, rows, db_path):
    sess_tokens = 0
    sess_cost = 0.0
    first_ts = last_ts = None
    for row in rows:
        inp = row["input_tokens"]
        out = row["output_tokens"]
        cache_read = row.get("cache_read_tokens") if _is_int(row.get("cache_read_tokens")) else 0
        created = row.get("created_at") if isinstance(row.get("created_at"), str) else None
        day = created[:10] if created else None

        base = _base_model(row.get("model"))
        cost = cost_of(inp, out, cache_read, 0, base, db_path=db_path) if base in PRICED_MODELS else None
        step_cost = cost or 0.0
        step_tokens = inp + out + cache_read

        project["input"] += inp
        project["output"] += out
        project["cache_read"] += cache_read
        project["messages"] += 1
        if cost is None:
            project["cost_incomplete"] = True
        else:
            project["cost"] += cost
        if day:
            project["by_day"][day]["tokens"] += step_tokens
            project["by_day"][day]["cost"] += step_cost

        sess_tokens += step_tokens
        sess_cost += step_cost
        if created:
            first_ts = created if first_ts is None or created < first_ts else first_ts
            last_ts = created if last_ts is None or created > last_ts else last_ts

    project["session_count"] += 1
    project["sessions_detail"].append({
        "session_id": conv_id,
        "tokens": sess_tokens,
        "cost": round(sess_cost, 4),
        "title": title,
        "first_ts": first_ts,
        "last_ts": last_ts,
        "cwd": cwd,
        "date": first_ts[:10] if first_ts else None,
    })


def _finalize(project):
    return {
        "input": project["input"],
        "output": project["output"],
        "cache_read": project["cache_read"],
        "cache_write": 0,
        "total_tokens": project["input"] + project["output"] + project["cache_read"],
        "cost": round(project["cost"], 4),
        "cost_incomplete": project["cost_incomplete"],
        "messages": project["messages"],
        "session_count": project["session_count"],
        "by_day": {k: {"tokens": v["tokens"], "cost": round(v["cost"], 4)}
                   for k, v in project["by_day"].items()},
        "sessions_detail": project["sessions_detail"],
    }


def collect(base_dir=None, db_path=None):
    """{ruta_proyecto: dict} con la forma común de los colectores. {} si no hay datos."""
    if base_dir is None:
        base_dir = os.path.expanduser(DEFAULT_BASE)
    brain = os.path.join(base_dir, "brain")
    try:
        conv_ids = sorted(os.listdir(brain))
    except OSError:
        return {}

    summaries = _load_summaries(base_dir)
    history_ws = _load_history_workspaces(base_dir)
    projects = defaultdict(_new_project)

    for conv_id in conv_ids:
        path = os.path.join(brain, conv_id, ".system_generated", "logs", "transcript.jsonl")
        rows = _read_planner_rows(path)
        if not rows:
            continue
        info = summaries.get(conv_id, {})
        cwd = info.get("workspace") or history_ws.get(conv_id) or "unknown"
        _add_conversation(projects[cwd], conv_id, info.get("title", ""), cwd, rows, db_path)

    return {cwd: _finalize(p) for cwd, p in projects.items()}
