# The job container of the Linux browser lanes (bead 08jv0): Ubuntu 24.04 with Chromium, WebKit and their host
# libraries already installed, so a lane needs no apt-get, no Ubuntu mirror and no browser download at job time.
# Docker's official Ubuntu image, by digest, from its public ECR mirror (hosted runners' anonymous Docker Hub pulls
# were refused). Built only by .github/workflows/browser-image.yml on main; ci.yml pins the result by digest
# (.github/browser-image/pin). Every input is pinned: the base by digest, Node.js by sha256, Playwright by the
# version web/package.json pins (the build passes it in and refuses another).
FROM public.ecr.aws/docker/library/ubuntu:24.04@sha256:b70dd3c4c01054b2d52f59986b17a9b070612a0a8eee1bc8a8dde885bd120e18

ARG PLAYWRIGHT_VERSION
ARG NODE_VERSION=24.19.0
ARG NODE_SHA256=14b342e71204f811bde6153be8e04b62aef63c236fef92b55f9c83154b409647
ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# What the lanes call besides the browsers: git (checkout and the install-from-git tests), make, curl, the archivers
# actions/cache needs (zstd), and sudo for parity with the hosted runner. The weekly rebuild takes Ubuntu's updates.
RUN apt-get update \
 && apt-get -y upgrade \
 && apt-get install -y --no-install-recommends ca-certificates curl git make sudo xz-utils zstd unzip \
 && rm -rf /var/lib/apt/lists/*

# Playwright installs the browsers and, with --with-deps, their host libraries; Node.js only runs that installer and
# is removed afterwards (the lanes take Node.js from the nodejs-wheel-binaries wheel). Both browsers must launch. The
# baked browsers are read-only to the job; the folder itself takes Playwright's install lock and its .links.
RUN test -n "$PLAYWRIGHT_VERSION" \
 && curl -fsSLo /tmp/node.tar.xz "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
 && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum -c - \
 && mkdir /tmp/node && tar -xJf /tmp/node.tar.xz -C /tmp/node --strip-components=1 \
 && mkdir /tmp/pw && cd /tmp/pw \
 && PATH=/tmp/node/bin:$PATH npm install --no-save --no-audit --no-fund "playwright-core@${PLAYWRIGHT_VERSION}" \
 && PATH=/tmp/node/bin:$PATH ./node_modules/.bin/playwright-core install --with-deps chromium webkit \
 && PATH=/tmp/node/bin:$PATH node -e "const p=require('playwright-core');(async()=>{for(const b of [p.chromium,p.webkit]){const x=await b.launch();await x.close()}})().catch(e=>{console.error(e);process.exit(1)})" \
 && chmod -R a+rX,go-w /ms-playwright && chmod 1777 /ms-playwright && install -d -m 1777 /ms-playwright/.links \
 && cd / && rm -rf /tmp/node /tmp/node.tar.xz /tmp/pw /root/.npm /var/lib/apt/lists/*

# The hosted runner's user (uid 1001) with passwordless sudo, so the job runs unprivileged as it does on the host, and
# a checkout the runner made is owned by the user that reads it. Git trusts the mounted workspace whatever its owner.
RUN useradd --uid 1001 --create-home --shell /bin/bash runner \
 && echo 'runner ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/runner && chmod 0440 /etc/sudoers.d/runner \
 && git config --system --add safe.directory '*'

LABEL org.opencontainers.image.source=https://github.com/helmut-hoffer-von-ankershoffen/heinzel \
      org.opencontainers.image.description="Heinzel CI: Ubuntu 24.04 with Playwright Chromium and WebKit"
USER runner
