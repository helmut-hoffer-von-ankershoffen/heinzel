import pytest
from packaging.version import Version

from tests._versions import stable_latest

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("installed", "latest"),
    [("0.9.98", "0.9.98"), ("0.9.99rc1", "0.9.98"), ("0.10.0rc2", "0.9.0"), ("1.0.0rc1", "0.0.0")],
)
def test_the_stable_latest_of_a_candidate_is_an_older_final(installed, latest):
    """Integration tests use this as Latest, so they hold on an rc release PR, where the live version is an rc."""
    assert stable_latest(installed) == latest
    assert not Version(latest).is_prerelease
    assert Version(latest) <= Version(installed)
