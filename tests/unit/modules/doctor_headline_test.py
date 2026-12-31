"""The doctor's one sentence for a person: which finding, what is wrong, who acts, how many more (shsrv)."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

import heinzel
from heinzel import Check, Login, Status
from heinzel.modules.system.doctor import _said
from heinzel.services.core import _health_runs
from heinzel.services.core._headline import THEN, WRONG, headline

pytestmark = pytest.mark.unit

UP, DEGRADED, DOWN = Status.UP, Status.DEGRADED, Status.DOWN
FITS = {"cause": 64, "remedy": 52, "by_itself": 52}
CORE = Path(heinzel.__file__).parent
NOT_IN_THE_REPORT = {
    "modules/system/connector/_service.py": "a live test of one connector, asked for on its page",
    "modules/system/plugin/_setup.py": "a row of the setup checklist, which has its own words",
}


def words(checks: dict[str, list[Check]]) -> tuple[str, str]:
    said = headline(checks)
    assert said is not None
    return said.title, said.detail


def finding(cause: str, status: Status = DEGRADED, **more: str) -> Check:
    return Check(name=cause, status=status, detail="technical", cause=cause, **more)


def test_nothing_is_said_while_everything_is_up():
    assert headline({}) is None
    assert headline({"m": [Check(name="ok", status=UP)]}) is None


def test_one_check_says_what_is_wrong_and_who_acts_and_no_number():
    checks = {"ai.access": [finding("Your AI isn't signed in", remedy="Sign in"), Check(name="ok", status=UP)]}
    assert words(checks) == ("Your AI isn't signed in", "Sign in.")


def test_what_is_down_comes_before_what_is_degraded():
    """Also when Heinzel mends it by itself and the other one waits for the person."""
    checks = {
        "a": [finding("Degraded", remedy="Act")],
        "b": [finding("Down", DOWN, by_itself="Heinzel tries again by itself")],
    }
    assert words(checks) == ("Down", "Heinzel tries again by itself. 1 more in Doctor.")


def test_what_the_person_must_do_comes_before_what_heinzel_mends_by_itself():
    checks = {
        "a": [finding("Mended", by_itself="Heinzel tries again by itself")],
        "b": [finding("Yours", remedy="Do it")],
    }
    assert words(checks)[0] == "Yours"


def signed_out(**more: object) -> Check:
    """A connector's finding as one writes it that knows only its program's name."""
    said = "gws no longer accepts token 4711 in ~/.config/gws/credentials.enc (invalid_grant)"
    login = Login(signed_in=False, command="hz setup acme")
    return Check.model_validate({"name": "gws", "status": DEGRADED, "detail": said, "login": login, **more})


def test_a_sign_in_that_ended_says_so_and_names_the_connector_whose_button_mends_it():
    said = headline({"acme": [signed_out()]}, sign_ins=frozenset({"acme"}))
    assert said is not None
    assert (said.title, said.detail, said.sign_in) == (
        "Heinzel is not signed in to Acme",
        "Sign in again, right here.",
        "acme",
    )


def test_a_sign_in_hz_cannot_run_has_no_button():
    said = headline({"acme": [signed_out()]}, sign_ins=frozenset({"another"}))
    assert said is not None
    assert said.sign_in is None
    assert "right here" not in said.detail


def test_a_finding_that_no_sign_in_mends_names_none_whatever_it_says():
    """The button comes from what the check declares, never from words in it."""
    text = "Sign in again: hz setup acme"
    said = headline({"acme": [finding("Broken", remedy=text)]}, sign_ins=frozenset({"acme"}))
    assert said is not None
    assert said.sign_in is None


def record(name: str, plugin: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(qualname=name, origin=SimpleNamespace(builtin=plugin is None, distribution=plugin))


@pytest.mark.parametrize("real", [{"remedy": "Do it"}, {"by_itself": "Heinzel tries again by itself"}, {}])
def test_a_check_that_did_not_answer_comes_after_everything_that_is_really_wrong(real):
    checks = {"a": [_health_runs._no_answer(record("a"), 0.0)], "b": [finding("Really wrong", **real)]}
    assert words(checks)[0] == "Really wrong"
    assert words(checks)[1].endswith((" 1 more in Doctor.", " 1 more there."))


def test_checks_that_did_not_answer_are_told_when_nothing_else_is_wrong():
    checks = {name: [_health_runs._no_answer(record(name), 0.0)] for name in ("acme.feed", "system.daemon")}
    assert words(checks) == ("A health check did not answer in time", "Look again later. 1 more in Doctor.")


@pytest.mark.parametrize(
    ("plugin", "then"), [(None, "Report it."), ("heinzel-acme", "Update, reinstall or remove the plugin heinzel-acme.")]
)
def test_a_check_that_tried_to_end_the_program_names_what_was_not_checked(plugin, then):
    checks = {"acme.feed": [_health_runs._exited(record("acme.feed", plugin))]}
    assert words(checks) == ("Heinzel couldn't check feed", then)


def test_it_is_calm_only_while_heinzel_mends_everything_by_itself():
    mends = finding("Mended", by_itself="Heinzel tries again by itself")
    assert headline({"a": [mends], "b": [mends, Check(name="ok", status=UP)]}).calm is True
    assert headline({"a": [mends], "b": [finding("Yours", remedy="Do it")]}).calm is False
    assert headline({"a": [mends], "b": [_health_runs._no_answer(record("b"), 0.0)]}).calm is False
    assert headline({"a": [finding("Down", DOWN, by_itself="Heinzel tries again by itself")]}).calm is False


@pytest.mark.parametrize(
    ("detail", "fix"),
    [("Signed in as Ada Example without rights", ""), ("missing", "Ask Ada Example to let you in")],
)
def test_no_word_a_plugin_did_not_write_for_it_leaves_this_computer(detail, fix):
    """A name looks like any other plain word, and a notice goes to a phone and into a chat (review N3)."""
    checks = {"acme": [Check(name="acme feed", status=DEGRADED, detail=detail, fix=fix)]}
    assert "Ada Example" in " ".join(words(checks))  # local diagnostic wording
    there = headline(checks, leaves=True)
    assert there.title == "Heinzel found a problem with acme feed"
    assert there.detail == ("Doctor shows how to fix it." if fix else "Doctor shows what it found.")
    own = {"acme": [Check(name="feed", status=DEGRADED, detail=detail, cause="The feed is off", remedy="Turn it on")]}
    assert headline(own, leaves=True) == headline(own)


def test_today_keeps_diagnostic_words_out_of_the_card_and_its_chat_draft(make_kernel):
    checks = {
        "acme": [
            Check(
                name="feed",
                status=DEGRADED,
                detail="Ada Example cannot read the feed",
                fix="Ask Ada Example for access",
            ),
            finding("Another problem", remedy="Review it"),
        ]
    }
    said = _said(make_kernel(), checks)
    assert said is not None
    assert said.title == "Heinzel found a problem with feed"
    assert said.next_step == "Doctor shows how to fix it."
    assert said.detail == "Doctor shows how to fix it. 1 more there."


def test_alike_findings_keep_one_order_whatever_order_the_modules_come_in():
    first, second = finding("First", remedy="Act"), finding("Second", remedy="Act")
    other = finding("Other", remedy="Act")
    assert words({"b": [other], "a": [first, second]})[0] == "First"
    assert words({"a": [first, second], "b": [other]})[0] == "First"


def test_four_checks_name_one_and_count_three():
    checks = {name: [finding(name.upper(), remedy="Sign in")] for name in "abcd"}
    assert words(checks) == ("A", "Sign in. 3 more in Doctor.")


@pytest.mark.parametrize(
    ("fix", "then"),
    [
        ("", "Doctor shows what it found. 1 more there."),
        ("Run `hz system doctor fix`", "Doctor shows how to fix it. 1 more there."),
        ("claude auth login", "Doctor shows how to fix it. 1 more there."),
        ("Install it from https://example.com", "Doctor shows how to fix it. 1 more there."),
        ("Choose " + "a" * THEN, "Doctor shows how to fix it. 1 more there."),
        ("Choose a connector for mail; then look again", "Choose a connector for mail. 1 more in Doctor."),
    ],
)
def test_without_words_for_a_person_the_fix_is_repeated_only_if_it_is_no_command(fix, then):
    checks = {"plugin": [Check(name=n, status=DEGRADED, detail="x", cause="Off", fix=fix) for n in ("one", "two")]}
    assert words(checks) == ("Off", then)


@pytest.mark.parametrize(
    ("name", "detail", "title"),
    [
        ("acme login", "not signed in", "acme login: not signed in"),
        ("feed", "The feed has no entries. It was read at noon.", "The feed has no entries"),
        ("acme.feed: reader", "missing", "reader: missing"),
        ("feed", "HTTP 401 at https://example.com/feed", "Heinzel found a problem with feed"),
        ("feed", "ValueError: bad line", "Heinzel found a problem with feed"),
        ("feed", "signed in as mira@example.com, who may not read it", "Heinzel found a problem with feed"),
        ("feed", "set [feed] url", "Heinzel found a problem with feed"),
        ("feed", "word " * (WRONG // 4), "Heinzel found a problem with feed"),
    ],
)
def test_a_plugins_own_detail_is_repeated_only_if_anybody_can_read_it(name, detail, title):
    """No address, path or account on a card. (A notice repeats no detail at all.)"""
    assert words({"acme": [Check(name=name, status=DEGRADED, detail=detail)]})[0] == title


def test_a_check_of_the_version_before_an_update_has_no_words_and_is_still_told():
    class Older:
        name, status, detail, fix, cause = "feed", DEGRADED, "missing", "", None

    assert words({"acme": [Older()]}) == ("feed: missing", "Doctor shows what it found.")  # type: ignore[list-item]


def problems_of_core() -> list[tuple[str, dict[str, ast.expr]]]:
    """Every `Check(...)` of the core that may not be up: where it is, and its arguments."""
    found: list[tuple[str, dict[str, ast.expr]]] = []
    for path in sorted(CORE.rglob("*.py")):
        where = path.relative_to(CORE).as_posix()
        if where in NOT_IN_THE_REPORT or "Check(" not in (text := path.read_text(encoding="utf-8")):
            continue
        for node in ast.walk(ast.parse(text)):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") != "Check":
                continue
            given = {word.arg: word.value for word in node.keywords if word.arg}
            if "status" in given and ast.unparse(given["status"]) not in {"Status.UP", "status"}:
                found.append((f"{where}:{node.lineno}", given))
    return found


def test_every_check_of_the_core_says_in_plain_words_what_is_wrong():
    """A check added without them would put "uv is not on PATH" on somebody's first page."""
    found = problems_of_core()
    assert len(found) > 50
    assert [where for where, given in found if "cause" not in given] == []


def texts_in(node: ast.AST) -> list[str]:
    """The texts an argument is written with; a value put into one reads as a name."""
    if isinstance(node, ast.JoinedStr):
        return ["".join(part.value if isinstance(part, ast.Constant) else "acme" for part in node.values)]  # type: ignore[misc]
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.IfExp):
        return texts_in(node.body) + texts_in(node.orelse)
    return [text for child in ast.iter_child_nodes(node) for text in texts_in(child)]


def test_the_words_of_the_core_need_no_knowledge_of_programs():
    texts = [
        (where, field, text)
        for where, given in problems_of_core()
        for field in ("cause", "remedy", "by_itself")
        if field in given
        for text in texts_in(given[field])
    ]
    assert len(texts) > 50
    for where, field, text in texts:
        said = headline({"m": [Check(name="n", status=DEGRADED, detail=f"X {text}")]})
        assert said is not None
        assert said.title.startswith("X "), f"{where}: {text}"
        assert not text.endswith("."), f"{where}: {text}"
        assert len(text) <= FITS[field], f"{where}: {text}"  # two lines and one on a phone 390 px wide
