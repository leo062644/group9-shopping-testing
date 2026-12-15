"""Recheck the archived shopping-cart cases under three budget and filtering conditions."""

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import sys


ACTION_LIMIT = 50
CONDITIONS = {
    "exclude_exact": (True, None),
    "action_cap": (False, ACTION_LIMIT),
    "both": (True, ACTION_LIMIT),
}


def sequence_key(steps):
    return json.dumps(steps, separators=(",", ":"))


def select_cases(cases, qualification, exclude_exact, action_limit):
    selected = []
    actions = 0
    removed = 0
    for index, case in enumerate(cases, 1):
        if exclude_exact and sequence_key(case) in qualification:
            removed += 1
            continue
        if action_limit is not None and actions + len(case) > action_limit:
            break
        selected.append(index)
        actions += len(case)
    return selected, actions, removed


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    project = args.project.resolve()
    archive = project / "artifacts/formal"
    sys.path.insert(0, str(project))

    from experiment import confirms, covered, execute, mismatch, serve, sync_playwright, write_json
    from review_results import read, review

    formal = review(archive)
    qualification = {sequence_key(row["steps"]) for row in read(archive / "qualification.json").values()}
    rounds = [row for row in formal["rounds"] if row["method"] != "BVA/ECP" or row["round"] == 1]
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    rows = []
    with serve() as address, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=channel) if channel else playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(address, wait_until="domcontentloaded")
            for condition, (exclude, limit) in CONDITIONS.items():
                for row in rounds:
                    raw = read(archive / row["raw"])
                    label = f'{condition}-{Path(row["raw"]).stem}'
                    indices, actions, removed = select_cases(raw["cases"], qualification, exclude, limit)
                    cases = [raw["cases"][i - 1] for i in indices]
                    normal, _, coverage = covered(page, cases, out, label)
                    if any(result is not None for result in normal):
                        raise RuntimeError(f"Baseline mismatch or execution error in {label}")
                    effects = {}
                    witnesses = {}
                    for defect in formal["mutants"]:
                        results = [execute(page, case, defect) for case in cases]
                        if any(result and not mismatch(result) for result in results):
                            raise RuntimeError(f"Execution error in {label}/{defect}")
                        if results != [raw["differences"][defect][i - 1] for i in indices]:
                            raise RuntimeError(f"Replay differs from the archived outcomes in {label}/{defect}")
                        effects[defect] = [i for i, result in zip(indices, results) if mismatch(result)]
                        if effects[defect]:
                            original_index = effects[defect][0]
                            ok, _, observed = confirms(page, raw["cases"][original_index - 1], defect)
                            if not ok:
                                raise RuntimeError(f"Could not confirm {label}/{defect}")
                            witnesses[defect] = {"case_id": original_index, "difference": observed}
                    record = {
                        "condition": condition, "method": row["method"], "round": row["round"],
                        "archived_round": row["raw"], "retained_cases": len(cases),
                        "action_count": actions, "removed_exact_before_cutoff": removed,
                        "explorations": len(cases) * len(row["versions"]),
                        "confirmations": 2 * len(witnesses), "normal_mismatches": 0, "execution_errors": 0,
                        "confirmed": list(witnesses), "coverage": coverage,
                    }
                    rows.append(record)
                    write_json(out / f"{label}.json", {**record, "case_ids": indices,
                                                       "mismatch_case_ids": effects, "witnesses": witnesses})
                    print(condition, row["method"], row["round"], actions, list(witnesses), flush=True)
            browser_version = browser.version
        finally:
            browser.close()
    tracked = ["summary.json", "qualification.json", *(row["raw"] for row in rounds)]
    write_json(out / "summary.json", {
        "completed_utc": datetime.now(timezone.utc).isoformat(), "action_cap": ACTION_LIMIT,
        "browser": browser_version, "browser_channel": channel or "chromium", "python": sys.version,
        "packages": {name: version(name) for name in ("playwright", "coverage")},
        "formal_sha256": {name: hashlib.sha256((archive / name).read_bytes()).hexdigest() for name in tracked},
        "rounds": rows,
    })
    fields = ["condition", "method", "round", "archived_round", "retained_cases", "action_count",
              "removed_exact_before_cutoff", "explorations", "confirmations", "normal_mismatches",
              "execution_errors"]
    with (out / "summary.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow([*fields, "defects", "branch_covered", "branch_total"])
        for row in rows:
            writer.writerow([*(row[field] for field in fields), " ".join(row["confirmed"]),
                             row["coverage"]["covered"], row["coverage"]["total"]])


if __name__ == "__main__":
    main()
