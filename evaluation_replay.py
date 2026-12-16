"""Recompute the order analysis and replay five archived model batches."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from random import Random
from statistics import mean, stdev
import sys
from unittest.mock import patch


ORDER_SEED = 20261216
ORDER_DRAWS = 1000
ACTION_CAP = 50
MODEL_ACTION_CAPS = (25, 50, 75, 100)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sequence_key(case):
    return json.dumps(case, ensure_ascii=False, separators=(",", ":"))


def capped_hits(cases):
    actions = 0
    hits = set()
    for length, defects in cases:
        if actions + length > ACTION_CAP:
            break
        actions += length
        hits.update(defects)
    return hits


def order_analysis(project, formal):
    directory = project / "artifacts/formal"
    excluded = {sequence_key(row["steps"]) for row in read(directory / "qualification.json").values()}
    rng = Random(ORDER_SEED)
    result = []
    for name in ("BVA/ECP", "Random", "PBT", "Codex LLM"):
        batches = []
        for row in formal["rounds"]:
            if row["method"] != name or (name == "BVA/ECP" and row["round"] != 1):
                continue
            raw = read(directory / row["raw"])
            cases = []
            for i, case in enumerate(raw["cases"]):
                if sequence_key(case) in excluded:
                    continue
                differences = {variant for variant in formal["mutants"]
                               if (raw["differences"][variant][i] or {}).get("kind") == "mismatch"}
                if not differences <= set(row["confirmed"]):
                    raise ValueError(f"Unconfirmed differences in {row['raw']}")
                cases.append((len(case), differences))
            batches.append(cases)
        original = mean(len(capped_hits(cases)) for cases in batches) * 100 / len(formal["mutants"])
        draws = []
        for _ in range(ORDER_DRAWS):
            counts = []
            for cases in batches:
                shuffled = list(cases)
                rng.shuffle(shuffled)
                counts.append(len(capped_hits(shuffled)))
            draws.append(mean(counts) * 100 / len(formal["mutants"]))
        result.append({"strategy": name, "original_detection": original,
                       "shuffled_mean_detection": mean(draws), "draw_detection_rates": draws})
    return {"seed": ORDER_SEED, "draws": ORDER_DRAWS, "action_cap": ACTION_CAP, "strategies": result}


def convert_batch(batch, validate_case):
    cases = []
    for case in batch["cases"]:
        operations = []
        for step in case["steps"]:
            action = step["action"]
            if action == "checkout":
                operations.append([action, step["approved"]])
            elif action == "set":
                operations.append([action, step["sku"], step["quantity"]])
            elif action == "remove":
                operations.append([action, step["sku"]])
            else:
                raise ValueError(f"Unknown operation: {action}")
        validate_case(operations)
        cases.append(operations)
    if len(cases) != 50:
        raise ValueError(f"Expected 50 cases in batch {batch['batch']}")
    return cases


def run_saved_batch(experiment, page, out, batch, cases, mutants):
    def archived_cases(name, seed, count):
        if name != "Codex LLM" or count != len(cases):
            raise ValueError("Unexpected method or budget")
        return cases

    with patch.object(experiment, "generate", new=archived_cases):
        row = experiment.run_method(page, out, "Codex LLM", batch, None, len(cases), mutants)
    if row["normal_mismatches"] or row["execution_errors"]:
        raise RuntimeError(f"Unexpected execution outcome in {out.name}, batch {batch}")
    return row


def replay_batches(project, formal, inputs, out, study_caps=False):
    from playwright.sync_api import sync_playwright

    import experiment
    from server import serve, validate_case
    from sensitivity import select_cases

    batches = inputs["batches"]
    if [b["batch"] for b in batches] != list(range(1, 6)):
        raise ValueError("Expected exactly five batches numbered 1 through 5")
    if len({b["session_sha256"] for b in batches}) != 5:
        raise ValueError("Expected five distinct generation sessions")
    prompt_hash = hashlib.sha256(inputs["prompt"].encode()).hexdigest()
    if {b["prompt_sha256"] for b in batches} != {prompt_hash}:
        raise ValueError("Each batch must use the saved prompt")
    if len({(b["requested_model"], b["reasoning_effort"]) for b in batches}) != 1:
        raise ValueError("Each batch must use the same model configuration")
    cases_by_batch = [convert_batch(batch, validate_case) for batch in batches]
    qualified = {sequence_key(row["steps"]) for row in read(project / "artifacts/formal/qualification.json").values()}
    caps = MODEL_ACTION_CAPS if study_caps else (None,)
    profiles = []
    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    with serve() as address, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            page = browser.new_page()
            page.goto(address, wait_until="domcontentloaded")
            experiment.qualify(page, pilot=False)
            for limit in caps:
                target = out if limit is None else out / f"cap-{limit:03}"
                if limit is not None:
                    target.mkdir()
                rows = []
                distinct_across_batches = set()
                for batch, cases in zip(batches, cases_by_batch):
                    indices, actions, _ = select_cases(cases, set(), False, limit)
                    selected = [cases[index - 1] for index in indices]
                    row = run_saved_batch(experiment, page, target, batch["batch"], selected, formal["mutants"])
                    distinct = {sequence_key(case) for case in selected}
                    distinct_across_batches.update(distinct)
                    row["distinct_cases"] = len(distinct)
                    row["exact_qualification_matches"] = len(distinct & qualified)
                    if limit is not None:
                        row["actions_per_version"] = actions
                        row["case_indices"] = indices
                    rows.append(row)
                rates = [len(row["confirmed"]) * 100 / len(formal["mutants"]) for row in rows]
                profiles.append({"action_cap": limit, "rounds": rows, "mean_detection": mean(rates),
                                 "detection_sd_pp": stdev(rates),
                                 "stock_defect_hits": sum("M8" in r["confirmed"] for r in rows),
                                 "distinct_across_batches": len(distinct_across_batches)})
            browser_version = browser.version
        finally:
            browser.close()
    metadata = {"model": batches[0]["requested_model"], "browser_version": browser_version,
                "browser_channel": channel or "chromium", "source_sha256": formal["source_sha256"]}
    return {**metadata, "profiles": profiles} if study_caps else {**metadata, **profiles[0]}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("inputs", type=Path)
    cli.add_argument("output", type=Path)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument("--order-only", action="store_true")
    mode.add_argument("--model-action-caps", action="store_true")
    args = cli.parse_args()
    project = args.project.resolve()
    sys.path.insert(0, str(project))
    from review_results import review

    formal = review(project / "artifacts/formal")
    args.output.mkdir(parents=True, exist_ok=False)
    if args.model_action_caps:
        result = replay_batches(project, formal, read(args.inputs), args.output, study_caps=True)
        result["completed_utc"] = datetime.now(timezone.utc).isoformat()
        (args.output / "model-action-caps.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        return
    order = order_analysis(project, formal)
    (args.output / "order-analysis.json").write_text(json.dumps(order, indent=2), encoding="utf-8")
    if not args.order_only:
        result = replay_batches(project, formal, read(args.inputs), args.output)
        result["completed_utc"] = datetime.now(timezone.utc).isoformat()
        (args.output / "model-replay.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
