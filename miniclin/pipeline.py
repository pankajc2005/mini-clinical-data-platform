"""Raw CSV folder -> clean, private research.duckdb.

Raw data lives only in a temporary database that is deleted after the run.
"""
import csv
import hashlib
import hmac
import tempfile
from pathlib import Path

import duckdb

from .drugs import generic_name

REQUIRED = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE"],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "PAYER", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION",
                     "VALUE", "UNITS", "TYPE"],
}
EVENTS = {"conditions": "START", "medications": "START", "observations": "DATE"}
IDENTIFYING = ["Id", "SSN", "DRIVERS", "PASSPORT", "FIRST", "LAST", "MAIDEN",
               "BIRTHPLACE", "ADDRESS", "CITY"]

# LOINC code -> the one unit we keep. Other tests use their most common unit.
CANONICAL = [
    ("4548-4", "%"), ("10834-0", "g/dL"), ("1742-6", "U/L"), ("1920-8", "U/L"),
    ("6768-6", "U/L"), ("33914-3", "mL/min/{1.73_m2}"),
]
# code, incoming unit, multiply by, then add
CONVERSIONS = [
    ("4548-4", "mmol/mol", 0.09148, 2.152),   # NGSP master equation
    ("10834-0", "g/L", 1.0, 0.0),
    ("1742-6", "[iU]/L", 1.0, 0.0),
    ("1920-8", "[iU]/L", 1.0, 0.0),
    ("6768-6", "[iU]/L", 1.0, 0.0),
    ("33914-3", "mL/min", 1.0, 0.0),          # this LOINC code is already per 1.73 m2
]
PLAUSIBLE = [("4548-4", 2.0, 25.0), ("10834-0", 0.1, 10.0)]


def _q(text):
    return str(text).replace("'", "''")


def _day(col):
    """Calendar date exactly as written. No timezone conversion."""
    return (f"TRY_CAST(CASE WHEN regexp_matches(trim({col}), "
            f"'^[0-9]{{4}}-[0-9]{{2}}-[0-9]{{2}}($|[T ])') "
            f"THEN substr(trim({col}), 1, 10) END AS DATE)")


def _token(prefix, col, key):
    """Keyed, repeatable made-up ID, calculated inside the database."""
    k = hashlib.sha256(key).hexdigest()
    return (f"CASE WHEN nullif(trim({col}), '') IS NULL THEN NULL ELSE '{prefix}_' || "
            f"substr(sha256('{k}' || sha256('{k}' || lower(trim({col})))), 1, 16) END")


def _count(con, sql):
    return con.execute(sql).fetchone()[0]


def load(con, folder, name):
    path = folder / f"{name}.csv"
    if not path.is_file():
        raise SystemExit(f"Missing file: {name}.csv")
    with open(path, encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f))
    missing = [c for c in REQUIRED[name] if c not in header]
    if missing:
        raise SystemExit(f"{name}.csv is missing columns: {missing}")
    columns = ", ".join(f"'{_q(c)}': 'VARCHAR'" for c in header)
    con.execute(f"""
        CREATE TABLE raw_{name} AS
        SELECT row_number() OVER () AS rec, *
        FROM read_csv('{_q(path)}', header=true, delim=',', quote='"', escape='"',
                      columns={{{columns}}}, store_rejects=true,
                      rejects_table='bad_{name}', rejects_scan='scan_{name}')""")
    return header


def stage_patients(con, header, key):
    cols = ", ".join(f'"{c}"' for c in header)
    gender = "trim(GENDER)" if "GENDER" in header else "NULL::VARCHAR"
    con.execute(f"""
        CREATE TABLE st_patients AS
        WITH a AS (
            SELECT *, row_number() OVER (PARTITION BY {cols} ORDER BY rec) AS dup_no,
                   nullif(lower(trim(Id)), '') AS pid
            FROM raw_patients)
        SELECT *, {gender} AS clean_gender,
               {_day('BIRTHDATE')} AS birth, {_day('DEATHDATE')} AS death,
               CASE WHEN dup_no > 1 THEN 'duplicate_row'
                    WHEN pid IS NULL THEN 'missing_patient_id'
                    WHEN row_number() OVER (PARTITION BY pid ORDER BY rec) > 1
                         THEN 'conflicting_patient_id' END AS reason
        FROM a""")

    def digest(purpose, pid):
        return hmac.new(key, f"{purpose}:{pid}".encode(), hashlib.sha256).hexdigest()

    ids = [r[0] for r in con.execute(
        "SELECT pid FROM st_patients WHERE reason IS NULL").fetchall()]
    con.execute("CREATE TABLE key_map (pid VARCHAR, pkey VARCHAR, day_shift INTEGER)")
    if ids:
        con.executemany("INSERT INTO key_map VALUES (?, ?, ?)", [
            (p, "P_" + digest("id", p)[:16], 30 + int(digest("shift", p), 16) % 366)
            for p in ids])
    con.execute("""
        CREATE TABLE people AS
        SELECT s.pid, k.pkey, k.day_shift, s.birth, s.death, s.clean_gender AS gender
        FROM st_patients s JOIN key_map k ON s.pid = k.pid WHERE s.reason IS NULL""")


def stage_events(con, name, header):
    cols = ", ".join(f'"{c}"' for c in header)
    date_col = f'"{EVENTS[name]}"'
    con.execute(f"""
        CREATE TABLE st_{name} AS
        WITH a AS (
            SELECT *, row_number() OVER (PARTITION BY {cols} ORDER BY rec) AS dup_no,
                   nullif(lower(trim(PATIENT)), '') AS pid,
                   {_day(date_col)} AS event_day,
                   nullif(trim(CODE), '') AS clean_code
            FROM raw_{name})
        SELECT a.*, p.pkey, p.day_shift, p.birth, p.death,
               CASE WHEN dup_no > 1 THEN 'duplicate_row'
                    WHEN a.pid IS NULL THEN 'missing_patient_id'
                    WHEN p.pid IS NULL THEN 'unknown_patient'
                    WHEN nullif(trim({date_col}), '') IS NULL THEN 'missing_date'
                    WHEN event_day IS NULL OR event_day < DATE '1850-01-01'
                         OR event_day > current_date THEN 'impossible_date'
                    WHEN clean_code IS NULL THEN 'missing_code'
                    WHEN regexp_matches(clean_code, '^[0-9.]+[eE][+][0-9]+$')
                         THEN 'excel_damaged_code' END AS reason
        FROM a LEFT JOIN people p ON a.pid = p.pid""")


def normalize_labs(con):
    con.execute("CREATE TABLE canon (code VARCHAR, unit VARCHAR)")
    con.executemany("INSERT INTO canon VALUES (?, ?)", CANONICAL)
    con.execute("CREATE TABLE conv (code VARCHAR, unit VARCHAR, mul DOUBLE, plus DOUBLE)")
    con.executemany("INSERT INTO conv VALUES (?, ?, ?, ?)", CONVERSIONS)
    con.execute("CREATE TABLE plausible (code VARCHAR, lo DOUBLE, hi DOUBLE)")
    con.executemany("INSERT INTO plausible VALUES (?, ?, ?)", PLAUSIBLE)
    con.execute("""
        CREATE TABLE lab AS
        SELECT s.*, TRY_CAST(trim(VALUE) AS DOUBLE) AS num,
               CASE WHEN lower(trim(UNITS)) IN ('', 'null') THEN NULL
                    ELSE trim(UNITS) END AS unit,
               (coalesce(lower(trim(TYPE)), '') = 'numeric'
                OR clean_code IN (SELECT code FROM canon)) AS is_num
        FROM st_observations s""")
    con.execute("""
        CREATE TABLE common_unit AS
        SELECT clean_code AS code, mode(unit) AS unit
        FROM lab WHERE reason IS NULL AND is_num GROUP BY 1""")
    con.execute("DROP TABLE st_observations")
    con.execute("""
        CREATE TABLE st_observations AS
        WITH j AS (
            SELECT l.* EXCLUDE (reason), l.reason AS first_reason,
                   coalesce(c.unit, m.unit) AS target, v.mul, v.plus, b.lo, b.hi
            FROM lab l
            LEFT JOIN canon c ON c.code = l.clean_code
            LEFT JOIN common_unit m ON m.code = l.clean_code
            LEFT JOIN conv v ON v.code = l.clean_code AND v.unit = l.unit
            LEFT JOIN plausible b ON b.code = l.clean_code),
        k AS (
            SELECT *, CASE WHEN NOT is_num THEN NULL
                           WHEN unit IS NOT DISTINCT FROM target THEN num
                           WHEN mul IS NOT NULL THEN num * mul + plus END AS std
            FROM j)
        SELECT *, CASE
            WHEN first_reason IS NOT NULL THEN first_reason
            WHEN nullif(trim(VALUE), '') IS NULL THEN 'blank_value'
            WHEN is_num AND (num IS NULL OR NOT isfinite(num)) THEN 'non_numeric_value'
            WHEN is_num AND std IS NULL THEN 'unknown_unit'
            WHEN is_num AND lo IS NOT NULL AND (std < lo OR std > hi)
                 THEN 'implausible_value' END AS reason
        FROM k""")


def publish(con, header, key):
    names = con.execute("SELECT DISTINCT DESCRIPTION FROM st_medications "
                        "WHERE DESCRIPTION IS NOT NULL").fetchall()
    con.execute("CREATE TABLE drug_map (description VARCHAR, drug VARCHAR)")
    if names:
        con.executemany("INSERT INTO drug_map VALUES (?, ?)",
                        [(n, generic_name(n)) for (n,) in names])

    def patient_token(prefix, *cols):
        found = [f"coalesce(trim(s.\"{c}\"), '')" for c in cols if c in header]
        joined = " || ' ' || ".join(found)
        return _token(prefix, f"({joined})", key) if found else "NULL::VARCHAR"

    con.execute(f"""CREATE TABLE pub.patients AS
        SELECT p.pkey AS patient_key,
               {patient_token('N', 'FIRST', 'LAST')} AS name_id,
               {patient_token('A', 'ADDRESS', 'CITY', 'ZIP')} AS address_id,
               {patient_token('S', 'SSN')} AS ssn_id,
               {patient_token('D', 'DRIVERS')} AS licence_id,
               {patient_token('T', 'PASSPORT')} AS passport_id,
               p.gender, p.birth - p.day_shift AS birth_date,
               p.death - p.day_shift AS death_date
        FROM people p JOIN st_patients s ON s.pid = p.pid AND s.reason IS NULL
        ORDER BY patient_key""")
    con.execute(f"""CREATE TABLE pub.conditions AS
        SELECT pkey AS patient_key, {_token('E', 'ENCOUNTER', key)} AS encounter_id,
               clean_code AS code, trim(DESCRIPTION) AS description,
               event_day - day_shift AS start_date,
               {_day('"STOP"')} - day_shift AS stop_date
        FROM st_conditions WHERE reason IS NULL""")
    # Age is calculated BEFORE shifting: leap days could otherwise change it.
    con.execute(f"""CREATE TABLE pub.medications AS
        SELECT pkey AS patient_key, {_token('E', 'ENCOUNTER', key)} AS encounter_id,
               {_token('Y', 'PAYER', key)} AS payer_id, clean_code AS code, m.drug,
               event_day - day_shift AS start_date,
               {_day('"STOP"')} - day_shift AS stop_date,
               year(event_day) - year(birth)
                 - CASE WHEN strftime(event_day, '%m%d') < strftime(birth, '%m%d')
                        THEN 1 ELSE 0 END AS age_at_start
        FROM st_medications s LEFT JOIN drug_map m ON s.DESCRIPTION = m.description
        WHERE reason IS NULL""")
    con.execute(f"""CREATE TABLE pub.observations AS
        SELECT pkey AS patient_key, {_token('E', 'ENCOUNTER', key)} AS encounter_id,
               clean_code AS code, trim(DESCRIPTION) AS description,
               event_day - day_shift AS test_date, std AS value_num,
               CASE WHEN is_num THEN NULL ELSE trim(VALUE) END AS value_text,
               CASE WHEN is_num THEN target ELSE unit END AS unit
        FROM st_observations WHERE reason IS NULL""")

    # The reject log never holds raw values or real IDs.
    con.execute("CREATE TABLE pub.rejects (file VARCHAR, record_no BIGINT, "
                "rule VARCHAR, patient_key VARCHAR)")
    con.execute("INSERT INTO pub.rejects SELECT 'patients', rec, reason, NULL "
                "FROM st_patients WHERE reason IS NOT NULL")
    for name in EVENTS:
        con.execute(f"INSERT INTO pub.rejects SELECT '{name}', rec, reason, pkey "
                    f"FROM st_{name} WHERE reason IS NOT NULL")
    for name in REQUIRED:
        con.execute(f"INSERT INTO pub.rejects SELECT DISTINCT '{name}', line, "
                    f"'malformed_row', NULL FROM bad_{name}")


def write_report(con):
    out = []
    for name in REQUIRED:
        read = (_count(con, f"SELECT count(*) FROM raw_{name}")
                + _count(con, f"SELECT count(DISTINCT line) FROM bad_{name}"))
        kept = _count(con, f"SELECT count(*) FROM pub.{name}")
        removed = con.execute("SELECT rule, count(*) FROM pub.rejects WHERE file = ? "
                              "GROUP BY 1 ORDER BY 1", [name]).fetchall()
        if read != kept + sum(n for _, n in removed):
            raise RuntimeError(f"{name}: rows do not add up")
        out += [(name, "read", "all rows", read), (name, "kept", "clean rows", kept)]
        out += [(name, "removed", rule, n) for rule, n in removed]

    def note(name, kind, rule, where):
        n = _count(con, f"SELECT count(*) FROM st_{name} WHERE reason IS NULL AND {where}")
        out.append((name, kind, rule, n))

    note("patients", "flagged", "birth date missing or invalid", "birth IS NULL")
    for name in EVENTS:
        note(name, "flagged", "dated after death, kept", "event_day > death")
        note(name, "flagged", "dated before birth, kept", "event_day < birth")
    stop = _day('"STOP"')
    for name in ("conditions", "medications"):
        note(name, "kept as is", "blank STOP, may be ongoing",
             "nullif(trim(\"STOP\"), '') IS NULL")
        note(name, "changed", "invalid STOP set to blank",
             f"nullif(trim(\"STOP\"), '') IS NOT NULL AND {stop} IS NULL")
        note(name, "flagged", "STOP before START, kept", f"{stop} < event_day")
    for name in ("medications", "observations"):
        note(name, "changed", "timestamp cut to calendar date",
             f"length(trim(\"{EVENTS[name]}\")) > 10")
    note("medications", "changed", "description replaced by generic name",
         "DESCRIPTION IS NOT NULL")
    note("observations", "changed", "unit converted or relabelled",
         "is_num AND unit IS DISTINCT FROM target")
    note("observations", "kept as is", "text result with no unit",
         "NOT is_num AND unit IS NULL")
    out.append(("medications", "flagged", "same prescription, only cost differs", _count(con, """
        SELECT count(*) - count(DISTINCT (pid, "START", coalesce("STOP", ''),
               coalesce(ENCOUNTER, ''), clean_code))
        FROM st_medications WHERE reason IS NULL""")))
    con.execute("CREATE TABLE pub.rule_report (file VARCHAR, kind VARCHAR, "
                "rule VARCHAR, row_count BIGINT)")
    con.executemany("INSERT INTO pub.rule_report VALUES (?, ?, ?, ?)", out)
    return out


def leak_check(con, headers):
    """Fail if any real identifier appears in any published text column."""
    parts = [f'SELECT trim("{c}") AS v FROM raw_patients'
             for c in IDENTIFYING if c in headers["patients"]]
    parts += [f"SELECT trim(ENCOUNTER) FROM raw_{name}" for name in EVENTS]
    parts.append("SELECT trim(PAYER) FROM raw_medications")
    con.execute("CREATE TABLE identifiers AS SELECT DISTINCT v FROM ("
                + " UNION ALL ".join(parts) + ") WHERE nullif(v, '') IS NOT NULL")
    columns = con.execute("SELECT table_name, column_name FROM duckdb_columns() "
                          "WHERE database_name = 'pub' AND data_type = 'VARCHAR'").fetchall()
    for table, col in columns:
        if _count(con, f'SELECT count(*) FROM pub."{table}" WHERE "{col}" IN '
                       "(SELECT v FROM identifiers)"):
            raise RuntimeError(f"Real identifier found in {table}.{col}")
    return len(columns)


def run(data, out, key):
    data, out = Path(data), Path(out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "research.duckdb"
    target.unlink(missing_ok=True)
    finished = False
    with tempfile.TemporaryDirectory() as tmp:
        con = duckdb.connect(str(Path(tmp) / "raw_store.duckdb"))
        try:
            headers = {name: load(con, data, name) for name in REQUIRED}
            stage_patients(con, headers["patients"], key)
            for name in EVENTS:
                stage_events(con, name, headers[name])
            normalize_labs(con)
            con.execute(f"ATTACH '{_q(target)}' AS pub")
            publish(con, headers["patients"], key)
            report = write_report(con)
            con.execute("COPY (SELECT * FROM pub.rejects ORDER BY file, record_no) "
                       f"TO '{_q(out / 'rejects.csv')}' (HEADER)")
            checked = leak_check(con, headers)
            units = con.execute("""
                SELECT clean_code, unit, count(*), round(median(num), 2), target,
                       round(median(std), 2)
                FROM st_observations
                WHERE reason IS NULL AND is_num AND clean_code IN (
                    SELECT clean_code FROM st_observations WHERE is_num AND reason IS NULL
                    GROUP BY 1 HAVING count(DISTINCT unit) > 1)
                GROUP BY ALL ORDER BY ALL""").fetchall()
            con.execute("DETACH pub")
            finished = True
        finally:
            con.close()
            if not finished:
                target.unlink(missing_ok=True)
    return {"database": target, "report": report, "units": units, "columns_checked": checked}