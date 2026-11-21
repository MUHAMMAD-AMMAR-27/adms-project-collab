"""Gazette crawlers: download a board's official result-gazette PDF and turn
every line into a StudentResult. Each board lays its gazette out differently,
so each gets its own small parser."""
import re
from pathlib import Path
from typing import Iterator

import pdfplumber

from bise.models import StudentResult

YEAR, EXAM = 2026, "SSC Annual"
PAGE_RANGE: tuple[int, int] | None = None   # set by crawl.py --pages for quick tests


def _pages(pdf_path: Path) -> Iterator[str]:
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for page in pages:
            yield page.extract_text() or ""
            page.flush_cache()          # keep memory flat on 2000+ page PDFs


# ---------------------------------------------------------------- Rawalpindi
# "**107576*OPF GIRLS SECONDARY SCHOOL ..."      -> institution header
# "128173 KISAA FATIMA PASS 1014 A+"               -> passed
# "158137 ASWAH BASHIR CSC-II PHY-II PST"          -> compartment / other status
RWP_INST = re.compile(r"^\*\*(\d+)\*(.+)$")
# A student entry starts with a 6-digit roll number followed by a name. One printed
# line can hold two entries (two columns), sometimes glued: "PHY-II141808 FATIMA".
RWP_START = re.compile(r"(\d{6})(?= [A-Z])")
RWP_PASS = re.compile(r"^(.*?) PASS (\d{3,4}) (A\+|[A-F])$")
# status part = failed-paper codes like "PHY-II", "BIO-P", "GMC-I" plus flags like PST/ABSENT
RWP_CODE = re.compile(r"^(?:[A-Z]{1,5}-(?:I{1,2}|P)?|I{1,2}|PST|ABSENT|ABS|UFM|R\.?L\.?|FAIL|WITHHELD)$")


def _rwp_entry(roll: str, rest: str, institution: str) -> StudentResult | None:
    base = dict(institution=institution, total_marks=1200)
    if m := RWP_PASS.match(rest):
        return StudentResult("RWP", YEAR, EXAM, roll, name=m.group(1), obtained_marks=int(m.group(2)),
                             grade=m.group(3), status="PASS", **base)
    tokens = rest.split()
    for i, tok in enumerate(tokens):
        if RWP_CODE.match(tok) and i > 0 and all(RWP_CODE.match(t) for t in tokens[i:]):
            return StudentResult("RWP", YEAR, EXAM, roll, name=" ".join(tokens[:i]),
                                 status=" ".join(tokens[i:]), **base)
    return None   # not a student line (e.g. statistics page)


def parse_rwp(pdf_path: Path) -> Iterator[StudentResult]:
    institution = ""
    for text in _pages(pdf_path):
        if "RESULT GAZETTE OF SECONDARY SCHOOL" not in text:
            continue                                 # cover / statistics pages
        for line in text.splitlines():
            line = line.strip()
            if m := RWP_INST.match(line):
                institution = m.group(2).strip()
                continue
            starts = list(RWP_START.finditer(line))
            for k, m in enumerate(starts):
                end = starts[k + 1].start() if k + 1 < len(starts) else len(line)
                if r := _rwp_entry(m.group(1), line[m.end():end].strip(), institution):
                    yield r


# ---------------------------------------------------------------- Hyderabad
# "GAZZETTE FOR SSC-II ANNUAL EXAMINATION 2026 GROUP: SCIENCE PAGE : 1 of 148"
# "Institute: 0001. GOVT (B) NAVAL RAI HIRANAND HIGH SCHOOL HYD"
# "100001 889 (A1) pass 100002 794 (A) pass 105017 627 fail ..."
HYD_GROUP = re.compile(r"GROUP:\s*([A-Z ]+?)\s+PAGE", re.I)
HYD_INST = re.compile(r"^Institute:\s*\d+\.\s*(.+)$")
HYD_ROW = re.compile(r"(\d{6}) (\d{1,4}) (?:\((A1|[A-F])\) )?(pass|fail|absent|withheld)", re.I)


def parse_hyd(pdf_path: Path) -> Iterator[StudentResult]:
    group = institution = ""
    for text in _pages(pdf_path):
        if m := HYD_GROUP.search(text):
            group = m.group(1).strip().title()
        for line in text.splitlines():
            if m := HYD_INST.match(line.strip()):
                institution = m.group(1).strip()
                continue
            for m in HYD_ROW.finditer(line):
                yield StudentResult("HYD", YEAR, EXAM, m.group(1), group=group,
                                    institution=institution,
                                    obtained_marks=int(m.group(2)), grade=m.group(3) or "",
                                    status=m.group(4).upper())


# ---------------------------------------------------------------- Gujranwala
# Two columns per page. Inside a column each student is:
#     PI: PHY,CH            <- optional, failed Part-I (9th) papers, line ABOVE
#     412454 ABDULLAH NASEER
#     637 | PII:ENG,MTH     <- marks, or failed Part-II (10th) papers, line BELOW
# School headers ("111218-CRESCENT PUBLIC HIGH SCHOOL ...") span both columns.
GRW_STUDENT = re.compile(r"^(\d{6}) ([A-Z][A-Z .'-]*)$")
GRW_INST = re.compile(r"^\d{5,6}-([A-Z].+)$")


def _lines(page):
    return [(ln["top"], ln["text"].strip()) for ln in page.extract_text_lines()]


def parse_grw(pdf_path: Path) -> Iterator[StudentResult]:
    institution = ""
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for page in pages:
            words = page.extract_words()
            heads = [w for w in words if w["text"].startswith("Roll-No")]
            if len(heads) < 2:
                page.flush_cache()
                continue                                  # not a result page
            mid = heads[1]["x0"] - 2
            inst_lines = [(t, GRW_INST.match(s).group(1)) for t, s in _lines(page) if GRW_INST.match(s)]

            def inst_at(top):
                above = [name for t, name in inst_lines if t <= top]
                return above[-1] if above else institution

            for box in ((0, 0, mid, page.height), (mid, 0, page.width, page.height)):
                lines = _lines(page.crop(box))
                for i, (top, text) in enumerate(lines):
                    m = GRW_STUDENT.match(text)
                    if not m:
                        continue
                    prev = lines[i - 1][1] if i > 0 else ""
                    nxt = lines[i + 1][1] if i + 1 < len(lines) else ""
                    part1 = prev if prev.startswith("PI:") else ""
                    r = StudentResult("GRW", YEAR, EXAM, m.group(1), name=m.group(2).strip(),
                                      institution=inst_at(top), total_marks=1200)
                    if nxt.isdigit():
                        r.obtained_marks = int(nxt)
                        r.status = f"COMPARTMENT {part1}" if part1 else "PASS"
                    else:
                        r.status = " ".join(x for x in (part1, nxt) if x) or "UNKNOWN"
                    yield r
            if inst_lines:
                institution = inst_lines[-1][1]
            page.flush_cache()


# ---------------------------------------------------------------- Sukkur
# Only roll ("seat") numbers, grouped under a grade heading:
#   "District: SUKKUR Group: SCIENCE Page No: 1"
#   "GRADE A-1" / "GRADE B" / ... / "Failure Candidates"
#   "230026 230066 230177 ..."
SKR_HEAD = re.compile(r"District:\s*(\w[\w ]*?)\s+Group:\s*(\w+)")
SKR_GRADE = re.compile(r"^GRADE\s+([A-Z](?:-1)?)$")
SKR_ROLLS = re.compile(r"^(?:\d{6}\s*)+$")


def parse_skr(pdf_path: Path) -> Iterator[StudentResult]:
    district = group = grade = ""
    status = "PASS"
    for text in _pages(pdf_path):
        if m := SKR_HEAD.search(text):
            district, group = m.group(1).title(), m.group(2).title()
        for line in text.splitlines():
            line = line.strip()
            if m := SKR_GRADE.match(line):
                grade, status = m.group(1), "PASS"
            elif line.lower().startswith("failure"):
                grade, status = "", "FAIL"
            elif SKR_ROLLS.match(line):
                for roll in line.split():
                    yield StudentResult("SKR", YEAR, EXAM, roll, group=group,
                                        institution=f"District {district}",
                                        grade=grade, status=status)


# ---------------------------------------------------------------- Lahore
# BISE Lahore official SSC Annual result gazette.
# Standard PBCC Punjab format:
#   Institution header: "**[CODE]*[SCHOOL NAME]" or "[CODE]-[SCHOOL NAME]"
#   Student line: "[ROLL_NO] [NAME] PASS [MARKS] [GRADE]" or "[ROLL_NO] [NAME] [PAPERS/STATUS]"
LHR_INST = re.compile(r"^(?:\*\*(\d+)\*|(\d{5,6})\s*-\s*)(.+)$")
LHR_START = re.compile(r"(\d{6})(?=\s*[A-Z])")
LHR_PASS = re.compile(r"^(.*?) PASS (\d{3,4})(?:\s+(A\+|[A-F]))?$")
LHR_CODE = re.compile(r"^(?:[A-Z]{1,5}-(?:I{1,2}|P)?|I{1,2}|PST|ABSENT|ABS|UFM|R\.?L\.?|FAIL|WITHHELD|COMPARTMENT|CANCELLED|DISQUALIFIED|DEFECTIVE|FEE)$")
LHR_LINE = re.compile(r"^(\d{6})\s*([A-Za-z\s\.\'\-]+?)\s+(\d{2}/\d{2}/\d{2})\s*(.*)$")


def _lhr_entry(roll: str, rest: str, institution: str) -> StudentResult | None:
    base = dict(institution=institution, total_marks=1200)
    if m := LHR_PASS.match(rest):
        return StudentResult("LHR", YEAR, EXAM, roll, name=m.group(1).strip(),
                             obtained_marks=int(m.group(2)), grade=m.group(3) or "",
                             status="PASS", **base)
    tokens = rest.split()
    for i, tok in enumerate(tokens):
        if LHR_CODE.match(tok) and i > 0 and all(LHR_CODE.match(t) for t in tokens[i:]):
            return StudentResult("LHR", YEAR, EXAM, roll, name=" ".join(tokens[:i]),
                                 status=" ".join(tokens[i:]), **base)
    return None


def parse_lhr(pdf_path: Path) -> Iterator[StudentResult]:
    institution = ""
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for p in pages:
            text_preview = p.extract_text() or ""
            if "ROLL NO" not in text_preview and not any(re.search(r"\b1\d{5}\b", ln) for ln in text_preview.splitlines()[:5]):
                p.flush_cache()
                continue
            w, h = p.width, p.height
            cols = [
                (0, 30, w / 3, h),
                (w / 3, 30, 2 * w / 3, h),
                (2 * w / 3, 30, w, h)
            ]
            for box in cols:
                crop = p.crop(box)
                txt = crop.extract_text() or ""
                for line in txt.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if m_inst := LHR_INST.match(line):
                        institution = (m_inst.group(3) or "").strip()
                        continue
                    if m := LHR_LINE.match(line):
                        roll = m.group(1)
                        name = m.group(2).strip()
                        rest = m.group(4).strip()
                        parts = rest.split()
                        obtained, grade, status = None, "", "UNKNOWN"
                        if "PASS" in parts:
                            idx = parts.index("PASS")
                            if idx + 1 < len(parts) and parts[idx + 1].isdigit():
                                obtained = int(parts[idx + 1])
                                grade = parts[idx + 2] if idx + 2 < len(parts) and len(parts[idx + 2]) <= 2 else ""
                                status = "PASS"
                        elif parts and parts[0].isdigit():
                            obtained = int(parts[0])
                            grade = parts[1] if len(parts) > 1 and len(parts[1]) <= 2 else ""
                            status = "PASS"
                        else:
                            status = rest or "UNKNOWN"
                        yield StudentResult("LHR", YEAR, EXAM, roll, name=name,
                                            institution=institution, total_marks=1200,
                                            obtained_marks=obtained, grade=grade, status=status)
            p.flush_cache()


# ---------------------------------------------------------------- Bannu
BNU_INST = re.compile(r"^([A-Z0-9\.\,\s\-\(\)\'\"]+?)\s*\[\s*(\d+)\s*\]$")
BNU_STUDENT = re.compile(r"^(\d{6})\s+(.+?)\s+(\d{2}-\d{2}-\d{4})\s+[a-z0-9]?(\d{10,20})\s+(.*)$", re.I)
BNU_WATERMARK = re.compile(r"^[moc\.063elatew\s]+$", re.I)


def parse_bnu(pdf_path: Path) -> Iterator[StudentResult]:
    institution = ""
    for text in _pages(pdf_path):
        for line in text.splitlines():
            line = line.strip()
            if not line or BNU_WATERMARK.match(line):
                continue
            if m_inst := BNU_INST.match(line):
                institution = m_inst.group(1).strip()
                continue
            if m := BNU_STUDENT.match(line):
                roll = m.group(1)
                names = m.group(2).strip()
                rest = re.sub(r"^[a-z]+", "", m.group(5), flags=re.I).strip()
                tokens = rest.split()
                obtained, grade, status = None, "", "UNKNOWN"
                if tokens and tokens[0].isdigit():
                    obtained = int(tokens[0])
                    grade = tokens[1] if len(tokens) > 1 and len(tokens[1]) <= 2 else ""
                    status = "PASS"
                else:
                    status = rest or "FAIL"
                total = 1200 if roll.startswith("2") else 550
                yield StudentResult("BNU", YEAR, EXAM, roll, name=names,
                                    institution=institution, total_marks=total,
                                    obtained_marks=obtained, grade=grade, status=status)


# ---------------------------------------------------------------- Larkana
LRK_GROUP = re.compile(r"GROUP:\s*([A-Z ]+?)(?:\s+PAGE|\s*$)", re.I)
LRK_ROW = re.compile(
    r"(?:\b|[^\d])(2\d{5})\s+.*?(\d{1,4}|0)\s*(?:[\(\[]\s*([A-Za-z0-9\-\+]+)\s*[\)\]])?\s*(pass|fail|absent|rwh|withheld)?",
    re.I
)


def parse_lrk(pdf_path: Path) -> Iterator[StudentResult]:
    import pytesseract
    group = "Science"
    tess_cfg = "--tessdata-dir data/tessdata --psm 6"
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for page in pages:
            text = page.extract_text() or ""
            if "RESULT GAZZETTE" not in text and len(re.findall(r"\b2\d{5}\b", text)) < 5:
                try:
                    im = page.to_image(resolution=200).original
                    text = pytesseract.image_to_string(im, config=tess_cfg)
                except Exception:
                    page.flush_cache()
                    continue
            if m := LRK_GROUP.search(text):
                group = m.group(1).strip().title()
            for m in LRK_ROW.finditer(text):
                roll = m.group(1)
                marks = int(m.group(2)) if m.group(2).isdigit() else None
                grade = m.group(3) or ""
                status = (m.group(4) or ("PASS" if marks else "FAIL")).upper()
                yield StudentResult("LRK", YEAR, EXAM, roll, group=group,
                                    total_marks=1100, obtained_marks=marks,
                                    grade=grade, status=status)
            page.flush_cache()


# ---------------------------------------------------------------- Multan
# Two columns per page (left: 0..318, right: 318..width).
# Header is at top < 65.
# Student lines start with a 6-digit roll number:
#   "100006MUHAMMAD SULAIMAN 843" -> PASS 843 marks
#   "100001MARIA HASSAN PHY-A CH-A CH-B TILL SA-2028" -> Compartment / Failure subjects
#   "100084ALIA BATOOL ABSENT" -> ABSENT
# Multi-line failure lists continue on subsequent lines until the next roll number.
MTN_START = re.compile(r"^(\d{6})\s*(.*)$")
MTN_SUBJ_PAT = r"(?<!\w)(UR-[AB]|ENG-[AB]|ISL|HQURAN-[AB]|PS|MATHS-[AB]|G\.MATHS-[AB]|PHY-[AB]|PHY-PR|CH-[AB]|CH-PR|BIO-[AB]|BIO-PR|CSC-[AB]|CSC-PR|CIV-[AB]|ECO-[AB]|EDU-[AB]|ARB-[AB]|PER-[AB]|PST)(?!\w)"
MTN_SUBJ_SPLIT = re.compile(r"([A-Za-z])(" + r"UR-[AB]|ENG-[AB]|ISL|HQURAN-[AB]|PS|MATHS-[AB]|PHY-[AB]|PHY-PR|CH-[AB]|CH-PR|BIO-[AB]|BIO-PR|CSC-[AB]|CIV-[AB]" + r")")


def _mtn_grade(marks: int | None, total: int = 1200) -> str:
    if not marks or not total:
        return ""
    pct = (marks / total) * 100
    if pct >= 80:
        return "A+"
    if pct >= 70:
        return "A"
    if pct >= 60:
        return "B"
    if pct >= 50:
        return "C"
    if pct >= 40:
        return "D"
    if pct >= 33:
        return "E"
    return "F"


def parse_mtn(pdf_path: Path) -> Iterator[StudentResult]:
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for p in pages:
            text_preview = p.extract_text() or ""
            if "Multan" not in text_preview and "Result Gazette" not in text_preview and not any(re.search(r"\b1\d{5}\b", ln) for ln in text_preview.splitlines()[:5]):
                p.flush_cache()
                continue
            w, h = p.width, p.height
            cols = [
                (0, 65, 318, h),
                (318, 65, w, h)
            ]
            for box in cols:
                crop = p.crop(box)
                col_txt = crop.extract_text(x_tolerance=1.5) or ""
                merged = []
                for line in col_txt.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    m = MTN_START.match(line)
                    if m:
                        merged.append(line)
                    elif merged:
                        merged[-1] += " " + line
                for item in merged:
                    m = MTN_START.match(item)
                    if not m:
                        continue
                    roll = m.group(1)
                    rest = m.group(2).strip()
                    m_pass = re.search(r"^(.*?)\s+(\d{3,4})$", rest)
                    if m_pass:
                        name = m_pass.group(1).strip()
                        marks = int(m_pass.group(2))
                        yield StudentResult("MTN", YEAR, EXAM, roll, name=name,
                                            total_marks=1200, obtained_marks=marks,
                                            grade=_mtn_grade(marks), status="PASS")
                        continue
                    m_abs = re.search(r"^(.*?)\s+ABSENT$", rest)
                    if m_abs:
                        name = m_abs.group(1).strip()
                        yield StudentResult("MTN", YEAR, EXAM, roll, name=name,
                                            total_marks=1200, status="ABSENT")
                        continue
                    rest_split = MTN_SUBJ_SPLIT.sub(r"\1 \2", rest)
                    m_fail = re.search(r"^(.*?)\s+(" + MTN_SUBJ_PAT + r".*)$", rest_split)
                    if m_fail:
                        name = m_fail.group(1).strip()
                        status = m_fail.group(2).strip()
                        yield StudentResult("MTN", YEAR, EXAM, roll, name=name,
                                            total_marks=1200, status=status)
                        continue
                    m_other = re.search(r"^(.*?)\s+(RCD\b.*|RWH\b.*|CANCELLED\b.*|DISQUALIFIED\b.*|FAIL\b.*)$", rest_split)
                    if m_other:
                        name = m_other.group(1).strip()
                        status = m_other.group(2).strip()
                        yield StudentResult("MTN", YEAR, EXAM, roll, name=name,
                                            total_marks=1200, status=status)
                        continue
                    yield StudentResult("MTN", YEAR, EXAM, roll, name=rest,
                                        total_marks=1200, status="UNKNOWN")
            p.flush_cache()


# ---------------------------------------------------------------- Sargodha
# Public SSC 1st Annual 2026 gazette (no CAPTCHA / B-Form needed). Result pages
# are a 3-column "ROLL NO NAME RESULT" table. Institution headers use codes
# starting 1xx/3xx; student rolls start 5xx/6xx. RESULT is either total marks
# ("500001 HANIA AROOJ 833") or a compartment/failure list ending in
# "TILL 2ND A/2028" ("500002 SABA PHYII CHM MATI TILL 2ND A/2028").
SGD_START = re.compile(r"^(\d{6})\s+(.*)$")
SGD_PASS = re.compile(r"^(.*?)\s+(\d{3,4})$")
SGD_SUBJ = (r"UR|ENG|ISL|HQURAN|PS|MATHS?|MAT|PHY|CHM|BIO|CSC|CIV|ECO|EDU|ARB|"
            r"PER|PST|PKS|EGL|G\.?MATHS")
SGD_STATUS = re.compile(
    r"\b(?:" + SGD_SUBJ + r")[I]{0,2}\b|\b(?:TILL|FAIL|ABSENT|RWH|RCD|"
    r"CANCELLED|DISQUALIFIED|WITHHELD|DEFECTIVE|Fee)\b"
)
SGD_WATERMARK = re.compile(r"^[moc063elatew\.]$")   # vertical "moc.063elatew" watermark
SGD_ROLLS = re.compile(r"(?<!\d)(\d{5}[lI]\d|\d{6})(?!\d)")
SGD_GLUED_SUBJ = re.compile(r"(?<=\d)(?=(?:" + SGD_SUBJ + r")[I]{0,2}\b)")


def _sgd_entries(line: str) -> list[str]:
    """Split glued rows and strip the vertical watermark from a merged line."""
    rolls = list(SGD_ROLLS.finditer(line))
    parts = []
    for i, m in enumerate(rolls):
        end = rolls[i + 1].start() if i + 1 < len(rolls) else len(line)
        roll_txt = m.group(1).replace("l", "1").replace("I", "1")  # OCR'd digit
        seg = roll_txt + line[m.end():end]
        seg = re.sub(r"(?:^|\s)[a-z.]+(?=\d{3,4}\b)", " ", seg)  # "w1160" -> "1160"
        seg = SGD_GLUED_SUBJ.sub(" ", seg)                       # "0BIOII" -> "0 BIOII"
        seg = re.sub(r"\s+[mocwtaz.]+$", "", seg)                # trailing watermark
        seg = re.sub(r"\s+", " ", seg).strip()
        if seg:
            parts.append(seg)
    return parts


def _sgd_grade(marks: int, total: int = 1200) -> str:
    pct = (marks / total) * 100
    if pct >= 80:
        return "A+"
    if pct >= 70:
        return "A"
    if pct >= 60:
        return "B"
    if pct >= 50:
        return "C"
    if pct >= 40:
        return "D"
    if pct >= 33:
        return "E"
    return "F"


def parse_sgd(pdf_path: Path) -> Iterator[StudentResult]:
    institution = ""
    with pdfplumber.open(pdf_path) as pdf:
        pages = pdf.pages if PAGE_RANGE is None else pdf.pages[PAGE_RANGE[0]:PAGE_RANGE[1] + 1]
        for p in pages:
            preview = p.extract_text() or ""
            if "ROLL NO NAME RESULT" not in preview:
                p.flush_cache()
                continue
            words = p.extract_words()
            headers = sorted({round(w["x0"]) for w in words if w["text"].upper() == "ROLL"})
            if len(headers) < 3:
                p.flush_cache()
                continue
            top = max(w["bottom"] for w in words if w["text"].upper() == "ROLL")
            w, h = p.width, p.height
            bounds = [0] + [headers[i] - 3 for i in (1, 2)] + [w]
            for col in range(3):
                txt = p.crop((bounds[col], top, bounds[col + 1], h)).extract_text(
                    x_tolerance=1.2
                ) or ""
                merged: list[str] = []
                for line in txt.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if SGD_START.match(line):
                        merged.append(line)
                    elif merged and not SGD_WATERMARK.match(line):
                        merged[-1] += " " + line
                for item in merged:
                    for entry in _sgd_entries(item):
                        m = SGD_START.match(entry)
                        if not m:
                            continue
                        roll, rest = m.group(1), m.group(2).strip()
                        if roll[0] in "13":        # institution header, not a student
                            institution = rest
                            continue
                        sm = SGD_STATUS.search(rest)
                        mp = SGD_PASS.match(rest)
                        if mp and not sm and int(mp.group(2)) <= 1200:
                            marks = int(mp.group(2))
                            yield StudentResult("SGD", YEAR, EXAM, roll,
                                                name=mp.group(1).strip(),
                                                institution=institution,
                                                total_marks=1200, obtained_marks=marks,
                                                grade=_sgd_grade(marks), status="PASS")
                            continue
                        if not sm and (mw := re.match(r"^(.*?)\s+[036](\d{3,4})$", rest)) \
                                and int(mw.group(2)) <= 1200:
                            marks = int(mw.group(2))
                            yield StudentResult("SGD", YEAR, EXAM, roll,
                                                name=mw.group(1).strip(),
                                                institution=institution,
                                                total_marks=1200, obtained_marks=marks,
                                                grade=_sgd_grade(marks), status="PASS")
                            continue
                        if sm:
                            name = rest[:sm.start()].strip()
                            status = rest[sm.start():].strip()
                        else:
                            name, status = rest, "UNKNOWN"
                        name = re.sub(r"\s+\d{1,4}$", "", name)   # stray mark/watermark
                        yield StudentResult("SGD", YEAR, EXAM, roll, name=name,
                                            institution=institution, total_marks=1200,
                                            status=status)
            p.flush_cache()


PARSERS = {
    "RWP": parse_rwp, "HYD": parse_hyd, "GRW": parse_grw, "SKR": parse_skr,
    "LHR": parse_lhr, "BNU": parse_bnu, "LRK": parse_lrk, "MTN": parse_mtn,
    "SGD": parse_sgd,
}
