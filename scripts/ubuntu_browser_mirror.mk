.PHONY: docs-browser-mirror
docs-browser-mirror:
	sudo python3 -I scripts/ubuntu_browser_mirror.py
	sudo install -o root -g root -m 0644 scripts/ubuntu_browser_mirror.conf /etc/apt/apt.conf.d/99-heinzel-browser-sources

# Keep the Ubuntu packages Playwright's --with-deps downloads (WebKit's media stack, about 130 MB) in a runner-owned
# directory the workflow caches; only runs on main write that cache, pull requests read it. The key names the runner
# image. Upgrade "false": the libraries Playwright names that the image already has (libstdc++6, libicu74) stay as they
# are instead of pulling about 90 MB of gcc-14 and ICU upgrades; a new package that needs a newer one still upgrades it.
APT_ARCHIVES ?= $(HOME)/.cache/heinzel-apt-archives

.PHONY: apt-archive-cache
apt-archive-cache:
	install -d -m 0755 $(APT_ARCHIVES)/partial
	printf 'Dir::Cache::archives "%s/";\nAPT::Keep-Downloaded-Packages "true";\nAPT::Get::Upgrade "false";\n' '$(APT_ARCHIVES)' | sudo tee /etc/apt/apt.conf.d/98-heinzel-apt-archives >/dev/null
	echo "key=apt-browser-$${ImageOS:-unknown}-$${ImageVersion:-unknown}" >> "$$GITHUB_OUTPUT"

# APT checks only the size of a package in the archive directory, but the hashes of the signed index for a file in
# partial/: a restored package moved there is used when its hash matches and downloaded again when it does not.
.PHONY: apt-archive-recheck
apt-archive-recheck:
	find $(APT_ARCHIVES) -maxdepth 1 -name '*.deb' -exec mv -t $(APT_ARCHIVES)/partial/ {} +

# The second and last attempt of test-browser-deps after a failed or stopped one: the runner's own Azure mirror first,
# over HTTPS. CI left Azure for archive.ubuntu.com on 2026-11-05 (commit 7d8c9bf3) because Azure was slow then, not
# because it served wrong packages; signed InRelease files and package hashes verify either host, so the host that was
# not slow just now goes first. Packages the first attempt finished stay in the archive directory and are not fetched
# again; dpkg --configure -a finishes an install the deadline stopped halfway (a no-op otherwise).
MIRROR_LIST ?= /etc/apt/heinzel-browser-mirrors.txt

.PHONY: prefer-azure
prefer-azure:
	sudo dpkg --configure -a
	printf '%s/\tpriority:1\n%s/\tpriority:2\n%s/\tpriority:3\n' https://azure.archive.ubuntu.com/ubuntu https://archive.ubuntu.com/ubuntu https://mirrors.edge.kernel.org/ubuntu | sudo tee "$(MIRROR_LIST)" >/dev/null
