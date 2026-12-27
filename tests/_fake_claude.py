"""What every fake Claude Code CLI shares: a claude.ai login, a release, its option contract and how it is asked."""

import inspect
import json

from heinzel.kernel._claude_code import CONTRACT_OPTIONS


def request_of(arguments, stdin):
    """One request in parts: `model`, `system`, the `messages` as lists of their parts, the names in `tools`, `outputs`.

    `report` is the name of the output that takes a report, if there is one.

    A fake executable carries this function's source, so it uses nothing but `json`.
    """
    [line] = stdin.splitlines()
    blocks = [block["text"] for block in json.loads(line)["message"]["content"]]
    system = arguments[arguments.index("--system-prompt") + 1]
    if "The listed outputs:" not in system and blocks and "The listed outputs:" in blocks[0]:
        system = blocks.pop(0)  # too long for the command line
    actions, _, outputs = system.partition("The listed outputs:\n")
    _, _, actions = actions.partition("The listed actions;")

    def full(name):
        return "mcp__" + name.replace(".", "__", 1) if "." in name else name  # as hz calls it, not as the wire does

    def named(text):
        return [full(row[2:].split("(", 1)[0]) for row in text.splitlines() if row.startswith("- ") and "(" in row]

    reports = [row for row in outputs.splitlines() if row.startswith("- ") and "report" in row.partition("(")[2]]
    messages = [[json.loads(part) for part in block.split("\n")] for block in blocks]
    while len(messages) > 1 and all("message" in part for part in messages[0] + messages[1]):
        messages[:2] = [messages[0] + messages[1]]  # the talk up to the question, a block for each message of it
    model = arguments[arguments.index("--model") + 1] if "--model" in arguments else None
    found = {"tools": named(actions), "outputs": named(outputs), "report": next(iter(named("\n".join(reports))), None)}
    return {"model": model, "system": system, "messages": messages, **found}


CLAUDE_PRELUDE = f"""if sys.argv[1:] == ['auth','status','--json']:
 print(json.dumps({{'loggedIn':True,'authMethod':'claude.ai','apiProvider':'firstParty'}})); raise SystemExit
if sys.argv[1:] == ['--version']:
 print('2.1.312 (Claude Code)'); raise SystemExit
if sys.argv[1:] == ['--help']:
 print({" ".join(CONTRACT_OPTIONS)!r}); raise SystemExit
{inspect.getsource(request_of)}"""
"""Paste as one line of a fake's source; the fake imports json and sys first, then may ask `request_of`."""
