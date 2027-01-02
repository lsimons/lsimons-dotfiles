# The claude-sbx and opencode-sbx templates: sbx's own image for each agent plus
# the tools the claude-docker image has, so a sandbox can do what a container
# session can.
#
# The build context is claude-docker/image, to share claude_env.sh and
# session_start.sh with it; tools.toml comes in as the "sbx" context. The
# topics' install.py runs the build through the wrapper's --build, which also
# loads the result into sbx. For claude (opencode is the same):
#   docker build -t claude-sbx:local -f sbx/image/Dockerfile --target claude \
#     --build-arg AGENT=claude --build-context sbx=sbx/image claude-docker/image
#
# Tools go in /usr/local/share/mise (mise's system directory), not under
# /home/agent, so a project's mise.toml can still pick its own versions.
#
# The -docker variants, as sbx uses by default: they run a Docker daemon inside
# the sandbox, which the plain images lack.
ARG AGENT
FROM docker/sandbox-templates:claude-code-docker@sha256:4a94d9144a70df744fd9247e0c365a14cfb97024afab8db7597c8ba3e0637642 AS claude-base
FROM docker/sandbox-templates:opencode-docker@sha256:f36f91fef60ee2035fe07a5467cf00409d6301071ed790aa0c80c91f5c958d68 AS opencode-base

FROM ${AGENT}-base AS tools
ARG AGENT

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
# sbx/sandbox.py tells its own sandboxes apart by this directory.
RUN mkdir "/usr/local/share/${AGENT}-sbx" \
 && echo '. /usr/local/share/claude-docker-lsimons/claude_env.sh' >> /etc/sandbox-persistent.sh

USER agent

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

FROM tools AS claude
# The base image's Claude Code trails claude-docker's pin.
RUN claude install 2.1.358

FROM tools AS opencode
# The base image has OpenCode 1, whose config format differs. Keep this at the
# version the host has, as the config copied in is the host's.
RUN npm uninstall -g opencode-ai \
 && npm install -g @opencode/cli@2.7.0 \
 && opencode --version | grep -F 2.7.0
ENV OPENCODE_DISABLE_AUTOUPDATE=1
