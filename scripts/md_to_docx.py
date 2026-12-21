"""Convert the Markdown documentation into a single Word (.docx) file.

Usage: python scripts/md_to_docx.py [output.docx]
Needs: pip install python-docx
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DEFAULT_OUT = DOCS / "Документация_оцифровка_счётчиков.docx"

INLINE = re.compile(r"(\*\*.+?\*\*|`.+?`|\[.+?\]\(.+?\))")


# --- low-level helpers ------------------------------------------------------
def set_run_font(run, name: str) -> None:
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs"):
        rfonts.set(qn(attr), name)


def shade(element, fill: str) -> None:
    properties = element.get_or_add_pPr() if hasattr(element, "get_or_add_pPr") else element
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    properties.append(shd)


def shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def add_page_numbers(doc: Document) -> None:
    footer = doc.sections[0].footer
    paragraph = footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    for tag, attr, text in (
        ("w:fldChar", "w:fldCharType", "begin"),
        ("w:instrText", "xml:space", " PAGE "),
        ("w:fldChar", "w:fldCharType", "end"),
    ):
        element = OxmlElement(tag)
        element.set(qn(attr), text)
        run._r.append(element)


def configure_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
    normal.paragraph_format.line_spacing_rule = WD_LINE_SPACING.MULTIPLE
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)

    palette = {1: "1F3864", 2: "2C44C9", 3: "3A4363"}
    for level, color in palette.items():
        style = doc.styles[f"Heading {level}"]
        style.font.name = "Arial"
        style.font.bold = True
        style.font.size = Pt({1: 18, 2: 14, 3: 12.5}[level])
        style.font.color.rgb = RGBColor.from_string(color)
        style.paragraph_format.space_before = Pt(16 if level == 1 else 10)
        style.paragraph_format.space_after = Pt(8)

    for section in doc.sections:
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(1.5)
        section.top_margin = Cm(2)
        section.bottom_margin = Cm(2)


# --- content helpers --------------------------------------------------------
def add_inline(paragraph, text: str) -> None:
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            run = paragraph.add_run(part[2:-2])
            run.bold = True
        elif part.startswith("`") and part.endswith("`"):
            run = paragraph.add_run(part[1:-1])
            set_run_font(run, "Consolas")
            run.font.size = Pt(10.5)
        elif part.startswith("["):
            match = re.match(r"\[(.+?)\]\((.+?)\)", part)
            if match:
                run = paragraph.add_run(match.group(1))
                run.font.color.rgb = RGBColor(0x2C, 0x44, 0xC9)
                run.underline = True
                if match.group(2) != match.group(1):
                    small = paragraph.add_run(f" ({match.group(2)})")
                    small.font.size = Pt(10)
                    small.font.color.rgb = RGBColor(0x66, 0x70, 0x8C)
            else:
                paragraph.add_run(part)
        else:
            paragraph.add_run(part)


def add_table(doc: Document, rows: list[str]) -> None:
    cells = [
        [cell.strip() for cell in row.strip().strip("|").split("|")]
        for row in rows
        if not re.fullmatch(r"\|[\s:|-]+\|?", row.strip())
    ]
    if not cells:
        return
    width = max(len(row) for row in cells)
    table = doc.add_table(rows=len(cells), cols=width)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, row in enumerate(cells):
        for j in range(width):
            text = row[j] if j < len(row) else ""
            paragraph = table.cell(i, j).paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(2)
            add_inline(paragraph, text)
            for run in paragraph.runs:
                run.font.size = Pt(10.5)
            if i == 0:
                shade_cell(table.cell(i, j), "E9EDFF")
                for run in paragraph.runs:
                    run.bold = True
    doc.add_paragraph()


def add_code(doc: Document, lines: list[str]) -> None:
    paragraph = doc.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(12)
    paragraph.paragraph_format.space_before = Pt(4)
    paragraph.paragraph_format.space_after = Pt(10)
    shade(paragraph._p, "F3F5FA")
    run = paragraph.add_run("\n".join(lines))
    set_run_font(run, "Consolas")
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x33, 0x3A, 0x4D)


def convert_markdown(doc: Document, text: str) -> None:
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            code: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            add_code(doc, code)
        elif stripped.startswith("|"):
            table: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table.append(lines[i])
                i += 1
            add_table(doc, table)
            continue
        elif stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:], level=1)
        elif re.match(r"^[-•] ", stripped):
            paragraph = doc.add_paragraph(style="List Bullet")
            add_inline(paragraph, stripped[2:])
        elif re.match(r"^\d+\. ", stripped):
            paragraph = doc.add_paragraph(style="List Number")
            add_inline(paragraph, re.sub(r"^\d+\. ", "", stripped))
        elif stripped.startswith(">"):
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Pt(18)
            run = paragraph.add_run(stripped.lstrip("> ").strip())
            run.italic = True
            run.font.color.rgb = RGBColor(0x66, 0x70, 0x8C)
        elif stripped:
            paragraph = doc.add_paragraph()
            add_inline(paragraph, stripped)
        i += 1


def add_title_page(doc: Document) -> None:
    for _ in range(3):
        doc.add_paragraph()
    for text, size, bold in (
        ("МОСКОВСКАЯ ПРЕДПРОФЕССИОНАЛЬНАЯ", 15, True),
        ("ОЛИМПИАДА ШКОЛЬНИКОВ", 15, True),
        ("Практика «Информационные технологии»", 13, False),
    ):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        set_run_font(run, "Arial")
        run.font.size = Pt(size)
        run.bold = bold
    doc.add_paragraph()
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Командный кейс")
    run.font.size = Pt(13)
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("«Оцифровка показаний аналоговых счётчиков»")
    set_run_font(run, "Arial")
    run.font.size = Pt(20)
    run.bold = True
    run.font.color.rgb = RGBColor(0x1F, 0x38, 0x64)
    doc.add_paragraph()
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("Документация проекта")
    run.font.size = Pt(16)
    for _ in range(4):
        doc.add_paragraph()
    for text in (
        "Команда: ____________________",
        "Участники: ____________________",
        "Школа: ____________________",
        "Руководитель: ____________________",
    ):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(12)
    for _ in range(4):
        doc.add_paragraph()
    for text in ("Москва", "2026/2027 уч. г."):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(12)
    doc.add_page_break()


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    doc = Document()
    configure_styles(doc)
    add_page_numbers(doc)
    add_title_page(doc)

    files = sorted(DOCS.glob("[0-9][0-9]_*.md"))
    for index, path in enumerate(files):
        if index:
            doc.add_page_break()
        convert_markdown(doc, path.read_text(encoding="utf-8"))

    readme = ROOT / "README.md"
    if readme.exists():
        doc.add_page_break()
        doc.add_heading("README", level=1)
        convert_markdown(doc, readme.read_text(encoding="utf-8"))

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)
    print("saved", output)


if __name__ == "__main__":
    main()
