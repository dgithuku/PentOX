"""Write the closing-meeting slides as a PowerPoint file.

Built directly from the published Open XML format, because Debian 13 has no package for a PowerPoint library.
"""

import zipfile
from xml.sax.saxutils import escape

from pentox.office import COLOURS, INK, PALE, STATUS_TEXT, TEAL, clean, plural

W, H = 12192000, 6858000  # 16:9, in EMU
CM = 360000
NS = (
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
)
HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
TREE = (
    '<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/>'
    '<a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
)


def short(text, limit):
    text = " ".join(clean(text).split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:. ") + "…"


class Slide:
    def __init__(self, title, background="FFFFFF", title_box=(1.5, 1.0, 30.8, 1.8), size=28, colour=TEAL):
        self.shapes, self.background = [], background
        self.add(title_box, [[(title, size, True, colour)]], placeholder="title", name="Title")

    def add(self, box, paragraphs=(), fill=None, placeholder=None, name="Text", anchor="t", align="l", gap=0):
        """box in cm: x, y, width, height. Each paragraph is a list of (text, size, bold, colour)."""
        x, y, w, h = (round(v * CM) for v in box)
        n = len(self.shapes) + 2
        body = ""
        for runs in paragraphs or [[]]:
            body += f'<a:p><a:pPr algn="{align}"><a:spcAft><a:spcPts val="{gap * 100}"/></a:spcAft></a:pPr>'
            for text, size, bold, colour in runs:
                body += (
                    f'<a:r><a:rPr lang="en-GB" sz="{round(size * 100)}" b="{int(bold)}" dirty="0"><a:solidFill>'
                    f'<a:srgbClr val="{colour}"/></a:solidFill><a:latin typeface="Arial"/><a:cs typeface="Arial"/></a:rPr>'
                    f"<a:t>{escape(clean(text))}</a:t></a:r>"
                )
            body += "</a:p>"
        paint = f'<a:solidFill><a:srgbClr val="{fill}"/></a:solidFill>' if fill else "<a:noFill/>"
        kind = f'<p:nvPr><p:ph type="{placeholder}"/></p:nvPr>' if placeholder else "<p:nvPr/>"
        inset = 'lIns="0" rIns="0"' if not fill else ""
        self.shapes.append(
            f'<p:sp><p:nvSpPr><p:cNvPr id="{n}" name="{name} {n}"/><p:cNvSpPr/>{kind}</p:nvSpPr><p:spPr><a:xfrm>'
            f'<a:off x="{x}" y="{y}"/><a:ext cx="{w}" cy="{h}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>{paint}'
            f'<a:ln><a:noFill/></a:ln></p:spPr><p:txBody><a:bodyPr wrap="square" {inset} anchor="{anchor}"><a:normAutofit/></a:bodyPr>'
            f"<a:lstStyle/>{body}</p:txBody></p:sp>"
        )

    def xml(self):
        return (
            f'{HEAD}<p:sld {NS}><p:cSld><p:bg><p:bgPr><a:solidFill><a:srgbClr val="{self.background}"/></a:solidFill>'
            f"<a:effectLst/></p:bgPr></p:bg><p:spTree>{TREE}{''.join(self.shapes)}</p:spTree></p:cSld>"
            "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>"
        )


def deck(facts):
    grey = "667085"
    s = Slide("Penetration test results" if facts.pro else "Lab results", TEAL, (2, 6.2, 29, 2.2), 40, "FFFFFF")
    s.add((2, 8.6, 29, 3), [[(facts.client, 22, False, "FFFFFF")], [(facts.period, 16, False, "D5E8E8")]], gap=6)
    yield s

    total = len(facts.findings)
    if total:
        serious = facts.counts["critical"] + facts.counts["high"]
        title = (
            f"{plural(serious, 'serious finding')} out of {total}"
            if serious
            else f"{plural(total, 'finding')}, none critical or high"
        )
    else:
        title = "No findings were recorded"
    s = Slide(title)
    most = max([*facts.counts.values(), 1])
    for i, (name, n) in enumerate(facts.counts.items()):
        y = 4 + i * 1.9
        s.add((1.5, y, 4, 1.2), [[(name.capitalize(), 18, False, INK)]], anchor="ctr")
        if n:
            s.add((5.8, y, max(0.4, 20 * n / most), 1.2), fill=COLOURS[name], name="Bar")
        s.add((6.2 + (max(0.4, 20 * n / most) if n else 0), y, 3, 1.2), [[(str(n), 20, True, INK)]], anchor="ctr")
    closed = total - len(facts.open)
    s.add((1.5, 14.2, 30, 1.4), [[(f"{len(facts.open)} open, {closed} fixed or accepted", 16, False, grey)]])
    yield s

    s = Slide("What we were allowed to test")
    rows = [
        ("In scope", short(", ".join(facts.allow) or "None recorded", 320)),
        ("Excluded", short(", ".join(facts.deny) or "None", 200)),
    ]
    if facts.pro:
        rows.append(("Authorisation", short(facts.ws.meta("auth"), 90)))
    for i, (label, value) in enumerate(rows):
        s.add((1.5, 4 + i * 3.6, 5, 3), [[(label, 18, True, INK)]])
        s.add((7, 4 + i * 3.6, 25, 3.3), [[(value, 18, False, INK)]])
    yield s

    top = [f for f in facts.findings if f["severity"] in ("critical", "high")][:5] or facts.findings[:3]
    for f in top:
        s = Slide(short(f["title"], 90), title_box=(1.5, 2.5, 30.8, 2.3), size=26)
        s.add(
            (1.5, 1.1, 3.6, 1),
            [[(f["severity"].capitalize(), 14, True, "FFFFFF")]],
            fill=COLOURS[f["severity"]],
            anchor="ctr",
            align="ctr",
            name="Severity",
        )
        s.add(
            (5.5, 1.1, 26, 1),
            [
                [
                    (
                        f"{short(f['target'], 70) or 'Affected system not recorded'}  |  {STATUS_TEXT[f['status']]}",
                        14,
                        False,
                        grey,
                    )
                ]
            ],
            anchor="ctr",
        )
        for x, label, key in ((1.5, "What we found", "description"), (17.3, "How to fix it", "fix")):
            s.add((x, 5.4, 15, 11.6), fill=PALE, name="Panel")
            s.add((x + 0.8, 6, 13.4, 1.2), [[(label, 16, True, TEAL)]])
            s.add((x + 0.8, 7.4, 13.4, 9), [[(short(f[key], 420) or "To write", 18, False, INK)]])
        yield s

    urgent = [f for f in facts.open if f["severity"] != "info"] or facts.open
    if urgent:
        s = Slide("Fix these first" if len(urgent) > 1 else "Fix this first")
        for i, f in enumerate(urgent[:6]):
            y = 3.9 + i * 2.1
            s.add(
                (1.5, y, 3.2, 1.1),
                [[(f["severity"].capitalize(), 13, True, "FFFFFF")]],
                fill=COLOURS[f["severity"]],
                anchor="ctr",
                align="ctr",
                name="Severity",
            )
            s.add(
                (5.2, y - 0.25, 27, 1.9),
                [
                    [(short(f["title"], 75), 17, True, INK)],
                    [(short(f["fix"], 105) or "Fix to be agreed", 14, False, grey)],
                ],
            )
        more = len(facts.open) - min(len(urgent), 6)
        if more > 0:
            s.add((1.5, 16.9, 30, 1.2), [[(f"{plural(more, 'more open finding')} in the report", 14, False, grey)]])
        yield s

    s = Slide("Next steps")
    steps = [
        "Agree an owner and date for each open finding.",
        "Fix the most serious ones first.",
        "Tell us when they are ready and we will retest.",
        "Keep the report confidential: it describes live weaknesses.",
    ]
    if not facts.pro:
        steps = [
            "Fix each weakness in the lab.",
            "Run the same tests again and compare.",
            *[short(x, 110) for x in facts.lessons[:3]],
        ]
    for i, text in enumerate(steps):
        s.add((1.5, 4 + i * 2.2, 1.4, 1.4), [[(str(i + 1), 16, True, "FFFFFF")]], fill=TEAL, anchor="ctr", align="ctr")
        s.add((3.6, 4 + i * 2.2, 28, 1.6), [[(text, 20, False, INK)]], anchor="ctr")
    yield s


def relations(items):
    return (
        f'{HEAD}<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + "".join(
            f'<Relationship Id="rId{i}" Type="{t if t.startswith("http") else REL + "/" + t}" Target="{target}"/>'
            for i, (t, target) in enumerate(items, 1)
        )
        + "</Relationships>"
    )


def slides(facts, path):
    pages = list(deck(facts))
    fills = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>' * 3
    line = '<a:ln w="9525"><a:solidFill><a:schemeClr val="phClr"/></a:solidFill></a:ln>' * 3
    effect = "<a:effectStyle><a:effectLst/></a:effectStyle>" * 3
    colours = [
        ("dk1", INK),
        ("lt1", "FFFFFF"),
        ("dk2", TEAL),
        ("lt2", PALE),
        ("accent1", TEAL),
        ("accent2", COLOURS["high"]),
        ("accent3", COLOURS["medium"]),
        ("accent4", COLOURS["low"]),
        ("accent5", COLOURS["critical"]),
        ("accent6", COLOURS["info"]),
        ("hlink", COLOURS["low"]),
        ("folHlink", COLOURS["info"]),
    ]
    font = '<a:latin typeface="Arial"/><a:ea typeface=""/><a:cs typeface=""/>'
    theme = (
        f'{HEAD}<a:theme {NS.split(" xmlns:r")[0]} name="PentOX"><a:themeElements><a:clrScheme name="PentOX">'
        + "".join(f'<a:{k}><a:srgbClr val="{v}"/></a:{k}>' for k, v in colours)
        + f'</a:clrScheme><a:fontScheme name="PentOX"><a:majorFont>{font}</a:majorFont><a:minorFont>{font}</a:minorFont>'
        f'</a:fontScheme><a:fmtScheme name="PentOX"><a:fillStyleLst>{fills}</a:fillStyleLst><a:lnStyleLst>{line}</a:lnStyleLst>'
        f"<a:effectStyleLst>{effect}</a:effectStyleLst><a:bgFillStyleLst>{fills}</a:bgFillStyleLst></a:fmtScheme>"
        "</a:themeElements></a:theme>"
    )
    holder = (
        '<p:sp><p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr>'
        f'<p:ph type="title"/></p:nvPr></p:nvSpPr><p:spPr><a:xfrm><a:off x="{round(1.5 * CM)}" y="{CM}"/>'
        f'<a:ext cx="{round(30.8 * CM)}" cy="{round(1.8 * CM)}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
        '</p:spPr><p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:rPr lang="en-GB"/><a:t>Title</a:t></a:r></a:p></p:txBody></p:sp>'
    )
    tree = f"<p:spTree>{TREE}{holder}</p:spTree>"
    level = '<a:lvl1pPr><a:defRPr sz="{}"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/></a:defRPr></a:lvl1pPr>'
    master = (
        f'{HEAD}<p:sldMaster {NS}><p:cSld><p:bg><p:bgPr><a:solidFill><a:schemeClr val="bg1"/></a:solidFill><a:effectLst/>'
        f'</p:bgPr></p:bg>{tree}</p:cSld><p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" '
        'accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" '
        'folHlink="folHlink"/><p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst><p:txStyles>'
        f"<p:titleStyle>{level.format(2800)}</p:titleStyle><p:bodyStyle>{level.format(1800)}</p:bodyStyle>"
        f"<p:otherStyle>{level.format(1800)}</p:otherStyle></p:txStyles></p:sldMaster>"
    )
    layout = (
        f'{HEAD}<p:sldLayout {NS} type="titleOnly"><p:cSld name="Title only">{tree}</p:cSld>'
        "<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sldLayout>"
    )
    count = range(1, len(pages) + 1)
    show = (
        f'{HEAD}<p:presentation {NS}><p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst><p:sldIdLst>'
        + "".join(f'<p:sldId id="{255 + i}" r:id="rId{i + 1}"/>' for i in count)
        + f'</p:sldIdLst><p:sldSz cx="{W}" cy="{H}"/><p:notesSz cx="{H}" cy="{W}"/></p:presentation>'
    )
    kind = "application/vnd.openxmlformats-officedocument.presentationml"
    types = [
        ("/ppt/presentation.xml", kind + ".presentation.main+xml"),
        ("/ppt/slideMasters/slideMaster1.xml", kind + ".slideMaster+xml"),
        ("/ppt/slideLayouts/slideLayout1.xml", kind + ".slideLayout+xml"),
        ("/ppt/theme/theme1.xml", "application/vnd.openxmlformats-officedocument.theme+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        *((f"/ppt/slides/slide{i}.xml", kind + ".slide+xml") for i in count),
    ]
    content = (
        f'{HEAD}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="{a}" ContentType="{b}"/>' for a, b in types)
        + "</Types>"
    )
    core = (
        f'{HEAD}<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{escape("Results: " + clean(facts.client))}</dc:title></cp:coreProperties>'
    )
    files = {
        "[Content_Types].xml": content,
        "_rels/.rels": relations(
            [
                ("officeDocument", "ppt/presentation.xml"),
                (
                    "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties",
                    "docProps/core.xml",
                ),
            ]
        ),
        "docProps/core.xml": core,
        "ppt/presentation.xml": show,
        "ppt/_rels/presentation.xml.rels": relations(
            [("slideMaster", "slideMasters/slideMaster1.xml")]
            + [("slide", f"slides/slide{i}.xml") for i in count]
            + [("theme", "theme/theme1.xml")]
        ),
        "ppt/theme/theme1.xml": theme,
        "ppt/slideMasters/slideMaster1.xml": master,
        "ppt/slideMasters/_rels/slideMaster1.xml.rels": relations(
            [("slideLayout", "../slideLayouts/slideLayout1.xml"), ("theme", "../theme/theme1.xml")]
        ),
        "ppt/slideLayouts/slideLayout1.xml": layout,
        "ppt/slideLayouts/_rels/slideLayout1.xml.rels": relations(
            [("slideMaster", "../slideMasters/slideMaster1.xml")]
        ),
    }
    for i, page in zip(count, pages):
        files[f"ppt/slides/slide{i}.xml"] = page.xml()
        files[f"ppt/slides/_rels/slide{i}.xml.rels"] = relations([("slideLayout", "../slideLayouts/slideLayout1.xml")])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
