# The jail image of crew-claude (SPEC §4). Every pin is here, and a changed pin means a new crew-claude version.
# The layers are in the order of SPEC §4. Each ARG stands before the first layer that uses it, because a changed ARG
# rebuilds every later layer.
FROM node:24.23.0-trixie-slim AS node
FROM ghcr.io/astral-sh/uv:0.13.12 AS uv

FROM debian:trixie-slim

# The fonts and libraries after ImageMagick are those that Playwright installs for Chromium on Debian 13, plus Noto
# for CJK and emoji. Debian names fd `fdfind`.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl fd-find ffmpeg gh git imagemagick jq less openssh-client pkg-config \
        postgresql-17 postgresql-17-pgvector \
        procps python3 python3-pil python3-pip python3-venv ripgrep sqlite3 unzip xauth xvfb xz-utils \
        fonts-dejavu-core fonts-freefont-ttf fonts-ipafont-gothic fonts-liberation fonts-noto-cjk \
        fonts-noto-color-emoji fonts-tlwg-loma-otf fonts-unifont fonts-wqy-zenhei xfonts-scalable \
        libasound2t64 libatk-bridge2.0-0t64 libatk1.0-0t64 libatspi2.0-0t64 libcairo2 libcups2t64 libdbus-1-3 \
        libdrm2 libfontconfig1 libfreetype6 libgbm1 libglib2.0-0t64 libnspr4 libnss3 libpango-1.0-0 libx11-6 \
        libxcb1 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxkbcommon0 libxrandr2 \
    && rm -rf /var/lib/apt/lists/* \
    && ln -s /usr/bin/fdfind /usr/local/bin/fd

ARG TEMURIN_VERSION=25.0.5.1+2
ARG TEMURIN_SHA256_AMD64=760f91b22c3efc9bd1b64ff950598231be82928cc807e30691a0e7a2995a62c0
ARG TEMURIN_SHA256_ARM64=c37879e0d08eeb1baa69fcbb7758cd455b7b1c0ceab1e2a136ccb1713c530984
# Temurin's release tag and file name write the `+` of the version as `%2B` and `_`.
RUN set -eu; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) temurin_arch=x64; temurin_sum="$TEMURIN_SHA256_AMD64" ;; \
        arm64) temurin_arch=aarch64; temurin_sum="$TEMURIN_SHA256_ARM64" ;; \
        *) echo "crew-claude has no pins for the architecture $arch" >&2; exit 1 ;; \
    esac; \
    release="https://github.com/adoptium/temurin25-binaries/releases/download/jdk-${TEMURIN_VERSION%+*}%2B${TEMURIN_VERSION#*+}"; \
    curl -fsSL -o /tmp/jdk.tgz "$release/OpenJDK25U-jdk_${temurin_arch}_linux_hotspot_${TEMURIN_VERSION%+*}_${TEMURIN_VERSION#*+}.tar.gz"; \
    echo "$temurin_sum  /tmp/jdk.tgz" | sha256sum -c -; \
    mkdir -p /opt/java/temurin-25; \
    tar -xzf /tmp/jdk.tgz -C /opt/java/temurin-25 --strip-components=1; \
    rm /tmp/jdk.tgz
ENV JAVA_HOME=/opt/java/temurin-25

ARG GO_VERSION=1.27.4
ARG GO_SHA256_AMD64=7226736c2339719cda28fbf3a54d71aa63bcefe376e98cef00034268dab24840
ARG GO_SHA256_ARM64=3392582988a273a87ab5043ee1b2c9c17a2c3c00580bf9326c47a2e0aaaeac92
RUN set -eu; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) go_sum="$GO_SHA256_AMD64" ;; \
        arm64) go_sum="$GO_SHA256_ARM64" ;; \
        *) echo "crew-claude has no pins for the architecture $arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/go.tgz "https://go.dev/dl/go${GO_VERSION}.linux-${arch}.tar.gz"; \
    echo "$go_sum  /tmp/go.tgz" | sha256sum -c -; \
    tar -xzf /tmp/go.tgz -C /usr/local; \
    rm /tmp/go.tgz

# Claude Code's npm package needs Node 22 or later, and Debian trixie ships Node 20.
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# The Python release carries the driver of the Node release, so both use the same browser builds. greenlet is the
# only dependency of the Python package.
ARG PLAYWRIGHT_VERSION=1.65.2
ARG PLAYWRIGHT_PYTHON_VERSION=1.65.3
ARG GREENLET_VERSION=3.5.6
# Playwright's own Chromium builds, headless shell and full browser, for the global Node package and for the Python
# package of the system `python3`. `playwright` on the PATH is the Node one, and `python3 -m playwright` the other.
# `NODE_PATH` lets any script `require()` the global packages. A Playwright of another version installs its browsers
# here too, so the directory is writable for the jail user. SPEC §4 has what both cost.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright \
    NODE_PATH=/usr/local/lib/node_modules
RUN pip install --break-system-packages --root-user-action=ignore --no-cache-dir \
        "playwright==${PLAYWRIGHT_PYTHON_VERSION}" "greenlet==${GREENLET_VERSION}" \
    && rm -f /usr/local/bin/playwright \
    && npm install --global "playwright@${PLAYWRIGHT_VERSION}" \
    && playwright install --with-deps chromium chromium-headless-shell \
    && mkdir -p "$PLAYWRIGHT_BROWSERS_PATH/.links" \
    && chmod a+rwx "$PLAYWRIGHT_BROWSERS_PATH" "$PLAYWRIGHT_BROWSERS_PATH/.links" \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /uvx /usr/local/bin/

ARG TOKENSAVE_VERSION=7.18.0
ARG TOKENSAVE_SHA256_AMD64=aa44208157c0e05109829e8b4b1121a70024c6d4cabe653fd59036a668cdbce7
ARG TOKENSAVE_SHA256_ARM64=8d7b696761ea353e5a38b51d10870a4373c0d0fba0f4827fe4a33f61cceb722d
RUN set -eu; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
        amd64) tokensave_arch=x86_64; tokensave_sum="$TOKENSAVE_SHA256_AMD64" ;; \
        arm64) tokensave_arch=aarch64; tokensave_sum="$TOKENSAVE_SHA256_ARM64" ;; \
        *) echo "crew-claude has no pins for the architecture $arch" >&2; exit 1 ;; \
    esac; \
    release="https://github.com/aovestdipaperino/tokensave/releases/download/v${TOKENSAVE_VERSION}"; \
    curl -fsSL -o /tmp/tokensave.tgz "$release/tokensave-v${TOKENSAVE_VERSION}-${tokensave_arch}-linux.tar.gz"; \
    echo "$tokensave_sum  /tmp/tokensave.tgz" | sha256sum -c -; \
    tar -xzf /tmp/tokensave.tgz -C /usr/local/bin tokensave; \
    rm /tmp/tokensave.tgz

ARG CLAUDE_CODE_VERSION=2.1.332
RUN npm install --global "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm cache clean --force

COPY --chmod=755 crew-enter crew-login /usr/local/bin/

# The launcher passes the uid and gid of the host user, so files written in the jail belong to that user.
ARG UID=1000
ARG GID=1000
RUN groupadd --non-unique --gid "$GID" crew \
    && useradd --non-unique --uid "$UID" --gid "$GID" --create-home --shell /bin/bash crew
USER crew
# The mount points of a jail without a private home (login, maintain) belong to the jail user.
RUN mkdir -p /home/crew/.claude /home/crew/.crew-claude
ENV PATH=/home/crew/.local/bin:/home/crew/go/bin:/usr/local/go/bin:$JAVA_HOME/bin:$PATH \
    LANG=C.UTF-8
WORKDIR /home/crew
