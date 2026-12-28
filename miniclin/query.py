"""Counts only. Nothing here returns a patient row or a patient key."""
MIN_COUNT = 10
REFUSAL = "Refused: fewer than 10 patients match."


def safe(n):
    """0 to 9 all get the same reply, so zero is not revealed either."""
    if n < MIN_COUNT:
        return {"status": "refused", "count": None, "message": REFUSAL}
    return {"status": "ok", "count": n, "message": None}


def count_patients(con, diagnosis=None, drug=None, lab=None, above=None, below=None,earlier=None):
    if lab is None and (above is not None or below is not None):
        raise ValueError("Choose a lab test before setting a value.")
    sql, args = "SELECT count(*) FROM patients p WHERE true", []
    if diagnosis:
        sql += " AND p.patient_key IN (SELECT patient_key FROM conditions WHERE code = ?)"
        args.append(diagnosis)
    if drug:
        sql += (" AND p.patient_key IN (SELECT patient_key FROM medications "
                "WHERE list_contains(string_split(drug, ' + '), ?))")
        args.append(drug.strip().lower())
    if lab:
        sql += " AND p.patient_key IN (SELECT patient_key FROM observations WHERE code = ?"
        args.append(lab)
        if above is not None:
            sql += " AND value_num > ?"
            args.append(above)
        if below is not None:
            sql += " AND value_num < ?"
            args.append(below)
        sql += ")"
        
    if earlier is None:
        return safe(con.execute(sql, args).fetchone()[0])
    # Guard: compare the matching group with every group already answered.
    listing = sql.replace("count(*)", "p.patient_key", 1)
    group = frozenset(key for (key,) in con.execute(listing, args).fetchall())
    result = safe(len(group))
    if result["status"] == "ok":
        if any(0 < len(group ^ old) < MIN_COUNT for old in earlier):
            return {"status": "refused", "count": None,
                    "message": "Refused: too close to an earlier query."}
        if group not in earlier:
            earlier.append(group)
    return result


def research_question(con, diagnosis="44054006", drug="metformin", lab="4548-4",
                      above=5.7, min_age=18):
    counts = con.execute("""
        WITH dx AS (SELECT DISTINCT patient_key FROM conditions WHERE code = ?),
        starts AS (
            SELECT patient_key, min(start_date) AS first_day,
                   arg_min(age_at_start, start_date) AS age
            FROM medications
            WHERE list_contains(string_split(drug, ' + '), ?) GROUP BY 1),
        high AS (
            SELECT DISTINCT s.patient_key
            FROM starts s JOIN observations o
              ON o.patient_key = s.patient_key AND o.test_date > s.first_day
            WHERE o.code = ? AND o.value_num > ?)
        SELECT count(*), count(s.first_day), count(*) FILTER (WHERE s.age >= ?),
               count(*) FILTER (WHERE s.age >= ? AND h.patient_key IS NOT NULL)
        FROM dx LEFT JOIN starts s ON s.patient_key = dx.patient_key
                LEFT JOIN high h ON h.patient_key = dx.patient_key
        """, [diagnosis, drug, lab, above, min_age, min_age]).fetchone()
    labels = ["Type 2 diabetes", "Started metformin", f"Aged {min_age} or over at start",
              f"HbA1c above {above}% on a later day"]
    steps, last_shown = [], None
    for label, n in reversed(list(zip(labels, counts))):
        visible = n >= MIN_COUNT and (last_shown is None or n - last_shown >= MIN_COUNT)
        steps.append({"label": label, "count": n if visible else None})
        if visible:
            last_shown = n
    return {"answer": safe(counts[-1]), "steps": steps[::-1]}