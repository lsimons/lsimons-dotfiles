import datetime
import io
import json
import subprocess
import tempfile
import threading
import time
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from test_agent_integrations import REPO_ROOT, load_module

statusline = load_module("codex_statusline_test", REPO_ROOT / "codex/statusline.py")
THREAD_ID = "11111111-1111-4111-8111-111111111111"


class ImmediateReports:
    def get(self, key, ttl, load, loading, unavailable):
        return load()


class CodexStatuslineTests(unittest.TestCase):
    def state(self):
        return {
            "thread": {
                "id": THREAD_ID,
                "model": {"display_name": "GPT-5", "reasoning_level": "medium"},
                "workspace": {"cwd": "/tmp/project"},
                "usage": {"context": {"used_percentage": 25}},
            }
        }

    def test_config_enables_native_provider_and_telemetry_opt_out(self):
        config = tomllib.loads((REPO_ROOT / "codex/config.toml.base").read_text())
        self.assertTrue(config["features"]["tui_extensions_statusline"])
        provider = config["tui"]["status_line_provider"]
        self.assertEqual(provider["tool"], statusline.TOOL["name"])
        server = config["mcp_servers"][provider["server"]]
        self.assertEqual(server["env"]["DO_NOT_TRACK"], "1")
        self.assertEqual(server["command"], "python3")

    def test_render_session_and_current_calendar_month_not_today(self):
        class Date(datetime.date):
            @classmethod
            def today(cls):
                return cls(2028, 2, 10)

        def report(args):
            if args[0] == "statusline":
                self.assertEqual(args, ["statusline", "--id", THREAD_ID])
                return {"costUSD": 1.234, "scope": "session"}
            self.assertEqual(
                args, ["monthly", "--since", "2028-02-01", "--until", "2028-02-29"]
            )
            return {"totals": {"costUSD": 45.678}}

        with (
            patch.object(statusline.datetime, "date", Date),
            patch.object(statusline, "run_report", side_effect=report),
            patch.object(statusline, "branch", return_value="main"),
        ):
            tree = statusline.render(self.state(), ImmediateReports())
        text = [node["children"][0] for node in tree["children"]]
        self.assertEqual(
            text,
            [
                "GPT-5 (medium)",
                "project",
                "main",
                "75% context left",
                "Est. $1.23 session · $45.68/mo",
            ],
        )

    def test_no_thread_clears_footer_and_invalid_id_is_rejected(self):
        self.assertIsNone(statusline.render({}, ImmediateReports()))
        with self.assertRaises(ValueError):
            statusline.render({"thread": {"id": "--bad-id"}}, ImmediateReports())

    def test_missing_optional_state_and_terminal_controls(self):
        state = {"thread": {"id": THREAD_ID, "model": {"display_name": "model\n\x1b"}}}
        with patch.object(
            statusline,
            "run_report",
            side_effect=[
                {"costUSD": 0},
                {"totals": {"costUSD": 0}},
            ],
        ):
            tree = statusline.render(state, ImmediateReports())
        self.assertEqual(tree["children"][0]["children"], ["model"])
        self.assertEqual(
            tree["children"][-1]["children"], ["Est. $0.00 session · $0.00/mo"]
        )

    def test_unknown_pricing_is_explicit_and_bad_prices_are_not_zero(self):
        self.assertEqual(
            statusline.cost({"costUSD": 0, "unpricedModels": ["proxy/model"]}, "/mo"),
            "$0.00/mo (incomplete pricing)",
        )
        for value in (None, True, "1.00", -1, float("nan"), float("inf")):
            with self.subTest(value=value), self.assertRaises((TypeError, ValueError)):
                statusline.cost({"costUSD": value}, " session")
        self.assertEqual(statusline.cost({"totalCost": 2}, "/mo"), "$2.00/mo")

    def test_reports_are_offline_noninteractive_and_timeout_bounded(self):
        with patch.object(
            statusline.subprocess,
            "run",
            return_value=subprocess.CompletedProcess([], 0, '{"costUSD":2}', ""),
        ) as run:
            self.assertEqual(
                statusline.run_report(["statusline", "--id", THREAD_ID]), {"costUSD": 2}
            )
        args, kwargs = run.call_args
        self.assertEqual(args[0][-2:], ["--json", "--offline"])
        self.assertEqual(args[0][-4:-2], ["--timezone", "local"])
        self.assertEqual(kwargs["env"]["DO_NOT_TRACK"], "1")
        self.assertTrue(kwargs["check"])
        self.assertEqual(kwargs["timeout"], 30)

    def test_background_cache_never_blocks_and_deduplicates_pending_work(self):
        reports = statusline.Reports()
        started, release = threading.Event(), threading.Event()
        calls = []

        def load():
            calls.append(1)
            started.set()
            release.wait(2)
            return "$1.00 session"

        key = ("session", THREAD_ID)
        try:
            self.assertEqual(
                reports.get(key, 5, load, "loading", "unavailable"), "loading"
            )
            self.assertTrue(started.wait(1))
            for _ in range(10):
                self.assertEqual(
                    reports.get(key, 5, load, "loading", "unavailable"), "loading"
                )
            self.assertEqual(calls, [1])
        finally:
            release.set()
        deadline = time.monotonic() + 2
        while key in reports.pending and time.monotonic() < deadline:
            time.sleep(0.001)
        self.assertEqual(
            reports.get(key, 5, load, "loading", "unavailable"), "$1.00 session"
        )
        self.assertEqual(calls, [1])

    def test_failures_are_unavailable_and_cache_is_bounded(self):
        reports = statusline.Reports()
        with patch.object(statusline.sys, "stderr", io.StringIO()) as stderr:

            def load():
                raise FileNotFoundError("ccusage")

            reports.refresh(("session", THREAD_ID), load, "session unavailable")
        self.assertIn("refresh failed", stderr.getvalue())
        self.assertEqual(
            reports.cache[("session", THREAD_ID)][1], "session unavailable"
        )
        for i in range(40):
            reports.refresh(("session", str(i)), lambda: "cost", "unavailable")
        self.assertEqual(len(reports.cache), 32)

    def test_new_month_and_thread_do_not_reuse_wrong_totals(self):
        reports = statusline.Reports()
        reports.refresh(("month", "2026-12"), lambda: "$50/mo", "unavailable")
        reports.refresh(("session", THREAD_ID), lambda: "$2 session", "unavailable")
        with patch.object(statusline.threading, "Thread"):
            self.assertEqual(
                reports.get(("month", "2027-01"), 60, lambda: "", "loading", ""),
                "loading",
            )
            self.assertEqual(
                reports.get(("session", "other"), 5, lambda: "", "loading", ""),
                "loading",
            )

    def test_mcp_discovery_resource_read_and_errors(self):
        reports = ImmediateReports()
        tools = statusline.respond("tools/list", {}, reports)["tools"]
        self.assertEqual(
            tools[0]["_meta"]["openai/ui"]["entrypoints"][0]["resourceUri"],
            statusline.URI,
        )
        result = statusline.respond("resources/read", {"uri": statusline.URI}, reports)
        self.assertIsNone(json.loads(result["contents"][0]["text"]))
        with self.assertRaises(ValueError):
            statusline.respond("resources/read", {"uri": "wrong"}, reports)
        with self.assertRaises(KeyError):
            statusline.respond("wrong-method", {}, reports)

    def test_stdio_protocol_handles_notifications_parse_errors_and_ping(self):
        requests = (
            '{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            "bad json\n"
            '{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
            '{"jsonrpc":"2.0","id":2,"method":"unknown"}\n'
        )
        result = subprocess.run(
            ["python3", str(REPO_ROOT / "codex/statusline.py")],
            input=requests,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(replies), 3)
        self.assertEqual(replies[0]["error"]["code"], -32700)
        self.assertEqual(replies[1], {"jsonrpc": "2.0", "id": 1, "result": {}})
        self.assertEqual(replies[2]["error"]["code"], -32601)
        self.assertEqual(result.stderr, "")

    def test_installer_renders_provider_path_for_actual_home(self):
        installer = load_module(
            "codex_cost_install_test", REPO_ROOT / "codex/install.py"
        )
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with (
                patch.object(installer, "private_overlay", return_value=None),
                patch.object(installer, "write_file") as write,
            ):
                self.assertTrue(installer.write_config(home, REPO_ROOT / "codex"))
            config = tomllib.loads(write.call_args.args[1])
            self.assertEqual(
                config["mcp_servers"]["dotfiles-statusline"]["args"],
                [str(home / "statusline.py")],
            )


if __name__ == "__main__":
    unittest.main()
