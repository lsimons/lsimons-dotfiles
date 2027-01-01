"""Native Codex footer: model, workspace, context and ccusage session/month costs.

Newline-delimited MCP over stdio, following Codex's create-statusline sample.
Reports run off the request thread; no network, telemetry or disk cache writes.
"""

import calendar
import datetime
import json
import math
import os
import subprocess
import sys
import threading
import time
import uuid

URI = "ui://dotfiles/codex-costs"
TOOL = {
    "name": "codex_cost_statusline",
    "title": "Codex session and monthly costs",
    "description": "Show local ccusage estimated session and calendar-month costs.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {
        "readOnlyHint": True,
        "destructiveHint": False,
        "openWorldHint": False,
    },
    "_meta": {
        "ui": {"visibility": ["app"]},
        "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]},
    },
}


def run_report(args):
    result = subprocess.run(
        ["ccusage", "codex", *args, "--timezone", "local", "--json", "--offline"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
        env={**os.environ, "DO_NOT_TRACK": "1"},
    )
    return json.loads(result.stdout)


def cost(report, label):
    value = report.get("costUSD", report.get("totalCost"))
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError("Missing cost in ccusage report")
    if not math.isfinite(value) or value < 0:
        raise ValueError("Invalid cost in ccusage report")
    suffix = " (incomplete pricing)" if report.get("unpricedModels") else ""
    return f"${value:.2f}{label}{suffix}"


class Reports:
    """Bounded, process-local cache; each key has at most one background refresh."""

    def __init__(self):
        self.lock = threading.Lock()
        self.cache = {}
        self.pending = set()

    def get(self, key, ttl, load, loading, unavailable):
        with self.lock:
            updated, value = self.cache.get(key, (0, loading))
            # A single Codex provider normally has one thread, but keep churn bounded.
            if (
                time.monotonic() - updated >= ttl
                and key not in self.pending
                and len(self.pending) < 8
            ):
                self.pending.add(key)
                threading.Thread(
                    target=self.refresh, args=(key, load, unavailable), daemon=True
                ).start()
            return value

    def refresh(self, key, load, unavailable):
        try:
            value = load()
        except (
            OSError,
            subprocess.SubprocessError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            print(f"Codex statusline: {key[0]} refresh failed: {exc}", file=sys.stderr)
            value = unavailable
        with self.lock:
            self.cache.pop(key, None)
            self.cache[key] = (time.monotonic(), value)
            self.pending.discard(key)
            while len(self.cache) > 32:
                del self.cache[next(iter(self.cache))]


def branch(cwd):
    result = subprocess.run(
        ["git", "-C", cwd, "branch", "--show-current"],
        capture_output=True,
        text=True,
        check=True,
        timeout=5,
    )
    return result.stdout.strip()


def clean(value):
    return "".join(c for c in str(value) if c.isprintable())[:256]


def render(state, reports):
    thread = state.get("thread", {})
    thread_id = thread.get("id")
    if thread_id is None:
        return None
    uuid.UUID(thread_id)
    model = thread.get("model", {})
    label = clean(model.get("display_name") or "Codex")
    if reasoning := model.get("reasoning_level"):
        label += f" ({clean(reasoning)})"
    fields = [(label, "status-model")]
    cwd = thread.get("workspace", {}).get("cwd")
    if cwd:
        fields.append((clean(os.path.basename(cwd) or cwd), "status-path"))
        name = reports.get(("branch", cwd), 5, lambda: branch(cwd), "", "")
        if name:
            fields.append((clean(name), "status-branch"))
    context = thread.get("usage", {}).get("context", {})
    if (used := context.get("used_percentage")) is not None:
        fields.append((f"{max(0, 100 - used):.0f}% context left", "status-usage"))
    session = reports.get(
        ("session", thread_id),
        5,
        lambda: cost(run_report(["statusline", "--id", thread_id]), " session"),
        "session loading…",
        "session unavailable",
    )
    today = datetime.date.today()
    month = today.strftime("%Y-%m")
    last_day = calendar.monthrange(today.year, today.month)[1]
    monthly = reports.get(
        ("month", month),
        60,
        lambda: cost(
            run_report(
                ["monthly", "--since", f"{month}-01", "--until", f"{month}-{last_day}"]
            )["totals"],
            "/mo",
        ),
        "month loading…",
        "month unavailable",
    )
    fields.append((f"Est. {session} · {monthly}", "status-usage"))
    return {
        "type": "row",
        "props": {"gap": 2, "rowGap": 0, "wrap": "wrap"},
        "children": [
            {"type": "text", "props": {"color": color}, "children": [text]}
            for text, color in fields
        ],
    }


def respond(method, params, reports):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "dotfiles-codex-statusline", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("Unknown tool name")
        return {
            "content": [
                {"type": "text", "text": "Select this provider in /statusline."}
            ]
        }
    if method == "resources/list":
        return {
            "resources": [
                {"name": "footer", "uri": URI, "mimeType": "application/json"}
            ]
        }
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(render(state, reports), ensure_ascii=False),
                }
            ]
        }
    raise KeyError(method)


def main():
    reports = Reports()
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(
                request.get("method"), str
            ):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(
                    request["method"], request.get("params", {}), reports
                )
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except TypeError, ValueError, AttributeError:
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
