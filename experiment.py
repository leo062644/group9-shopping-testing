"""Execute the benchmark through the browser and retain raw comparisons."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import sys
from time import perf_counter

from coverage import Coverage
from playwright.sync_api import Error as BrowserError, sync_playwright

from mutants import DEFECTS
from oracle import difference, expected
from server import serve
from strategies import generate

ROOT = Path(__file__).resolve().parent
SEEDS = (271, 433, 619, 877, 1069)
METHODS = ("BVA/ECP", "Random", "PBT", "Codex LLM")
SCRIPT = """({steps, variant}) => new Promise((resolve, reject) => {
  const form = document.getElementById('scenario');
  const done = () => {
    clearTimeout(timeout);
    try { resolve(JSON.parse(document.getElementById('output').textContent)); }
    catch (error) { reject(error); }
  };
  const timeout = setTimeout(() => {
    form.removeEventListener('scenario-complete', done);
    reject(new Error('Scenario timed out'));
  }, 6000);
  form.addEventListener('scenario-complete', done, {once: true});
  document.getElementById('steps').value = JSON.stringify(steps);
  document.getElementById('variant').value = variant;
  form.requestSubmit();
})"""


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def execute(page, steps, variant):
    try:
        actual = page.evaluate(SCRIPT, {"steps": steps, "variant": variant})
        want = expected(steps)
        mismatch = difference(want, actual)
        if mismatch and mismatch["kind"] == "execution_error":
            mismatch["response"] = actual
        return mismatch
    except BrowserError as error:
        return {"kind": "execution_error", "detail": str(error)}


def mismatch(value):
    return value is not None and value["kind"] == "mismatch"


def confirms(page, steps, variant):
    base = execute(page, steps, "base")
    observed = execute(page, steps, variant)
    return base is None and mismatch(observed), base, observed


def covered(page, cases, output, label):
    cov = Coverage(branch=True, include=[str(ROOT / "shop.py")], data_file=None)
    cov.start()
    started = perf_counter()
    try:
        results = [execute(page, case, "base") for case in cases]
    finally:
        cov.stop()
    elapsed = perf_counter() - started
    coverage_file = output / f"coverage-{label}.json"
    cov.json_report(outfile=str(coverage_file))
    files = json.loads(coverage_file.read_text(encoding="utf-8"))["files"]
    report = next(iter(files.values()))
    stats = report["summary"]
    return results, elapsed, {
        "covered": stats["covered_branches"], "total": stats["num_branches"],
        "missing": report["missing_branches"], "file": coverage_file.name,
    }


def diagnose(page, variant, trials, cases, limit):
    first = next((index for index, result in enumerate(trials) if mismatch(result)), None)
    if first is None:
        return None, 0, 0.0
    started = perf_counter()
    original = cases[first]
    ok, base, actual = confirms(page, original, variant)
    used = 2
    diagnostic = {"case_id": first + 1, "original": original, "normal_replay": base,
                  "variant_replay": actual, "confirmed": ok, "attempts": []}
    if ok:
        short = original
        while len(short) > 1 and used + 2 <= limit:
            reduced = False
            for index in range(len(short)):
                if used + 2 > limit:
                    break
                candidate = short[:index] + short[index + 1:]
                candidate_ok, candidate_base, candidate_mutant = confirms(page, candidate, variant)
                used += 2
                diagnostic["attempts"].append({"steps": candidate, "confirmed": candidate_ok,
                                               "normal_replay": candidate_base,
                                               "variant_replay": candidate_mutant})
                if candidate_ok:
                    short = candidate
                    reduced = True
                    break
            if not reduced:
                break
        diagnostic["minimized"] = short
    return diagnostic, used, perf_counter() - started


def run_method(page, output, name, repeat, seed, budget, variants):
    started = perf_counter()
    cases = generate(name, seed, budget)
    prepared = perf_counter() - started
    label = f"{METHODS.index(name)+1}-{repeat}"
    raw_path = output / f"round-{label}.json"
    base, explore_seconds, coverage = covered(page, cases, output, label)
    effects = {"base": base}
    timings = {}
    witnesses = {}
    first_failure_seconds = {}
    diagnosed = 0
    diagnostic_seconds = 0
    for variant in variants:
        outcomes = []
        started = perf_counter()
        for case in cases:
            observed = execute(page, case, variant)
            outcomes.append(observed)
            if mismatch(observed) and variant not in first_failure_seconds:
                first_failure_seconds[variant] = perf_counter() - started
        timings[variant] = perf_counter() - started
        effects[variant] = outcomes
        diagnostic, used, seconds = diagnose(page, variant, outcomes, cases, 20)
        diagnosed += used
        diagnostic_seconds += seconds
        if diagnostic is not None:
            witnesses[variant] = diagnostic
    counts = Counter(record["kind"] for records in effects.values()
                     for record in records if record is not None)
    record = {
        "method": name, "round": repeat, "seed": seed if name in ("Random", "PBT") else None,
        "cases_per_version": len(cases), "versions": list(effects),
        "explorations": len(cases) * len(effects), "diagnostic_executions": diagnosed,
        "local_preparation_seconds": prepared,
        "explore_seconds": explore_seconds + sum(timings.values()),
        "diagnostic_seconds": diagnostic_seconds,
        "normal_mismatches": sum(mismatch(item) for item in base),
        "execution_errors": counts["execution_error"],
        "confirmed": [v for v, d in witnesses.items() if d["confirmed"]],
        "coverage": coverage, "raw": raw_path.name,
    }
    write_json(raw_path, {**record, "cases": cases, "differences": effects,
                         "witnesses": witnesses, "variant_seconds": timings,
                         "first_candidate_failure_seconds": first_failure_seconds})
    print(name, repeat, "coverage", f'{coverage["covered"]}/{coverage["total"]}',
          "confirmed", ",".join(record["confirmed"]) or "-",
          "errors", record["execution_errors"], flush=True)
    return record


def qualify(page, pilot):
    witnesses = ({"pilot": ("先導", "數量 10 被錯誤拒絕", [["set", "hub", 10]])}
                 if pilot else DEFECTS)
    records = {}
    for variant, (category, description, steps) in witnesses.items():
        accepted, normal, fault = confirms(page, steps, variant)
        if not accepted:
            raise RuntimeError(f"Defect qualification failed for {variant}: {normal}, {fault}")
        records[variant] = {"category": category, "description": description, "steps": steps,
                            "normal": normal, "fault": fault}
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="Path to a new output directory")
    parser.add_argument("--pilot", action="store_true", help="Three trials on a separate pilot fault")
    parser.add_argument("--budget", type=int, default=50, choices=range(1, 51), metavar="[1-50]")
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    variants = ("pilot",) if args.pilot else tuple(DEFECTS)
    method_names = METHODS[:3] if args.pilot else METHODS
    repeat_seeds = (11, 23, 47) if args.pilot else SEEDS
    records = []
    with serve() as address, sync_playwright() as pw:
        channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
        browser = pw.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            page = browser.new_page()
            page.goto(address, wait_until="domcontentloaded")
            evidence = qualify(page, args.pilot)
            for name in method_names:
                seeds = repeat_seeds if name != "Codex LLM" else repeat_seeds[:1]
                for repeat, seed in enumerate(seeds, 1):
                    records.append(run_method(page, output, name, repeat, seed, args.budget, variants))
            browser_version = browser.version
        finally:
            browser.close()
    write_json(output / "qualification.json", evidence)
    source_files = ["SPEC.md", "shop.py", "oracle.py", "mutants.py", "server.py",
                    "web/index.html", "cases/codex_batch.json", "strategies.py", "experiment.py"]
    summary = {
        "mode": "pilot" if args.pilot else "formal", "completed_utc": datetime.now(timezone.utc).isoformat(),
        "python": sys.version, "platform": platform.platform(), "browser": browser_version,
        "packages": {name: version(name) for name in ("playwright", "pytest", "hypothesis", "coverage")},
        "browser_channel": channel or "chromium", "budget": args.budget, "mutants": list(variants),
        "source_sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                          for name in source_files},
        "rounds": records,
    }
    write_json(output / "summary.json", summary)
    with (output / "summary.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        fields = ["method", "round", "seed", "cases_per_version", "explorations",
                  "diagnostic_executions", "normal_mismatches", "execution_errors",
                  "local_preparation_seconds", "explore_seconds", "diagnostic_seconds"]
        writer = csv.writer(stream)
        writer.writerow(fields + ["confirmed_count", "branch_covered", "branch_total"])
        for record in records:
            writer.writerow([record[name] for name in fields] + [len(record["confirmed"]),
                            record["coverage"]["covered"], record["coverage"]["total"]])
    if any(record["normal_mismatches"] or record["execution_errors"] for record in records):
        raise RuntimeError("Check the saved results for baseline or execution errors")


if __name__ == "__main__":
    main()
