"""Sindh boards -> MySQL / MariaDB (tables `results` and `subject_marks`)."""
import os

import pymysql

from bise.models import StudentResult

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS results (
        board VARCHAR(10) NOT NULL, year SMALLINT NOT NULL, exam VARCHAR(40),
        roll_no VARCHAR(20) NOT NULL, name VARCHAR(120), father_name VARCHAR(120),
        `group` VARCHAR(60), institution VARCHAR(200), total_marks INT,
        obtained_marks INT, grade VARCHAR(10), status VARCHAR(40),
        PRIMARY KEY (board, year, roll_no)
    ) CHARACTER SET utf8mb4""",
    """CREATE TABLE IF NOT EXISTS subject_marks (
        board VARCHAR(10) NOT NULL, roll_no VARCHAR(20) NOT NULL,
        subject VARCHAR(80) NOT NULL, total INT, obtained INT, grade VARCHAR(10),
        PRIMARY KEY (board, roll_no, subject)
    ) CHARACTER SET utf8mb4""",
]


class MySQLStore:
    def __init__(self):
        self.conn = pymysql.connect(
            host=os.getenv("MYSQL_HOST", "localhost"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            user=os.getenv("MYSQL_USER", "bise"),
            password=os.environ["MYSQL_PASSWORD"],
            database=os.getenv("MYSQL_DB", "bise_results"),
            charset="utf8mb4",
        )
        with self.conn.cursor() as c:
            for stmt in SCHEMA:
                c.execute(stmt)
        self.conn.commit()

    def save(self, results: list[StudentResult]) -> None:
        cols = ", ".join(f"`{c}`" for c in StudentResult.COLUMNS)
        ph = ", ".join(["%s"] * len(StudentResult.COLUMNS))
        with self.conn.cursor() as c:
            c.executemany(f"REPLACE INTO results ({cols}) VALUES ({ph})", [r.row() for r in results])
            c.executemany("REPLACE INTO subject_marks VALUES (%s,%s,%s,%s,%s,%s)",
                          [s for r in results for s in r.subject_rows()])
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
