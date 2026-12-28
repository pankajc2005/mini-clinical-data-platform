"""Read-only query API and page. Fixed filters, never free SQL."""
from pathlib import Path

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from .sandbox import try_lab

from .query import MIN_COUNT, count_patients, research_question

FILTERS = {"diagnosis", "drug", "lab", "above", "below"}
PAGE = Path(__file__).with_name("page.html")


def load_options(con):
    """Only list choices shared by enough patients: a rare name is a clue too."""
    diagnoses = con.execute("""
        SELECT code, min(description) FROM conditions GROUP BY code
        HAVING count(DISTINCT patient_key) >= ? ORDER BY 2""", [MIN_COUNT]).fetchall()
    drugs = con.execute("""
        SELECT name FROM (SELECT patient_key, unnest(string_split(drug, ' + ')) AS name
                          FROM medications)
        GROUP BY name HAVING count(DISTINCT patient_key) >= ? ORDER BY 1""",
                        [MIN_COUNT]).fetchall()
    labs = con.execute("""
        SELECT code, min(description), min(unit) FROM observations
        WHERE value_num IS NOT NULL GROUP BY code
        HAVING count(DISTINCT patient_key) >= ? ORDER BY 2""", [MIN_COUNT]).fetchall()
    return {"diagnoses": [{"code": c, "name": n} for c, n in diagnoses],
            "drugs": [n for (n,) in drugs],
            "labs": [{"code": c, "name": n, "unit": u} for c, n, u in labs]}


def create_app(database):
    con = duckdb.connect(str(database), read_only=True)
    options = load_options(con)
    earlier = []
    app = FastAPI(title="Mini Clinical Data Platform")

    @app.get("/")
    def page():
        return FileResponse(PAGE)

    @app.get("/api/options")
    def get_options():
        return options

    @app.get("/api/research-question")
    def get_research_question():
        return research_question(con.cursor())

    @app.get("/api/count")
    def get_count(request: Request, diagnosis: str | None = None, drug: str | None = None,
                  lab: str | None = None, above: float | None = None,
                  below: float | None = None, guard: bool = False):
        if set(request.query_params) - FILTERS:
            raise HTTPException(400, f"Unknown filter. Allowed: {', '.join(sorted(FILTERS))}")
        try:
         return count_patients(con.cursor(), diagnosis, drug, lab, above, below,
                                  earlier if guard else None)
        except ValueError as error:
            raise HTTPException(400, str(error))

    @app.get("/api/report")
    def get_report():
        rows = con.cursor().execute(
            "SELECT file, kind, rule, row_count FROM rule_report").fetchall()
        return [{"file": f, "kind": k, "rule": r,
                 "rows": None if 0 < n < MIN_COUNT else n} for f, k, r, n in rows]

    return app