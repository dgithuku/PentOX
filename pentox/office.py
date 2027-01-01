"""Pent Office: client documents made from the engagement's own records."""

import datetime as dt
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from pentox import SEVERITIES, PentoxError, Workspace, excerpt, findings, friendly, hashlib, home
from pentox.redact import hide

COLOURS = {"critical": "7F1D1D", "high": "B42318", "medium": "A15C07", "low": "175CD3", "info": "475467"}
STATUS_TEXT = {"open": "Open", "fixed": "Fixed", "accepted": "Risk accepted"}
INK, TEAL, PALE = "1D2939", "0F5C5C", "EEF4F4"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # not allowed in Office files


def clean(text):
    return CONTROL.sub("", str(text or ""))


def plural(n, word):
    return f"{n} {word}{'' if n == 1 else 's'}"


class Facts:
    """Everything a document needs, read once."""

    def __init__(self, ws, keep_secrets=False):
        self.ws, self.keep = ws, keep_secrets
        self.pro = ws.meta("mode") == "pro"
        self.client = ws.meta("client") or ws.meta("name")
        self.allow, self.deny = (list(map(friendly, ws.scope(x))) for x in (False, True))
        self.runs = {r["id"]: r for r in ws.db.execute("SELECT * FROM runs WHERE status!='blocked' ORDER BY id")}
        self.hidden, self.findings = [], []
        for n, f in enumerate(findings(ws), 1):
            item = {k: clean(f[k]) for k in ("title", "severity", "target", "description", "fix", "status")}
            item.update(n=n, id=f["id"], retested=f["retested"], run=self.runs.get(f["run_id"]), proof="")
            if item["run"]:
                item["proof"], kinds = excerpt(ws, item["run"], 25, keep_secrets)
                item["proof"] = clean(item["proof"])
                self.hidden += kinds
            self.findings.append(item)
        self.counts = {s: sum(f["severity"] == s for f in self.findings) for s in SEVERITIES}
        self.open = [f for f in self.findings if f["status"] == "open"]
        self.lessons = [clean(r["text"]) for r in ws.db.execute("SELECT text FROM notes WHERE lesson=1 ORDER BY id")]
        days = [r["started"][:10] for r in self.runs.values()]
        self.period = f"{nice(min(days))} to {nice(max(days))}" if days else "No tests recorded"
        if days and min(days) == max(days):
            self.period = nice(days[0])

    def command(self, run):
        return clean(run["command"] if self.keep else hide(run["command"])[0])


def nice(day):
    d = dt.date.fromisoformat(day[:10])
    return f"{d.day} {d:%B %Y}"


# -------------------------------------------------------------------- check


def problems(facts):
    """Return (stop, warn): reasons not to export, and things worth fixing."""
    stop, warn = [], []
    ws = facts.ws
    everything = []
    for f in facts.findings:
        typed = "\n".join((f["title"], f["target"], f["description"], f["fix"]))
        everything += [typed, f["proof"]]
        for kind in dict.fromkeys(hide(typed)[1]):
            stop.append(f"Finding {f['id']} seems to contain a secret in its text ({kind}). Reword it.")
        missing = [
            label
            for key, label in (
                ("target", "affected system"),
                ("description", "description"),
                ("fix", "fix"),
                ("run", "evidence"),
            )
            if not f[key]
        ]
        if missing:
            warn.append(f"Finding {f['id']} ({f['title']}) has no {', '.join(missing)}.")
        run = f["run"]
        if run:
            path = ws.path / (run["file"] or "")
            if not path.is_file():
                stop.append(f"The evidence for finding {f['id']} is missing (run {run['id']}).")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != run["sha256"]:
                stop.append(f"The evidence for finding {f['id']} changed after it was recorded (run {run['id']}).")
    everything += [facts.command(r) for r in facts.runs.values()] + facts.lessons
    text = "\n".join(everything)
    for name in other_clients(ws):
        if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", text, re.I):
            stop.append(f"Another client's name appears: {name}.")
    if not facts.findings:
        warn.append("There are no findings yet.")
    return stop, warn


def other_clients(ws):
    mine = ws.meta("client").lower()
    names = set()
    for db in home().glob("*/pentox.db"):
        if db.parent == ws.path:
            continue
        other = Workspace(db.parent)
        name = other.meta("client").strip()
        other.close()
        if len(name) >= 3 and name.lower() not in mine:
            names.add(name)
    return sorted(names)


# ------------------------------------------------------------------- report


def report(facts, path):
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_BREAK, WD_COLOR_INDEX
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor

    doc = Document()
    page = doc.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.2)
    page.top_margin, page.bottom_margin = Cm(2.2), Cm(2)
    width = 16.6

    def font(style, size, colour=INK, bold=None, name="Arial"):
        f = doc.styles[style].font
        f.name, f.size, f.color.rgb = name, Pt(size), RGBColor.from_string(colour)
        if bold is not None:
            f.bold = bold
        fonts = doc.styles[style].element.get_or_add_rPr().get_or_add_rFonts()
        for k in list(fonts.attrib):
            if k.endswith("Theme"):
                del fonts.attrib[k]
        for k in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            fonts.set(qn(k), name)

    def spacing(style, before, after, line=None):
        p = doc.styles[style].paragraph_format
        p.space_before, p.space_after = Pt(before), Pt(after)
        if line:
            p.line_spacing = line

    font("Normal", 11)
    spacing("Normal", 0, 6, 1.15)
    font("Title", 30, TEAL, True)
    font("Heading 1", 18, TEAL, True)
    spacing("Heading 1", 20, 8)
    font("Heading 2", 13, INK, True)
    spacing("Heading 2", 16, 4)
    font("Heading 3", 11, TEAL, True)
    spacing("Heading 3", 10, 2)
    border = doc.styles["Title"].element.pPr.find(qn("w:pBdr"))
    if border is not None:
        doc.styles["Title"].element.pPr.remove(border)
    code = doc.styles.add_style("Evidence", 1)
    code.base_style = doc.styles["Normal"]
    font("Evidence", 8.5, INK, name="Courier New")
    spacing("Evidence", 0, 0, 1.0)

    def shade(element, colour):
        s = OxmlElement("w:shd")
        for k, v in (("w:val", "clear"), ("w:color", "auto"), ("w:fill", colour)):
            s.set(qn(k), v)
        element.append(s)

    def todo(paragraph, text):
        paragraph.add_run(f"[To write: {text}]").font.highlight_color = WD_COLOR_INDEX.YELLOW

    def field(paragraph, instruction):
        for kind in ("begin", None, "end"):
            run = paragraph.add_run()
            if kind:
                e = OxmlElement("w:fldChar")
                e.set(qn("w:fldCharType"), kind)
            else:
                e = OxmlElement("w:instrText")
                e.text = instruction
            run._r.append(e)
            run.font.size = Pt(8.5)

    def table(widths, rows, header=True, label_column=False, size=9.5):
        t = doc.add_table(rows=0, cols=len(widths))
        t.style, t.alignment, t.autofit = "Table Grid", WD_TABLE_ALIGNMENT.CENTER, False
        borders = OxmlElement("w:tblBorders")
        for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
            b = OxmlElement(f"w:{side}")
            for k, v in (("w:val", "single"), ("w:sz", "4"), ("w:color", "D0D5DD")):
                b.set(qn(k), v)
            borders.append(b)
        t._tbl.tblPr.append(borders)
        margins = OxmlElement("w:tblCellMar")
        for side, v in (("top", 60), ("left", 100), ("bottom", 60), ("right", 100)):
            m = OxmlElement(f"w:{side}")
            m.set(qn("w:w"), str(v))
            m.set(qn("w:type"), "dxa")
            margins.append(m)
        t._tbl.tblPr.append(margins)
        for i, row in enumerate(rows):
            cells = t.add_row()
            properties = cells._tr.get_or_add_trPr()
            properties.append(OxmlElement("w:cantSplit"))
            if header and i == 0:
                properties.append(OxmlElement("w:tblHeader"))
            for j, value in enumerate(row):
                cell = cells.cells[j]
                cell.width = Cm(widths[j])
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(0)
                run = p.add_run(clean(value))
                run.font.size = Pt(size)
                if header and i == 0:
                    run.font.bold, run.font.color.rgb = True, RGBColor(255, 255, 255)
                    shade(cell._tc.get_or_add_tcPr(), TEAL)
                elif label_column and j == 0:
                    run.font.bold = True
                    shade(cell._tc.get_or_add_tcPr(), PALE)
                elif str(value).lower() in COLOURS:
                    run.font.bold, run.font.color.rgb = True, RGBColor(255, 255, 255)
                    shade(cell._tc.get_or_add_tcPr(), COLOURS[value.lower()])
        for column, w in zip(t.columns, widths):
            column.width = Cm(w)
        gap = doc.add_paragraph().paragraph_format
        gap.space_after, gap.line_spacing = Pt(0), Pt(8)

    title = "Penetration test report" if facts.pro else "Lab write-up"
    doc.core_properties.title = f"{title}: {facts.client}"
    doc.core_properties.author, doc.core_properties.comments = "", ""
    head = page.header.paragraphs[0].add_run(f"{title}  |  {facts.client}" + ("  |  Confidential" if facts.pro else ""))
    head.font.size, head.font.color.rgb = Pt(8.5), RGBColor.from_string("667085")
    foot = page.footer.paragraphs[0]
    foot.add_run("Draft. Page ").font.size = Pt(8.5)
    field(foot, "PAGE")
    foot.add_run(" of ").font.size = Pt(8.5)
    field(foot, "NUMPAGES")

    doc.add_paragraph(title, style="Title")
    sub = doc.add_paragraph().add_run(facts.client)
    sub.font.size = Pt(16)
    rows = [("Testing period", facts.period), ("Document status", f"Draft, {nice(dt.date.today().isoformat())}")]
    if facts.pro:
        rows[:0] = [
            ("Client", facts.client),
            ("Authorisation", facts.ws.meta("auth")),
            ("Testing allowed until", nice(facts.ws.meta("until"))),
        ]
    table([5, width - 5], rows, header=False, label_column=True)

    doc.add_heading("Summary", 1)
    found = [f"{n} {s}" for s, n in facts.counts.items() if n]
    if facts.findings:
        worst = facts.findings[0]
        text = f"Testing recorded {plural(len(facts.findings), 'finding')}: {', '.join(found)}. "
        text += f"The most serious is “{worst['title']}”" + (
            f", affecting {worst['target']}." if worst["target"] else "."
        )
        closed = len(facts.findings) - len(facts.open)
        if closed:
            text += f" {len(facts.open)} still open, {closed} fixed or accepted."
    else:
        text = "Testing recorded no findings. That does not prove that there are none."
    doc.add_paragraph(clean(text))
    if facts.pro:
        todo(doc.add_paragraph(), "what this means for the business, in two or three plain sentences")
        todo(doc.add_paragraph(), "what the client did well")
    if facts.findings:
        table(
            [1.1, 2.3, 6.6, 4.1, 2.5],
            [("No.", "Severity", "Finding", "Affected", "Status")]
            + [
                (f["n"], f["severity"].capitalize(), f["title"], f["target"] or "To write", STATUS_TEXT[f["status"]])
                for f in facts.findings
            ],
        )

    doc.add_heading("Scope", 1)
    doc.add_paragraph("Testing was limited to the systems below.")
    table(
        [5, width - 5],
        [("In scope", ", ".join(facts.allow) or "None recorded"), ("Excluded", ", ".join(facts.deny) or "None")],
        header=False,
        label_column=True,
    )

    doc.add_heading("Findings", 1)
    if not facts.findings:
        doc.add_paragraph("None recorded.")
    for f in facts.findings:
        doc.add_heading(f"{f['n']}. {f['title']}", 2)
        retest = f" (checked {nice(f['retested'])})" if f["retested"] else ""
        table(
            [3.2, width - 3.2],
            [
                ("Severity", f["severity"].capitalize()),
                ("Affected", f["target"] or "To write"),
                ("Status", STATUS_TEXT[f["status"]] + retest),
            ],
            header=False,
            label_column=True,
        )
        for heading, key, hint in (
            ("What we found", "description", "what you did, what happened and what an attacker could do"),
            ("How to fix it", "fix", "the change that removes the problem"),
        ):
            doc.add_heading(heading, 3)
            if f[key]:
                for part in f[key].split("\n"):
                    doc.add_paragraph(part)
            else:
                todo(doc.add_paragraph(), hint)
        doc.add_heading("Evidence", 3)
        if f["run"]:
            lines = f["proof"].split("\n")
            p = doc.add_paragraph(style="Evidence")
            shade(p._p.get_or_add_pPr(), "F2F4F7")
            for i, line in enumerate(lines):
                run = p.add_run(line.replace("\t", "    "))
                if i < len(lines) - 1:
                    run.add_break(WD_BREAK.LINE)
            note = doc.add_paragraph()
            note.paragraph_format.space_before = Pt(4)
            small = note.add_run(
                f"Run {f['run']['id']}, {f['run']['started'][:16].replace('T', ' ')} UTC. "
                f"SHA-256 of the full output: {f['run']['sha256']}"
                + (" Secrets are hidden in this excerpt." if "[hidden]" in f["proof"] else "")
            )
            small.font.size, small.font.color.rgb = Pt(8), RGBColor.from_string("667085")
        else:
            todo(doc.add_paragraph(), "link a run as evidence")

    if facts.lessons and not facts.pro:
        doc.add_heading("What I learned", 1)
        for lesson in facts.lessons:
            doc.add_paragraph(lesson, style="List Bullet")

    doc.add_heading("Activity log", 1)
    if facts.runs:
        doc.add_paragraph("Every test that was run, in order. Times are UTC.")
        table(
            [1.2, 3.3, width - 4.5],
            [("Run", "Started", "Command")]
            + [(r["id"], r["started"][:16].replace("T", " "), facts.command(r)) for r in facts.runs.values()],
            size=8.5,
        )
    else:
        doc.add_paragraph("No tests were run.")
    doc.save(path)


# -------------------------------------------------------------------- sheet


def sheet(facts, path):
    from openpyxl import Workbook
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation

    book = Workbook()
    summary, page = book.active, book.create_sheet("Findings")
    summary.title = "Summary"
    thin = Side(style="thin", color="D0D5DD")
    box = Border(left=thin, right=thin, top=thin, bottom=thin)
    white = Font(name="Arial", size=10, bold=True, color="FFFFFF")

    def put(ws, row, column, value, font=None, fill=None, wrap=False, text=True):
        cell = ws.cell(row, column, value)
        if text and isinstance(value, str):
            cell.data_type = "s"  # text from a target must never run as a formula
        cell.font = font or Font(name="Arial", size=10)
        cell.alignment = Alignment(vertical="top", wrap_text=wrap)
        cell.border = box
        if fill:
            cell.fill = PatternFill("solid", fgColor=fill)
        return cell

    columns = [
        ("No.", 6),
        ("Severity", 11),
        ("Finding", 38),
        ("Affected", 24),
        ("How to fix it", 48),
        ("Status", 15),
        ("Checked on", 13),
        ("Owner", 18),
        ("Due date", 13),
        ("Client comments", 36),
    ]
    for c, (label, width) in enumerate(columns, 1):
        put(page, 1, c, label, white, TEAL)
        page.column_dimensions[page.cell(1, c).column_letter].width = width
    for f in facts.findings:
        r = f["n"] + 1
        checked = dt.date.fromisoformat(f["retested"][:10]) if f["retested"] else None
        values = [
            f["n"],
            f["severity"].capitalize(),
            f["title"],
            f["target"],
            f["fix"],
            STATUS_TEXT[f["status"]],
            checked,
            None,
            None,
            None,
        ]
        for c, v in enumerate(values, 1):
            cell = put(page, r, c, v, wrap=c in (3, 4, 5, 10))
            if c in (7, 9):
                cell.number_format = "d mmm yyyy"
    last = max(len(facts.findings) + 1, 2)
    page.freeze_panes = "D2"
    page.auto_filter.ref = f"A1:J{last}"
    choice = DataValidation(type="list", formula1='"' + ",".join(STATUS_TEXT.values()) + '"', allow_blank=False)
    page.add_data_validation(choice)
    choice.add(f"F2:F{last + 50}")
    for s, colour in COLOURS.items():
        page.conditional_formatting.add(
            f"B2:B{last + 50}",
            CellIsRule(
                operator="equal",
                formula=[f'"{s.capitalize()}"'],
                font=Font(color="FFFFFF", bold=True),
                fill=PatternFill("solid", bgColor=colour),
            ),
        )
    page.conditional_formatting.add(
        f"I2:I{last + 50}",
        FormulaRule(formula=['AND($I2<>"",$I2<TODAY(),$F2="Open")'], font=Font(color="B42318", bold=True)),
    )
    page.page_setup.orientation, page.page_setup.fitToWidth, page.page_setup.fitToHeight = "landscape", 1, 0
    page.sheet_properties.pageSetUpPr.fitToPage = True
    page.print_title_rows = "1:1"

    big = Font(name="Arial", size=16, bold=True, color=TEAL)
    summary["A1"], summary["A1"].font = f"Findings tracker: {clean(facts.client)}", big
    summary["A2"] = "Update Status on the Findings sheet; these totals follow."
    summary["A2"].font = Font(name="Arial", size=10, color="667085")
    heads = ["Severity", *STATUS_TEXT.values(), "Total"]
    for c, label in enumerate(heads, 1):
        put(summary, 4, c, label, white, TEAL)
        summary.column_dimensions[summary.cell(4, c).column_letter].width = 16
    for i, s in enumerate(SEVERITIES):
        r = 5 + i
        put(summary, r, 1, s.capitalize(), white, COLOURS[s])
        for c in range(2, 5):
            letter = summary.cell(4, c).column_letter
            put(summary, r, c, f"=COUNTIFS(Findings!$B:$B,$A{r},Findings!$F:$F,{letter}$4)", text=False)
        put(summary, r, 5, f"=SUM(B{r}:D{r})", text=False)
    bold = Font(name="Arial", size=10, bold=True)
    put(summary, 10, 1, "Total", bold, PALE)
    for c in range(2, 6):
        letter = summary.cell(4, c).column_letter
        put(summary, 10, c, f"=SUM({letter}5:{letter}9)", bold, PALE, text=False)
    summary.sheet_view.showGridLines = False
    book.properties.creator, book.properties.title = "", f"Findings tracker: {clean(facts.client)}"
    book.save(path)


# ----------------------------------------------------------------- commands


def to_pdf(path):
    office = shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        raise PentoxError("PDF needs LibreOffice. The Word report is ready; open it elsewhere and export it")
    with tempfile.TemporaryDirectory() as profile:
        subprocess.run(
            [
                office,
                f"-env:UserInstallation={Path(profile).as_uri()}",
                "--headless",
                "--convert-to",
                "pdf",
                "--outdir",
                str(path.parent),
                str(path),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=300,
        )
    pdf = path.with_suffix(".pdf")
    if not pdf.exists():
        raise PentoxError("LibreOffice could not make the PDF")
    return pdf


def free_path(folder, stem, suffix):
    """Never overwrite: an earlier version may hold the user's own edits."""
    folder.mkdir(exist_ok=True)
    n = 1
    while any((folder / f"{stem}-v{n}{s}").exists() for s in {suffix, ".pdf" if suffix == ".docx" else suffix}):
        n += 1
    return folder / f"{stem}-v{n}{suffix}"


def command(a):
    ws = Workspace.active()
    facts = Facts(ws, a.keep_secrets)
    stop, warn = problems(facts)
    for text in stop:
        print(f"STOP  {text}")
    for text in warn:
        print(f"Note  {text}")
    if facts.hidden:
        print(f"Note  Hid {plural(len(facts.hidden), 'possible secret')} in evidence. Look for any it missed.")
    if a.what == "check":
        if not stop and not warn:
            print("No problems found. Still read the document yourself before you send it.")
        return 1 if stop else 0
    if stop and not a.anyway:
        raise PentoxError("nothing was made. Fix the STOP lines, or add --anyway")
    if a.pdf and a.what != "report":
        raise PentoxError("--pdf works with the report only")
    try:
        if a.what == "slides":
            from pentox.slides import slides as make

            suffix = ".pptx"
        else:
            make, suffix = (report, ".docx") if a.what == "report" else (sheet, ".xlsx")
        path = free_path(ws.path / "documents", f"{ws.meta('name')}-{a.what}", suffix)
        make(facts, path)
    except ImportError as e:
        raise PentoxError(f"a document library is missing ({e.name}). Install python-docx and openpyxl") from None
    print(f"Saved {path}")
    if a.pdf:
        print(f"Saved {to_pdf(path)}")
