"""The script `bin/<name>` of the installed core is held to the form uv writes for the wheel's entry point."""

import pytest

from heinzel.services.install import _startup_adoption as proof

pytestmark = pytest.mark.unit

TAIL = (
    "# -*- coding: utf-8 -*-\nimport sys\nfrom heinzel import main\n"
    'if __name__ == "__main__":\n'
    '    if sys.argv[0].endswith("-script.pyw"):\n        sys.argv[0] = sys.argv[0][:-11]\n'
    '    elif sys.argv[0].endswith(".exe"):\n        sys.argv[0] = sys.argv[0][:-4]\n'
    "    sys.exit(main())\n"
)
RELEASE = proof.CoreRelease("1.0.0", "0" * 64, {}, frozenset({"hz"}), "release", targets={"hz": "heinzel:main"})


def check(tmp_path, text: str, release: proof.CoreRelease = RELEASE) -> None:
    (tmp_path / "bin").mkdir(exist_ok=True)
    (tmp_path / "bin" / "hz").write_text(text)
    proof._require_script_form(release, tmp_path, "hz")


def test_the_short_and_the_long_path_form_uv_writes_are_the_script_of_the_entry_point(tmp_path):
    python = f"{tmp_path.resolve()}/bin/python"
    check(tmp_path, f"#!{python}\n{TAIL}")
    check(tmp_path, f"#!/bin/sh\n'''exec' '{python}' \"$0\" \"$@\"\n' '''\n{TAIL}")


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda text, python: text + "import os\n", id="extra-code"),
        pytest.param(
            lambda text, python: text.replace("from heinzel import main", "from evil import main"), id="other-module"
        ),
        pytest.param(lambda text, python: text.replace("sys.exit(main())", "sys.exit(other())"), id="other-function"),
        pytest.param(lambda text, python: text.replace(python, "/usr/bin/python3"), id="other-python"),
        pytest.param(lambda text, python: text.replace("#!", "import os\n#!"), id="code-before-shebang"),
        pytest.param(lambda text, python: text.replace("\nimport sys", "\nimport sys; import os"), id="extra-import"),
    ],
)
def test_any_other_script_is_refused(tmp_path, change):
    python = f"{tmp_path.resolve()}/bin/python"
    with pytest.raises(proof.AdoptionRefusedError, match="not the script uv writes"):
        check(tmp_path, change(f"#!{python}\n{TAIL}", python))


def test_a_script_with_no_entry_point_in_the_wheel_or_a_link_is_refused(tmp_path):
    python = f"{tmp_path.resolve()}/bin/python"
    bare = proof.CoreRelease("1.0.0", "0" * 64, {}, frozenset({"hz"}), "release")
    with pytest.raises(proof.AdoptionRefusedError, match="no entry point"):
        check(tmp_path, f"#!{python}\n{TAIL}", bare)
    (tmp_path / "bin" / "hz").unlink()
    (tmp_path / "bin" / "hz").symlink_to("/bin/sh")
    with pytest.raises(proof.AdoptionRefusedError, match="can't be read"):
        proof._require_script_form(RELEASE, tmp_path, "hz")
