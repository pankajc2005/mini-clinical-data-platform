"""Send one test row through the real pipeline, in a temporary folder of made-up patients."""
import csv
import tempfile
from pathlib import Path

import duckdb

from .pipeline import run
from .query import research_question

BASE = [f"demo-{i:02}" for i in range(12)]   # already meet every condition
TESTER = "demo-tester"                       # meets all of them except the HbA1c
METFORMIN = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"


def _write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header.split(",")] + rows)


def try_lab(value, unit, date, known=True):
    people = BASE + [TESTER]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        _write(folder / "patients.csv", "Id,BIRTHDATE,DEATHDATE,GENDER",
               [[p, "1960-05-01", "", "F"] for p in people])
        _write(folder / "conditions.csv", "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
               [["2014-01-01", "", p, f"visit-{p}", "44054006", "Diabetes"] for p in people])
        _write(folder / "medications.csv",
               "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION",
               [["2015-01-01T09:00:00Z", "", p, "payer", f"visit-{p}", "860975", METFORMIN]
                for p in people])
        tests = [["2015-06-01T09:00:00Z", p, f"visit-{p}", "4548-4", "Baseline",
                  "6.9", "%", "numeric"] for p in BASE]
        tests.append([date, TESTER if known else "demo-unknown", "visit-test", "4548-4",
                      "Test row", value, unit, "numeric"])
        _write(folder / "observations.csv",
               "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE", tests)

        result = run(folder, folder / "out", b"sandbox-only")
        con = duckdb.connect(str(result["database"]), read_only=True)
        try:
            removed = con.execute("SELECT rule FROM rejects").fetchone()
            stored = con.execute("SELECT value_num FROM observations "
                                 "WHERE description = 'Test row'").fetchone()
            answer = research_question(con)["answer"]["count"]
        finally:
            con.close()
    return {"removed": removed[0] if removed else None,
            "stored": stored[0] if stored else None,
            "counted": answer == len(BASE) + 1}