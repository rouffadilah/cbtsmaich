#!/usr/bin/env python3
"""Pure-Python XLSX reader/writer and DOCX text extractor (stdlib only).
No pip install required; works 100% offline.
"""
from __future__ import annotations

import io
import re
import zipfile
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_WORD = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

# Excel column index (1-based) <-> letters
def _col_letter(idx: int) -> str:
    res = ""
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        res = chr(65 + rem) + res
    return res


def _col_index(ref: str) -> int:
    letters = "".join(ch for ch in ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx


def _xml_escape(val) -> str:
    if val is None:
        return ""
    text = str(val)
    # Remove XML-illegal control characters except tab, LF, CR
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return escape(text)


# ---------------------------------------------------------------------------
# XLSX READER
# ---------------------------------------------------------------------------
def read_xlsx_rows(data: bytes) -> list[dict[str, str]]:
    """Read the first worksheet of an .xlsx file into a list of dicts keyed by row 1 headers."""
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{{{NS_MAIN}}}si"):
                parts = [t.text or "" for t in si.iter(f"{{{NS_MAIN}}}t")]
                shared_strings.append("".join(parts))

        # Locate first sheet XML path via workbook.xml + rels
        sheet_path = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in zf.namelist() and "xl/_rels/workbook.xml.rels" in zf.namelist():
            try:
                wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
                rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
                rel_map = {}
                for rel in rels_root.findall(f"{{{NS_PKG_REL}}}Relationship"):
                    target = rel.attrib.get("Target", "").lstrip("/")
                    if not target.startswith("xl/"):
                        target = "xl/" + target
                    rel_map[rel.attrib.get("Id", "")] = target
                first_sheet = wb_root.find(f".//{{{NS_MAIN}}}sheet")
                if first_sheet is not None:
                    rid = first_sheet.attrib.get(f"{{{NS_REL}}}id", "")
                    if rid in rel_map and rel_map[rid] in zf.namelist():
                        sheet_path = rel_map[rid]
            except Exception:
                pass

        if sheet_path not in zf.namelist():
            candidates = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not candidates:
                raise ValueError("File Excel tidak memiliki lembar kerja (sheet).")
            sheet_path = candidates[0]

        ws_root = ET.fromstring(zf.read(sheet_path))
        rows_raw: list[dict[int, str]] = []
        max_col = 0

        for row_el in ws_root.findall(f".//{{{NS_MAIN}}}sheetData/{{{NS_MAIN}}}row"):
            row_vals: dict[int, str] = {}
            seq_col = 1
            for c_el in row_el.findall(f"{{{NS_MAIN}}}c"):
                ref = c_el.attrib.get("r", "")
                col = _col_index(ref) if ref else seq_col
                seq_col = col + 1
                if col > max_col:
                    max_col = col
                c_type = c_el.attrib.get("t", "")
                val = ""
                if c_type == "s":
                    v_el = c_el.find(f"{{{NS_MAIN}}}v")
                    if v_el is not None and v_el.text is not None:
                        try:
                            val = shared_strings[int(v_el.text)]
                        except (ValueError, IndexError):
                            val = v_el.text
                elif c_type == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.iter(f"{{{NS_MAIN}}}t"))
                elif c_type == "b":
                    v_el = c_el.find(f"{{{NS_MAIN}}}v")
                    val = "TRUE" if (v_el is not None and v_el.text == "1") else "FALSE"
                else:
                    v_el = c_el.find(f"{{{NS_MAIN}}}v")
                    if v_el is not None and v_el.text is not None:
                        val = v_el.text
                        # Convert integer floats like "1.0" cleanly
                        if re.fullmatch(r"-?\d+\.0", val):
                            val = val[:-2]
                row_vals[col] = val
            if any(str(v).strip() != "" for v in row_vals.values()):
                rows_raw.append(row_vals)

        if not rows_raw:
            return []

        header_row = rows_raw[0]
        headers: dict[int, str] = {}
        for col in range(1, max_col + 1):
            h = str(header_row.get(col, "")).strip()
            if h:
                headers[col] = h

        result: list[dict[str, str]] = []
        for r in rows_raw[1:]:
            obj = {}
            has_data = False
            for col, h in headers.items():
                v = r.get(col, "")
                if str(v).strip() != "":
                    has_data = True
                obj[h] = v
            if has_data:
                result.append(obj)
        return result


# ---------------------------------------------------------------------------
# DOCX TEXT EXTRACTOR
# ---------------------------------------------------------------------------
def extract_docx_text(data: bytes) -> str:
    """Extract plain paragraph text from a .docx file."""
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("File Word (.docx) tidak valid atau rusak.")
        root = ET.fromstring(zf.read("word/document.xml"))
        paragraphs: list[str] = []
        for p in root.iter(f"{{{NS_WORD}}}p"):
            chunks: list[str] = []
            for el in p.iter():
                if el.tag == f"{{{NS_WORD}}}t" and el.text:
                    chunks.append(el.text)
                elif el.tag == f"{{{NS_WORD}}}tab":
                    chunks.append("\t")
                elif el.tag == f"{{{NS_WORD}}}br":
                    chunks.append("\n")
            line = "".join(chunks).strip()
            if line:
                paragraphs.append(line)
        return "\n".join(paragraphs)


# ---------------------------------------------------------------------------
# XLSX WRITER (with optional multiple sheets, header styling, row fills, widths)
# ---------------------------------------------------------------------------
# Style indices inside xl/styles.xml:
# 0: Default normal
# 1: Header (white bold Calibri 11 on #1F4E78, center, wrap, thin border)
# 2: Body left wrap
# 3: Body center wrap
# 4: Title banner (white bold Calibri 13 on #1F4E78, center)
# 5: PG row left (#EAF3F8)
# 6: PG row center (#EAF3F8)
# 7: PGK row left (#FFF2CC)
# 8: PGK row center (#FCE4D6)
# 9: Menjodohkan row left (#E2F0D9)
# 10: Menjodohkan row center (#E2F0D9)
# 11: Essay row left (#FFF2CC)
# 12: Essay row center (#FFF2CC)
# 13: Summary total row (#D9EAD3 bold center)
_STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="4">
    <font><sz val="11"/><name val="Calibri"/><color rgb="FF000000"/></font>
    <font><b/><sz val="11"/><name val="Calibri"/><color rgb="FFFFFFFF"/></font>
    <font><b/><sz val="13"/><name val="Calibri"/><color rgb="FFFFFFFF"/></font>
    <font><b/><sz val="11"/><name val="Calibri"/><color rgb="FF000000"/></font>
  </fonts>
  <fills count="8">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEAF3F8"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFF2CC"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFCE4D6"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFE2F0D9"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFD9EAD3"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border>
      <left style="thin"><color rgb="FFD0D7DE"/></left>
      <right style="thin"><color rgb="FFD0D7DE"/></right>
      <top style="thin"><color rgb="FFD0D7DE"/></top>
      <bottom style="thin"><color rgb="FFD0D7DE"/></bottom>
      <diagonal/>
    </border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="14">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="5" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="6" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="6" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="left" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
    <xf numFmtId="0" fontId="3" fillId="7" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>
  </cellXfs>
</styleSheet>"""


def _build_sheet_xml(
    rows: list[list],
    col_widths: list[float] | None = None,
    row_styles: list[list[int]] | None = None,
    row_heights: dict[int, float] | None = None,
    freeze_top: bool = False,
    merges: list[str] | None = None,
) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>']
    lines.append(f'<worksheet xmlns="{NS_MAIN}">')
    if freeze_top:
        lines.append('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>')
    if col_widths:
        lines.append("<cols>")
        for i, w in enumerate(col_widths, start=1):
            lines.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
        lines.append("</cols>")
    lines.append("<sheetData>")
    for r_idx, row in enumerate(rows, start=1):
        ht = (row_heights or {}).get(r_idx)
        ht_attr = f' ht="{ht}" customHeight="1"' if ht else ""
        lines.append(f'<row r="{r_idx}"{ht_attr}>')
        styles_for_row = row_styles[r_idx - 1] if row_styles and r_idx - 1 < len(row_styles) else None
        for c_idx, val in enumerate(row, start=1):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            s_id = styles_for_row[c_idx - 1] if styles_for_row and c_idx - 1 < len(styles_for_row) else (1 if r_idx == 1 else 2)
            if val is None or val == "":
                lines.append(f'<c r="{ref}" s="{s_id}"/>')
            elif isinstance(val, (int, float)) and not isinstance(val, bool):
                lines.append(f'<c r="{ref}" s="{s_id}"><v>{val}</v></c>')
            else:
                txt = _xml_escape(val)
                lines.append(f'<c r="{ref}" s="{s_id}" t="inlineStr"><is><t xml:space="preserve">{txt}</t></is></c>')
        lines.append("</row>")
    lines.append("</sheetData>")
    if merges:
        lines.append(f'<mergeCells count="{len(merges)}">')
        for m in merges:
            lines.append(f'<mergeCell ref="{m}"/>')
        lines.append("</mergeCells>")
    lines.append("</worksheet>")
    return "".join(lines)


def write_xlsx_bytes(sheets: list[dict]) -> bytes:
    """Create an .xlsx file in memory from a list of sheet dicts:
    {"name": str, "rows": list[list], "widths": [...], "styles": [...], "heights": {...}, "freeze_top": bool, "merges": [...]}
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
        ]
        wb_sheets = []
        wb_rels = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            f'<Relationships xmlns="{NS_PKG_REL}">',
            '<Relationship Id="rIdStyles" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>',
        ]

        for i, sh in enumerate(sheets, start=1):
            safe_name = re.sub(r'[\[\]:*?/\\]', " ", str(sh.get("name") or f"Sheet{i}"))[:31].strip() or f"Sheet{i}"
            part = f"xl/worksheets/sheet{i}.xml"
            content_types.append(f'<Override PartName="/{part}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
            wb_sheets.append(f'<sheet name="{_xml_escape(safe_name)}" sheetId="{i}" r:id="rId{i}"/>')
            wb_rels.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>')
            xml_str = _build_sheet_xml(
                rows=sh.get("rows", []),
                col_widths=sh.get("widths"),
                row_styles=sh.get("styles"),
                row_heights=sh.get("heights"),
                freeze_top=bool(sh.get("freeze_top", False)),
                merges=sh.get("merges"),
            )
            zf.writestr(part, xml_str.encode("utf-8"))

        content_types.append("</Types>")
        wb_rels.append("</Relationships>")

        zf.writestr("[Content_Types].xml", "".join(content_types).encode("utf-8"))
        zf.writestr(
            "_rels/.rels",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<Relationships xmlns="{NS_PKG_REL}">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>"
            ).encode("utf-8"),
        )
        zf.writestr(
            "xl/workbook.xml",
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                f'<workbook xmlns="{NS_MAIN}" xmlns:r="{NS_REL}">'
                f'<sheets>{"".join(wb_sheets)}</sheets>'
                "</workbook>"
            ).encode("utf-8"),
        )
        zf.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels).encode("utf-8"))
        zf.writestr("xl/styles.xml", _STYLES_XML.encode("utf-8"))

    return buf.getvalue()
