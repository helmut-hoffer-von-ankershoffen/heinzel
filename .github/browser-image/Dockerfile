# The job container of the Linux browser lanes (bead 08jv0): Ubuntu 24.04 with Chromium, WebKit and their host
# libraries already installed, so a lane needs no apt-get, no Ubuntu mirror and no browser download at job time.
# Docker's official Ubuntu image, by digest, from its public ECR mirror (hosted runners' anonymous Docker Hub pulls
# were refused). Built only by .github/workflows/browser-image.yml on main; ci.yml pins the result by digest
# (.github/browser-image/pin). Every input is pinned: the base by digest, Node.js by sha256, Playwright by the
# version web/package.json pins (the build passes it in; the image carries it as a label).
FROM public.ecr.aws/docker/library/ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

ARG PLAYWRIGHT_VERSION
ARG NODE_VERSION=24.19.0
ARG NODE_SHA256=14b342e71204f811bde6153be8e04b62aef63c236fef92b55f9c83154b409647
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
COPY smoke.mjs /tmp/pw/smoke.mjs

# One layer, in this order:
# - Ubuntu's updates (the weekly rebuild takes them) and what the lanes call besides the browsers: git (checkout and
#   the install-from-git tests), make, curl, the archivers actions/cache needs (zstd), sudo for parity with the runner.
# - The hosted runner's user (uid 1001) with passwordless sudo: the job runs unprivileged as on the runner, and a
#   checkout the runner made is owned by the user that reads it. Git trusts the mounted workspace whatever its owner.
# - Playwright installs the browsers and, with --with-deps, their host libraries; both must launch. Node.js only runs
#   that installer and is removed (the lanes take Node.js from the nodejs-wheel-binaries wheel).
# - The browsers stay root's and read-only; the folder belongs to `runner`, so Playwright can take its install lock
#   and write .links there. test-browser-deps refuses to download into it (a browser missing from the image fails).
RUN apt-get update \
 && apt-get -y upgrade \
 && apt-get install -y --no-install-recommends ca-certificates curl git make sudo unzip xz-utils zstd \
 && useradd --uid 1001 --create-home --shell /bin/bash runner \
 && echo 'runner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/runner \
 && chmod 0440 /etc/sudoers.d/runner \
 && git config --system --add safe.directory '*' \
 && test -n "$PLAYWRIGHT_VERSION" \
 && curl --proto '=https' --tlsv1.2 -fsSLo /tmp/node.tar.xz \
      "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
 && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
 && mkdir /tmp/node \
 && tar -xJf /tmp/node.tar.xz -C /tmp/node --strip-components=1 \
 && cd /tmp/pw \
 && PATH=/tmp/node/bin:$PATH npm install --no-save --no-audit --no-fund "playwright-core@${PLAYWRIGHT_VERSION}" \
 && PATH=/tmp/node/bin:$PATH ./node_modules/.bin/playwright-core install --with-deps chromium webkit \
 && PATH=/tmp/node/bin:$PATH node smoke.mjs \
 && chmod -R a+rX,go-w /ms-playwright \
 && chown runner:runner /ms-playwright \
 && install -d -o runner -g runner -m 0755 /ms-playwright/.links \
 && cd / \
 && rm -rf /tmp/node /tmp/node.tar.xz /tmp/pw /root/.npm /var/lib/apt/lists/*

LABEL org.opencontainers.image.source=https://github.com/helmut-hoffer-von-ankershoffen/heinzel \
      org.opencontainers.image.description="Heinzel CI: Ubuntu 24.04 with Playwright Chromium and WebKit"
USER runner
