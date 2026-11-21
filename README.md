# BISE 2026 Matric Result Crawlers (ADMS project)

Python crawlers that collect **2026 Matric (SSC) results** from Pakistani education
boards and store them in a different database/file format per region:

| Region | Storage | Where the output goes |
|---|---|---|
| Punjab + Federal | MS Access (`.accdb`) | `data/output/access/punjab_federal_matric_results.accdb` |
| Multan (MTN) | CSV (`.csv`) | `data/output/csv/multan.csv` |
| KPK | Plain text (tab-separated `.txt`) | `data/output/txt/<BOARD>_matric_results.txt` |
| Sindh | MySQL / MariaDB | database `bise_results`, tables `results` + `subject_marks` |
| AJK + Balochistan | Excel (`.xlsx`) | `data/output/excel/<BOARD>_matric_results.xlsx` |

## How results are collected

Two kinds of crawler:

1. **Gazette crawlers** (`bise/boards/gazettes.py`) – some boards publish the whole result
   as a PDF "gazette". The crawler downloads it once and reads every page with
   `pdfplumber`, turning each line into a student record using regular expressions.
   Gujranwala's two-column layout is handled by splitting each page into halves and
   using the vertical position of every line.
2. **Lookup crawlers** (`bise/boards/crawlers.py`) – other boards only have a "type your roll
   number" page. The crawler sends the same request the web page would send, one roll
   number at a time, and reads the answer (HTML table, JSON, …). Each board needs its own
   small class because every site is different (CSRF tokens, ASP.NET view-state, AJAX
   endpoints, rate limits).

Every crawler produces the same `StudentResult` object (`bise/models.py`), so the
four storage back-ends (`bise/storage/`) don't care which board the data came from.

### Being a polite crawler
* Minimum 1.5–3 s between requests (`bise/http.py`), automatic retry with back-off.
* Stops a range after 200 empty roll numbers in a row.
* Saves progress to `data/state/<BOARD>.json` – re-running continues where it stopped.
* Date of birth is shown by some boards but is **not stored**.

### Multan (MTN) detail lookups
The gazette gives names, marks and status without a CAPTCHA. Subject-wise marks come
from the online result card, which requires solving reCAPTCHA v2 locally; Google
rate-limits repeated audio solves per IP. To avoid being blocked:

* solves are paced ~20 s apart with jitter, and a run stops after 50 solves
  (`MTN_SOLVE_INTERVAL` / `MTN_SOLVES_PER_RUN` can override these — slower is safer)
* if Google replies "take a break or change your ip", wait at least 30–60 minutes
  (overnight is safest) before retrying; every retry while blocked extends the ban
* progress is checkpointed, so short sessions with breaks are cheap
* there is no public MTN results API; the gazette is the only bulk source

If you are using **OpenCode**, read `opencode.md` (loaded automatically via
`AGENTS.md`) before continuing the MTN run — it has the exact slow-start command,
ban-response rules, and data-sharing steps for a collaborator on a clean IP.

### Sargodha (SGD)
The online portal asks for each student's B-Form number, but the board publishes a
**public 2026 SSC gazette PDF** — the same data with no CAPTCHA or personal ID. It is a
3-column `ROLL NO / NAME / RESULT` table; the parser splits the columns, strips the
watermark, and keeps institution headers plus compartment/failure statuses. Full run:

```bash
.venv/bin/python crawl.py run SGD        # ~101k students -> data/output/csv/sargodha.csv
.venv/bin/python crawl.py run SGD --pages 198-200   # quick test
.venv/bin/python tools/test_sgd.py       # parser tests
```

### Boards that are not crawled, and why
CAPTCHAs, Cloudflare Turnstile and "enter the student's B-Form number" checks exist to
stop automated access, so this project does **not** bypass them. `python crawl.py list`
shows every surveyed board with the reason it is unavailable.

## Setup (Manjaro / Arch Linux)

```bash
sudo pacman -S --needed mariadb jre-openjdk-headless
sudo mariadb-install-db --user=mysql --basedir=/usr --datadir=/var/lib/mysql
sudo systemctl enable --now mariadb
sudo mariadb -e "CREATE DATABASE bise_results CHARACTER SET utf8mb4;
  CREATE USER 'bise'@'localhost' IDENTIFIED BY 'your-password';
  GRANT ALL ON bise_results.* TO 'bise'@'localhost';"

python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                   # then put your MySQL password in .env
```

On **Windows** the Access part uses `pyodbc` + the Microsoft Access Database Engine instead
of Java (create an empty `.accdb` in Access first).

## Usage

```bash
.venv/bin/python crawl.py list                         # all boards + status
.venv/bin/python crawl.py run HYD SKR                  # gazette boards
.venv/bin/python crawl.py run RWP --pages 1495-1504    # quick test on a few PDF pages
.venv/bin/python crawl.py run AJK                      # lookup board, its known roll ranges
.venv/bin/python crawl.py run QTA --from 800001 --to 800500
.venv/bin/python crawl.py run BNU --limit 50           # KPK hybrid: gazette rolls -> e-DMC subject marks -> TXT
.venv/bin/python crawl.py run LRK --limit 50           # Sindh: gazette OCR -> MySQL
.venv/bin/python crawl.py run MTN --limit 50           # Multan: gazette + reCAPTCHA detail -> CSV
.venv/bin/python crawl.py run LHR --limit 50           # Punjab hybrid: gazette rolls -> detail card -> MS Access
.venv/bin/python crawl_lhr_detail.py --limit 50        # Lahore standalone detail crawler with OCR -> MS Access
.venv/bin/python crawl_lhr_detail.py --roll 100001     # Single student scorecard lookup
.venv/bin/python crawl.py probe FSD --from 100001 --to 900001 --step 50000
.venv/bin/python crawl.py run --all                    # everything (takes many hours)
```

## Project layout

```
crawl.py                 command-line entry point
bise/models.py           StudentResult / SubjectMark – the common data shape
bise/http.py             polite HTTP session (delay, retries, downloads)
bise/boards/registry.py  every board: region, method, URLs, roll ranges, notes
bise/boards/gazettes.py  PDF gazette parsers (RWP, GRW, HYD, SKR, LHR, BNU, LRK)
bise/boards/lookup.py    base class for roll-number crawlers (loop, resume)
bise/boards/crawlers.py  one class per lookup board
bise/storage/            access_store, csv_store, txt_store, mysql_store, excel_store, router
tools/setup_ucanaccess.sh
```
