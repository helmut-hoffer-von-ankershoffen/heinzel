"""The real packages behind an answer, in a process of their own: only what is used of them is loaded.

Loading them takes a second of processor time where nothing else runs, so this one stands here and the rules in
tests/unit/light_imports_test.py.
"""

import json
import subprocess
import sys

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration

CLIENT = """
import json, sys
from heinzel._light_imports import load_lightly
load_lightly()
from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
Agent(AnthropicModel("claude-sonnet-5-6", provider=AnthropicProvider(api_key="none")))
types = [name for name in sys.modules if name.startswith("anthropic.types")]
print(json.dumps([len(types), len(sys.modules)]))
"""


def test_a_model_is_built_with_a_part_of_its_packages():
    done = subprocess.run(
        [sys.executable, "-c", CLIENT], capture_output=True, text=True, check=True, timeout=scaled(60)
    )
    types, everything = json.loads(done.stdout)
    assert types < 600, "of 2,200; 420 with the versions tried"
    assert everything < 2000, "of 3,400"
