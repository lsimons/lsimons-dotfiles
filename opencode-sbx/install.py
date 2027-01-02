#!/usr/bin/env python3
"""Installation script for opencode-sbx: OpenCode in a local Docker Sandbox.

Opt-in per machine through `opencode.sbx` in machines/<hostname>.json: it needs
the sbx CLI, a running docker engine and a multi-GB image.

It links ~/.local/bin/opencode-sbx to bin/opencode-sbx.py and ~/.local/bin/git-sign
to claude-docker's signing script, and builds the sbx template when missing.
The steps are in sbx/installer.py; sbx itself comes from the sbx topic.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "sbx"))
import installer

if __name__ == "__main__":
    sys.exit(installer.install("opencode"))
