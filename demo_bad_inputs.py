"""Show how the platform responds to bad inputs: python demo_bad_inputs.py"""
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from miniclin.api import create_app
from miniclin.query import research_question
from tests.test_pipeline import IDS, a1c, build, dx

LATER = "2016-01-01T09:00:00Z"
CASES = [
    ("HbA1c in mmol/mol (39)", a1c(IDS[0], "39", "mmol/mol", LATER)),
    ("HbA1c in an unknown unit (mg/dL)", a1c(IDS[0], "6.9", "mg/dL", LATER)),
    ("mmol/mol number labelled as % (48)", a1c(IDS[0], "48", "%", LATER)),
    ("Impossible date (30 February)", a1c(IDS[0], when="2021-02-30T09:00:00Z")),
    ("Record for an unknown patient", a1c("ghost-999")),
    ("Exact repeat of a row", a1c(IDS[0])),
]

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    print("Test folder: 12 made-up patients who all match the research question\n")
    for number, (title, row) in enumerate(CASES, 1):
        folder = Path(tmp) / str(number)
        folder.mkdir()
        con = build(folder, observations=[row])
        logged = con.execute("SELECT rule, record_no FROM rejects").fetchall()
        if logged:
            result = f"removed and logged as '{logged[0][0]}' (record {logged[0][1]})"
        else:
            low = con.execute("SELECT min(value_num) FROM observations").fetchone()[0]
            result = f"converted to {low:.2f} %"
        count = research_question(con)["answer"]["count"]
        print(f"{number}. {title}\n   {result}; answer stays {count}\n")
        con.close()

    folder = Path(tmp) / "query"
    folder.mkdir()
    build(folder, conditions=[dx(IDS[0], "123", "Rare disease")]).close()
    api = TestClient(create_app(folder / "out" / "research.duckdb"))
    print("7. Query that matches one patient")
    print("  ", api.get("/api/count", params={"diagnosis": "123"}).json()["message"])
    print("\n8. Query that matches nobody (same reply, so zero is not revealed)")
    print("  ", api.get("/api/count", params={"diagnosis": "none"}).json()["message"])
    print("\n9. Query by patient ID")
    print("  ", api.get("/api/count", params={"patient_key": "P_1"}).json()["detail"])