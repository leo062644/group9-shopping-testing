"""Replay the pre-frozen shopping-cart cases on six held-out faults over Playwright."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import json
import os
from pathlib import Path
from statistics import mean
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from experiment import confirms, covered, diagnose, execute, mismatch, write_json
from holdout_variants import HOLDOUT
from mutants import VARIANTS
from sensitivity import select_cases, sequence_key
from server import serve, validate_case


ROOT = Path(__file__).resolve().parent
FROZEN_SHA256 = "a6ed4eb27bace9275cb16a498439ab7eb330471f780e05be5743dd5b6ebb2582"
FREEZE_COMMIT = "57a7d702da6fb523aeb1a96a051055653042dac5"
ADD_VARIANTS = (
    "(names) => names.forEach(name => document.getElementById('variant').add(new Option(name, name)))"
)


def run_batch(page, batch, out, label, action_cap):
    cases = batch["cases"]
    for case in cases:
        validate_case(case)
    selected, actions, _ = select_cases(cases, set(), False, action_cap)
    capped_count = len(selected)
    if (capped_count, actions) != (batch["capped_case_count"], batch["capped_actions"]):
        raise ValueError("The prefix differs from the frozen operation budget")
    retries = []

    def execute_checked(current_page, steps, variant):
        result = execute(current_page, steps, variant)
        if result and not mismatch(result):
            retries.append({"variant": variant, "steps": steps, "first_attempt": result})
            current_page.reload()
            current_page.evaluate(ADD_VARIANTS, list(HOLDOUT))
            result = execute(current_page, steps, variant)
            if result and not mismatch(result):
                raise RuntimeError(f"Repeated execution error in batch {label}, {variant}: {result}")
        return result

    with patch("experiment.execute", execute_checked):
        baseline, _, coverage = covered(page, cases, out, label)
        if any(result is not None for result in baseline):
            first = next(result for result in baseline if result is not None)
            raise RuntimeError(f"Unexpected baseline difference in batch {label}: {first}")
        full, capped, witnesses, differences = [], [], {}, {"base": baseline}
        diagnostic_count = 0
        for name in HOLDOUT:
            outcomes = [execute_checked(page, case, name) for case in cases]
            differences[name] = outcomes
            witness, used, _ = diagnose(page, name, outcomes, cases, 20)
            diagnostic_count += used
            if witness is not None:
                if not witness["confirmed"]:
                    raise RuntimeError(f"Could not confirm {name} in {label}")
                full.append(name)
                witnesses[name] = witness
                if witness["case_id"] <= capped_count:
                    capped.append(name)
    qualification_keys = {sequence_key(steps) for _, _, steps in HOLDOUT.values()}
    return {"method": batch["method"], "round": batch["round"], "seed": batch["seed"],
            "cases_per_version": len(cases), "actions_per_version": sum(map(len, cases)),
            "capped_cases_per_version": capped_count, "capped_actions_per_version": actions,
            "exact_qualification_matches": sum(sequence_key(case) in qualification_keys for case in cases),
            "explorations": len(cases) * (len(HOLDOUT) + 1), "diagnostics": diagnostic_count,
            "coverage": {key: coverage[key] for key in ("covered", "total", "missing")},
            "confirmed_full": full, "confirmed_capped": capped, "execution_retries": retries,
            "differences": differences, "witnesses": witnesses}


def collect(frozen_path, output):
    raw = frozen_path.read_bytes()
    if sha256(raw).hexdigest() != FROZEN_SHA256:
        raise ValueError("The frozen benchmark input file differs from the original")
    frozen = json.loads(raw)
    for relative, digest in frozen["source_sha256"].items():
        if sha256((ROOT / relative).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Frozen source changed: {relative}")
    output.mkdir(parents=True, exist_ok=False)
    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    options = {"channel": channel} if channel else {}
    qualification = {}
    rounds = []
    with patch.dict(VARIANTS, {name: entry[0] for name, entry in HOLDOUT.items()}):
        with serve() as url, sync_playwright() as playwright:
            browser = playwright.chromium.launch(**options)
            browser_version = browser.version
            try:
                page = browser.new_page()
                page.goto(url)
                page.evaluate(ADD_VARIANTS, list(HOLDOUT))
                for name, (_, description, steps) in HOLDOUT.items():
                    ok, baseline, actual = confirms(page, steps, name)
                    if not ok:
                        raise RuntimeError(f"Qualification failed for {name}")
                    qualification[name] = {"description": description, "steps": steps,
                                           "baseline_difference": baseline, "variant_difference": actual}
                for index, batch in enumerate(frozen["batches"], 1):
                    row = run_batch(page, batch, output, str(index), frozen["action_cap"])
                    rounds.append(row)
                    print(row["method"], row["round"], row["confirmed_full"], row["confirmed_capped"], flush=True)
            finally:
                browser.close()

    methods = dict.fromkeys(row["method"] for row in rounds)
    summary = {}
    for method in methods:
        group = [row for row in rounds if row["method"] == method]
        full = [len(row["confirmed_full"]) for row in group]
        capped = [len(row["confirmed_capped"]) for row in group]
        summary[method] = {"batches": len(group), "full_counts": full, "capped_counts": capped,
                           "full_percent": round(mean(full) * 100 / len(HOLDOUT), 2),
                           "capped_percent": round(mean(capped) * 100 / len(HOLDOUT), 2),
                           "full_hit_batches": {name: sum(name in row["confirmed_full"] for row in group)
                                                for name in HOLDOUT},
                           "capped_hit_batches": {name: sum(name in row["confirmed_capped"] for row in group)
                                                  for name in HOLDOUT}}
    write_json(output / "results.json", {
        "completed_utc": datetime.now(timezone.utc).isoformat(), "frozen_utc": frozen["frozen_utc"],
        "freeze_commit": FREEZE_COMMIT, "frozen_sha256": FROZEN_SHA256,
        "variants_sha256": sha256((ROOT / "holdout_variants.py").read_bytes()).hexdigest(),
        "action_cap": frozen["action_cap"], "browser": browser_version,
        "playwright": version("playwright"), "qualification": qualification,
        "qualification_executions": 2 * len(qualification),
        "total_explorations": sum(row["explorations"] for row in rounds),
        "total_diagnostics": sum(row["diagnostics"] for row in rounds),
        "total_execution_retries": sum(len(row["execution_retries"]) for row in rounds),
        "summary": summary, "rounds": rounds,
    })


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New directory for replay results")
    parser.add_argument("--frozen", type=Path, default=ROOT / "artifacts/holdout/frozen_inputs.json")
    args = parser.parse_args()
    collect(args.frozen, args.output)
