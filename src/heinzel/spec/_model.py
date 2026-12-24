"""The base of Core's own models: pydantic's, but a model is built when it is first used.

A start declares some 600 models and uses fewer than twenty of them; building all took a tenth of a short command's
time. A model that can't be built is thus no longer found by importing it. `tests/unit/model_build_test.py` builds each
one instead, and there too a start may build only a few.
"""

from typing import Any

import pydantic


class BaseModel(pydantic.BaseModel):
    """As pydantic's; for a model of Core. Pydantic builds it under a lock, so threads may use it first together."""

    model_config = pydantic.ConfigDict(defer_build=True)

    @classmethod
    def __pydantic_init_subclass__(cls, **options: Any) -> None:  # noqa: ANN401 - as pydantic's
        """Build a plugin's model at once: a broken one is then named when the plugin is loaded, as with pydantic's."""
        super().__pydantic_init_subclass__(**options)
        if cls.__module__.partition(".")[0] != "heinzel":
            cls.model_rebuild(raise_errors=False)
