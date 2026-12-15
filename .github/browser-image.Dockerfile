# The Linux web end-to-end lanes' browsers (bead 5bxj5): Chromium and WebKit of web/pnpm-lock.yaml's playwright-core,
# with their Ubuntu host libraries, so a hosted job starts its tests without apt or a browser download.
#
# Built only by .github/workflows/browser-image.yml (on main, when the lockfile or this file changes) and used by
# digest in ci.yml's e2e job. The job's first browser step compares PLAYWRIGHT_CORE below with the checkout's lockfile
# and falls back to today's install when they differ, so a stale image is never used silently.
#   docker build -f .github/browser-image.Dockerfile --build-arg PLAYWRIGHT_CORE=1.65.2 \
#     --build-arg PLAYWRIGHT_INTEGRITY=sha512-... .github/browser-image
FROM ubuntu@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391

# The playwright-core of web/pnpm-lock.yaml and its lockfile integrity; the build refuses any other tarball.
ARG PLAYWRIGHT_CORE
ARG PLAYWRIGHT_INTEGRITY
# Node.js only runs the installer and is removed afterwards; the tests use the nodejs-wheel-binaries Node of uv.lock.
ARG NODE_VERSION=24.19.0
ARG NODE_SHA256_AMD64=14b342e71204f811bde6153be8e04b62aef63c236fef92b55f9c83154b409647
ARG NODE_SHA256_ARM64=01443c1e1a29e531ccad5a46fefa6df490d2189c49f7955904aecdbb0fe86fdc
ARG TARGETARCH

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8

SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

# What the e2e job runs besides the browsers: git (tests clone this repository) and make. For the job's fallback
# install only: sudo (Playwright adds host libraries through it as the runner's user), python3 (the mirror check) and
# procps (pkill stops an apt-get a timed-out first try left holding the APT locks).
RUN test -n "$PLAYWRIGHT_CORE" && test -n "$PLAYWRIGHT_INTEGRITY" \
    && apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git make procps python3 sudo xz-utils zstd \
    && case "$TARGETARCH" in \
         amd64) node_arch=x64; node_sha="$NODE_SHA256_AMD64" ;; \
         arm64) node_arch=arm64; node_sha="$NODE_SHA256_ARM64" ;; \
         *) echo "unsupported architecture: $TARGETARCH" >&2; exit 1 ;; \
       esac \
    && work="$(mktemp -d)" \
    && curl -fsSL --retry 5 -o "$work/node.tar.xz" \
         "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${node_arch}.tar.xz" \
    && echo "$node_sha  $work/node.tar.xz" | sha256sum -c - \
    && mkdir "$work/node" && tar -xJf "$work/node.tar.xz" -C "$work/node" --strip-components=1 \
    && curl -fsSL --retry 5 -o "$work/core.tgz" \
         "https://registry.npmjs.org/playwright-core/-/playwright-core-${PLAYWRIGHT_CORE}.tgz" \
    && test "sha512-$(openssl dgst -sha512 -binary "$work/core.tgz" | base64 -w0)" = "$PLAYWRIGHT_INTEGRITY" \
    && mkdir "$work/core" && tar -xzf "$work/core.tgz" -C "$work/core" --strip-components=1 \
    && "$work/node/bin/node" "$work/core/cli.js" install --with-deps chromium webkit \
    && rm -rf "$work" /var/lib/apt/lists/* \
    && mkdir -p /opt/heinzel \
    && printf '%s\n' "$PLAYWRIGHT_CORE" > /opt/heinzel/playwright-core \
    && chmod -R a+rwX "$PLAYWRIGHT_BROWSERS_PATH" \
    && useradd --uid 1001 --create-home runner \
    && printf 'runner ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/runner \
    && chmod 0440 /etc/sudoers.d/runner

LABEL org.opencontainers.image.source="https://github.com/helmut-hoffer-von-ankershoffen/heinzel" \
      org.opencontainers.image.description="Chromium and WebKit for Heinzel's Linux web end-to-end CI lanes" \
      org.heinzel.playwright-core="${PLAYWRIGHT_CORE}"
