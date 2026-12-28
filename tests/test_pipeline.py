"""Every trap and bad input, tested on small made-up folders."""
import csv
from collections import Counter

import duckdb
import pytest
from fastapi.testclient import TestClient

from miniclin.api import create_app
from miniclin.drugs import generic_name
from miniclin.pipeline import run
from miniclin.query import REFUSAL, count_patients, research_question

KEY = b"test-key"
IDS = [f"real-{i:02}" for i in range(12)]
X = "real-extra"

def test_two_close_queries_are_refused(tmp_path):
    con, earlier = build(tmp_path, [person(X)]), []
    assert count_patients(con, earlier=earlier)["count"] == 13
    assert count_patients(con, diagnosis="44054006", earlier=earlier)["status"] == "refused"
    assert count_patients(con, diagnosis="44054006")["count"] == 12

def person(pid, born="1960-05-01"):
    return [pid, born, "", f"999-{pid}", f"First-{pid}", f"Last-{pid}", f"1 Street {pid}", "F"]


def dx(pid, code="44054006", text="Diabetes"):
    return ["2014-01-01", "", pid, f"enc-{pid}", code, text]


def med(pid, start="2015-01-01T23:30:00Z"):
    return [start, "", pid, "payer-1", f"enc-{pid}", "860975",
            "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"]


def a1c(pid, value="6.9", unit="%", when="2015-06-01T02:00:00Z"):
    return [when, pid, f"enc-{pid}", "4548-4", "Hemoglobin A1c", value, unit, "numeric"]


def write(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([header.split(",")] + rows)


def build(tmp_path, patients=(), conditions=(), medications=(), observations=(),
          key=KEY, out="out"):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    write(data / "patients.csv", "Id,BIRTHDATE,DEATHDATE,SSN,FIRST,LAST,ADDRESS,GENDER",
          [person(i) for i in IDS] + list(patients))
    write(data / "conditions.csv", "START,STOP,PATIENT,ENCOUNTER,CODE,DESCRIPTION",
          [dx(i) for i in IDS] + list(conditions))
    write(data / "medications.csv", "START,STOP,PATIENT,PAYER,ENCOUNTER,CODE,DESCRIPTION",
          [med(i) for i in IDS] + list(medications))
    write(data / "observations.csv",
          "DATE,PATIENT,ENCOUNTER,CODE,DESCRIPTION,VALUE,UNITS,TYPE",
          [a1c(i) for i in IDS] + list(observations))
    return duckdb.connect(str(run(data, tmp_path / out, key)["database"]), read_only=True)


def with_extra(tmp_path, test, born="1960-05-01", code="44054006"):
    return build(tmp_path, [person(X, born)], [dx(X, code)], [med(X)], [test])


def answer(con):
    return research_question(con)["answer"]["count"]


def rules(con):
    return Counter(r for (r,) in con.execute("SELECT rule FROM rejects").fetchall())


@pytest.mark.parametrize("name,test,born,code", [
    ("same day as metformin", a1c(X, when="2015-01-01T23:59:00Z"), "1960-05-01", "44054006"),
    ("exactly 5.7", a1c(X, "5.7"), "1960-05-01", "44054006"),
    ("one day before turning 18", a1c(X), "1997-01-02", "44054006"),
    ("prediabetes only", a1c(X), "1960-05-01", "15777000"),
    ("unit we do not know", a1c(X, "6.9", "mg/dL"), "1960-05-01", "44054006"),
    ("mmol/mol number labelled %", a1c(X, "48", "%"), "1960-05-01", "44054006"),
])
def test_patient_is_not_counted(tmp_path, name, test, born, code):
    assert answer(with_extra(tmp_path, test, born, code)) == 12


@pytest.mark.parametrize("name,test,born", [
    ("next day, minutes after midnight", a1c(X, when="2015-01-02T00:05:00Z"), "1960-05-01"),
    ("18th birthday", a1c(X), "1997-01-01"),
    ("39 mmol/mol is 5.72%", a1c(X, "39", "mmol/mol"), "1960-05-01"),
])
def test_patient_is_counted(tmp_path, name, test, born):
    assert answer(with_extra(tmp_path, test, born)) == 13


def test_bad_rows_are_logged_without_real_ids(tmp_path):
    con = build(
        tmp_path,
        conditions=[dx(IDS[0], "1.63E+08", "Obesity"), ["2014-01-01"]],
        observations=[a1c(IDS[0], when="2021-02-30T10:00:00Z"),
                      a1c(IDS[0], when="2999-01-01T10:00:00Z"),
                      a1c("ghost-999"), a1c(IDS[0]), a1c(IDS[0], "", when="2016-01-01")])
    assert rules(con) == {"excel_damaged_code": 1, "malformed_row": 1, "impossible_date": 2,
                          "unknown_patient": 1, "duplicate_row": 1, "blank_value": 1}
    logged = str(con.execute("SELECT * FROM rejects").fetchall())
    assert "ghost" not in logged and "real-" not in logged
    assert answer(con) == 12


def test_every_row_is_accounted_for(tmp_path):
    con = build(tmp_path, observations=[a1c("ghost-999"), a1c(IDS[0])])
    for name in ("patients", "conditions", "medications", "observations"):
        total = dict(con.execute("SELECT kind, sum(row_count) FROM rule_report "
                                 "WHERE file = ? GROUP BY 1", [name]).fetchall())
        assert total["read"] == total["kept"] + total.get("removed", 0)


def test_query_for_one_patient_is_refused(tmp_path):
    con = build(tmp_path, conditions=[dx(IDS[0], "123", "Rare disease")])
    path = con.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()[0]
    api = TestClient(create_app(path))
    one = api.get("/api/count", params={"diagnosis": "123"}).json()
    nobody = api.get("/api/count", params={"diagnosis": "no-such-code"}).json()
    assert one == nobody and one["message"] == REFUSAL
    assert api.get("/api/count", params={"patient_key": "P_1"}).status_code == 400
    assert api.get("/api/count", params={"diagnosis": "44054006"}).json()["count"] == 12
    assert "Rare disease" not in api.get("/api/options").text


def test_new_key_changes_ids_and_dates_but_not_the_answer(tmp_path):
    first, again = build(tmp_path, out="a"), build(tmp_path, out="b")
    other = build(tmp_path, key=b"another-key", out="c")
    sql = "SELECT patient_key, birth_date FROM patients ORDER BY 1"
    rows = first.execute(sql).fetchall()
    assert rows == again.execute(sql).fetchall()
    assert not {k for k, _ in rows} & {k for k, _ in other.execute(sql).fetchall()}
    assert answer(first) == answer(other) == 12


def test_run_fails_if_a_real_name_would_leak(tmp_path):
    with pytest.raises(RuntimeError, match="Real identifier"):
        build(tmp_path, conditions=[dx(IDS[0], "555", f"Last-{IDS[1]}")])
    assert not (tmp_path / "out" / "research.duckdb").exists()


@pytest.mark.parametrize("text,expected", [
    ("NDA020800 0.3 ML Epinephrine 1 MG/ML Auto-Injector", "epinephrine"),
    ("1 ML heparin sodium  porcine 5000 UNT/ML Injection", "heparin"),
    ("Acetaminophen/Hydrocodone", "acetaminophen + hydrocodone"),
    ("Vitamin B 12 5 MG/ML Injectable Solution", "vitamin b 12"),
    ("ferrous sulfate 325 MG Oral Tablet", "ferrous sulfate"),
    ("Yaz 28 Day Pack", "drospirenone + ethinyl estradiol"),
])
def test_generic_names(text, expected):
    assert generic_name(text) == expected