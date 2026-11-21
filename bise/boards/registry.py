"""Every board we surveyed, its region, and how (or why not) its results are collected.

method:
  "gazette"     - the board publishes the full result as a PDF; we download + parse it.
  "lookup"      - the board has a per-roll-number search page WITHOUT a CAPTCHA.
  "unavailable" - no legitimate automated route for 2026 matric results (see `note`).
                  We do not bypass CAPTCHAs, Turnstile or personal-ID checks.
Survey date: 2026-11-16.
"""
from dataclasses import dataclass, field

SUK = "https://www.bisesuksindh.edu.pk/assets/"


@dataclass(frozen=True)
class Board:
    code: str
    name: str
    region: str
    method: str
    urls: dict = field(default_factory=dict)
    note: str = ""
    ranges: tuple = ()          # known valid roll-number ranges for lookup boards


BOARDS = {b.code: b for b in [
    # ---------------- Punjab (MS Access) ----------------
    Board("RWP", "BISE Rawalpindi", "Punjab", "gazette",
          {"gazette": "https://www.biserawalpindi.edu.pk/Content/Gazette/G-SSC2K26A.PDF",
           "detail": "https://results.biserawalpindi.edu.pk/Result_Detail"},
          note="gazette roll numbers + result card per roll (subject-wise marks)"),
    Board("GRW", "BISE Gujranwala", "Punjab", "gazette",
          {"gazette": "https://www.bisegrw.edu.pk/download/GAZETTE/Gz_Ma2p26.pdf"},
          note="gazette only: subject-wise result page has a CAPTCHA"),
    Board("FSD", "BISE Faisalabad", "Punjab", "lookup",
          {"lookup": "https://www.bisefsd.edu.pk/MatricResults.aspx"}, ranges=((400001, 599999),)),   # 100001-39xxxx are 9th class (Part I only)
    Board("DGK", "BISE DG Khan", "Punjab", "lookup",
          {"lookup": "https://bisedgkhan.edu.pk/ResullltSSCMa2026/index.php"}, ranges=((200001, 700000),)),
    Board("LHR", "BISE Lahore", "Punjab", "gazette",
          {"gazette": "https://www.biselahore.com/Content/Gazette/Matric_Annual_2026.pdf",
           "detail": "https://result.biselahore.com/"},
          note="gazette roll numbers + result card per roll via automated OCR (subject-wise marks)"),
    Board("BWP", "BISE Bahawalpur", "Punjab", "lookup",
          {"lookup": "https://results.bisebwp.pk/indexSSC_PII.aspx"},
          ranges=((500001, 999508),),
          note="per-roll result card via neural OCR (MSCaptcha solved locally)"),
    Board("MTN", "BISE Multan", "Punjab", "gazette",
          {"gazette": "https://drive.google.com/uc?export=download&id=1uUTvRkv53w4-Rbq2T0_PGQvgYJHsCoD9"},
          ranges=((100001, 600200),),
          note="gazette PDF (1,119 pages, names + marks) -> CSV (data/output/csv/multan.csv)"),
    Board("SGD", "BISE Sargodha", "Punjab", "gazette",
          {"gazette": "https://cdn.ilmkidunya.com//files/customfiles/2026/08/10th%20class%20result%20sargodha%20board%20gazette%202026.pdf"},
          note="public gazette PDF (1,264 pages, roll/name/result) -> CSV; online portal needs B-Form"),
    Board("SWL", "BISE Sahiwal", "Punjab", "unavailable", note="result page has a CAPTCHA"),
    # ---------------- Federal (MS Access) ----------------
    Board("FED", "FBISE Islamabad", "Federal", "lookup",
          {"lookup": "https://portal.fbise.edu.pk/fbise-conduct/result/"},
          ranges=((1050001, 1099999), (1550001, 1599999))),
    # ---------------- KPK (TXT) ----------------
    Board("ATD", "BISE Abbottabad", "KPK", "lookup",
          {"lookup": "https://www.biseatd.edu.pk/all_results.php"}, ranges=((200001, 299999),)),
    Board("MKD", "BISE Malakand", "KPK", "lookup",
          {"lookup": "https://www.bisemalakand.edu.pk/results/latest-annual"},
          ranges=((300001, 399999), (400001, 499999))),
    Board("PSH", "BISE Peshawar", "KPK", "unavailable", note="search now serves HSSC 2026 only"),
    Board("MDN", "BISE Mardan", "KPK", "unavailable", note="search now serves HSSC 2026 only"),
    Board("SWT", "BISE Swat", "KPK", "unavailable", note="reCAPTCHA"),
    Board("KHT", "BISE Kohat", "KPK", "unavailable", note="result page has a CAPTCHA"),
    Board("BNU", "BISE Bannu", "KPK", "gazette",
          {"gazette": "https://cdn1.taleem360.com/books/files/3046-10th-class-result-gazette-2026-bannu-board-pdf-download-(taleem360.com)-SE20q.pdf?dl=1",
           "detail": "https://portal.biseb.edu.pk/biseb_online_admission/OnlineDMC/"},
          ranges=((200001, 299999),),
          note="gazette roll numbers + e-DMC subject-wise marks -> TXT"),
    Board("DIK", "BISE DI Khan", "KPK", "unavailable", note="no SSC 2026 result online"),
    # ---------------- Sindh (MySQL) ----------------
    Board("HYD", "BISE Hyderabad", "Sindh", "gazette",
          {"gazette": ["https://www.biseh.edu.pk/SSC2026Sci.pdf",
                       "https://www.biseh.edu.pk/SSC26gres.pdf"]},
          note="gazette only: no per-roll result page online"),
    Board("SKR", "BISE Sukkur", "Sindh", "gazette",
          {"gazette": [SUK + f for f in (
              "SUKKUR_Gazette_SSC%20_%20II%201ST%20ANNUAL_SCIENCE_26-D0Rmjy6T.pdf",
              "KHAIRPUR_Gazette_SSC%20_%20II%201ST%20ANNUAL_SCIENCE_26-EE2OLwLS.pdf",
              "GHOTKI_Gazette_SSC%20_%20II%201ST%20ANNUAL_SCIENCE_26-DUQ3s44g.pdf")],
           "detail": "https://api.bisesuksindh.edu.pk/Result/GetResultForStudent"},
          note="gazette seat numbers + result API per seat (name, school, total; no subject marks)"),
    Board("KHI", "BSE Karachi", "Sindh", "unavailable", note="Cloudflare Turnstile; only Class IX online"),
    Board("LRK", "BISE Larkana", "Sindh", "gazette",
          {"gazette": "https://www.result.pk/downloads/2026/results/bise-larkana-ssc-matric-science-and-general-group-result-2026-gazette.pdf",
           "detail": "https://biselrk.com/results"},
          ranges=((214000, 299999),),
          note="gazette seat numbers + detail lookups -> MySQL"),
    Board("SBA", "BISE Shaheed Benazirabad", "Sindh", "unavailable", note="site's database server is down"),
    Board("MPK", "BISE Mirpurkhas", "Sindh", "unavailable", note="website offline"),
    # ---------------- AJK + Balochistan (Excel) ----------------
    Board("AJK", "AJK BISE Mirpur", "AJK", "lookup",
          {"lookup": "https://sscresult.ajkbise.net/SSC-II/index.php"},
          ranges=((100001, 199999), (700001, 700999))),
    Board("QTA", "BBISE Quetta", "Balochistan", "lookup",
          {"lookup": "https://result.bbise.edu.pk/Results/SSC"}, ranges=((800001, 899999),)),
]}

ACTIVE = [b for b in BOARDS.values() if b.method != "unavailable"]
