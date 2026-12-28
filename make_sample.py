"""Copy every second patient into a new folder: python make_sample.py <folder> <new folder>"""
import csv
import sys
from pathlib import Path

source, target = Path(sys.argv[1]), Path(sys.argv[2])
target.mkdir(parents=True, exist_ok=True)
chosen = set()
for name, id_col in (("patients", "Id"), ("conditions", "PATIENT"),
                     ("medications", "PATIENT"), ("observations", "PATIENT")):
    with open(source / f"{name}.csv", encoding="utf-8-sig", newline="") as f, \
         open(target / f"{name}.csv", "w", encoding="utf-8", newline="") as g:
        reader, writer = csv.reader(f), csv.writer(g)
        header = next(reader)
        writer.writerow(header)
        col = header.index(id_col)
        for number, row in enumerate(reader):
            if name == "patients" and number % 2 == 0:
                chosen.add(row[col])
            if row[col] in chosen:
                writer.writerow(row)