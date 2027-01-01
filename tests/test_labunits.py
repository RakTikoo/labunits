"""Tests for labunits.

Run from the repo root:  python3 run_tests.py

The factor-verification test is the important one: for every molar
analyte, it re-derives the factor from the analyte's molar mass
(factor = 10**mw_power / molar_mass, the independent second
authority) and asserts the shipped AMA factor agrees within 1%.
If a factor is ever edited without re-verification, this fails.
"""

import csv
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from labunits import core  # noqa: E402
from labunits.analytes import ANALYTES, REFUSED  # noqa: E402


def run_cli(*argv):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-m", "labunits", *argv],
        capture_output=True, text=True, cwd=ROOT, env=env)


class FactorVerificationTests(unittest.TestCase):
    def test_molar_factors_match_molar_mass_derivation(self):
        checked = 0
        for key, info in ANALYTES.items():
            if info["molar_mass"] is None:
                continue
            derived = 10 ** info["mw_power"] / info["molar_mass"]
            rel = abs(info["factor"] - derived) / derived
            self.assertLess(
                rel, 0.01,
                f"{key}: shipped AMA factor {info['factor']} disagrees "
                f"with molar-mass derivation {derived:.6g} by "
                f"{rel * 100:.2f}%")
            checked += 1
        self.assertGreaterEqual(checked, 40)

    def test_every_shipped_analyte_has_two_sources(self):
        for key, info in ANALYTES.items():
            self.assertTrue(info["ama"], key)
            self.assertTrue(info["second"], key)

    def test_shipped_count_in_range(self):
        # Task scope: ~40-60 analytes including the two specials.
        total = len(ANALYTES) + 2  # + hba1c, bun
        self.assertGreaterEqual(total, 40)
        self.assertLessEqual(total, 62)


class RoundTripTests(unittest.TestCase):
    def test_round_trip_every_linear_analyte(self):
        for key in ANALYTES:
            for value in (0.37, 1.0, 12.5, 100.0, 999.0):
                si = core.convert_value(key, value, "conventional", "si")
                back = core.convert_value(key, si, "si", "conventional")
                self.assertAlmostEqual(back, value, places=7,
                                       msg=f"{key} round trip")

    def test_round_trip_specials(self):
        for key in ("hba1c", "bun"):
            for value in (3.1, 7.0, 42.0):
                si = core.convert_value(key, value, "conventional", "si")
                back = core.convert_value(key, si, "si", "conventional")
                self.assertAlmostEqual(back, value, places=7, msg=key)


class WorkedPairTests(unittest.TestCase):
    def test_published_worked_pairs(self):
        # Glucose 100 mg/dL = 5.55 mmol/L; cholesterol 200 = 5.17;
        # NGSP table: 7.0% = 53 mmol/mol, 6.5% = 48; BUN 14 = urea 5.0.
        for key, conv, expected, tol in core.WORKED_PAIRS:
            got = core.convert_value(key, conv, "conventional", "si")
            self.assertAlmostEqual(got, expected, delta=tol,
                                   msg=f"{key}: {conv} -> {got}")

    def test_check_command_passes(self):
        failures, _ = core.run_check()
        self.assertEqual(failures, [])


class HbA1cTests(unittest.TestCase):
    def test_master_equation_forward(self):
        # (7.0 - 2.152) / 0.09148 = 52.99... -> NGSP table value 53.
        got = core.convert_value("hba1c", 7.0, "conventional", "si")
        self.assertAlmostEqual(got, 53.0, delta=0.1)
        self.assertEqual(round(got), 53)

    def test_master_equation_inverse(self):
        got = core.convert_value("hba1c", 53.0, "si", "conventional")
        self.assertAlmostEqual(got, 7.0, delta=0.01)

    def test_not_a_factor(self):
        # An affine equation is not proportional: doubling the %
        # must NOT double the mmol/mol.
        a = core.convert_value("hba1c", 5.0, "conventional", "si")
        b = core.convert_value("hba1c", 10.0, "conventional", "si")
        self.assertNotAlmostEqual(b, 2 * a, places=1)


class BunUreaTests(unittest.TestCase):
    def test_bun_to_urea_mmol(self):
        self.assertAlmostEqual(
            core.convert_value("bun", 14.0, "conventional", "si"),
            5.0, delta=0.01)
        self.assertAlmostEqual(
            core.convert_value("bun", 10.0, "conventional", "si"),
            3.57, delta=0.001)

    def test_bun_to_urea_mgdl_is_a_different_number(self):
        # The classic silent error: BUN 14 mg/dL is urea 30 mg/dL
        # (x2.14) but urea 5.0 mmol/L (x0.357). Both must hold.
        self.assertAlmostEqual(core.bun_to_urea_mgdl(14.0), 29.96,
                               delta=0.01)
        self.assertAlmostEqual(core.urea_mgdl_to_bun(29.96), 14.0,
                               delta=0.01)

    def test_urea_itself_is_a_separate_analyte(self):
        # Urea reported as the whole molecule in mg/dL uses 0.1665,
        # NOT the BUN factor 0.357.
        got = core.convert_value("urea", 60.0, "conventional", "si")
        self.assertAlmostEqual(got, 9.99, delta=0.01)
        self.assertNotAlmostEqual(
            got, core.convert_value("bun", 60.0, "conventional", "si"),
            places=1)

    def test_bun_output_is_labelled_urea(self):
        info = core.analyte_info("bun")
        self.assertIn("urea", info["si_unit"])


class RefusalTests(unittest.TestCase):
    def test_refused_analytes_raise_with_reason(self):
        for name in ("insulin", "alt", "lpa", "ammonia", "lipase"):
            with self.assertRaises(core.LabunitsError, msg=name) as ctx:
                core.resolve_analyte(name)
            self.assertIn("refused", str(ctx.exception))

    def test_refused_table_is_enforced(self):
        # Every name in REFUSED must actually be refused.
        for name in REFUSED:
            with self.assertRaises(core.LabunitsError, msg=name):
                core.resolve_analyte(name)

    def test_unknown_analyte_refused(self):
        with self.assertRaises(core.LabunitsError):
            core.resolve_analyte("unobtainium")

    def test_cli_refuses_insulin(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_text("patient,insulin\nP1,12\n")
            out = Path(td) / "out.csv"
            proc = run_cli("convert", str(src), "--columns", "insulin",
                           "--from", "conventional", "--to", "si",
                           "--out", str(out))
            self.assertEqual(proc.returncode, 2)
            self.assertIn("refused", proc.stderr)
            self.assertFalse(out.exists())

    def test_same_system_refused(self):
        with self.assertRaises(core.LabunitsError):
            core.convert_value("glucose", 100.0, "si", "si")

    def test_lpa_standard_spelling_refused_not_unknown(self):
        # 'Lp(a)' is the standard clinical spelling; it must get the
        # specific Lp(a) refusal, not a misleading 'unknown analyte'.
        for name in ("Lp(a)", "lipoprotein(a)", "lp_a"):
            with self.assertRaises(core.LabunitsError, msg=name) as ctx:
                core.resolve_analyte(name)
            self.assertIn("refused", str(ctx.exception), name)

    def test_bare_and_full_names_refused(self):
        for name in ("troponin", "creatine_kinase",
                     "alanine aminotransferase"):
            with self.assertRaises(core.LabunitsError, msg=name) as ctx:
                core.resolve_analyte(name)
            self.assertIn("refused", str(ctx.exception), name)

    def test_urea_nitrogen_is_bun_alias(self):
        # 'Urea nitrogen' is the AMA table's own name for BUN.
        self.assertEqual(core.resolve_analyte("urea_nitrogen"), "bun")


class AmmoniaBasisTests(unittest.TestCase):
    REFUSAL = (
        "refused: 'ammonia' -- ammonia is reported on two different "
        "bases -- as nitrogen (AMA factor 0.714 from ug/dL) and as NH3 "
        "(factor 0.587) -- and labunits cannot tell from a CSV column "
        "which basis a value uses. Guessing would risk a 20% error, so "
        "it refuses.")

    def test_refusal_without_basis_is_unchanged(self):
        # Without the declared basis ammonia refuses with the exact
        # message it printed while it was in the refused table.
        with self.assertRaises(core.LabunitsError) as ctx:
            core.resolve_analyte("ammonia")
        self.assertEqual(str(ctx.exception), self.REFUSAL)

    def test_cli_without_basis_still_refuses(self):
        proc = run_cli("convert-one", "--analyte", "ammonia", "--value",
                       "100", "--from", "conventional", "--to", "si")
        self.assertEqual(proc.returncode, 2)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.stderr.strip(), "error: " + self.REFUSAL)

    def test_both_bases_convert_with_their_factors(self):
        n = core.convert_value("ammonia", 100.0, "conventional", "si",
                               basis="n")
        nh3 = core.convert_value("ammonia", 100.0, "conventional", "si",
                                 basis="nh3")
        self.assertAlmostEqual(n, 71.4, delta=0.01)
        self.assertAlmostEqual(nh3, 58.7, delta=0.01)
        self.assertNotAlmostEqual(n, nh3, places=0)
        for basis in ("n", "nh3"):
            si = core.convert_value("ammonia", 100.0, "conventional",
                                    "si", basis=basis)
            back = core.convert_value("ammonia", si, "si",
                                      "conventional", basis=basis)
            self.assertAlmostEqual(back, 100.0, places=7, msg=basis)

    def test_basis_factors_have_two_authorities(self):
        from labunits import analytes
        bases = analytes.BASIS_ANALYTES["ammonia"]["bases"]
        self.assertEqual(sorted(bases), ["n", "nh3"])
        for basis, expected in (("n", 0.714), ("nh3", 0.587)):
            entry = bases[basis]
            self.assertEqual(entry["factor"], expected, basis)
            self.assertTrue(entry["ama"], basis)
            self.assertTrue(entry["second"], basis)
            derived = 10 ** entry["mw_power"] / entry["molar_mass"]
            rel = abs(entry["factor"] - derived) / derived
            self.assertLess(rel, 0.01, f"{basis}: {entry['factor']} vs "
                            f"{derived:.6g}")

    def test_unknown_basis_refused(self):
        with self.assertRaises(core.LabunitsError):
            core.resolve_analyte("ammonia", "no3")
        with self.assertRaises(core.LabunitsError):
            core.convert_value("ammonia", 100.0, "conventional", "si",
                               basis="no3")
        with self.assertRaises(core.LabunitsError):
            core.analyte_info("ammonia", "no3")

    def test_cli_convert_one_names_basis(self):
        for basis, value, factor in (("n", "71.4", "0.714"),
                                     ("nh3", "58.7", "0.587")):
            proc = run_cli("convert-one", "--analyte", "ammonia",
                           "--value", "100", "--from", "conventional",
                           "--to", "si", "--ammonia-basis", basis)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn(value, proc.stdout, basis)
            self.assertIn(factor, proc.stdout, basis)
            self.assertIn(f"ammonia basis: {basis}", proc.stdout, basis)

    def test_cli_convert_csv_names_basis_in_factor_column(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_text("patient,ammonia\nP1,100\nP2,200\n")
            out = Path(td) / "out.csv"
            proc = run_cli("convert", str(src), "--columns", "ammonia",
                           "--from", "conventional", "--to", "si",
                           "--ammonia-basis", "nh3", "--out", str(out))
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("ammonia basis: nh3", proc.stdout)
            with out.open() as fh:
                rows = list(csv.DictReader(fh))
            self.assertAlmostEqual(
                float(rows[0]["ammonia__umol_L"]), 58.7, delta=0.01)
            self.assertAlmostEqual(
                float(rows[1]["ammonia__umol_L"]), 117.4, delta=0.01)
            self.assertIn("0.587", rows[0]["ammonia__factor"])
            self.assertIn("ammonia basis: nh3", rows[0]["ammonia__factor"])

    def test_cli_convert_csv_without_basis_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "in.csv"
            src.write_text("patient,ammonia\nP1,100\n")
            out = Path(td) / "out.csv"
            proc = run_cli("convert", str(src), "--columns", "ammonia",
                           "--from", "conventional", "--to", "si",
                           "--out", str(out))
            self.assertEqual(proc.returncode, 2)
            self.assertEqual(proc.stderr.strip(), "error: " + self.REFUSAL)
            self.assertFalse(out.exists())

    def test_cli_reverse_direction_uses_basis_factor(self):
        proc = run_cli("convert-one", "--analyte", "ammonia", "--value",
                       "58.7", "--from", "si", "--to", "conventional",
                       "--ammonia-basis", "nh3")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("100 ug/dL", proc.stdout)
        self.assertIn("ammonia basis: nh3", proc.stdout)

    def test_basis_flag_does_not_change_other_analytes(self):
        self.assertEqual(core.resolve_analyte("glucose", "n"), "glucose")
        self.assertAlmostEqual(
            core.convert_value("glucose", 100.0, "conventional", "si",
                               basis="n"),
            5.55, delta=0.001)


class InvalidValueTests(unittest.TestCase):
    def test_negative_and_nonfinite_values_refused(self):
        import math
        for bad in (-1.0, -100.0, math.nan, math.inf, -math.inf):
            for key in ("glucose", "hba1c", "bun"):
                with self.assertRaises(core.LabunitsError,
                                       msg=f"{key} {bad}"):
                    core.convert_value(key, bad, "conventional", "si")
                with self.assertRaises(core.LabunitsError,
                                       msg=f"{key} {bad} reverse"):
                    core.convert_value(key, bad, "si", "conventional")

    def test_zero_is_allowed(self):
        self.assertEqual(
            core.convert_value("glucose", 0.0, "conventional", "si"),
            0.0)

    def test_bun_helpers_reject_invalid(self):
        with self.assertRaises(core.LabunitsError):
            core.bun_to_urea_mgdl(-14.0)
        with self.assertRaises(core.LabunitsError):
            core.urea_mgdl_to_bun(float("nan"))


class CliConvertTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def _write(self, name, text):
        p = self.dir / name
        p.write_text(text)
        return p

    def test_convert_columns_mode(self):
        src = self._write(
            "labs.csv",
            "patient,glucose,creatinine\nP1,100,1.0\nP2,200,2.0\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--columns",
                       "glucose,creatinine", "--from", "conventional",
                       "--to", "si", "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["glucose"], "100")  # original kept
        self.assertAlmostEqual(
            float(rows[0]["glucose__mmol_L"]), 5.55, delta=0.001)
        self.assertAlmostEqual(
            float(rows[1]["creatinine__umol_L"]), 176.8, delta=0.01)
        self.assertIn("0.0555", rows[0]["glucose__factor"])

    def test_convert_reverse_direction(self):
        src = self._write("labs.csv", "patient,glucose\nP1,5.55\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--columns", "glucose",
                       "--from", "si", "--to", "conventional",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertAlmostEqual(
            float(rows[0]["glucose__mg_dL"]), 100.0, delta=0.01)

    def test_convert_spec_mode_renamed_columns(self):
        src = self._write(
            "labs.csv", "patient,glucose_mgdl,a1c_pct\nP1,100,7.0\n")
        spec = self._write(
            "spec.csv",
            "analyte,column\nglucose,glucose_mgdl\nhba1c,a1c_pct\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertAlmostEqual(
            float(rows[0]["a1c_pct__mmol_mol_IFCC"]), 53.0, delta=0.1)

    def test_missing_direction_refused(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        proc = run_cli("convert", str(src), "--columns", "glucose",
                       "--out", str(self.dir / "o.csv"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("refuses to guess", proc.stderr)

    def test_missing_column_is_clean_error(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        proc = run_cli("convert", str(src), "--columns", "creatinine",
                       "--from", "conventional", "--to", "si",
                       "--out", str(self.dir / "o.csv"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not found", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_non_numeric_cell_is_clean_error(self):
        src = self._write("labs.csv", "patient,glucose\nP1,high\n")
        proc = run_cli("convert", str(src), "--columns", "glucose",
                       "--from", "conventional", "--to", "si",
                       "--out", str(self.dir / "o.csv"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not a number", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_empty_cells_pass_through_empty(self):
        src = self._write("labs.csv", "patient,glucose\nP1,\nP2,100\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--columns", "glucose",
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertEqual(rows[0]["glucose__mmol_L"], "")

    def test_invalid_cells_are_clean_errors(self):
        # float() would parse every one of these; none is a lab value.
        for cell in ("-100", "nan", "inf", "-inf", "1_000", "1e999"):
            src = self._write("labs.csv",
                              f"patient,glucose\nP1,{cell}\n")
            out = self.dir / "o.csv"
            proc = run_cli("convert", str(src), "--columns", "glucose",
                           "--from", "conventional", "--to", "si",
                           "--out", str(out))
            self.assertEqual(proc.returncode, 2, cell)
            self.assertNotIn("Traceback", proc.stderr, cell)
            self.assertFalse(out.exists(), cell)

    def test_out_equal_to_input_refused(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        proc = run_cli("convert", str(src), "--columns", "glucose",
                       "--from", "conventional", "--to", "si",
                       "--out", str(src))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("input file", proc.stderr)
        self.assertEqual(src.read_text(), "patient,glucose\nP1,100\n")

    def test_convert_one(self):
        proc = run_cli("convert-one", "--analyte", "glucose",
                       "--value", "100", "--from", "conventional",
                       "--to", "si")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("5.55", proc.stdout)

    def test_check_subcommand(self):
        proc = run_cli("check")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_check_coverage_matches_pairs_and_shipped_table(self):
        proc = run_cli("check")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        keys = {key for key, *_ in core.WORKED_PAIRS}
        total = len(ANALYTES) + 2  # hba1c and bun use equations
        expected = f"coverage: {len(keys)} of {total} shipped analytes: "
        coverage = [line for line in proc.stdout.splitlines() if line.startswith(expected)]
        self.assertEqual(len(coverage), 1, proc.stdout)
        self.assertEqual(coverage[0][len(expected):].split(", "), sorted(keys))
        self.assertIn("PASS", proc.stdout.splitlines()[-1])

    def test_list_subcommand(self):
        proc = run_cli("list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("glucose", proc.stdout)
        self.assertIn("insulin", proc.stdout)  # in the refused list

    def test_list_csv_matches_analyte_table(self):
        proc = run_cli("list", "--csv")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        reader = csv.DictReader(proc.stdout.splitlines())
        self.assertEqual(
            reader.fieldnames,
            ["analyte", "conventional_unit", "si_unit", "factor"])
        rows = {row["analyte"]: row for row in reader}
        self.assertEqual(len(rows), len(ANALYTES) + 2)
        self.assertEqual(
            rows["glucose"],
            {"analyte": "glucose", "conventional_unit": "mg/dL",
             "si_unit": "mmol/L", "factor": "0.0555"})
        for key, info in ANALYTES.items():
            row = rows[key]
            self.assertEqual(row["conventional_unit"], info["conv_unit"], key)
            self.assertEqual(row["si_unit"], info["si_unit"], key)
            self.assertEqual(row["factor"], f"{info['factor']:g}", key)

    def test_list_csv_marks_equation_analytes(self):
        proc = run_cli("list", "--csv")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = {row["analyte"]: row
                for row in csv.DictReader(proc.stdout.splitlines())}
        self.assertEqual(rows["hba1c"]["factor"], "equation")
        self.assertEqual(rows["bun"]["factor"], "equation")

    def test_list_plain_output_has_no_csv_header(self):
        proc = run_cli("list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("analyte,conventional_unit", proc.stdout)
        self.assertTrue(
            proc.stdout.startswith("key "), proc.stdout.splitlines()[0])


class SpecPerColumnUnitsTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.dir = Path(self.td.name)

    def _write(self, name, text):
        p = self.dir / name
        p.write_text(text)
        return p

    def test_mixed_spec_matches_separate_runs(self):
        # One SI column and two conventional columns, each converted
        # from its own stated system in a single run; every converted
        # cell must equal converting that column on its own.
        src = self._write(
            "mixed.csv",
            "patient,glucose_mmol,creat_mgdl,a1c_pct\n"
            "M1,7.2,1.0,7.0\nM2,5.55,0.8,5.9\n")
        spec = self._write(
            "spec.csv",
            "analyte,column,from_unit,to_unit\n"
            "glucose,glucose_mmol,si,conventional\n"
            "creatinine,creat_mgdl,conventional,si\n"
            "hba1c,a1c_pct,conventional,si\n")
        out = self.dir / "mixed_out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            mixed = list(csv.DictReader(fh))

        expected = {}
        for col, analyte, frm, to in (
                ("glucose_mmol", "glucose", "si", "conventional"),
                ("creat_mgdl", "creatinine", "conventional", "si"),
                ("a1c_pct", "hba1c", "conventional", "si")):
            one = self.dir / f"one_{col}.csv"
            one_spec = self._write(
                f"one_{col}_spec.csv",
                f"analyte,column\n{analyte},{col}\n")
            p = run_cli("convert", str(src), "--spec", str(one_spec),
                        "--from", frm, "--to", to, "--out", str(one))
            self.assertEqual(p.returncode, 0, p.stderr)
            with one.open() as fh:
                expected[col] = list(csv.DictReader(fh))

        conv_cols = {
            "glucose_mmol": "glucose_mmol__mg_dL",
            "creat_mgdl": "creat_mgdl__umol_L",
            "a1c_pct": "a1c_pct__mmol_mol_IFCC",
        }
        for i, row in enumerate(mixed):
            for col, conv_col in conv_cols.items():
                self.assertEqual(
                    float(row[conv_col]),
                    float(expected[col][i][conv_col]),
                    f"{col} row {i}")
                self.assertEqual(
                    row[f"{col}__factor"],
                    expected[col][i][f"{col}__factor"], f"{col} row {i}")
        # Spot-check the hand arithmetic: 7.2 mmol/L / 0.0555 = 129.73.
        self.assertAlmostEqual(
            float(mixed[0]["glucose_mmol__mg_dL"]), 129.73, delta=0.01)
        self.assertAlmostEqual(
            float(mixed[1]["a1c_pct__mmol_mol_IFCC"]), 40.97, delta=0.01)

    def test_spec_row_without_units_uses_run_level(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        spec = self._write(
            "spec.csv", "analyte,column\nglucose,glucose\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("direction : conventional -> si", proc.stdout)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        self.assertAlmostEqual(
            float(rows[0]["glucose__mmol_L"]), 5.55, delta=0.001)
        self.assertIn("0.0555", rows[0]["glucose__factor"])

    def test_partial_unit_pair_is_clean_error(self):
        # Only one of from_unit/to_unit is a clear row error, and the
        # run aborts without writing an output file.
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        for spec_text in (
                "analyte,column,from_unit\nglucose,glucose,si\n",
                "analyte,column,to_unit\nglucose,glucose,si\n"):
            spec = self._write("spec.csv", spec_text)
            out = self.dir / "out.csv"
            proc = run_cli("convert", str(src), "--spec", str(spec),
                           "--from", "conventional", "--to", "si",
                           "--out", str(out))
            self.assertEqual(proc.returncode, 2, spec_text)
            self.assertIn("from_unit and to_unit", proc.stderr)
            self.assertNotIn("Traceback", proc.stderr)
            self.assertFalse(out.exists())

    def test_unknown_unit_name_is_clean_error(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        spec = self._write(
            "spec.csv",
            "analyte,column,from_unit,to_unit\n"
            "glucose,glucose,metric,si\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("conventional", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertFalse(out.exists())

    def test_same_from_and_to_in_spec_refused(self):
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        spec = self._write(
            "spec.csv",
            "analyte,column,from_unit,to_unit\n"
            "glucose,glucose,si,si\n")
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(self.dir / "out.csv"))
        self.assertEqual(proc.returncode, 2)
        self.assertIn("nothing to convert", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_hba1c_and_bun_keep_special_handling_per_column(self):
        # SI -> conventional for both specials still uses the master
        # equation for HbA1c and urea as the SI-side analyte for BUN.
        src = self._write(
            "labs.csv", "patient,a1c_mmol,bun_mmol\nP1,53,5.0\n")
        spec = self._write(
            "spec.csv",
            "analyte,column,from_unit,to_unit\n"
            "hba1c,a1c_mmol,si,conventional\n"
            "bun,bun_mmol,si,conventional\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with out.open() as fh:
            rows = list(csv.DictReader(fh))
        # (53 - 2.152) / 0.09148 = 7.0 by the inverse master equation.
        self.assertAlmostEqual(
            float(rows[0]["a1c_mmol__pct_NGSP"]), 7.0, delta=0.01)
        self.assertIn("0.09148", rows[0]["a1c_mmol__factor"])
        # 5.0 mmol/L urea / 0.357 = 14.0 mg/dL BUN.
        self.assertAlmostEqual(
            float(rows[0]["bun_mmol__mg_dL_as_nitrogen"]), 14.0,
            delta=0.01)
        self.assertIn("0.357", rows[0]["bun_mmol__factor"])

    def test_shipped_mixed_example_output_matches_file(self):
        example_in = ROOT / "examples" / "mixed_units.csv"
        example_spec = ROOT / "examples" / "spec_mixed.csv"
        example_out = ROOT / "examples" / "mixed_units_converted.csv"
        out = self.dir / "mixed.csv"
        proc = run_cli("convert", str(example_in),
                       "--spec", str(example_spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(out.read_bytes(), example_out.read_bytes())

    def test_spec_without_unit_columns_output_unchanged(self):
        # Existing spec files (no from_unit/to_unit columns) keep the
        # same summary shape: one direction line, no per-column arrow.
        src = self._write("labs.csv", "patient,glucose\nP1,100\n")
        spec = self._write(
            "spec.csv", "analyte,column\nglucose,glucose\n")
        out = self.dir / "out.csv"
        proc = run_cli("convert", str(src), "--spec", str(spec),
                       "--from", "conventional", "--to", "si",
                       "--out", str(out))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn("(conventional -> si)", proc.stdout)
        self.assertNotIn("mixed", proc.stdout)


if __name__ == "__main__":
    unittest.main()
