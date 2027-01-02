# claude-sbx template: sbx's Claude Code image plus the tools the
# claude-docker image has, so a sandbox can do what a container session can.
#
# The build context is claude-docker/image, to share claude_env.sh and
# session_start.sh with it; tools.toml comes in as the "sbx" context.
# claude-sbx/install.py runs the build and loads the result into sbx:
#   docker build -t claude-sbx:local -f claude-sbx/image/Dockerfile \
#     --build-context sbx=claude-sbx/image claude-docker/image
#
# Tools go in /usr/local/share/mise (mise's system directory), not under
# /home/agent, so a project's mise.toml can still pick its own versions.
#
# The -docker variant, as sbx uses by default: it runs a Docker daemon inside
# the sandbox, which the plain claude-code image lacks.
FROM docker/sandbox-templates:claude-code-docker@sha256:4a94d9144a70df744fd9247e0c365a14cfb97024afab8db7597c8ba3e0637642

USER root

# git-lfs, tmux, minisign and a toolchain, as in claude-docker; then the
# libraries Playwright's Chromium needs (see claude-docker/image/Dockerfile).
RUN apt-get update \
 && apt-get install -y --no-install-recommends build-essential git-lfs minisign tmux \
      libglib2.0-0t64 libnspr4 libnss3 libatk1.0-0t64 libatk-bridge2.0-0t64 \
      libdbus-1-3 libcups2t64 libxcb1 libxkbcommon0 libasound2t64 libgbm1 \
      libx11-6 libxext6 libcairo2 libpango-1.0-0 libxcomposite1 libxdamage1 \
      libxfixes3 libxrandr2 libatspi2.0-0t64 fonts-liberation \
 && git lfs install --system --skip-repo \
 && rm -rf /var/lib/apt/lists/*

COPY --from=jdxcode/mise:2026.12.4@sha256:4a17663483f4ca51d52fb5cee31ad9bff217ea484f4f20739aea8e08b51c29cd \
     /usr/local/bin/mise /usr/local/bin/mise

COPY --from=sbx tools.toml /etc/mise/config.toml
RUN MISE_YES=1 mise install --system \
 && UV_TOOL_DIR=/opt/uv-tools UV_TOOL_BIN_DIR=/usr/local/bin \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python \
    uv tool install --no-cache --managed-python --python 3.13 azure-cli==2.94.1

COPY claude_env.sh session_start.sh /usr/local/share/claude-docker-lsimons/
# bin/claude-sbx.py tells its own sandboxes apart by this directory.
RUN mkdir /usr/local/share/claude-sbx \
 && echo '. /usr/local/share/claude-docker-lsimons/claude_env.sh' >> /etc/sandbox-persistent.sh

USER agent

# The base image's Claude Code trails claude-docker's pin.
RUN claude install 2.1.358

# The same settings as claude-docker's image, for the same reasons.
ENV MISE_YES=1 \
    MISE_MINIMUM_RELEASE_AGE=7d \
    PATH="/home/agent/.local/share/mise/shims:/usr/local/share/mise/shims:${PATH}" \
    UV_LINK_MODE=symlink \
    pnpm_config_enable_global_virtual_store=true \
    pnpm_config_store_dir=/home/agent/.local/share/pnpm/store \
    CARGO_BUILD_BUILD_DIR="{cargo-cache-home}/build/{workspace-path-hash}" \
    PYTHONPYCACHEPREFIX=/home/agent/.cache/pycache \
    RUFF_CACHE_DIR=/home/agent/.cache/ruff
