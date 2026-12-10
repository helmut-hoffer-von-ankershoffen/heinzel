"""Feature flags keep big work dark until someone names it."""

import pytest

from heinzel.kernel import Settings, feature_enabled
from heinzel.kernel.ai._features import FEATURES, unknown_features

pytestmark = pytest.mark.unit


def test_every_flag_is_off_by_default():
    assert not any(feature_enabled(Settings(), name) for name in FEATURES)


def test_a_named_flag_is_on_and_others_stay_off(monkeypatch):
    monkeypatch.setitem(FEATURES, "other", "Another one.")
    monkeypatch.setitem(FEATURES, "preview", "A preview.")
    settings = Settings(features=frozenset({"preview"}))
    assert feature_enabled(settings, "preview")
    assert not feature_enabled(settings, "other")


def test_the_environment_takes_a_comma_separated_list(monkeypatch):
    monkeypatch.setitem(FEATURES, "preview", "A preview.")
    monkeypatch.setenv("HZ_FEATURES", "preview, typo")
    settings = Settings()
    assert feature_enabled(settings, "preview")
    assert unknown_features(settings) == ["typo"]


def test_an_unregistered_name_in_code_is_a_bug():
    settings = Settings()
    with pytest.raises(KeyError):
        feature_enabled(settings, "typo")


@pytest.mark.parametrize(
    "retired",
    [
        "persistent_web",
        "sidebar_browser",
        "durable_agents",
        "connected_frontdoor",
        "connected_channels",
        "captured_writes",
    ],
)
def test_retired_preview_setting_is_harmless_without_hiding_other_unknown_flags(retired):
    settings = Settings(features={retired, "misspelled"})
    assert retired not in FEATURES
    assert unknown_features(settings) == ["misspelled"]


def test_the_retired_one_chat_flag_is_harmless_without_hiding_other_unknown_flags():
    """ADR 0157: the new chat shipped with no flag; a profile that still names `one_chat` gets no report for it."""
    settings = Settings(features={"one_chat", "persistent_web", "misspelled"})
    assert "one_chat" not in FEATURES
    assert unknown_features(settings) == ["misspelled"]


def test_the_deleted_connected_channels_flag_switches_nothing_on():
    """ADR 0160 sends notices and questions to the owner's own chat; the channel preview and its reply job are gone."""
    settings = Settings(features=frozenset({"connected_channels"}))
    assert "connected_channels" not in FEATURES
    assert unknown_features(settings) == []
    with pytest.raises(KeyError):
        feature_enabled(settings, "connected_channels")


def test_the_deleted_captured_writes_flag_switches_nothing_on():
    """ADR 0121 was not built: the captured-write preview, its tools and its review UI are gone."""
    settings = Settings(features=frozenset({"captured_writes"}))
    assert "captured_writes" not in FEATURES
    assert unknown_features(settings) == []
    with pytest.raises(KeyError):
        feature_enabled(settings, "captured_writes")
