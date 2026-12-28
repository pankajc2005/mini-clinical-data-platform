"""Independent check of the research answer. Standard library only."""
import csv
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

folder = Path(sys.argv[1])


def rows(name):
    with open(folder / f"{name}.csv", encoding="utf-8-sig", newline="") as f:
        yield from csv.DictReader(f)


def day(text):
    return date.fromisoformat(text[:10])  # date as written, no timezone change


def age_on(born, when):
    return when.year - born.year - ((when.month, when.day) < (born.month, born.day))


birth = {r["Id"]: day(r["BIRTHDATE"]) for r in rows("patients")}
orphans, drugs, units = Counter(), Counter(), defaultdict(Counter)
diabetic, diabetic_by_word, first = set(), set(), {}

for r in rows("conditions"):
    orphans["conditions"] += r["PATIENT"] not in birth
    if r["CODE"] == "44054006":
        diabetic.add(r["PATIENT"])
    if "diabet" in r["DESCRIPTION"].lower():
        diabetic_by_word.add(r["PATIENT"])

for r in rows("medications"):
    orphans["medications"] += r["PATIENT"] not in birth
    drugs[r["DESCRIPTION"]] += 1
    if "metformin" in r["DESCRIPTION"].lower():
        d = day(r["START"])
        first[r["PATIENT"]] = min(d, first.get(r["PATIENT"], d))

tests, not_numbers, blank_values = defaultdict(list), 0, 0
for r in rows("observations"):
    orphans["observations"] += r["PATIENT"] not in birth
    units[r["CODE"], r["TYPE"]][r["UNITS"]] += 1
    blank_values += not r["VALUE"].strip()
    if r["TYPE"] == "numeric":
        try:
            value = float(r["VALUE"])
        except ValueError:
            not_numbers += 1
            continue
        if r["CODE"] == "4548-4":
            tests[r["PATIENT"]].append((day(r["DATE"]), value))

started = {p for p in first if p in birth}
adults = {p for p in started if age_on(birth[p], first[p]) >= 18}
high_after = {p for p in started if any(d > first[p] and v > 5.7 for d, v in tests[p])}

print("Type 2 diabetes:              ", len(diabetic & birth.keys()))
print("+ started metformin:          ", len(diabetic & started))
print("+ aged 18 or over at start:   ", len(diabetic & adults))
print("+ HbA1c > 5.7 on a later day: ", len(diabetic & adults & high_after), "<-- ANSWER")

same_day = {p for p in started if any(d >= first[p] and v > 5.7 for d, v in tests[p])}
at_least = {p for p in started if any(d > first[p] and v >= 5.7 for d, v in tests[p])}
year_only = {p for p in started if first[p].year - birth[p].year >= 18}
print("\nWhat common mistakes would give:")
print("  counting same-day tests:    ", len(diabetic & adults & same_day))
print("  counting exactly 5.7:       ", len(diabetic & adults & at_least))
print("  year minus year for age:    ", len(diabetic & year_only & high_after))
print("  matching the word diabetes: ", len(diabetic_by_word & adults & high_after))
print("  ignoring the diagnosis:     ", len(adults & high_after))

print("\nUnknown patients:", dict(orphans))
print("Blank values:", blank_values, "| numeric rows that are not numbers:", not_numbers)
print("\nTests with a blank unit or more than one unit:")
for (code, kind), found in sorted(units.items()):
    if len(found) > 1 or "" in found:
        print(" ", code, kind, dict(found))
print("\nDrug names:")
for name in sorted(drugs, key=str.lower):
    print(" ", name)