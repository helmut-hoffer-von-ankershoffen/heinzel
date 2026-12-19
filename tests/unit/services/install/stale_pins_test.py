"""Which receipt constraints a change of named plugins replaces: their exact pins only (bead n3qo4)."""

import pytest

from heinzel.services.install._stale_pins import exact_pin

pytestmark = pytest.mark.unit
INSTALLED = {"heinzel-hm": "0.3.61"}


@pytest.mark.parametrize(
    ("entry", "replaced"),
    [
        ({"name": "heinzel-hm", "specifier": "==0.3.61"}, True),
        ({"name": "heinzel-hm", "specifier": "== 0.3.61.0"}, True),  # the same version, written otherwise
        ({"name": "heinzel-hm", "specifier": "==0.3.50"}, False),  # a hold at another version a person set stays
        ({"name": "Heinzel_HM", "specifier": "==0.3.61"}, True),  # by canonical name
        ({"name": "heinzel-clock", "specifier": "==0.9.17"}, False),  # another plugin's pin holds it
        ({"name": "heinzel-hm", "specifier": "<0.4"}, False),  # a range a person set stays
        ({"name": "heinzel-hm", "specifier": "==0.3.*"}, False),
        ({"name": "heinzel-hm", "specifier": ">=0.3,==0.3.61"}, False),
        ({"name": "heinzel-hm", "specifier": "===0.3.61"}, False),
        ({"name": "heinzel-hm", "specifier": "==0.3.61", "marker": "sys_platform == 'darwin'"}, False),
        ({"name": "heinzel-hm", "url": "file:///w/heinzel_hm-0.3.61-py3-none-any.whl"}, False),
        ("heinzel-hm==0.3.61", False),
    ],
)
def test_only_the_exact_pin_of_a_moving_plugin_at_its_installed_version_is_replaced(entry, replaced):
    assert exact_pin(entry, INSTALLED) is replaced
