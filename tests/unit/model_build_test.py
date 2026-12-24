"""Core's models are built when they are first used (`heinzel.spec._model`): here each is, and a start builds few."""

import json
import os
import subprocess
import sys

import pydantic
import pytest

from heinzel.spec._model import BaseModel
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

PROBE_SECONDS = 60  # as in lazy_modules_test: one probe boots Python and imports every built-in module
BUILT_AT_A_START = 60
"""Settings, which a start reads, and what modules declare as values, 52 together; all of Core's would be 595.

More means that a file which a start loads imports pydantic's `BaseModel` instead of `heinzel.spec._model`'s.
"""
MODELS = """
import importlib, json, pkgutil, sys
import pydantic
def below(kind):
    for each in type.__subclasses__(kind):
        yield each
        yield from below(each)
def models():
    found = {each for each in below(pydantic.BaseModel) if each.__module__.partition(".")[0] == "heinzel"}
    return sorted((f"{each.__module__}.{each.__qualname__}", each) for each in found if "[" not in each.__qualname__)
"""


def _probe(code: str) -> dict[str, list[str]]:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("HZ_")}
    result = subprocess.run(
        [sys.executable, "-I", "-c", MODELS + code],
        capture_output=True,
        text=True,
        check=False,
        env=environment,
        timeout=scaled(PROBE_SECONDS),
    )
    assert result.returncode == 0, result.stderr[-4000:]
    found: dict[str, list[str]] = json.loads(result.stdout.splitlines()[-1])
    return found


@pytest.mark.timeout(PROBE_SECONDS + 10)  # outlast the probe, or the 5 s unit limit kills the test first
def test_a_start_builds_few_models() -> None:
    probe = _probe(
        "from heinzel.kernel import boot\n"
        "from heinzel.heads import cli\n"
        "cli.build(boot(builtin_only=True))\n"
        "found = models()\n"
        "print(json.dumps({'built': [n for n, m in found if m.__pydantic_complete__], 'all': [n for n, _ in found]}))\n"
    )
    assert len(probe["all"]) > 400, "the start no longer loads the models this counts"
    assert len(probe["built"]) <= BUILT_AT_A_START, probe["built"]


@pytest.mark.timeout(PROBE_SECONDS + 10)  # as above
def test_every_model_of_core_can_be_built() -> None:
    """What importing its file showed when pydantic built each model there. It takes no file from the disk any more.

    So a process whose files an update replaced can still build one.
    """
    probe = _probe(
        "import heinzel\n"
        "for info in pkgutil.walk_packages(heinzel.__path__, 'heinzel.'):\n"
        "    if not info.name.endswith('__main__'):\n"
        "        importlib.import_module(info.name)\n"
        "broken, before = [], set(sys.modules)\n"
        "for name, model in models():\n"
        "    try:\n"
        "        model.model_rebuild()\n"
        "    except Exception as exc:\n"
        "        broken.append(f'{name}: {type(exc).__name__}: {exc}')\n"
        "loaded = sorted(set(sys.modules) - before)\n"
        "print(json.dumps({'broken': broken, 'loaded': loaded, 'all': [name for name, _ in models()]}))\n"
    )
    assert probe["broken"] == []
    assert probe["loaded"] == []
    assert len(probe["all"]) > 600


def _declared(base: type[pydantic.BaseModel], module: str, kind: object) -> type[pydantic.BaseModel]:
    made: type[pydantic.BaseModel] = type(base)("Told", (base,), {"__module__": module, "__annotations__": {"a": kind}})
    return made


def test_a_plugins_broken_model_fails_when_it_is_declared_and_cores_when_it_is_used() -> None:
    """The plugin is then skipped and named; a model of Core is found by the test above."""

    class Unknown:
        """Nothing pydantic can read."""

    assert _declared(BaseModel, "heinzel_example", int).__pydantic_complete__
    with pytest.raises(pydantic.PydanticSchemaGenerationError, match="Unknown"):
        _declared(BaseModel, "heinzel_example", Unknown)
    waiting = _declared(BaseModel, "heinzel.example", Unknown)
    with pytest.raises(pydantic.PydanticSchemaGenerationError, match="Unknown"):
        waiting(a=1)
