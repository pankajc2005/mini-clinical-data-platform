"""One command: python run.py --data <folder>"""
import argparse
import os
import secrets
import time
from pathlib import Path

import duckdb

from miniclin.pipeline import run
from miniclin.query import research_question

KEY_FILE = Path(__file__).with_name(".secret_key")


def get_key():
    """The key stays outside the output folder and must never be submitted."""
    if os.environ.get("MINICLIN_KEY"):
        return os.environ["MINICLIN_KEY"].encode()
    if not KEY_FILE.exists():
        KEY_FILE.write_text(secrets.token_hex(32))
    return KEY_FILE.read_text().strip().encode()


def main():
    parser = argparse.ArgumentParser(description="Build the private research dataset.")
    parser.add_argument("--data", required=True, help="folder holding the four CSV files")
    parser.add_argument("--out", default="out", help="folder for the clean database")
    parser.add_argument("--serve", action="store_true", help="open the web page afterwards")
    args = parser.parse_args()

    began = time.time()
    result = run(args.data, args.out, get_key())
    print(f"\nBuilt {result['database']} in {time.time() - began:.0f} seconds")
    print(f"Leak check passed on {result['columns_checked']} text columns\n")
    for name, kind, rule, n in result["report"]:
        print(f"{name:13} {kind:11} {rule:40} {n:>10,}")
    print("\nTests with more than one unit (code, unit, rows, median, kept unit, new median)")
    for row in result["units"]:
        print("  ", row)

    con = duckdb.connect(str(result["database"]), read_only=True)
    answer = research_question(con)
    print("\nResearch question")
    for step in answer["steps"]:
        shown = step["count"] if step["count"] is not None else "hidden (small difference)"
        print(f"  {step['label']:40} {shown}")
    print("  ANSWER:", answer["answer"]["count"] or answer["answer"]["message"])
    con.close()
    if args.serve:
        import uvicorn
        from miniclin.api import create_app
        print("\nOpen http://127.0.0.1:8000")
        uvicorn.run(create_app(result["database"]), host="127.0.0.1", port=8000)

if __name__ == "__main__":
    main()