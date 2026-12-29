"""Ways a page can hold one test card number in its fields (ADR 0162), and what must stay readable."""

NUMBER = "4111111111111111"
_GROUPS = ("4111", "1111", "1111", "1111")
_BETWEEN = {
    "narrow space": "\u202f", "thin space": "\u2009", "figure space": "\u2007", "wide space": "\u3000", "tab": "\t",
    "two spaces": "  ", "no width": "\u200b", "soft hyphen": "\u00ad", "word joiner": "\u2060", "hyphen": "\u2010",
    "firm hyphen": "\u2011", "en dash": "\u2013", "em dash": " \u2014 ", "minus": "\u2212", "slash": " / ",
    "underscore": "_", "middle dot": "\u00b7", "comma": ", ", "long vowel": "\u30fc", "filler": "\u3164",
    "wrong-way mark": "\u202e", "brackets": ") (", "keycap": "\ufe0f\u20e3",
}  # fmt: skip
_ZEROS = {
    "Arabic": "\u0660", "Persian": "\u06f0", "Devanagari": "\u0966", "Thai": "\u0e50", "full width": "\uff10",
    "bold": "\U0001d7ce", "monospace": "\U0001d7f6", "Myanmar Pao": "\U000116d0", "Myanmar Karen": "\U000116da",
}  # fmt: skip
VALUES = {
    **{name: sign.join(_GROUPS) for name, sign in _BETWEEN.items()},
    **{name: "".join(chr(ord(zero) + int(one)) for one in NUMBER) for name, zero in _ZEROS.items()},
    "Chinese": "".join("\u3007\u4e00\u4e8c\u4e09\u56db"[int(one)] for one in NUMBER),
    "single digits": "\u2009".join(NUMBER),
}


def _boxes(*parts: str) -> str:
    return "".join(f"<input aria-label=Part value='{part}'>" for part in parts)


# Whole markup: the number stands in several elements of a field, or in several fields.
MARKUP = {
    "paragraphs": "<div contenteditable aria-label=Number>" + "".join(f"<p>{part}</p>" for part in _GROUPS) + "</div>",
    "lines": "<textarea aria-label=Number>" + "\n\n".join(_GROUPS) + "</textarea>",
    "a table": "<div contenteditable aria-label=Number><table><tr><td>" + "<td>".join(_GROUPS) + "</table></div>",
    "one element each": "<div role=textbox aria-label=Number>" + "".join(f"<b>{one}</b>" for one in NUMBER) + "</div>",
    "a list item": f"<ul><li contenteditable aria-label=Number>{NUMBER}</ul>",
    "a shadow tree": "<div role=textbox aria-label=Number><template shadowrootmode=open>"
    + "".join(f"<i>{part} </i>" for part in _GROUPS)
    + "</template></div>",
    "a part nobody can write in": "<div contenteditable aria-label=Number>4111 "
    "<b contenteditable=false>1111 1111</b> 1111</div>",
    "a list to choose several from": f"<select multiple aria-label=Way><option selected>{NUMBER}<option>Cash</select>",
    "four boxes": _boxes(*_GROUPS),
    "four boxes and an empty one": _boxes("4111", "", *_GROUPS[1:]),
    "four boxes with spaces": _boxes(*(" ".join(part) for part in _GROUPS)),
    "four boxes, far apart": "".join(f"<div><p>Part</p><div>{_boxes(part)}</div></div>" for part in _GROUPS),
    "drawn boxes": "".join(f"<div role=textbox aria-label=Part>{part}</div>" for part in _GROUPS),
    "three boxes": _boxes("3782", "822463", "10005"),
    "two boxes": _boxes("41111111", "11111111"),
    "sixteen boxes": _boxes(*NUMBER),
    "a name": "<input name=cardnumber><input aria-label='Number 4111\u202f1111\u202f1111\u202f1111' value=x>",
    "its own name": f"<input name=cardnumber value='{NUMBER}'><input aria-label='Security number 1111' value=1111>",
}
# Numbers that are no card, also where all digits together would check: they show, and so does what stands beside them.
HARMLESS = {
    "years": "<select aria-label=Year>" + "".join(f"<option value={y}>{y}" for y in range(2020, 2040)) + "</select>",
    "a telephone and a zip code": _boxes("01711234567", "10113"),
    "a number that does not check": _boxes("4111", "1111", "1111", "1112"),
    "a date": "<input aria-label=Day value='2026-12-28'>",
}
_FIELDS = ("<input aria-label=Number value='{}'>", "<div contenteditable aria-label=Number>{}</div>")
WAYS = {f"{way} {at}": field.format(value) for way, value in VALUES.items() for at, field in enumerate(_FIELDS)}
WAYS |= MARKUP | HARMLESS
