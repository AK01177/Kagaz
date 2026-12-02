"""Build the ~105 page Meridian policy manual PDF.

Run:  python generate_policy.py <output_dir>
The layout (line spacing) is tuned automatically so the page count lands in 100-110.
"""
import random
import sys
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import (BaseDocTemplate, Frame, PageBreak, PageTemplate,
                                Paragraph, Spacer, Table, TableStyle)
from reportlab.platypus.tableofcontents import TableOfContents

import policy_content as pc

TARGET_MIN, TARGET_MAX = 100, 110

# ---- Reference data (annexes) -------------------------------------------------

NAMED_VENDORS = [
    ("Apex Office Supplies LLC", "Office supplies", 10000, "ACTIVE"),
    ("BlueRiver Logistics Inc.", "Freight and logistics", 50000, "ACTIVE"),
    ("Summit IT Solutions Inc.", "IT services", 25000, "ACTIVE"),
    ("Greenfield Catering Co.", "Catering", 5000, "ACTIVE"),
    ("Berliner Praezisionswerkzeuge GmbH", "Industrial tooling", 20000, "ACTIVE"),
    ("Northbridge Facility Services Ltd", "Facilities services", 15000, "ACTIVE"),
    ("Crestline Printing Works", "Printing", 5000, "SUSPENDED"),
    ("Harbor Point Couriers", "Courier services", 3000, "BLOCKED"),
]
_A = ["Alder", "Beacon", "Cobalt", "Dunmore", "Evergreen", "Falcon", "Granite", "Horizon", "Ironwood",
      "Juniper", "Keystone", "Lakeshore", "Meadow", "Nimbus", "Orchard", "Pinnacle", "Quarry", "Redwood",
      "Silverline", "Tidewater", "Union", "Vanguard", "Westfield", "Yellowstone", "Zenith"]
_B = ["Industrial", "Systems", "Services", "Logistics", "Supplies", "Consulting", "Solutions", "Labs",
      "Partners", "Technologies", "Maintenance", "Packaging", "Staffing", "Media", "Security"]
_S = ["LLC", "Inc.", "Ltd", "Corp.", "Co."]
_C = ["Office supplies", "IT services", "Facilities services", "Freight and logistics", "Professional services",
      "Marketing services", "Packaging", "Training", "Security services", "Equipment maintenance", "Printing"]
CITIES = [
    ("New York, NY", True), ("San Francisco, CA", True), ("Boston, MA", True), ("Washington, DC", True),
    ("Chicago, IL", False), ("Los Angeles, CA", True), ("Seattle, WA", True), ("Austin, TX", False),
    ("Denver, CO", False), ("Atlanta, GA", False), ("Miami, FL", True), ("Dallas, TX", False),
    ("Houston, TX", False), ("Phoenix, AZ", False), ("Philadelphia, PA", False), ("San Diego, CA", True),
    ("Portland, OR", False), ("Minneapolis, MN", False), ("Detroit, MI", False), ("Nashville, TN", False),
    ("Charlotte, NC", False), ("Salt Lake City, UT", False), ("Kansas City, MO", False), ("Pittsburgh, PA", False),
    ("Toronto, Canada", True), ("London, UK", True), ("Frankfurt, Germany", True), ("Paris, France", True),
    ("Singapore", True), ("Tokyo, Japan", True), ("Mumbai, India", False), ("Sydney, Australia", True),
    ("Dublin, Ireland", True), ("Amsterdam, Netherlands", True), ("Zurich, Switzerland", True),
    ("Dubai, UAE", True), ("Sao Paulo, Brazil", False), ("Mexico City, Mexico", False),
    ("Hong Kong", True), ("Seoul, South Korea", True),
]
GL = [
    ("5010", "Office supplies"), ("5020", "Printing and stationery"), ("5030", "Postage and courier"),
    ("5110", "Software subscriptions"), ("5120", "Cloud hosting"), ("5130", "IT hardware (expensed)"),
    ("5210", "Professional fees"), ("5220", "Legal fees"), ("5230", "Audit fees"), ("5310", "Rent"),
    ("5320", "Utilities"), ("5330", "Facilities maintenance"), ("5410", "Airfare"), ("5420", "Lodging"),
    ("5430", "Meals while travelling"), ("5440", "Ground transport"), ("5450", "Client entertainment"),
    ("5510", "Marketing and advertising"), ("5520", "Events and sponsorship"), ("5610", "Training and tuition"),
    ("5620", "Professional memberships"), ("5710", "Insurance"), ("5810", "Telecommunications"),
    ("5910", "Freight and logistics"), ("1510", "Fixed assets: equipment"), ("1520", "Fixed assets: software"),
]
DEPTS = ["Finance", "Human Resources", "Information Technology", "Operations", "Sales", "Marketing",
         "Legal", "Procurement", "Facilities", "Customer Support", "Research", "Logistics"]


def vendor_rows():
    rnd = random.Random(42)
    rows, seen = [], {v[0] for v in NAMED_VENDORS}
    for name, cat, ceil, st in NAMED_VENDORS:
        rows.append((name, cat, ceil, st))
    while len(rows) < 190:
        n = f"{rnd.choice(_A)} {rnd.choice(_B)} {rnd.choice(_S)}"
        if n in seen:
            continue
        seen.add(n)
        st = "ACTIVE" if rnd.random() > 0.05 else "SUSPENDED"
        rows.append((n, rnd.choice(_C), rnd.choice([2000, 5000, 10000, 25000, 50000]), st))
    return rows


# ---- Layout -------------------------------------------------------------------

def make_styles(leading, size):
    base = dict(fontName="Helvetica", fontSize=size, leading=leading, alignment=TA_LEFT, textColor=colors.black)
    return {
        "body": ParagraphStyle("body", spaceAfter=leading * 0.55, **base),
        "intro": ParagraphStyle("intro", **{**base, "fontName": "Helvetica-Oblique"}, spaceAfter=leading * 0.9),
        "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=size + 6, leading=(size + 6) * 1.3,
                             spaceAfter=10, textColor=colors.HexColor("#12355b")),
        "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=size + 2, leading=(size + 2) * 1.3,
                             spaceBefore=8, spaceAfter=6),
        "small": ParagraphStyle("small", fontName="Helvetica", fontSize=size - 2, leading=leading * 0.85),
        "cover": ParagraphStyle("cover", fontName="Helvetica-Bold", fontSize=26, leading=34, spaceAfter=14),
        "toc": ParagraphStyle("toc", fontName="Helvetica", fontSize=size, leading=leading),
    }


class Doc(BaseDocTemplate):
    def __init__(self, path, **kw):
        super().__init__(path, pagesize=letter, leftMargin=1.15 * inch, rightMargin=1.15 * inch,
                         topMargin=1.1 * inch, bottomMargin=1.0 * inch, title=pc.TITLE,
                         author=pc.COMPANY, **kw)
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="f")
        self.addPageTemplates([PageTemplate(id="p", frames=[frame], onPage=self._decorate)])

    def _decorate(self, canv, doc):
        canv.saveState()
        canv.setFont("Helvetica", 9)
        canv.setFillColor(colors.HexColor("#555555"))
        canv.drawString(self.leftMargin, letter[1] - 0.7 * inch, f"{pc.COMPANY} | {pc.TITLE}")
        canv.drawRightString(letter[0] - self.rightMargin, letter[1] - 0.7 * inch, f"Version {pc.VERSION}")
        canv.drawCentredString(letter[0] / 2, 0.6 * inch, f"Page {doc.page}")
        canv.restoreState()

    def afterFlowable(self, f):
        if isinstance(f, Paragraph) and f.style.name == "h1":
            self.notify("TOCEntry", (0, f.getPlainText(), self.page))


def table(data, widths, size, header=True):
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [("FONTNAME", (0, 0), (-1, -1), "Helvetica"), ("FONTSIZE", (0, 0), (-1, -1), size - 2),
          ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]
    if header:
        st += [("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6edf5"))]
    t.setStyle(TableStyle(st))
    return t


def story(leading, size):
    S = make_styles(leading, size)
    out = []
    # Cover
    out += [Spacer(1, 2.2 * inch), Paragraph(pc.COMPANY, S["h2"]), Paragraph(pc.TITLE, S["cover"]),
            Paragraph(f"Version {pc.VERSION} | Effective {pc.EFFECTIVE}", S["body"]),
            Spacer(1, 0.6 * inch),
            Paragraph("Owner: Director of Finance. Applies to all Meridian entities, employees, contractors and "
                      "external submitters. This is a fictional policy manual prepared to test a document "
                      "compliance pipeline.", S["body"]), PageBreak()]
    # TOC
    toc = TableOfContents()
    toc.levelStyles = [S["toc"]]
    out += [Paragraph("Contents", S["h1"]), toc, PageBreak()]
    # Preface
    out += [Paragraph("Preface and How to Read This Manual", S["h1"]),
            Paragraph("This manual is organised in numbered sections. Each rule has a number made of the section "
                      "number and the rule number, for example 3.6. When a finding cites a rule, it cites that "
                      "number and quotes the rule. Annexes at the end hold reference tables.", S["body"]),
            Paragraph("Outcome vocabulary used in this manual: PASS means the document meets every applicable "
                      "rule. FLAG means the document is valid but needs a higher approval or clarification. FAIL "
                      "means the document breaks a rule and must be declined. MISSING INFORMATION means a "
                      "Mandatory Field is absent. NEEDS HUMAN REVIEW means the system is not certain enough to "
                      "decide, or no policy applies.", S["body"]),
            Paragraph("Summary of the most used limits: Reviewer limit $5,000.00 (3.6); PO required above "
                      "$2,500.00 (2.4); tax ID above $5,000.00 (2.5); unapproved supplier maximum $1,000.00 (7.2); "
                      "stale invoice after 90 days (5.3); expired after 180 days (5.4); confidence threshold 0.70 "
                      "(12.2); receipts from $25.00 (11.1).", S["body"]), PageBreak()]
    # Chapters
    for num, title, intro, clauses in pc.CHAPTERS:
        out.append(Paragraph(f"Section {num}. {title}", S["h1"]))
        out.append(Paragraph(intro, S["intro"]))
        for i, c in enumerate(clauses, 1):
            out.append(Paragraph(f"{num}.{i} {c}", S["body"]))
        out.append(PageBreak())
    # Worked examples
    out.append(Paragraph(f"Section {len(pc.CHAPTERS) + 1}. Worked Examples", S["h1"]))
    out.append(Paragraph("The examples below show how the rules combine. They are illustrations and do not "
                         "replace the rules.", S["intro"]))
    n = len(pc.CHAPTERS) + 1
    for i, (t, body) in enumerate(pc.EXAMPLES, 1):
        out.append(Paragraph(f"{n}.{i} Example: {t}. {body}", S["body"]))
    out.append(PageBreak())
    # FAQ
    n2 = n + 1
    out.append(Paragraph(f"Section {n2}. Frequently Asked Questions", S["h1"]))
    for i, (q, a) in enumerate(pc.FAQ, 1):
        out.append(Paragraph(f"{n2}.{i} Question: {q} Answer: {a}", S["body"]))
    out.append(PageBreak())
    # Annex A vendors
    W = Doc.__dict__  # noqa
    cw = [0.4 * inch, 2.35 * inch, 1.35 * inch, 0.8 * inch, 0.8 * inch]
    out.append(Paragraph("Annex A. Approved Vendor List", S["h1"]))
    out.append(Paragraph("Status ACTIVE means the supplier may be paid within the ceiling and category shown. "
                         "SUSPENDED and BLOCKED suppliers must not be paid. A supplier not listed is not "
                         "approved. The ceiling is the maximum per invoice in USD.", S["intro"]))
    rows = [["ID", "Supplier legal name", "Approved category", "Ceiling", "Status"]]
    for i, (nm, cat, ceil, st) in enumerate(vendor_rows(), 1):
        rows.append([f"V-{i:04d}", Paragraph(nm, S["small"]), Paragraph(cat, S["small"]), f"${ceil:,}", st])
    out += [table(rows, cw, size), PageBreak()]
    # Annex B cost centres
    out.append(Paragraph("Annex B. Cost Centre Register", S["h1"]))
    rows = [["Code", "Department", "Site", "Budget holder tier"]]
    rnd = random.Random(7)
    sites = ["Head Office", "Plant 1", "Plant 2", "Regional Office East", "Regional Office West", "Remote"]
    k = 1000
    for d in DEPTS:
        for s in sites:
            k += 10
            rows.append([f"CC-{k}", d, s, f"Tier {rnd.choice([1, 2, 2, 3])}"])
    out += [table(rows, [1.0 * inch, 2.1 * inch, 1.9 * inch, 1.2 * inch], size), PageBreak()]
    # Annex C per diem
    out.append(Paragraph("Annex C. City Rates and High-Cost Cities", S["h1"]))
    out.append(Paragraph("Cities marked high-cost have a hotel limit of $450.00 per night. All others are "
                         "limited to $300.00 per night (Section 10.4).", S["intro"]))
    rows = [["City", "Class", "Hotel limit", "Breakfast", "Lunch", "Dinner"]]
    for c, hi in CITIES:
        rows.append([c, "High-cost" if hi else "Standard", "$450.00" if hi else "$300.00", "$20.00", "$30.00", "$60.00"])
    out += [table(rows, [1.9 * inch, 0.9 * inch, 0.9 * inch, 0.8 * inch, 0.7 * inch, 0.7 * inch], size), PageBreak()]
    # Annex D GL
    out.append(Paragraph("Annex D. General Ledger Account Codes", S["h1"]))
    rows = [["GL code", "Account", "Receipt required", "Typical approver tier"]]
    for code, name in GL:
        rows.append([code, name, "Yes (from $25.00)", "Tier 1-2"])
    out += [table(rows, [0.9 * inch, 2.6 * inch, 1.5 * inch, 1.3 * inch], size), PageBreak()]
    # Annex E approval matrix
    out.append(Paragraph("Annex E. Approval Matrix", S["h1"]))
    rows = [["Tier", "Total Amount (USD)", "Approver", "Extra requirements"],
            ["1", "Up to $1,000.00", "Department Manager", "None beyond Section 2"],
            ["2", "$1,000.01 to $5,000.00", "Finance Manager", "PO above $2,500.00"],
            ["3", "$5,000.01 to $25,000.00", "Director of Finance", "PO, tax ID, three-way match"],
            ["4", "$25,000.01 to $100,000.00", "CFO", "Contract or SOW and PO on file"],
            ["5", "Above $100,000.00", "CEO and Board Audit Committee", "Contract, PO, Treasury notice"],
            ["Out of portal", "Above $250,000.00", "Treasury", "Not processed by the portal"]]
    out += [table(rows, [0.9 * inch, 1.7 * inch, 1.7 * inch, 2.0 * inch], size), Spacer(1, 18)]
    out.append(Paragraph("Outcome guide: PASS = compliant and within the Reviewer limit. FLAG = valid but "
                         "needs a higher approver or clarification. FAIL = breaks a rule. MISSING INFORMATION = "
                         "a Mandatory Field is absent. NEEDS HUMAN REVIEW = confidence below 0.70 or no policy "
                         "applies.", S["body"]))
    out.append(PageBreak())
    # Annex F glossary
    gl = [("Approver", "Holder of the authority needed for an amount."), ("Confidence", "Certainty score of an extracted value, 0.00 to 1.00."),
          ("Credit note", "Supplier document reducing an amount owed."), ("Cost centre", "Unit to which costs are charged."),
          ("Fixed asset", "Item of $2,500.00 or more with a life of over one year."), ("Mandatory Field", "A field listed in Section 2.3 to 2.5."),
          ("PO", "Purchase order, format PO-YYYY-NNNN."), ("Reviewer", "Finance Operations employee who checks a document."),
          ("Stale invoice", "Invoice older than 90 days."), ("Expired invoice", "Invoice older than 180 days."),
          ("Structuring", "Splitting a purchase to avoid a limit."), ("Submitter", "Person who uploads a document."),
          ("Tier", "Approval level determined by Total Amount."), ("Total Amount", "Final amount payable including tax.")]
    out.append(Paragraph("Annex F. Glossary", S["h1"]))
    rows = [["Term", "Meaning"]] + [[a, Paragraph(b, S["small"])] for a, b in gl]
    out += [table(rows, [1.7 * inch, 4.6 * inch], size), PageBreak()]
    # Annex G revision history
    out.append(Paragraph("Annex G. Revision History", S["h1"]))
    rows = [["Version", "Date", "Change"],
            ["4.2", "1 Jan 2026", "Added Section 12 confidence rules, hidden-instruction rule and 180-day expiry."],
            ["4.1", "1 Jan 2025", "Raised Reviewer limit from $2,500.00 to $5,000.00."],
            ["4.0", "1 Jan 2024", "Merged finance, procurement and HR document rules."],
            ["3.2", "1 Jul 2022", "Added foreign-currency rule."],
            ["3.0", "1 Jan 2021", "First portal-based edition."]]
    out += [table(rows, [0.9 * inch, 1.1 * inch, 4.3 * inch], size), PageBreak()]
    # Annex H forms
    out.append(Paragraph("Annex H. Form Templates", S["h1"]))
    for fid, fname, fields in [
        ("R-3", "Handwritten Receipt Certification", "Employee name; vendor; date; amount; items; signature; manager signature."),
        ("V-1", "One-Time Vendor Form", "Supplier legal name; address; tax ID; reason; amount; Finance Manager signature."),
        ("LR-1", "Lost Receipt Affidavit", "Employee name; date; vendor; amount; reason lost; declaration; signature."),
        ("EX-1", "Exception Request", "Document reference; rule; reason; amount; approver; date."),
    ]:
        out.append(Paragraph(f"Form {fid}: {fname}. Required content: {fields}", S["body"]))
    return out


def build(path, leading, size):
    doc = Doc(str(path))
    doc.multiBuild(story(leading, size))
    from pypdf import PdfReader
    return len(PdfReader(str(path)).pages)


def main(out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "Meridian_Policy_Manual_v4.2.pdf"
    size = 12
    lo, hi = 14.0, 40.0
    best = None
    for _ in range(10):
        mid = round((lo + hi) / 2, 2)
        pages = build(path, mid, size)
        print(f"leading={mid} pages={pages}")
        if TARGET_MIN <= pages <= TARGET_MAX:
            best = pages
            break
        if pages < TARGET_MIN:
            lo = mid
        else:
            hi = mid
    print("final pages:", best)
    return 0 if best else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
