// Web parity: run the shipped browser package (docs/py/) under Pyodide
// (Node) over the same cases as tools/web_parity_expected.py and compare
// exit code, stdout, stderr and output CSV exactly against CPython.
// Usage: PYODIDE_DIR=/path/to/node_modules/pyodide node tools/web_parity.mjs /tmp/labunits-expected.json
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const dir = process.env.PYODIDE_DIR;
if (!dir) { console.error("set PYODIDE_DIR"); process.exit(2); }
const { loadPyodide } = await import(pathToFileURL(dir + "/pyodide.mjs").href);
const pyodide = await loadPyodide({ indexURL: dir + "/" });

pyodide.FS.mkdir("/pkg"); pyodide.FS.mkdir("/pkg/labunits");
for (const f of ["__init__.py", "__main__.py", "analytes.py", "cli.py", "core.py"]) {
  pyodide.FS.writeFile("/pkg/labunits/" + f, readFileSync("docs/py/labunits/" + f, "utf8"));
}
pyodide.runPython("import sys; sys.path.insert(0, '/pkg')");

const COLUMNS = "glucose,cholesterol_total,triglycerides,creatinine,hba1c,bun,vitamin_d_25oh,sodium";
const CASES = [
  { case: "plain", files: { "in.csv": "examples/labs.csv" }, argv: ["convert", "in.csv", "--columns", COLUMNS, "--from", "conventional", "--to", "si", "--out", "out.csv"] },
  { case: "spec", files: { "in.csv": "examples/labs_renamed.csv", "spec.csv": "examples/spec.csv" }, argv: ["convert", "in.csv", "--spec", "spec.csv", "--from", "conventional", "--to", "si", "--out", "out.csv"] },
  { case: "mixed", files: { "in.csv": "examples/mixed_units.csv", "spec.csv": "examples/spec_mixed.csv" }, argv: ["convert", "in.csv", "--spec", "spec.csv", "--out", "out.csv"] },
  { case: "refusal-no-systems", files: { "in.csv": "examples/labs.csv" }, argv: ["convert", "in.csv", "--columns", "glucose", "--out", "out.csv"] },
  { case: "refusal-unknown-analyte", files: { "in.csv": "examples/labs.csv" }, argv: ["convert", "in.csv", "--columns", "not_an_analyte", "--from", "conventional", "--to", "si", "--out", "out.csv"] },
  { case: "list", files: {}, argv: ["list"] },
  { case: "convert-one", files: {}, argv: ["convert-one", "--analyte", "glucose", "--value", "126", "--from", "conventional", "--to", "si"] },
];

const expected = JSON.parse(readFileSync(process.argv[2], "utf8"));
let fail = 0, ci = 0;
for (const c of CASES) {
  const want = expected.find((e) => e.case === c.case);
  const cdir = "/case" + (ci++);
  pyodide.FS.mkdir(cdir);
  for (const [name, src] of Object.entries(c.files)) {
    pyodide.FS.writeFile(cdir + "/" + name, readFileSync(src));
  }
  pyodide.globals.set("argv", c.argv);
  const got = JSON.parse(pyodide.runPython([
    "import io, json, os, contextlib",
    "os.chdir(" + JSON.stringify(cdir) + ")",
    "from labunits import cli",
    "_o, _e = io.StringIO(), io.StringIO()",
    "try:",
    "    with contextlib.redirect_stdout(_o), contextlib.redirect_stderr(_e):",
    "        _code = cli.main([str(x) for x in argv.to_py()])",
    "except SystemExit as _x:",
    "    _code = _x.code if isinstance(_x.code, int) else 2",
    "_r = {'code': _code, 'stdout': _o.getvalue(), 'stderr': _e.getvalue(), 'out_csv': open('out.csv').read() if os.path.exists('out.csv') else None}",
    "json.dumps(_r)",
  ].join("\n")));
  const diffs = [];
  if (got.code !== want.code) diffs.push(`code ${want.code} vs ${got.code}`);
  if (got.stdout !== want.stdout) diffs.push("stdout");
  if (got.stderr !== want.stderr) diffs.push("stderr");
  if (got.out_csv !== want.out_csv) diffs.push("out_csv");
  if (diffs.length) {
    fail++;
    console.log("MISMATCH " + c.case + ": " + diffs.join(", "));
    if (diffs.includes("stdout")) { console.log("  stdout cpython:", JSON.stringify(want.stdout)); console.log("  stdout pyodide:", JSON.stringify(got.stdout)); }
    if (diffs.includes("stderr")) { console.log("  stderr cpython:", JSON.stringify(want.stderr)); console.log("  stderr pyodide:", JSON.stringify(got.stderr)); }
    if (diffs.includes("out_csv")) { console.log("  csv cpython:", JSON.stringify((want.out_csv || "").slice(0, 200))); console.log("  csv pyodide:", JSON.stringify((got.out_csv || "").slice(0, 200))); }
  }
}
console.log(`web parity: ${CASES.length - fail}/${CASES.length} cases match`);
process.exit(fail ? 1 : 0);
