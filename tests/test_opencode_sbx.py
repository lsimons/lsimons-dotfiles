"""Tests for what opencode-sbx does for OpenCode; test_sbx.py has the rest.

The costly mistakes are a real key reaching the sandbox, a placeholder being
replaced on a host that isn't the provider's, and losing the deny rules.
"""

import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO_ROOT / "script"), str(REPO_ROOT / "sbx")]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


wrapper = load_module(
    "dotfiles_opencode_sbx", REPO_ROOT / "opencode-sbx" / "bin" / "opencode-sbx.py"
)


def provider(url, key="{env:LITELLM_API_KEY}"):
    return {"options": {"baseURL": url, "apiKey": key}}


class ConfigTests(unittest.TestCase):
    def test_drops_only_the_approval_plugin(self):
        config = json.loads((REPO_ROOT / "opencode" / "opencode.json.symlink").read_text())
        self.assertEqual(wrapper.sandbox_config(config), config)
        plugins = [{"package": "github:me/opencode-auto-approval-plugin"}, {"package": "a"}, "b"]
        result = wrapper.sandbox_config({**config, "plugins": plugins})
        self.assertEqual(result, {**config, "plugins": [{"package": "a"}, "b"]})

    def test_writes_the_merged_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            host = Path(tmp)
            (host / "opencode.json").write_text('{"model": "ours", "permissions": [1]}')
            (host / "cli.json").write_text('{"session": {"sidebar": "hide", "permissions": "prompt"}}')
            agent = wrapper.OpenCode()
            agent.host_dir = host
            sandbox = '{"model": "sbx", "mcp": {"mcp-gateway": {}}}'
            with mock.patch.multiple(
                wrapper,
                copy_config=mock.DEFAULT,
                copy_instructions=mock.DEFAULT,
                stash_and_read=mock.Mock(return_value=sandbox),
                write_file=mock.DEFAULT,
            ) as mocks:
                self.assertEqual(agent.configure("x"), [])
        written = {c.args[2]: json.loads(c.args[3]) for c in mocks["write_file"].call_args_list}
        self.assertEqual(
            written["opencode.json"],
            {"model": "ours", "mcp": {"mcp-gateway": {}}, "permissions": [1]},
        )
        self.assertEqual(
            written["cli.json"], {"session": {"sidebar": "hide", "permissions": "autoaccept"}}
        )


class LiteLLMTests(unittest.TestCase):
    def set_key(self, config, credential):
        with mock.patch.object(
            wrapper, "get_provider_credential", side_effect=credential
        ), mock.patch.object(
            wrapper, "host_command", side_effect=lambda command, _: f"/bin/{command}"
        ), mock.patch.object(wrapper, "allow_host") as allow, mock.patch.object(
            wrapper, "sbx"
        ) as sbx, mock.patch("sys.stderr", new_callable=io.StringIO) as self.stderr:
            options = wrapper.set_litellm_key("x", config)
        return options, [c.args for c in allow.call_args_list], [c.args for c in sbx.call_args_list]

    def test_only_https_hosts_that_use_the_key(self):
        config = {
            "provider": {
                "a": provider("https://llm.example.internal/v1"),
                "b": provider("https://llm.example.internal/anthropic"),
                "c": provider("http://plain.example.internal/v1"),
                "d": provider("https://other.example.internal/v1", "{env:OTHER}"),
                "e": {},
            }
        }
        self.assertEqual(wrapper.litellm_hosts(config), ["llm.example.internal"])
        options, allowed, (secret,) = self.set_key(config, [("work", "op://V/i/f")])
        self.assertEqual(allowed, [("x", "llm.example.internal")])
        flags = dict(zip(secret[2::2], secret[3::2], strict=True))
        self.assertEqual(secret[:2], ("secret", "set-custom"))
        self.assertEqual(flags["--sandbox"], "x")
        self.assertEqual(flags["--host"], "llm.example.internal")
        self.assertEqual(flags["--command"], "/bin/op read --account work op://V/i/f")
        self.assertEqual(options, ["-e", f"LITELLM_API_KEY={flags['--placeholder']}"])

    def test_does_nothing_without_a_provider_or_credential(self):
        self.assertEqual(self.set_key({}, AssertionError), ([], [], []))
        config = {"provider": {"a": provider("https://llm.example.internal/v1")}}
        self.assertEqual(self.set_key(config, ValueError("none configured")), ([], [], []))
        self.assertIn("none configured", self.stderr.getvalue())


class LaunchTests(unittest.TestCase):
    def test_run_approves_by_itself(self):
        command = wrapper.OpenCode().command
        self.assertEqual(command(["run", "hi"])[4:], ["run", "--auto", "hi"])
        self.assertEqual(command(["--continue"])[4:], ["--continue"])

    def test_copilot_gets_the_github_placeholder_only_with_a_login(self):
        with tempfile.TemporaryDirectory() as tmp:
            stub = Path(tmp) / "opencode"
            stub.write_text('#!/bin/sh\necho "${COPILOT_GITHUB_TOKEN-none} $*"\n')
            stub.chmod(0o755)
            for env, expected in (
                ({"GH_TOKEN": "placeholder"}, "placeholder"),
                ({"GH_TOKEN": "placeholder", "SBX_CRED_GITHUB_MODE": "none"}, "none"),
                ({}, "none"),
            ):
                result = subprocess.run(
                    wrapper.OpenCode().command(["a b"]),
                    env={"PATH": f"{tmp}:/usr/bin:/bin", **env},
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(result.stdout, f"{expected} a b\n")


if __name__ == "__main__":
    unittest.main()
