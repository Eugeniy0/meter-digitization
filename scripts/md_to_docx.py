"""Convert the Markdown documentation into a single Word (.docx) file.

Usage: python scripts/md_to_docx.py [output.docx]
Needs: pip install python-docx Pillow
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
IMAGES = DOCS / "images"
DEFAULT_OUT = DOCS / "Документация_оцифровка_счётчиков.docx"

INLINE = re.compile(r"(\*\*.+?\*\*|`.+?`|\[.+?\]\(.+?\))")
DIAGRAM_MARKER = re.compile(r"^<!--\s*diagram:\s*([A-Za-z0-9_.-]+)\s*(?:\|\s*(.*?))?\s*-->$")
IMAGE_LINE = re.compile(r"^!\[(.*?)\]\((.+?)\)$")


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


def add_field(paragraph, instruction: str, placeholder: str = "", *, bold: bool = False,
              size: int | None = None) -> None:
    """Insert a Word field (PAGE, TOC, ...) with a cached placeholder result."""
    def run_with(element):
        run = paragraph.add_run()
        if size:
            run.font.size = Pt(size)
        if bold:
            run.bold = True
        run._r.append(element)
        return run

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)

    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    run_with(instr)

    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run_with(separate)

    if placeholder:
        run = paragraph.add_run(placeholder)
        if size:
            run.font.size = Pt(size)
        if bold:
            run.bold = True

    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)


def add_page_numbers(doc: Document) -> None:
    for section in doc.sections:
        footer = section.footer
        paragraph = footer.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        prefix = paragraph.add_run("Страница ")
        prefix.font.size = Pt(9)
        prefix.font.color.rgb = RGBColor(0x66, 0x70, 0x8C)
        add_field(paragraph, "PAGE", "1", size=9)
        prefix2 = paragraph.add_run(" из ")
        prefix2.font.size = Pt(9)
        prefix2.font.color.rgb = RGBColor(0x66, 0x70, 0x8C)
        add_field(paragraph, "NUMPAGES", "1", size=9)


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

    # Ask Word to refresh the TOC and page fields when the file is opened.
    settings = doc.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)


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


def add_caption(doc: Document, text: str) -> None:
    if not text:
        return
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_before = Pt(2)
    paragraph.paragraph_format.space_after = Pt(10)
    run = paragraph.add_run(text)
    run.italic = True
    run.font.size = Pt(10)
    run.font.color.rgb = RGBColor(0x5B, 0x66, 0x7F)


def add_picture(doc: Document, path: Path, caption: str = "", *, max_width_cm: float = 16.5,
                max_height_cm: float = 20.5) -> bool:
    if not path.exists():
        return False
    from PIL import Image

    with Image.open(path) as image:
        width_px, height_px = image.size
    if width_px <= 0 or height_px <= 0:
        return False
    width_cm = max_width_cm
    height_cm = width_cm * height_px / width_px
    if height_cm > max_height_cm:
        height_cm = max_height_cm
        width_cm = height_cm * width_px / height_px
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.space_before = Pt(6)
    run = paragraph.add_run()
    run.add_picture(str(path), width=Cm(width_cm), height=Cm(height_cm))
    add_caption(doc, caption)
    return True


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
    table.autofit = True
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
    # Repeat the header row on every page.
    first_row = table.rows[0]._tr
    tr_pr = first_row.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    tr_pr.append(header)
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
    pending_diagram: tuple[str, str] | None = None
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        marker = DIAGRAM_MARKER.match(stripped)
        if marker:
            pending_diagram = (marker.group(1), (marker.group(2) or "").strip())
            i += 1
            continue
        if stripped.startswith("```"):
            code: list[str] = []
            info = stripped[3:].strip().lower()
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            i += 1
            if pending_diagram is not None:
                name, caption = pending_diagram
                pending_diagram = None
                image_path = IMAGES / (name if name.endswith(".png") else name + ".png")
                if add_picture(doc, image_path, caption):
                    continue
            add_code(doc, code)
            continue
        if pending_diagram is not None and stripped:
            name, caption = pending_diagram
            pending_diagram = None
            image_path = IMAGES / (name if name.endswith(".png") else name + ".png")
            if add_picture(doc, image_path, caption):
                continue
        image_match = IMAGE_LINE.match(stripped)
        if image_match:
            caption, raw_path = image_match.groups()
            candidate = (Path(raw_path) if Path(raw_path).is_absolute() else DOCS / raw_path)
            if not candidate.exists():
                candidate = ROOT / raw_path
            if not add_picture(doc, candidate, caption):
                paragraph = doc.add_paragraph()
                add_inline(paragraph, stripped)
            i += 1
            continue
        if stripped.startswith("|"):
            table: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table.append(lines[i])
                i += 1
            add_table(doc, table)
            continue
        if stripped.startswith("### "):
            doc.add_heading(stripped[4:], level=3)
        elif stripped.startswith("## "):
            doc.add_heading(stripped[3:], level=2)
        elif stripped.startswith("# "):
            doc.add_heading(stripped[2:], level=1)
        elif re.match(r"^[-•] ", stripped):
            paragraph = doc.add_paragraph(style="List Bullet")
            add_inline(paragraph, stripped[2:])
        elif re.match(r"^\d+\. ", stripped):
            # Manual numbering with hanging indent keeps every list independent.
            number, rest = re.match(r"^(\d+)\.\s+(.*)$", stripped).groups()
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Cm(0.9)
            paragraph.paragraph_format.first_line_indent = Cm(-0.6)
            paragraph.paragraph_format.space_after = Pt(4)
            add_inline(paragraph, f"{number}. {rest}")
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


def parse_titul_fields() -> dict[str, str]:
    defaults = {
        "team": "____________________",
        "member1": "____________________",
        "member2": "____________________",
        "member3": "____________________",
        "school": "____________________",
        "supervisor": "____________________",
    }
    path = DOCS / "01_titul.md"
    if not path.exists():
        return defaults
    mapping = {
        "Название команды": "team",
        "Участник 1": "member1",
        "Участник 2": "member2",
        "Участник 3": "member3",
        "Номер школы": "school",
        "Руководитель": "supervisor",
    }
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^-\s*(.+?):\s*(.+?)\s*$", line)
        if not match:
            continue
        label = match.group(1).strip()
        value = match.group(2).strip().strip("`").strip()
        if label in mapping and value:
            defaults[mapping[label]] = value
    return defaults


def add_title_page(doc: Document, fields: dict[str, str]) -> None:
    for _ in range(2):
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
    for _ in range(3):
        doc.add_paragraph()
    team_lines = [
        f"Команда: {fields['team']}",
        f"Участник 1: {fields['member1']}",
        f"Участник 2: {fields['member2']}",
        f"Участник 3: {fields['member3']}",
        f"Школа: {fields['school']}",
        f"Руководитель: {fields['supervisor']}",
    ]
    for text in team_lines:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(12)
    for _ in range(3):
        doc.add_paragraph()
    for text in ("Москва", "2026/2027 уч. г."):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(text)
        run.font.size = Pt(12)
    doc.add_page_break()


def add_toc(doc: Document) -> None:
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(18)
    run = paragraph.add_run("Содержание")
    set_run_font(run, "Arial")
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = RGBColor(0x1F, 0x38, 0x64)

    paragraph = doc.add_paragraph()
    add_field(paragraph, 'TOC \\o "1-3" \\h \\z \\u',
              "Оглавление собирается Word при открытии файла. "
              "Если оно не появилось, нажмите Ctrl+A и F9 (или «Ссылки → Обновить таблицу»).")
    doc.add_page_break()


def main() -> None:
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    doc = Document()
    configure_styles(doc)
    add_page_numbers(doc)
    add_title_page(doc, parse_titul_fields())
    add_toc(doc)

    files = sorted(DOCS.glob("[0-9][0-9]_*.md"))
    files = [path for path in files if path.name != "01_titul.md"]
    for index, path in enumerate(files):
        if index:
            doc.add_page_break()
        convert_markdown(doc, path.read_text(encoding="utf-8"))

    readme = ROOT / "README.md"
    if readme.exists():
        doc.add_page_break()
        doc.add_heading("Приложение. README проекта и ссылка на репозиторий", level=1)
        convert_markdown(doc, readme.read_text(encoding="utf-8"))

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)
    print("saved", output)


if __name__ == "__main__":
    main()
