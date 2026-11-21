"""Roll-number lookup crawlers, one class per board.

Each class only answers two questions:
  fetch(roll) -> what the board's server sends back for that roll number
  parse(roll, response) -> a StudentResult, or None if there is no such student
Everything else (looping, delays, resume) lives in LookupCrawler.
"""
import json
import os
import random
import re
import time
from urllib.parse import urljoin

import requests

from bise.boards.lookup import LookupCrawler
from bise.captcha import CaptchaChallenge, CaptchaError, build_solver, solve_timeout
from bise.models import StudentResult, SubjectMark
from bise.ocr import solve_text_captcha

YEAR, EXAM = 2026, "SSC Annual"


def _int(v) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    v = str(v).strip()
    return int(v) if v.isdigit() else None


# ======================================================================= AJK
class AJKCrawler(LookupCrawler):
    """AJK Mirpur: the page calls a JSON endpoint, so we call it directly."""
    code = "AJK"
    URL = "https://sscresult.ajkbise.net/SSC-II/ajax_data.php"

    def fetch(self, roll_no):
        return self.http.post(self.URL, data={"rollno": roll_no}).text

    def parse(self, roll_no, body):
        d = {k: (v or "").strip() for k, v in json.loads(body)["Results"].items()}
        if not d.get("ROLL_NO"):
            return None
        subjects = []
        # Subject ids appear as S<id>_OBT; their names live in oddly-named keys.
        for key in d:
            if m := re.fullmatch(r"S(\w+?)_OBT", key):
                sid = m.group(1)
                name_key = {"3": "SUB3_NAME", "3P": "SUB23_NAME"}.get(sid, f"SUB2{sid}_NAME")
                if d.get(name_key):
                    subjects.append(SubjectMark(d[name_key], None, _int(d[key]),
                                                d.get(f"S{sid}_PASS", "")))
        return StudentResult(
            "AJK", YEAR, EXAM, roll_no, name=d["NAME"], father_name=d["FNAME"],
            group=d["GROUP_NAME"].title(), institution=d["INS_NAME"],
            total_marks=_int(d.get("TOTAL_MARKS")), obtained_marks=_int(d.get("TOTAL_OBT")),
            status=d.get("RESULT", ""), grade=d.get("SP_REMARKS", ""), subjects=subjects)


# ======================================================================= Quetta
class QTACrawler(LookupCrawler):
    """BBISE Quetta: ASP.NET Core form protected by an anti-forgery token
    (a hidden value we must read from the form page and send back)."""
    code = "QTA"
    FORM = "https://result.bbise.edu.pk/Results/SSC"
    POST = "https://result.bbise.edu.pk/Results/Search"

    def __init__(self):
        super().__init__()
        self._token = None

    def _get_token(self):
        page = self.soup(self.http.get(self.FORM).text)
        self._token = page.find("input", {"name": "__RequestVerificationToken"})["value"]

    def fetch(self, roll_no):
        if self._token is None:
            self._get_token()
        data = {"Qualification": "SSC", "RollNo": roll_no, "Year": str(YEAR),
                "Session": "1", "Part": "2", "__RequestVerificationToken": self._token}
        r = self.http.post(self.POST, data=data)
        if r.status_code == 400:            # token expired -> refresh once
            self._get_token()
            data["__RequestVerificationToken"] = self._token
            r = self.http.post(self.POST, data=data)
        return r.text

    def parse(self, roll_no, html):
        if "No result found" in html or "Result Card" not in html:
            return None
        s = self.soup(html)
        tables = s.find_all("table")
        info = {}
        for tr in tables[0].find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) == 2:
                info[cells[0]] = cells[1]
        subjects = []
        for tr in tables[1].find_all("tr"):
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if len(c) >= 12 and c[0].isdigit():
                theory_max, theory_tot = _int(c[2]), _int(c[6])
                prac_max, prac_tot = _int(c[7]), _int(c[11])
                total = (theory_max or 0) + (prac_max or 0)
                got = None if theory_tot is None else theory_tot + (prac_tot or 0)
                subjects.append(SubjectMark(c[1], total or None, got))
        text = s.get_text(" | ", strip=True)

        def after(label):
            m = re.search(rf"{label} \| ([^|]+)", text)
            return m.group(1).strip() if m else ""

        obtained, maximum = _int(after("Total Marks Obtained")), _int(after("Maximum Marks"))
        grade = after("Grade")
        status = after("Result") or ("PASS" if grade not in ("", "-") else "")
        inst = info.get("Institution", "")
        return StudentResult(
            "QTA", YEAR, EXAM, roll_no, name=info.get("Name", ""),
            father_name=info.get("S/D of", ""), group=info.get("Group", ""),
            institution="" if inst == "-" else inst, total_marks=maximum,
            obtained_marks=obtained, grade="" if grade == "-" else grade,
            status=status, subjects=subjects)


# ======================================================================= Faisalabad
class FSDCrawler(LookupCrawler):
    """BISE Faisalabad 'Matric Old Result' page (ASP.NET WebForms).
    WebForms needs the hidden __VIEWSTATE/__EVENTVALIDATION fields from the
    page to be posted back with every search."""
    code = "FSD"
    URL = "https://www.bisefsd.edu.pk/MatricResults.aspx"
    EXAM_ID = "76"          # "First Annual 2026" in the exam dropdown
    P = "ctl00$ContentPlaceHolder1$"

    def __init__(self):
        super().__init__()
        self._hidden = None

    def fetch(self, roll_no):
        if self._hidden is None:
            page = self.soup(self.http.get(self.URL).text)
            self._hidden = {i["name"]: i.get("value", "")
                            for i in page.find_all("input", type="hidden") if i.get("name")}
        data = dict(self._hidden)
        data.update({self.P + "ddlExam": self.EXAM_ID, self.P + "txtRollNo": roll_no,
                     self.P + "btnResult": "Result"})
        html = self.http.post(self.URL, data=data).text
        page = self.soup(html)          # keep the freshest viewstate for the next search
        fresh = {i["name"]: i.get("value", "")
                 for i in page.find_all("input", type="hidden") if i.get("name")}
        if "__VIEWSTATE" in fresh:
            self._hidden = fresh
        return html

    def parse(self, roll_no, html):
        s = self.soup(html)

        def span(name):
            el = s.find(id=f"ContentPlaceHolder1_{name}")
            return el.get_text(" ", strip=True) if el else ""

        if span("lblRollNoValue") != roll_no:
            return None
        subjects = []
        grid = s.find(id="ContentPlaceHolder1_gvSubjects")
        for tr in grid.find_all("tr")[1:] if grid else []:
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if len(c) >= 6:
                subjects.append(SubjectMark(c[1], _int(c[2]), _int(c[5])))
        note = span("lblNotification").replace("Notification:", "").strip()
        obtained = _int(note)
        return StudentResult(
            "FSD", YEAR, EXAM, roll_no, name=span("lblNameValue"),
            father_name=span("lblFatherValue"),
            total_marks=sum(x.total or 0 for x in subjects) or None,
            obtained_marks=obtained, status="PASS" if obtained else note,
            subjects=subjects)


def _label(text: str, label: str) -> str:
    """In 'A | 1 | B | 2' style text, return the value after `label`."""
    m = re.search(rf"\| {re.escape(label)} \| ([^|]*)", text)
    return m.group(1).strip() if m else ""


# ======================================================================= DG Khan
class DGKCrawler(LookupCrawler):
    """BISE DG Khan: simple PHP form with a per-page CSRF token.
    Valid roll numbers: 200001-700000 (the site's own error message says so)."""
    code = "DGK"
    URL = "https://bisedgkhan.edu.pk/ResullltSSCMa2026/index.php"

    def fetch(self, roll_no):
        page = self.soup(self.http.get(self.URL).text)
        tok = page.find("input", {"name": "csrf_token"})["value"]
        return self.http.post(self.URL, data={"csrf_token": tok, "RNO": roll_no}).text

    def parse(self, roll_no, html):
        s = self.soup(html)
        text = s.get_text(" | ", strip=True)
        if f"| Roll Number | {roll_no} |" not in text:
            return None
        subjects, obtained, status = [], None, ""
        table = s.find("table", class_="marks-table")
        for tr in table.find_all("tr")[1:] if table else []:
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if not c:
                continue
            if c[0] == "NOTIFICATION":
                obtained = _int(c[-1])
                status = "PASS" if obtained else c[-1]
            elif c[0] != "TOTAL" and len(c) >= 6:
                subjects.append(SubjectMark(c[0], _int(c[1]), _int(c[5])))
        return StudentResult(
            "DGK", YEAR, EXAM, roll_no, name=_label(text, "Candidate Name"),
            father_name=_label(text, "Father's Name"),
            institution=_label(text, "School/Institute Name"),
            total_marks=sum(x.total or 0 for x in subjects) or None,
            obtained_marks=obtained, status=status, subjects=subjects)


# ======================================================================= Abbottabad
class ATDCrawler(LookupCrawler):
    """BISE Abbottabad: AJAX endpoint get_results.php. Every response sends a
    fresh token in the X-New-Result-Token header that must be used next time.
    The site rate-limits (HTTP 429), so we go slower."""
    code = "ATD"
    delay = 5.0
    PAGE = "https://www.biseatd.edu.pk/all_results.php"
    API = "https://www.biseatd.edu.pk/get_results.php"

    def __init__(self):
        super().__init__()
        self._token = None

    def fetch(self, roll_no):
        import time
        if self._token is None:
            page = self.soup(self.http.get(self.PAGE).text)
            self._token = page.find("input", {"name": "result_form_token"})["value"]
        data = {"result_form_token": self._token, "website": "", "class": "1",
                "Year": str(YEAR), "Session": "2", "RollNo": roll_no}   # Session 2 = 10th Annual
        headers = {"X-Requested-With": "XMLHttpRequest", "Referer": self.PAGE}
        for attempt in range(6):
            r = self.http.post(self.API, data=data, headers=headers)
            if new := r.headers.get("X-New-Result-Token"):
                self._token = data["result_form_token"] = new
            if r.status_code != 429:
                return r.text
            wait = 30 * (attempt + 1)                   # back off politely: 30s, 60s, ... 180s
            print(f"[ATD] roll {roll_no}: rate-limited (429), waiting {wait}s", flush=True)
            time.sleep(wait)
        # Still refused: this is NOT an empty roll number, so never return "" (that would be
        # counted as a miss). Raise, and the base class waits even longer and tries again.
        raise requests.ConnectionError(f"still rate-limited on roll {roll_no}")

    def parse(self, roll_no, html):
        if "Roll No:" not in html:
            return None
        s = self.soup(html)
        tables = s.find_all("table")
        info = {}
        for tr in tables[0].find_all("tr"):
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if len(c) == 2:
                info[c[0].rstrip(":")] = c[1]
        subjects = []
        for tr in tables[1].find_all("tr")[1:] if len(tables) > 1 else []:
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if len(c) >= 4 and c[0].isdigit():
                th, pr = _int(c[2]), _int(c[3])
                subjects.append(SubjectMark(c[1], None,
                                            None if th is None else th + (pr or 0)))
        obtained = _int(info.get("Obtained Marks"))
        return StudentResult(
            "ATD", YEAR, EXAM, roll_no, name=info.get("Name", ""),
            father_name=info.get("Father Name", ""), total_marks=1200,
            obtained_marks=obtained, grade=info.get("Grade", ""),
            status=info.get("Remarks") or ("PASS" if obtained else ""), subjects=subjects)


# ======================================================================= Malakand
class MKDCrawler(LookupCrawler):
    """BISE Malakand (Laravel site): POST with a _token (CSRF) field; the answer
    is JSON {"success": true, "html": "<result card>"}."""
    code = "MKD"
    PAGE = "https://www.bisemalakand.edu.pk/results/latest-annual"
    API = "https://www.bisemalakand.edu.pk/results/ssc/search-curr-std"

    def __init__(self):
        super().__init__()
        self._hidden = None

    def fetch(self, roll_no):
        if self._hidden is None:
            page = self.soup(self.http.get(self.PAGE).text)
            form = page.find("form", action=re.compile("ssc/search-curr-std"))
            self._hidden = {i["name"]: i.get("value", "")
                            for i in form.find_all("input", type="hidden") if i.get("name")}
        data = dict(self._hidden, exam_code="1", roll_no=roll_no, name="", father_name="")  # 1 = 10th
        r = self.http.post(self.API, data=data)
        if r.status_code == 419:                      # Laravel "page expired" -> new token
            self._hidden = None
            return self.fetch(roll_no)
        return r.text

    def parse(self, roll_no, body):
        try:
            d = json.loads(body)
        except ValueError:
            return None
        if not d.get("success") or not d.get("html"):
            return None
        s = self.soup(d["html"])
        tables = s.find_all("table")
        info = {}
        for tr in tables[0].find_all("tr"):
            c = [x.get_text(" ", strip=True) for x in tr.find_all(["th", "td"])]
            for k in range(0, len(c) - 1, 2):
                info[c[k]] = c[k + 1]
        if info.get("Roll No.") != roll_no:
            return None
        subjects = []
        for t in tables[1:]:                           # Part-I table, Part-II table
            for tr in t.find_all("tr")[1:]:
                c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
                if len(c) >= 6 and c[0].isdigit():
                    th, pr = _int(c[4]), _int(c[5])
                    subjects.append(SubjectMark(f"{c[1]} ({c[2]})", _int(c[3]),
                                                None if th is None else th + (pr or 0)))
        marks = info.get("Obtained Marks", "")
        m = re.match(r"(\d+)\s*(?:\(([^)]+)\))?", marks)
        obtained = int(m.group(1)) if m else None
        grade = (m.group(2) or "").strip() if m else ""
        return StudentResult(
            "MKD", YEAR, EXAM, roll_no, name=info.get("Name", ""),
            father_name=info.get("Father Name", ""), group=info.get("Group", ""),
            total_marks=_int(info.get("Total Marks")) or 1200, obtained_marks=obtained,
            grade=grade, status=info.get("Remarks") or ("PASS" if obtained else marks[:40]),
            subjects=subjects)


# ======================================================================= FBISE
class FEDCrawler(LookupCrawler):
    """FBISE Islamabad: a plain GET per roll number. An unknown roll number
    returns a page whose script redirects to '?status=failed'."""
    code = "FED"
    URL = "https://portal.fbise.edu.pk/fbise-conduct/result/Result-link-ssc2.php"

    def fetch(self, roll_no):
        return self.http.get(self.URL, params={"rollNo": roll_no, "name": "",
                                               "annual": "SSC-II"}).text

    def parse(self, roll_no, html):
        if "status=failed" in html or "Student Name:" not in html:
            return None
        s = self.soup(html)
        text = s.get_text(" | ", strip=True)
        if f"| Roll No: | {roll_no} |" not in text:
            return None
        subjects = []
        table = s.find("table", class_="MsoNormalTable")
        for tr in table.find_all("tr")[1:] if table else []:
            c = [x.get_text(" ", strip=True) for x in tr.find_all("td")]
            if len(c) >= 3 and c[0].isdigit():
                th, pr = _int(c[2]), _int(c[3]) if len(c) > 3 else None
                subjects.append(SubjectMark(c[1], None, None if th is None else th + (pr or 0)))
        marks = _label(text, "Marks Obt:")                  # "Pass with: 542 Marks"
        m = re.search(r"(\d+)", marks)
        status = "PASS" if marks.lower().startswith("pass") else marks
        return StudentResult(
            "FED", YEAR, EXAM, roll_no, name=_label(text, "Student Name:"),
            father_name=_label(text, "Father Name:"), group=_label(text, "Group/Trade:").title(),
            institution=_label(text, "INSTITUTION:"), total_marks=1200,
            obtained_marks=int(m.group(1)) if m else None, status=status, subjects=subjects)


# ======================================================================= Detail lookups
# These boards publish a gazette (so we already know every roll number) AND have a
# per-roll result page with more detail. `enrich()` takes the gazette record and
# adds what the result page shows; anything the page lacks keeps the gazette value.

class RWPCrawler(LookupCrawler):
    """BISE Rawalpindi result card: a plain GET per roll number (no CAPTCHA).
    Gives theory/practical marks, percentile and relative grade for every subject."""
    code = "RWP"
    URL = "https://results.biserawalpindi.edu.pk/Result_Detail"

    def __init__(self):
        super().__init__()
        self._max_marks: dict[str, int] = {}

    def fetch(self, roll_no):
        return self.http.get(self.URL, params={"p": roll_no, "q": "2", "r": str(YEAR)}).text

    def parse(self, roll_no, html):
        s = self.soup(html)

        def span(i):
            el = s.find("span", id=i)
            return el.get_text(" ", strip=True) if el else ""

        if span("lblRollNumber") != roll_no:
            return None
        subjects = []
        k = 0
        while (name := s.find("span", id=f"Repeater_result4_Label1_{k}")) is not None:
            col = lambda n: span(f"Repeater_result4_Label{n}_{k}")
            subject = name.get_text(" ", strip=True)
            obtained = _int(col(6))
            maximum = self._max_marks.get(subject)
            try:            # max ~ obtained / percentile (127 / 84.67% -> 150), snapped to a real paper size
                est = obtained * 100 / float(col(7))
                maximum = min((50, 75, 100, 150, 200), key=lambda m: abs(m - est))
                self._max_marks[subject] = maximum          # remember for failed rows (no percentile)
            except (TypeError, ValueError, ZeroDivisionError):
                pass
            remark = col(4)                        # "Pass" or "Fail in P-II"
            grade = col(8) if remark.lower() == "pass" else remark.upper().replace("FAIL IN", "FAIL")
            subjects.append(SubjectMark(subject, maximum, obtained, grade[:10]))
            k += 1
        return StudentResult("RWP", YEAR, EXAM, roll_no, name=span("lblName"),
                             total_marks=1200, obtained_marks=_int(span("lblTotal")),
                             status=span("lblStatus"), subjects=subjects)

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        base.name = d.name or base.name
        base.obtained_marks = d.obtained_marks if d.obtained_marks is not None else base.obtained_marks
        base.status = d.status or base.status
        base.subjects = d.subjects
        return base


class SKRCrawler(LookupCrawler):
    """BISE Sukkur: the result page's search box calls a JSON API with the seat number.
    ClassId 5 = SSC Part-II 2026 (the API labels it "SSC - I", but the site's own
    2026 Part-II page uses ClassId 5). The API returns totals only - no subject marks."""
    code = "SKR"
    URL = "https://api.bisesuksindh.edu.pk/Result/GetResultForStudent"
    CLASS_ID = "5"

    def fetch(self, roll_no):
        return self.http.get(self.URL, params={"seatNumber": roll_no, "classId": self.CLASS_ID}).text

    def parse(self, roll_no, body):
        try:
            d = json.loads(body)
        except ValueError:
            return None
        if not isinstance(d, dict) or d.get("SeatNumber") != roll_no:
            return None                          # "Invalid SeatNumber Provided"
        inst = re.sub(r"^\d+\.\s*", "", (d.get("InstituteName") or "").strip())
        return StudentResult("SKR", YEAR, EXAM, roll_no, name=(d.get("StudentName") or "").strip(),
                             father_name=(d.get("FatherName") or "").strip(),
                             group=(d.get("GroupName") or "").title(), institution=inst,
                             total_marks=d.get("OverMarks"), obtained_marks=d.get("TotalMarks"))

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        for f in ("name", "father_name", "group", "institution", "total_marks", "obtained_marks"):
            if getattr(d, f) not in (None, ""):
                setattr(base, f, getattr(d, f))
        return base


# ======================================================================= Bannu
class BNUCrawler(LookupCrawler):
    """BISE Bannu (KPK): e-DMC & Result portal.
    Retrieves electronic DMCs with complete subject-wise marks -> TXT."""
    code = "BNU"
    URL = "https://portal.biseb.edu.pk/biseb_online_admission/OnlineDMC/"
    API = "https://portal.biseb.edu.pk/biseb_online_admission/OnlineDMC/sql_load.php?mode=SearchRollNo&module=SSC_Admission"

    def fetch(self, roll_no):
        data = {
            "SearchType": "rollno",
            "RollNo": str(roll_no),
            "StudentName": "",
            "FatherName": "",
            "Year": str(YEAR),
            "sltSession": "1",
            "sltClassID": "1",
            "SelfPage": ""
        }
        headers = {
            "X-Requested-With": "XMLHttpRequest",
            "Referer": self.URL
        }
        try:
            r = self.http.post(self.API, data=data, headers=headers, timeout=20)
            return r.text
        except Exception:
            return ""

    def parse(self, roll_no, html):
        if not html or "Roll No" not in html:
            return None
        s = self.soup(html)
        tables = s.find_all("table")
        if not tables:
            return None

        info = {}
        for tr in tables[0].find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) == 2:
                info[cells[0].rstrip(":").strip()] = cells[1].strip()

        subjects = []
        if len(tables) > 1:
            for tr in tables[1].find_all("tr")[1:]:
                c = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if len(c) >= 4:
                    if c[0].isdigit():
                        # Live OnlineDMC format: [S.No, Subject, Total, Theory, Practical, Remarks]
                        s_name = c[1].strip()
                        tot = _int(c[2])
                        th = _int(c[3])
                        pr = _int(c[4]) if len(c) > 4 else None
                        obt = (th or 0) + (pr or 0) if (th is not None or pr is not None) else None
                        rem = c[5].strip() if len(c) > 5 else ""
                    else:
                        # [Subject, Theory, Practical, Total, Grade]
                        s_name = c[0].strip()
                        th = _int(c[1])
                        pr = _int(c[2]) if c[2] != "-" else None
                        tot = _int(c[3])
                        obt = (th or 0) + (pr or 0) if (th is not None or pr is not None) else None
                        rem = c[4].strip() if len(c) > 4 else ""
                    subjects.append(SubjectMark(s_name, tot, obt, rem))

        obtained = _int(info.get("Obtained Marks") or info.get("Total Marks Obtained"))
        total = _int(info.get("Total Marks") or info.get("Maximum Marks")) or 1200
        grade = info.get("Grade", "")
        status = info.get("Remarks") or info.get("Status") or ("PASS" if obtained else "FAIL")

        return StudentResult(
            "BNU", YEAR, EXAM, str(roll_no),
            name=info.get("Name") or info.get("Student Name", ""),
            father_name=info.get("Father Name") or info.get("Father's Name", ""),
            group=info.get("Group", "").title(),
            institution=info.get("School") or info.get("Institution", ""),
            total_marks=total, obtained_marks=obtained, grade=grade,
            status=status, subjects=subjects
        )

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        base.name = d.name or base.name
        base.father_name = d.father_name or base.father_name
        base.group = d.group or base.group
        base.institution = d.institution or base.institution
        base.obtained_marks = d.obtained_marks if d.obtained_marks is not None else base.obtained_marks
        base.total_marks = d.total_marks or base.total_marks
        base.grade = d.grade or base.grade
        base.status = d.status or base.status
        base.subjects = d.subjects
        return base


# ======================================================================= Larkana
class LRKCrawler(LookupCrawler):
    """BISE Larkana (Sindh): Matric Result Portal.
    Uses official direct JSON API: https://apis.biselrk.edu.pk/api/Result

    NOTE: Larkana publishes only a summary (name, father, institute, total
    marks, grade, result) - neither the API, the portal page nor the scanned
    gazette contains per-subject marks, so ``subjects`` is always empty for
    this board. Do not invent subject rows here.
    """
    code = "LRK"
    API_URL = "https://apis.biselrk.edu.pk/api/Result"
    URL = "https://biselrk.com/"
    POST_URL = "https://biselrk.com/results"

    def fetch(self, roll_no):
        # 1. Primary: Direct official JSON API endpoint (no CAPTCHA required)
        for grp in ("Science", "General"):
            try:
                params = {
                    "_rollNo": str(roll_no),
                    "_class": "SSC-II",
                    "_session": str(YEAR),
                    "_group": grp,
                }
                r = self.http.get(self.API_URL, params=params, timeout=10)
                text = r.text.strip()
                # The API sometimes returns the *string* '"[]"' for missing
                # rolls - treat it like an empty list, not a valid record.
                if r.status_code == 200 and text not in ("", "[]", '"[]"', "null"):
                    return text
            except Exception:
                pass

        # 2. Fallback: Form post on web portal
        data = {"roll_no": str(roll_no), "seat_no": str(roll_no), "class": "10",
                "year": str(YEAR), "exam": "Annual", "submit": "Search"}
        try:
            page = self.soup(self.http.get(self.URL, timeout=15).text)
            if not page.find("form"):
                return None       # portal is now an info page, not a search form
            c_img = page.find("img", src=re.compile(r"captcha|code|sec", re.I))
            if c_img and c_img.get("src"):
                c_url = urljoin(self.URL, c_img["src"])
                code = solve_text_captcha(self.http.get(c_url, timeout=10).content)
                if code:
                    data["captcha"] = code
                    data["security_code"] = code
            r = self.http.post(self.POST_URL, data=data, timeout=30)
            if r.status_code == 200 and len(r.text) >= 300:
                return r.text
        except Exception:
            pass

        return None

    def parse(self, roll_no, html):
        if not html or html.strip() in ("[]", '"[]"', "null"):
            return None
        if "No Result Found" in html or "Record Not Found" in html:
            return None

        # Handle direct JSON response from apis.biselrk.edu.pk
        if html.strip().startswith(("[", "{")):
            try:
                data = json.loads(html)
                if isinstance(data, list) and data:
                    d = data[0]
                    if d.get("RollNo"):
                        obt = _int(d.get("Marks"))
                        return StudentResult(
                            self.code, YEAR, EXAM, str(roll_no),
                            name=(d.get("Name") or "").strip(),
                            father_name=(d.get("FName") or "").strip(),
                            group=(d.get("CGroup") or "Science").title(),
                            institution=(d.get("Institute") or "").strip(),
                            total_marks=1100,
                            obtained_marks=obt,
                            grade=(d.get("Grade") or "").strip(),
                            status=(d.get("Result") or ("PASS" if obt else "FAIL")).upper(),
                            subjects=[]
                        )
            except Exception:
                pass

        s = self.soup(html)
        tables = s.find_all("table")
        if not tables:
            return None

        info = {}
        for tr in tables[0].find_all("tr"):
            cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(cells) == 2:
                info[cells[0].rstrip(":").strip()] = cells[1].strip()

        subjects = []
        subj_table = tables[1] if len(tables) > 1 else tables[0]
        for tr in subj_table.find_all("tr")[1:]:
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) >= 3:
                name = cells[0].strip()
                if "subject" in name.lower() or "sr" in name.lower():
                    continue
                tot = _int(cells[1]) if len(cells) > 1 else None
                obt = _int(cells[2]) if len(cells) > 2 else None
                grade = cells[3].strip() if len(cells) > 3 else ""
                subjects.append(SubjectMark(name, tot, obt, grade))

        obtained = _int(info.get("Total Marks Obtained") or info.get("Obtained Marks") or info.get("Marks"))
        total = _int(info.get("Maximum Marks") or info.get("Total Marks")) or sum(s.total or 0 for s in subjects) or None
        grade = info.get("Grade", "")
        status = info.get("Result") or info.get("Status") or ("PASS" if obtained else "FAIL")

        return StudentResult(
            "LRK", YEAR, EXAM, str(roll_no),
            name=info.get("Candidate Name") or info.get("Name", ""),
            father_name=info.get("Father's Name") or info.get("Father Name", ""),
            group=info.get("Group", "").title(),
            institution=info.get("School") or info.get("Institution") or info.get("Center", ""),
            total_marks=total, obtained_marks=obtained, grade=grade,
            status=status, subjects=subjects
        )

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        base.name = d.name or base.name
        base.father_name = d.father_name or base.father_name
        base.group = d.group or base.group
        base.institution = d.institution or base.institution
        base.obtained_marks = d.obtained_marks if d.obtained_marks is not None else base.obtained_marks
        base.total_marks = d.total_marks or base.total_marks
        base.grade = d.grade or base.grade
        base.status = d.status or base.status
        base.subjects = d.subjects
        return base


# ======================================================================= Lahore
class LHRCrawler(LookupCrawler):
    """BISE Lahore (Punjab): ASP.NET result portal with OCR CAPTCHA solver.
    Enriches gazette results with student details and 8-subject marks -> MS Access."""
    code = "LHR"
    BASE_URL = "https://result.biselahore.com/"
    EXAM_TYPE = "2"  # 2 = Annual

    def fetch(self, roll_no, max_retries: int = 3):
        for attempt in range(max_retries):
            try:
                resp = self.http.get(self.BASE_URL, timeout=15)
                if resp.status_code != 200:
                    continue
                soup = self.soup(resp.text)
                vs = soup.find("input", {"name": "__VIEWSTATE"})
                vs_val = vs["value"] if vs else ""
                vsg = soup.find("input", {"name": "__VIEWSTATEGENERATOR"})
                vsg_val = vsg["value"] if vsg else ""
                ev = soup.find("input", {"name": "__EVENTVALIDATION"})
                ev_val = ev["value"] if ev else ""

                captcha_img = soup.find("img", id=lambda x: x and "captcha" in x.lower())
                if not captcha_img:
                    for img in soup.find_all("img"):
                        if "captcha" in img.get("src", "").lower():
                            captcha_img = img
                            break
                if not captcha_img or not captcha_img.get("src"):
                    continue

                c_url = urljoin(self.BASE_URL, captcha_img["src"])
                c_bytes = self.http.get(c_url, timeout=10).content
                code = solve_text_captcha(c_bytes)
                if len(code) < 4:
                    continue

                data = {
                    "__VIEWSTATE": vs_val,
                    "__VIEWSTATEGENERATOR": vsg_val,
                    "rdlistCourse": "SSC",
                    "txtFormNo": str(roll_no),
                    "ddlExamType": self.EXAM_TYPE,
                    "ddlExamYear": str(YEAR),
                    "txtCaptcha": code,
                    "Button1": "View Result",
                }
                if ev_val:
                    data["__EVENTVALIDATION"] = ev_val

                post_resp = self.http.post(self.BASE_URL, data=data, timeout=(10, 45))
                html = post_resp.text
                if "Invalid Captcha" in html or "invalid security code" in html.lower():
                    continue
                return html
            except Exception:
                continue
        return ""

    def parse(self, roll_no, html):
        if not html or "No Result Found" in html or "Record Not Found" in html or "Invalid Roll" in html:
            return None
        soup = self.soup(html)
        name_el = soup.find(id=lambda x: x and x.lower() in ("name", "lblname", "studentname"))
        fname_el = soup.find(id=lambda x: x and x.lower() in ("lblfathername", "fathername"))
        name = name_el.get_text(" ", strip=True) if name_el else ""
        fname = fname_el.get_text(" ", strip=True) if fname_el else ""

        all_text = soup.get_text(" | ", strip=True)
        if not name:
            m = re.search(r"Student\s*Name\s*[:|]\s*([^|]+)", all_text, re.I)
            if m:
                name = m.group(1).strip()
        if not fname:
            m = re.search(r"Father'?s?\s*Name\s*[:|]\s*([^|]+)", all_text, re.I)
            if m:
                fname = m.group(1).strip()

        # Group and Institution
        grp_el = soup.find(id=lambda x: x and x.lower() in ("lblgroup", "group"))
        inst_el = soup.find(id=lambda x: x and x.lower() in ("lblexamcenter", "lblschool", "lblinstitution", "school", "center"))
        grp = grp_el.get_text(" ", strip=True) if grp_el else ""
        inst = inst_el.get_text(" ", strip=True) if inst_el else ""

        if not grp:
            grp_m = re.search(r"GROUP\s*[:|]\s*([^|]+)", all_text, re.I)
            grp = grp_m.group(1).strip() if grp_m else ""
        if not inst:
            inst_m = re.search(r"Institution/District\s*[:|]\s*([^|]+)", all_text, re.I)
            inst = inst_m.group(1).strip() if inst_m else ""

        # Direct tag values for total, obtained, grade, status (if present)
        obt_el = soup.find(id=lambda x: x and x.lower() in ("lblobtainedmarks", "lblobtmarks", "lbltotal"))
        tot_el = soup.find(id=lambda x: x and x.lower() in ("lbltotalmarks", "lblmaxmarks"))
        grade_el = soup.find(id=lambda x: x and x.lower() in ("lblgrade", "grade"))
        status_el = soup.find(id=lambda x: x and x.lower() in ("lblstatus", "lblremarks", "status"))

        res_total = _int(tot_el.get_text()) if tot_el and _int(tot_el.get_text()) else 1100
        res_obt = _int(obt_el.get_text()) if obt_el and _int(obt_el.get_text()) else None
        grade = grade_el.get_text(strip=True) if grade_el and grade_el.get_text(strip=True) else ""
        status = status_el.get_text(strip=True) if status_el and status_el.get_text(strip=True) else ""

        table = soup.find("table", id="GridStudentData")
        if not table:
            for t in soup.find_all("table"):
                tid = str(t.get("id", "")).lower()
                if "gridstudentdata" in tid or "tblsubjects" in tid or "subject" in tid:
                    table = t
                    break

        subjects = []

        if table:
            for tr in table.find_all("tr"):
                cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
                if not cells:
                    continue
                first = cells[0].strip()
                if first.upper() in ("SUBJECT", "TH", "SR", "S.NO", "NAME"):
                    continue
                if first.upper() == "TOTAL":
                    if len(cells) > 1 and cells[1].isdigit():
                        res_total = int(cells[1])
                    if len(cells) > 2:
                        obt_m = re.search(r"MARKS\s*OBTAINED\s*[:\s]*(\d+)(?:\s+([A-F]\+?|A1))?", cells[2], re.I)
                        if obt_m:
                            res_obt = int(obt_m.group(1))
                            grade = obt_m.group(2) or grade
                    continue

                if len(cells) >= 8:
                    s_name = cells[0].strip()
                    tot = int(cells[3]) if cells[3].isdigit() else None
                    obt = int(cells[-4]) if cells[-4].isdigit() else None
                    g = cells[-2].strip()
                    subjects.append(SubjectMark(subject=s_name, total=tot, obtained=obt, grade=g))
                elif len(cells) >= 3:
                    s_name = cells[0].strip()
                    tot = _int(cells[1]) if len(cells) > 1 else None
                    obt = _int(cells[2]) if len(cells) > 2 else None
                    g = cells[3].strip() if len(cells) > 3 else ""
                    subjects.append(SubjectMark(subject=s_name, total=tot, obtained=obt, grade=g))

        if res_obt is None:
            obt_m = re.search(r"MARKS\s*OBTAINED\s*[:\s]*(\d+)(?:\s+([A-F]\+?|A1))?", all_text, re.I)
            if obt_m:
                res_obt = int(obt_m.group(1))
                grade = obt_m.group(2) or grade

        if not status:
            if "FAIL" in all_text:
                status = "FAIL"
            elif "ABSENT" in all_text:
                status = "ABSENT"
            else:
                status = "PASS" if res_obt else "FAIL"

        if not name and not subjects:
            return None

        return StudentResult(
            board=self.code,
            year=YEAR,
            exam=EXAM,
            roll_no=str(roll_no),
            name=name,
            father_name=fname,
            group=grp,
            institution=inst,
            total_marks=res_total,
            obtained_marks=res_obt,
            grade=grade,
            status=status,
            subjects=subjects,
        )

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        base.name = d.name or base.name
        base.father_name = d.father_name or base.father_name
        base.group = d.group or base.group
        base.institution = d.institution or base.institution
        base.obtained_marks = d.obtained_marks if d.obtained_marks is not None else base.obtained_marks
        base.total_marks = d.total_marks or base.total_marks
        base.grade = d.grade or base.grade
        base.status = d.status or base.status
        base.subjects = d.subjects
        return base


# ======================================================================= Bahawalpur
class BWPCrawler(LookupCrawler):
    """BISE Bahawalpur (Punjab): ASP.NET result portal with MSCaptcha and neural OCR.
    Enforces minimum 5.2s delay from render to prevent bot detection."""
    code = "BWP"
    BASE_URL = "https://results.bisebwp.pk/indexSSC_PII.aspx"
    MIN_WAIT = 5.2

    def __init__(self, out_dir=None, year=YEAR, exam=EXAM, auto_ocr=True, delay=5.2):
        super().__init__(out_dir=out_dir, year=year, exam=exam, delay=max(delay, self.MIN_WAIT))
        self.auto_ocr = auto_ocr
        self.http.headers.update({
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": self.BASE_URL,
            "Origin": "https://results.bisebwp.pk",
        })

    def fetch(self, roll_no, max_retries: int = 3):
        for attempt in range(max_retries):
            try:
                resp = self.http.get(self.BASE_URL, timeout=15)
                if resp.status_code != 200:
                    continue
                fetched_at = time.time()
                soup = self.soup(resp.text)
                img = soup.find("img", src=lambda x: x and "captchaimage" in str(x).lower())
                if not img or not img.get("src"):
                    continue
                img_url = urljoin(self.BASE_URL, img["src"])
                c_resp = self.http.get(img_url, timeout=15)
                code = solve_text_captcha(c_resp.content) if self.auto_ocr else ""
                if not code or len(code) < 4:
                    continue

                elapsed = time.time() - fetched_at
                if elapsed < self.MIN_WAIT:
                    time.sleep(self.MIN_WAIT - elapsed)

                data = {inp["name"]: inp.get("value", "") for inp in soup.find_all("input") if inp.get("name")}
                data["ctl00$ContentPlaceHolder1$txtHSSCPIRollNo"] = str(roll_no)
                data["ctl00$ContentPlaceHolder1$txtCaptcha"] = code
                data["ctl00$ContentPlaceHolder1$btnHSSCAPI"] = "View Result"
                data.pop("ctl00$ContentPlaceHolder1$btnHSSCSearchByName", None)
                data.pop("ctl00$ContentPlaceHolder1$ctl00", None)

                post_resp = self.http.post(self.BASE_URL, data=data, timeout=20)
                html = post_resp.text
                if "invalid captcha" in html.lower():
                    time.sleep(1)
                    continue
                return html
            except Exception:
                time.sleep(1)
                continue
        return None

    def parse(self, roll_no, html):
        if not html:
            return None
        if "No Record Found" in html or "Record Not Found" in html or "Invalid Roll" in html:
            return None

        soup = self.soup(html)
        err = soup.find(id="ContentPlaceHolder1_lbErrorMessage")
        if err and err.text.strip():
            msg = err.text.strip().lower()
            if "invalid" in msg or "not found" in msg or "no record" in msg:
                return None

        info = {}
        for td in soup.find_all(["td", "th"]):
            t = td.get_text(strip=True)
            if ":" in t and len(t) < 35:
                nxt = td.find_next_sibling(["td", "th"])
                if nxt:
                    key = t.replace(":", "").strip().lower()
                    info[key] = nxt.get_text(strip=True)

        name = info.get("student name", "")
        fname = info.get("father name", "")
        inst = info.get("institute", "")
        res_val = info.get("result", "")
        stat_val = info.get("status", "")

        tot_marks = 1200
        obt_marks = int(res_val) if res_val.isdigit() else None
        status = stat_val.upper() if stat_val else ("PASS" if obt_marks else "UNKNOWN")

        group = "General"
        grade = ""
        if status == "PASS" and obt_marks:
            pct = (obt_marks / tot_marks) * 100
            if pct >= 80: grade = "A+"
            elif pct >= 70: grade = "A"
            elif pct >= 60: grade = "B"
            elif pct >= 50: grade = "C"
            elif pct >= 40: grade = "D"
            elif pct >= 33: grade = "E"
            else: grade = "F"

        subj_table = None
        for tbl in soup.find_all("table"):
            txt = tbl.get_text().lower()
            if "percentile" in txt and len(tbl.find_all("table")) == 0:
                subj_table = tbl
                break

        subjects = []
        if subj_table:
            rows = subj_table.find_all("tr")
            for r in rows[2:]:
                cols = [td.get_text(strip=True) for td in r.find_all(["td", "th"])]
                if len(cols) < 5:
                    continue
                s1_name = cols[0]
                s1_th = cols[1]
                s2_name = cols[2] if len(cols) > 2 else ""
                s2_th = cols[3] if len(cols) > 3 else ""
                pr = cols[4] if len(cols) > 4 else ""
                s_grade = cols[6] if len(cols) > 6 else ""
                s_tot = cols[7] if len(cols) > 7 else ""

                if s1_name and s2_name:
                    base_name = re.sub(r"I+$", "", s1_name)
                    subj_title = base_name if base_name else f"{s1_name}/{s2_name}"
                elif s1_name:
                    subj_title = s1_name
                elif s2_name:
                    subj_title = s2_name
                else:
                    continue

                if any(k in subj_title.upper() for k in ["BIO", "PHY", "CHE", "CSE"]):
                    group = "Science"

                s_obt = int(s_tot) if s_tot.isdigit() else None
                if s_obt is None:
                    parts = [int(p) for p in [s1_th, s2_th, pr] if p.isdigit()]
                    if parts:
                        s_obt = sum(parts)

                subjects.append(SubjectMark(
                    subject=subj_title,
                    total=None,
                    obtained=s_obt,
                    grade=s_grade or None,
                ))

        if not name and not subjects:
            return None

        return StudentResult(
            board=self.code,
            year=YEAR,
            exam=EXAM,
            roll_no=str(roll_no),
            name=name,
            father_name=fname,
            group=group,
            institution=inst,
            total_marks=tot_marks,
            obtained_marks=obt_marks,
            grade=grade,
            status=status,
            subjects=subjects,
        )

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self.fetch(base.roll_no))
        if d is None:
            return base
        base.name = d.name or base.name
        base.father_name = d.father_name or base.father_name
        base.group = d.group or base.group
        base.institution = d.institution or base.institution
        base.obtained_marks = d.obtained_marks if d.obtained_marks is not None else base.obtained_marks
        base.total_marks = d.total_marks or base.total_marks
        base.grade = d.grade or base.grade
        base.status = d.status or base.status
        base.subjects = d.subjects
        return base


# ======================================================================= Multan
class MTNDetailCrawler(LookupCrawler):
    """BISE Multan archive: reCAPTCHA v2-protected JSON result card.

    The gazette only carries totals (and failed subject *codes*), so this
    crawler fetches the real card for each roll and returns every subject with
    theory/practical marks. CAPTCHA tokens come from the local PyPasser solver;
    CSRF is read from the archive
    page and refreshed from each JSON response, exactly as the site's own JS
    does.
    """

    code = "MTN"
    delay = 1.0
    # Google rate-limits repeated audio challenges per IP. Slow, jittered pacing
    # plus a per-run quota keeps us well below that limit; the checkpoint makes
    # breaking the work into short sessions cheap.
    SOLVE_INTERVAL = float(os.environ.get("MTN_SOLVE_INTERVAL", "20"))
    SOLVES_PER_RUN = int(os.environ.get("MTN_SOLVES_PER_RUN", "50"))
    PORTAL = "https://results.bisemultan.edu.pk/archive"
    FETCH = "https://results.bisemultan.edu.pk/archive/fetch"
    SITEKEY = "6LfN_xAUAAAAAPIbQodAlF-V9MvddQikeK0LbF7S"
    LEVEL = "tenth"
    SESSION = "cyNmMzIxdzRzZ2FubnVhbDIwMjY~"  # fallback: SSC 1st Annual 2026
    SOLVE_TIMEOUT = 60          # PyPasser can wait forever on a bad challenge
    MAX_SOLVE_RESETS = 3        # give up after this many stuck browsers

    def __init__(self, solver=None):
        super().__init__()
        self.solver = solver or build_solver()
        self._csrf: str | None = None
        self._session = self.SESSION
        self._pending_roll = ""
        self._solver_resets = 0
        self._last_solve = 0.0
        self._solves = 0
        self.http.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Referer": self.PORTAL,
            "X-Requested-With": "XMLHttpRequest",
        })

    def _refresh_csrf(self) -> None:
        html = self.http.get(self.PORTAL, timeout=20).text
        m = re.search(
            r"name:\s*['\"]csrf_res_name['\"]\s*,\s*value:\s*['\"]([a-f0-9]{32})['\"]",
            html,
        )
        if not m:
            raise RuntimeError("MTN: could not extract CSRF token from archive page")
        self._csrf = m.group(1)

        # The portal rotates session codes occasionally; read the live one from
        # the SESSIONS map the server renders into the archive page.
        self._session = self.SESSION
        sessions = re.search(r"var\s+SESSIONS\s*=\s*(\{.*?\});", html, re.S)
        if sessions:
            try:
                tenth = json.loads(sessions.group(1)).get("tenth", {})
                self._session = next(
                    (value for value, label in tenth.items()
                     if "1st Annual 2026" in label),
                    self.SESSION,
                )
            except (ValueError, AttributeError):
                pass

    def _prepare_page(self, page) -> None:
        """Used by browser-driving providers (PyPasser) before solving."""
        page.locator(f'.level-card[data-level="{self.LEVEL}"]').click()
        page.locator("#rno").fill(self._pending_roll)
        page.locator("#session").select_option(self._session)
        page.wait_for_timeout(300)

    def fetch(self, roll_no):
        self._pending_roll = str(roll_no)
        if self._csrf is None:
            self._refresh_csrf()
        challenge = CaptchaChallenge(
            sitekey=self.SITEKEY, url=self.PORTAL, prepare=self._prepare_page
        )
        if self._solves >= self.SOLVES_PER_RUN:
            raise CaptchaError(
                f"solve quota reached ({self.SOLVES_PER_RUN} this run) - take a break "
                f"before starting another batch"
            )
        wait = self.SOLVE_INTERVAL + random.uniform(-3, 6) - (time.monotonic() - self._last_solve)
        if wait > 0:
            time.sleep(wait)
        self._last_solve = time.monotonic()
        self._solves += 1
        for attempt in range(2):
            try:
                with solve_timeout(self.SOLVE_TIMEOUT, self.solver.name):
                    token = self.solver.solve(challenge)
                break
            except CaptchaError as exc:
                message = str(exc).lower()
                # A Google IP ban is not a stuck browser. Rebuilding the solver
                # here would only fire more blocked challenges and extend the ban.
                if any(text in message for text in
                       ("blocked this ip", "take a break", "too many tries")):
                    raise
                if attempt or self._solver_resets >= self.MAX_SOLVE_RESETS:
                    raise
                self._solver_resets += 1
                print(f"[MTN] solver failed ({exc}); restarting browser "
                      f"({self._solver_resets}/{self.MAX_SOLVE_RESETS})", flush=True)
                try:
                    self.solver.close()      # may still be usable after the interrupt
                except Exception:
                    pass
                self.solver = build_solver()
        payload = {
            "level": self.LEVEL,
            "rno": str(roll_no),
            "session": self._session,
            "csrf_res_name": self._csrf,
            "g-recaptcha-response": token,
        }
        response = self.http.post(self.FETCH, data=payload, timeout=30)
        data = response.json()
        if data.get("csrfToken"):
            self._csrf = data["csrfToken"]
        if not data.get("status"):
            message = str(data.get("message", ""))
            if "captcha" in message.lower():
                self._csrf = None       # force a fresh token for the next attempt
                raise RuntimeError(f"MTN: CAPTCHA token rejected: {message}")
            return json.dumps({"status": False, "message": message})
        return json.dumps(data.get("data") or {})

    def parse(self, roll_no, body):
        d = json.loads(body) if isinstance(body, (str, bytes)) else body
        if not isinstance(d, dict) or not d.get("META"):
            return None
        meta = d.get("META") or {}
        if meta.get("VIEW_TYPE") in (0, 1):        # message-only response
            return None
        subjects = []
        for raw in d.get("SUBJECTS") or []:
            parts = [_int(raw.get(k)) for k in
                     ("PART1_TH", "PART1_PR", "PART2_TH", "PART2_PR")]
            obtained = _int(raw.get("TOTAL"))
            if obtained is None and any(p is not None for p in parts):
                obtained = sum(p or 0 for p in parts)
            subjects.append(SubjectMark(
                subject=str(raw.get("TITLE") or "").strip(),
                total=_int(raw.get("MAX_MARKS")),
                obtained=obtained,
                grade=str(raw.get("GRADE") or raw.get("STATUS") or "").strip() or None,
            ))
        notification = str(d.get("NOTIFICATION") or "").strip()
        status = "PASS" if "pass" in notification.lower() else notification[:40]
        return StudentResult(
            "MTN", YEAR, EXAM, str(roll_no),
            name=str(d.get("NAME") or "").strip(),
            father_name=str(d.get("FATHER") or "").strip(),
            institution=str(d.get("INSTITUTE_DISTRICT") or "").strip(),
            total_marks=sum(s.total or 0 for s in subjects) or None,
            obtained_marks=sum(s.obtained or 0 for s in subjects) or None,
            grade="",
            status=status,
            subjects=subjects,
        )

    def enrich(self, base: StudentResult) -> StudentResult:
        d = self.parse(base.roll_no, self._fetch_retry(base.roll_no))
        if d is None:
            return base
        for field in ("name", "father_name", "institution", "obtained_marks", "status"):
            value = getattr(d, field)
            if value not in (None, ""):
                setattr(base, field, value)
        base.subjects = d.subjects
        return base

    def close(self) -> None:
        self.solver.close()


CRAWLERS = {c.code: c for c in [AJKCrawler, QTACrawler, FSDCrawler, DGKCrawler, ATDCrawler,
                                MKDCrawler, FEDCrawler, BNUCrawler, LRKCrawler, LHRCrawler, BWPCrawler]}
# gazette boards whose records are completed from a per-roll result page
DETAIL = {c.code: c for c in [RWPCrawler, SKRCrawler, BNUCrawler, LRKCrawler,
                              LHRCrawler, BWPCrawler, MTNDetailCrawler]}
