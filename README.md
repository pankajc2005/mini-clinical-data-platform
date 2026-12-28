# Mini Clinical Data Platform

By Pankaj Chavan, for Problem 3 (Healthcare) of the Dumroo Hackathon 2026.

Patient records are useful for research, but they're full of names, addresses and ID numbers. This project takes four raw CSV files, cleans them, hides who the patients are, and lets a researcher ask "how many patients...?" without ever seeing a patient.

**The hackathon question:** how many patients aged 18 or over when they started metformin, with type 2 diabetes, had an HbA1c above 5.7% after their first metformin date?

**Answer: 66.** I checked it with a second script that shares no code with the main pipeline.

## Set it up

You need Python 3.11 or newer. I built and tested it on Windows with Python 3.11.9.

**1. Open a terminal in the project folder and create an environment.**

Windows:
```
python -m venv .venv
.venv\Scripts\activate
```
Mac or Linux:
```
python3 -m venv .venv
source .venv/bin/activate
```

**2. Install the packages.**
```
python -m pip install -r requirements.txt
```

**3. Get the data.** It isn't included here. Download the zip from the hackathon brief and unzip it. Don't open and save the CSVs in Excel, because it changes long codes and cuts off the largest file.

**4. Run it.**
```
python run.py --data "path/to/coherent-clinical-data-csv" --serve
```

It takes about 30 seconds on my machine. Then open http://127.0.0.1:8000 in your browser.

## Run it on your own data

Point `--data` at any folder with these four files. Extra columns and a different column order are fine.

| File | Columns it needs |
|---|---|
| `patients.csv` | Id, BIRTHDATE, DEATHDATE |
| `conditions.csv` | START, STOP, PATIENT, ENCOUNTER, CODE, DESCRIPTION |
| `medications.csv` | START, STOP, PATIENT, PAYER, ENCOUNTER, CODE, DESCRIPTION |
| `observations.csv` | DATE, PATIENT, ENCOUNTER, CODE, DESCRIPTION, VALUE, UNITS, TYPE |

`PATIENT` must match `Id` in `patients.csv`. Dates should look like `2015-03-10` or `2015-03-10T09:00:00Z`. Diagnoses use SNOMED codes and lab tests use LOINC codes.

```
python run.py --data "my-data" --out "my-output" --serve
```

No second dataset? Make one from half the patients:
```
python make_sample.py "path/to/coherent-clinical-data-csv" "sample-data"
python check_answer.py "sample-data"
python run.py --data "sample-data" --out "out-sample"
```
Both methods should give 25.

This is a hackathon project, so please don't use it with real patient records.

## What to look at first

| Page | What it shows |
|---|---|
| Research question | The answer, and how many patients each condition leaves |
| Build a cohort | Counts by diagnosis, drug or lab value |
| Test it | 11 checks you can run, plus a form for your own bad row |
| Data quality | What happened to every row |

Prefer the terminal?
```
python -m pytest -v          # all the tests
python demo_bad_inputs.py    # what happens to each bad input
python check_answer.py DATA  # the second method, replace DATA with your folder
```
`check_answer.py` prints exact counts without privacy rules, so it's for whoever owns the data, not for researchers.

## What you get

| File | Contents |
|---|---|
| `out/research.duckdb` | The clean dataset with made-up IDs and shifted dates |
| `out/rejects.csv` | Every removed row, with the reason and no real IDs |
| `.secret_key` | Created on the first run and used to make the IDs |

Keep `.secret_key` private. The same key gives the same made-up IDs every time. If you delete it, the next run creates new ones.

## How I handled messy data

| What I found | What I did | Why | Rows |
|---|---|---|---|
| Exact repeated rows | Removed | The same event was recorded twice | 1,249 |
| Full timestamps | Kept the date as written | Changing the timezone could move a test to another day | 1,850,370 |
| Brand names, strengths and forms | Reduced to generic names | It's still the same drug | 371,210 |
| More than one unit for a test | Converted or relabelled | One unit per test | 27,443 |
| Blank STOP date | Kept | It usually means ongoing | 33,826 |
| Text results with no unit | Kept | They don't need one | 53,370 |
| Records dated after death | Kept and flagged | Odd, but not proof of a mistake | 2,222 |
| STOP before START | Kept and flagged | Same reason | 70 |
| Prescriptions differing only in cost | Kept and flagged | Both could be real | 66 |

Rows with an unknown patient, an impossible date, an unknown unit or an unusable result are removed and logged. The hackathon data has none of these, so I tested them with made-up rows.

One surprise: 12,773 globulin results are labelled `g/L`, but the values only make sense as `g/dL`. I fixed the label instead of converting the numbers.

## How privacy works

- Patient IDs, names, addresses and document numbers become made-up IDs.
- All of a patient's dates move by the same secret amount.
- Any count from 0 to 9 gets the same refusal, so you can't tell zero from nine.
- The run stops if a known name or ID turns up in the finished dataset.

## API

With the site running, you can also ask for counts directly:
```
http://127.0.0.1:8000/api/count?drug=metformin&lab=4548-4&above=5.7
```
The filters are `diagnosis`, `drug`, `lab`, `above` and `below`. Anything else is refused.

This counts tests from any date. The research question only counts tests after metformin started, so the numbers will differ.

## If something goes wrong

| Problem | Fix |
|---|---|
| `Missing file` or `missing columns` | Check the folder path and the column table above |
| `No module named duckdb` | Activate the environment, then repeat step 2 |
| The database file is in use | Stop the old server with Ctrl+C, then run again |
| Port 8000 is busy | Close the other program using it |
| `excel_damaged_code` in `rejects.csv` | Excel changed your file, so use the original |
| A brand name isn't converted | Add it to `BRANDS` in `miniclin/drugs.py` |
| A lab unit is rejected | Add it to `CONVERSIONS` in `miniclin/pipeline.py` |

## Where things are

```
run.py                 the one command
miniclin/pipeline.py   loading, cleaning and privacy
miniclin/drugs.py      generic drug names
miniclin/query.py      counts and refusals
miniclin/api.py        web API
miniclin/sandbox.py    the live checks on the Test it page
miniclin/page.html     the website
tests/                 automated tests
```

## Credits

Data: Coherent Data Set, MITRE, CC BY 4.0. I used an AI assistant while building this. My one-page write-up, submitted separately, explains what it got wrong and what I changed.