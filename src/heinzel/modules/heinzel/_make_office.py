"""Word and Excel files, written by hz itself: a zip with a few XML files in it (ADR 0236).

They hold only what the Heinzel wrote: no macro, no picture from outside, no link to another file, no name of anybody.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import io
import re
import zipfile
from collections.abc import Sequence
from datetime import date
from typing import Final
from xml.sax.saxutils import escape, quoteattr

from heinzel.modules.heinzel._make_sheet import Cell, column, digits, shown
from heinzel.modules.heinzel._make_words import Part, Run

_HEAD: Final = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_OFFICE: Final = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE: Final = "http://schemas.openxmlformats.org/package/2006"
_WORD: Final = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_EXCEL: Final = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_WHEN: Final = (2026, 1, 1, 0, 0, 0)
"""The same time for every part: the same words make the same file."""
_WIDE: Final = 9070
"""The width of the text on a page of A4, in twentieths of a point."""


def _zipped(parts: dict[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as file:
        for name, said in parts.items():
            file.writestr(zipfile.ZipInfo(name, _WHEN), _HEAD + said, zipfile.ZIP_DEFLATED)
    return out.getvalue()


def _types(main: str, kind: str, others: dict[str, str]) -> str:
    more = "".join(f'<Override PartName="/{name}" ContentType="{said}"/>' for name, said in others.items())
    return (
        f'<Types xmlns="{_PACKAGE}/content-types"><Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/{main}" ContentType="{kind}"/>{more}</Types>'
    )


def _links(to: Sequence[tuple[str, str, bool]]) -> str:
    said = "".join(
        f'<Relationship Id="rId{number}" Type="{_OFFICE}/{kind}" Target={quoteattr(target)}'
        f"{' TargetMode="External"' if outside else ''}/>"
        for number, (kind, target, outside) in enumerate(to, 1)
    )
    return f'<Relationships xmlns="{_PACKAGE}/relationships">{said}</Relationships>'


# Word -----------------------------------------------------------------------------------------------------------------

_STYLES: Final = (
    f'<w:styles xmlns:w="{_WORD}"><w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Helvetica Neue" w:hAnsi="Helvetica Neue" w:cs="Arial" w:eastAsia="Arial"/><w:sz w:val="22"/>'
    '</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="276" w:lineRule="auto"/></w:pPr>'
    '</w:pPrDefault></w:docDefaults><w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name '
    'w:val="Normal"/></w:style>'
    + "".join(
        f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/><w:basedOn '
        f'w:val="Normal"/><w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="{before}" w:after="120"/>'
        f'<w:outlineLvl w:val="{level - 1}"/></w:pPr><w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>'
        for level, before, size in ((1, 0, 36), (2, 280, 28), (3, 200, 24))
    )
    + "</w:styles>"
)


class _Word:
    def __init__(self) -> None:
        self.links: list[tuple[str, str, bool]] = [("styles", "styles.xml", False)]

    def runs(self, runs: Sequence[Run], *, bold: bool = False) -> str:
        return "".join(self._run(run, bold=bold) for run in runs)

    def _run(self, run: Run, *, bold: bool) -> str:
        looks = [
            '<w:rFonts w:ascii="Menlo" w:hAnsi="Menlo" w:cs="Menlo"/>' if run.fixed else "",
            "<w:b/>" if run.bold or bold else "",
            "<w:i/>" if run.italic else "",
            '<w:color w:val="1757AC"/>' if run.link else "",
            '<w:sz w:val="19"/>' if run.fixed else "",
            '<w:u w:val="single"/>' if run.link else "",
        ]
        look = f"<w:rPr>{''.join(looks)}</w:rPr>" if any(looks) else ""
        words = "<w:br/>".join(
            f'<w:t xml:space="preserve">{escape(line)}</w:t>' if line else "" for line in run.text.split("\n")
        )
        said = f"<w:r>{look}{words}</w:r>"
        if not run.link:
            return said
        self.links.append(("hyperlink", run.link, True))
        return f'<w:hyperlink r:id="rId{len(self.links)}">{said}</w:hyperlink>'

    def part(self, part: Part) -> str:
        if part.kind == "table":
            return self._table(part)
        how = {
            "heading": f'<w:pStyle w:val="Heading{part.level}"/>',
            "rule": '<w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="C8C8C8"/></w:pBdr>',
            "quote": '<w:pBdr><w:left w:val="single" w:sz="18" w:space="10" w:color="C8C8C8"/></w:pBdr>'
            '<w:ind w:left="340"/>',
            "code": '<w:shd w:val="clear" w:color="auto" w:fill="F4F4F4"/>',
            "item": f'<w:tabs><w:tab w:val="left" w:pos="{360 * (part.level + 1)}"/></w:tabs><w:spacing w:after="60"/>'
            f'<w:ind w:left="{360 * (part.level + 1)}" w:hanging="360"/>',
        }.get(part.kind, "")
        mark = f'<w:r><w:t xml:space="preserve">{escape(part.mark)}</w:t><w:tab/></w:r>' if part.kind == "item" else ""
        return f"<w:p>{f'<w:pPr>{how}</w:pPr>' if how else ''}{mark}{self.runs(part.runs)}</w:p>"

    def _table(self, part: Part) -> str:
        many = max(len(row) for row in part.rows)
        wide = [
            max((min(40, sum(len(run.text) for run in row[at])) for row in part.rows if at < len(row)), default=1) + 3
            for at in range(many)
        ]
        wide = [_WIDE * each // sum(wide) for each in wide]
        edges = "".join(
            f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="C8C8C8"/>'
            for side in ("top", "left", "bottom", "right", "insideH", "insideV")
        )
        rows = list[str]()
        for number, row in enumerate(part.rows):
            cells = list[str]()
            for at in range(many):
                right = '<w:jc w:val="right"/>' if at < len(part.right) and part.right[at] else ""
                fill = '<w:shd w:val="clear" w:color="auto" w:fill="F1F1F1"/>' if not number else ""
                runs = self.runs(row[at] if at < len(row) else [], bold=not number)
                cells.append(
                    f'<w:tc><w:tcPr><w:tcW w:w="{wide[at]}" w:type="dxa"/>{fill}</w:tcPr>'
                    f'<w:p><w:pPr><w:spacing w:before="50" w:after="50"/>{right}</w:pPr>{runs}</w:p></w:tc>'
                )
            head = "<w:tblHeader/>" if not number else ""
            rows.append(f"<w:tr><w:trPr><w:cantSplit/>{head}</w:trPr>{''.join(cells)}</w:tr>")
        grid = "".join(f'<w:gridCol w:w="{each}"/>' for each in wide)
        return (
            f'<w:tbl><w:tblPr><w:tblW w:w="{sum(wide)}" w:type="dxa"/><w:tblBorders>{edges}</w:tblBorders>'
            f'<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>{"".join(rows)}</w:tbl>'
            '<w:p><w:pPr><w:spacing w:after="80"/></w:pPr></w:p>'
        )


def word_file(parts: Sequence[Part]) -> bytes:
    """A Word file of A4 pages with these parts."""
    word = _Word()
    body = "".join(word.part(part) for part in parts)
    main = (
        f'<w:document xmlns:w="{_WORD}" xmlns:r="{_OFFICE}"><w:body>{body}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1418" w:right="1418" w:bottom="1418" w:left="1418" w:header="709" w:footer="709" '
        'w:gutter="0"/></w:sectPr></w:body></w:document>'
    )
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    return _zipped(
        {
            "[Content_Types].xml": _types(
                "word/document.xml", f"{kind}.document.main+xml", {"word/styles.xml": f"{kind}.styles+xml"}
            ),
            "_rels/.rels": _links([("officeDocument", "word/document.xml", False)]),
            "word/document.xml": main,
            "word/styles.xml": _STYLES,
            "word/_rels/document.xml.rels": _links(word.links),
        }
    )


# Excel ----------------------------------------------------------------------------------------------------------------


def excel_file(cells: Sequence[Sequence[Cell]]) -> bytes:
    """An Excel file with one sheet; the first row is bold and stays in sight if it holds no number."""
    head = len(cells) > 1 and all(isinstance(cell.value, str) and not cell.formula for cell in cells[0])
    looks = list[tuple[str, bool]]([("General", False), ("General", True)])
    rows = list[str]()
    for y, row in enumerate(cells):
        said = "".join(
            _excel_cell(f"{column(x)}{y + 1}", cell, looks, bold=head and not y) for x, cell in enumerate(row)
        )
        rows.append(f'<row r="{y + 1}">{said}</row>')
    many = max(map(len, cells))
    wide = [
        min(60, max((len(shown(row[x].value, digits(row[x]))) for row in cells if x < len(row)), default=0) + 3)
        for x in range(many)
    ]
    columns = "".join(
        f'<col min="{x + 1}" max="{x + 1}" width="{max(9, w)}" customWidth="1"/>' for x, w in enumerate(wide)
    )
    stays = '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' if head else ""
    sheet = (
        f'<worksheet xmlns="{_EXCEL}"><sheetViews><sheetView workbookViewId="0">{stays}</sheetView></sheetViews>'
        f"<cols>{columns}</cols><sheetData>{''.join(rows)}</sheetData></worksheet>"
    )
    book = (
        f'<workbook xmlns="{_EXCEL}" xmlns:r="{_OFFICE}"><sheets><sheet name="Table" sheetId="1" r:id="rId1"/></sheets>'
        '<calcPr calcId="191029" fullCalcOnLoad="1"/></workbook>'
    )
    kind = "application/vnd.openxmlformats-officedocument.spreadsheetml"
    return _zipped(
        {
            "[Content_Types].xml": _types(
                "xl/workbook.xml",
                f"{kind}.sheet.main+xml",
                {"xl/worksheets/sheet1.xml": f"{kind}.worksheet+xml", "xl/styles.xml": f"{kind}.styles+xml"},
            ),
            "_rels/.rels": _links([("officeDocument", "xl/workbook.xml", False)]),
            "xl/workbook.xml": book,
            "xl/_rels/workbook.xml.rels": _links(
                [
                    ("worksheet", "worksheets/sheet1.xml", False),
                    ("styles", "styles.xml", False),
                ]
            ),
            "xl/worksheets/sheet1.xml": sheet,
            "xl/styles.xml": _excel_looks(looks),
        }
    )


def _excel_cell(name: str, cell: Cell, looks: list[tuple[str, bool]], *, bold: bool) -> str:
    form = "General"
    if isinstance(cell.value, date):
        form = "yyyy-mm-dd"
    elif isinstance(cell.value, float) and (places := digits(cell)) + cell.percent:
        form = f"0{'.' + '0' * places if places else ''}{'%' if cell.percent else ''}"
    look = (form, bold)
    if look not in looks:
        looks.append(look)
    style = f' s="{looks.index(look)}"' if looks.index(look) else ""
    formula = f"<f>{escape(re.sub(r';', ',', cell.formula))}</f>" if cell.formula else ""
    if isinstance(cell.value, bool):
        return f'<c r="{name}"{style} t="b">{formula}<v>{int(cell.value)}</v></c>'
    if isinstance(cell.value, date):
        return f'<c r="{name}"{style}><v>{(cell.value - date(1899, 12, 30)).days}</v></c>'
    if isinstance(cell.value, float):
        return f'<c r="{name}"{style}>{formula}<v>{shown(cell.value)}</v></c>'
    if formula:
        return f'<c r="{name}"{style} t="str">{formula}<v>{escape(shown(cell.value))}</v></c>'
    if not cell.value:
        return ""
    return f'<c r="{name}"{style} t="inlineStr"><is><t xml:space="preserve">{escape(shown(cell.value))}</t></is></c>'


def _excel_looks(looks: Sequence[tuple[str, bool]]) -> str:
    forms = [form for form, _ in looks if form != "General"]
    names = {form: 164 + number for number, form in enumerate(dict.fromkeys(forms))}
    numbers = "".join(f'<numFmt numFmtId="{each}" formatCode={quoteattr(form)}/>' for form, each in names.items())
    each = "".join(
        f'<xf numFmtId="{names.get(form, 0)}" fontId="{int(bold)}" fillId="0" borderId="0" xfId="0" '
        'applyNumberFormat="1" applyFont="1"/>'
        for form, bold in looks
    )
    return (
        f'<styleSheet xmlns="{_EXCEL}">'
        + (f'<numFmts count="{len(names)}">{numbers}</numFmts>' if names else "")
        + '<fonts count="2"><font><sz val="12"/><name val="Helvetica Neue"/></font><font><b/><sz val="12"/><name '
        'val="Helvetica Neue"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill>'
        '<patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs '
        f'count="1"><xf/></cellStyleXfs><cellXfs count="{len(looks)}">{each}</cellXfs></styleSheet>'
    )


__all__ = ["excel_file", "word_file"]
