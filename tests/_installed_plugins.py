"""Plugins really installed in a folder, for tests that start hz as a process of its own."""

import os
import subprocess
import sys
from pathlib import Path

from heinzel.testing import scaled

OFFLINE = Path(__file__).parent / "fixtures/github_offline"
"""Keeps these processes from asking api.github.com: `hz system channel` used up to five of the 60 questions an hour."""
PLUGIN = """
import importlib
from pathlib import Path
from heinzel import Kernel, Module
Path({marks!r}, {name!r}).touch()

class Service:
    name = {name!r}

module = Module({name!r}, "A plugin.")
module.service(Service)
{jobs}
"""


class Site:
    """Plugins installed in a folder, and a profile of their own."""

    def __init__(self, root):
        self.site, self.marks, self.home = root / "site", root / "marks", root / "home"
        for path in (self.site, self.marks, self.home):
            path.mkdir()
        self.environment = {
            **{key: value for key, value in os.environ.items() if not key.startswith(("HZ_", "HEINZEL_"))},
            **{f"HZ_{name}_DIR": str(root / name.lower()) for name in ("CONFIG", "DATA", "STATE", "CACHE", "LOG")},
            "HOME": str(self.home),
            "PYTHONPATH": f"{self.site}{os.pathsep}{OFFLINE}",
            "HZ_UPDATE_CHECK": "false",
        }

    def install(self, name, *, jobs="", version="1.0", requires=(), before=""):
        """Install the plugin `heinzel-NAME`, or change it."""
        package = self.site / f"heinzel_{name}"
        package.mkdir(exist_ok=True)
        code = before + PLUGIN.format(marks=str(self.marks), name=name, jobs=jobs)
        (package / "__init__.py").write_text(code)
        info = self.site / f"heinzel_{name}-1.0.dist-info"
        info.mkdir(exist_ok=True)
        needs = "".join(f"Requires-Dist: {need}\n" for need in ("heinzel", *requires))
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: heinzel-{name}\nVersion: {version}\n{needs}")
        points = "".join(f"[heinzel.{group}]\n{name} = heinzel_{name}\n" for group in ("modules", "connected_sources"))
        (info / "entry_points.txt").write_text(points)
        files = [f"heinzel_{name}/__init__.py", *(f"{info.name}/{f}" for f in ("METADATA", "entry_points.txt"))]
        (info / "RECORD").write_text("".join(f"{file},,\n" for file in files))

    def submodule(self, name, below, code):
        """Give the plugin `heinzel-NAME` the submodule `below` with the operations in `code`."""
        package = self.site / f"heinzel_{name}" / below
        package.mkdir()
        declared = f"from heinzel import Kernel, Module\nmodule = Module({below!r}, 'A part.')\n"
        (package / "__init__.py").write_text(declared + code)

    def python(self, *arguments, **environment):
        """Run Python with these arguments; every plugin that is loaded leaves its mark."""
        for mark in self.marks.iterdir():
            mark.unlink()
        return subprocess.run(
            [sys.executable, *arguments],
            env={**self.environment, **environment},
            cwd=self.home,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(120),
        )

    def loaded(self):
        """The plugins the last process loaded."""
        return sorted(mark.name for mark in self.marks.iterdir())
