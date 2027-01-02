"""Generate expected converter results (CPython) for the web parity run.

Usage: python3 tools/web_parity_expected.py > /tmp/labunits-expected.json
(labunits is pure standard library — any CPython 3 works.)

The Node script tools/web_parity.mjs runs the same cases through the
browser package (docs/py/, via Pyodide) and requires the exit code,
stdout, stderr and the output CSV to match exactly.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from labunits import cli  # noqa: E402

COLUMNS = ("glucose,cholesterol_total,triglycerides,creatinine,hba1c,"
           "bun,vitamin_d_25oh,sodium")
CASES = [
    {"case": "plain", "files": {"in.csv": "examples/labs.csv"},
     "argv": ["convert", "in.csv", "--columns", COLUMNS,
              "--from", "conventional", "--to", "si", "--out", "out.csv"]},
    {"case": "spec", "files": {"in.csv": "examples/labs_renamed.csv",
                               "spec.csv": "examples/spec.csv"},
     "argv": ["convert", "in.csv", "--spec", "spec.csv",
              "--from", "conventional", "--to", "si", "--out", "out.csv"]},
    {"case": "mixed", "files": {"in.csv": "examples/mixed_units.csv",
                                "spec.csv": "examples/spec_mixed.csv"},
     "argv": ["convert", "in.csv", "--spec", "spec.csv",
              "--out", "out.csv"]},
    {"case": "refusal-no-systems", "files": {"in.csv": "examples/labs.csv"},
     "argv": ["convert", "in.csv", "--columns", "glucose",
              "--out", "out.csv"]},
    {"case": "refusal-unknown-analyte",
     "files": {"in.csv": "examples/labs.csv"},
     "argv": ["convert", "in.csv", "--columns", "not_an_analyte",
              "--from", "conventional", "--to", "si", "--out", "out.csv"]},
    {"case": "list", "files": {}, "argv": ["list"]},
    {"case": "convert-one", "files": {},
     "argv": ["convert-one", "--analyte", "glucose", "--value", "126",
              "--from", "conventional", "--to", "si"]},
]

root = Path(__file__).resolve().parent.parent
out = []
for case in CASES:
    with tempfile.TemporaryDirectory() as td:
        for name, src in case["files"].items():
            Path(td, name).write_bytes((root / src).read_bytes())
        old = os.getcwd()
        os.chdir(td)
        try:
            stdout, stderr = io.StringIO(), io.StringIO()
            try:
                with contextlib.redirect_stdout(stdout), \
                        contextlib.redirect_stderr(stderr):
                    code = cli.main(case["argv"])
            except SystemExit as exc:
                code = exc.code if isinstance(exc.code, int) else 2
            out_csv = Path("out.csv").read_text() \
                if Path("out.csv").exists() else None
        finally:
            os.chdir(old)
    out.append({"case": case["case"], "code": code,
                "stdout": stdout.getvalue(), "stderr": stderr.getvalue(),
                "out_csv": out_csv})
print(json.dumps(out))
