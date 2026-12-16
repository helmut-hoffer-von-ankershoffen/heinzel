.PHONY: docs-browser-mirror
docs-browser-mirror:
	sudo python3 -I scripts/ubuntu_browser_mirror.py
	sudo install -o root -g root -m 0644 scripts/ubuntu_browser_mirror.conf /etc/apt/apt.conf.d/99-heinzel-browser-sources

# Keep the Ubuntu packages Playwright's --with-deps downloads (221 MB, mostly WebKit's media stack) in a runner-owned
# directory the workflow caches. APT checks every cached .deb against the signed index's hashes and fetches it again on
# a mismatch, so the cache only saves time and never changes what is installed. The key names the runner image.
APT_ARCHIVES ?= $(HOME)/.cache/heinzel-apt-archives

.PHONY: apt-archive-cache
apt-archive-cache:
	install -d -m 0755 $(APT_ARCHIVES)/partial
	printf 'Dir::Cache::archives "%s/";\nAPT::Keep-Downloaded-Packages "true";\n' '$(APT_ARCHIVES)' | sudo tee /etc/apt/apt.conf.d/98-heinzel-apt-archives >/dev/null
	echo "key=apt-browser-$${ImageOS:-unknown}-$${ImageVersion:-unknown}" >> "$$GITHUB_OUTPUT"
