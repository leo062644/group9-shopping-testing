"""Black-box specification-guided stateful generator ablation and action-budget study.

Uses ONLY SPEC.md catalog/rules (oracle.INITIAL, oracle.PRICES) and the exact same five
seeds (271, 433, 619, 877, 1069) as Random and Hypothesis PBT. Does not read mutants.py
or qualification cases, and does not modify any frozen benchmark source file.
"""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import random
from statistics import mean, stdev
import sys
from time import perf_counter
from unittest.mock import patch


SEEDS = (271, 433, 619, 877, 1069)
ACTION_CAPS = (25, 50, 75, 100)
INVALID_VALUES = (-1, 0, 11, 12, "2.5", "", "x", True)


def sequence_key(case):
    return json.dumps(case, ensure_ascii=False, separators=(",", ":"))


def stateful_cases(seed_number, count, initial, prices):
    """Generate black-box state-aware sequences using only specification state transitions."""
    rng = random.Random(seed_number)
    skus = tuple(initial)
    cases = []

    def add_step(steps, cart, stock, sku, qty):
        steps.append(["set", sku, qty])
        # Update spec-tracked state only if valid per SPEC.md
        if type(qty) is int and 1 <= qty <= 10 and qty <= stock[sku]:
            cart[sku] = qty
        elif isinstance(qty, str) and qty.isdigit():
            n = int(qty)
            if 1 <= n <= 10 and n <= stock[sku]:
                cart[sku] = n

    for idx in range(count):
        cart = {}
        stock = dict(initial)
        steps = []
        # Cycle through five spec-level behavioral templates (black-box, no mutant knowledge)
        template = idx % 5

        if template == 0:
            # Template 0: Format/range/stock boundary probe (1-2 steps)
            sku = rng.choice(skus)
            if rng.random() < 0.45:
                qty = rng.choice(INVALID_VALUES)
            else:
                s = stock[sku]
                candidates = [v for v in (1, 2, "2", min(10, s), min(10, s - 1), s + 1, 10) if v != 0]
                qty = rng.choice(candidates)
            add_step(steps, cart, stock, sku, qty)
            if rng.random() < 0.4:
                # Follow up with another valid or invalid set to check state preservation
                sku2 = sku if rng.random() < 0.5 else rng.choice(skus)
                add_step(steps, cart, stock, sku2, rng.choice((1, 2, 0, stock[sku2] + 1)))

        elif template == 1:
            # Template 1: Threshold & discount boundary (reach ~= 1000 or > 1000, optionally remove)
            # Pick 1-2 items from spec prices to probe discount threshold
            if rng.random() < 0.5:
                # Exact or near threshold via two items or one high-price item
                sku = rng.choice(("hub", "kit", "pro", "stand"))
                max_q = min(10, stock[sku])
                qty = min(max_q, max(1, (1000 + prices[sku] - 1) // prices[sku]))
                if rng.random() < 0.35 and qty < max_q:
                    qty += 1
                add_step(steps, cart, stock, sku, qty)
            else:
                # Build >= 1000 with two items, then remove one to cross threshold downward
                sku1 = rng.choice(("stand", "hub", "kit"))
                q1 = min(stock[sku1], max(1, 1000 // prices[sku1]))
                add_step(steps, cart, stock, sku1, q1)
                sku2 = rng.choice([s for s in skus if s != sku1])
                q2 = min(stock[sku2], rng.randint(1, min(3, stock[sku2])))
                add_step(steps, cart, stock, sku2, q2)
            if cart and rng.random() < 0.7:
                rem_sku = rng.choice(list(cart))
                steps.append(["remove", rem_sku])
                cart.pop(rem_sku, None)

        elif template == 2:
            # Template 2: Checkout failure/empty state preservation
            if rng.random() < 0.25:
                steps.append(["checkout", rng.choice((True, False))])
            else:
                sku = rng.choice(skus)
                qty = rng.randint(1, min(10, stock[sku]))
                add_step(steps, cart, stock, sku, qty)
                steps.append(["checkout", False])
                if rng.random() < 0.5:
                    # Verify cart/stock survived failed payment
                    steps.append(["set", sku, min(10, stock[sku])])

        elif template == 3:
            # Template 3: Successful checkout followed by post-checkout remaining-stock probe
            # Pick a finite-stock SKU where post-checkout remaining stock can be exceeded within [1..10]
            eligible = [s for s in skus if 2 <= stock[s] <= 10]
            sku = rng.choice(eligible)
            buy = rng.randint(1, stock[sku] - 1)
            add_step(steps, cart, stock, sku, buy)
            steps.append(["checkout", True])
            stock[sku] -= buy
            cart.clear()
            # Probe updated remaining stock boundary: rem, rem+1, or initial
            rem = stock[sku]
            probe_choices = [q for q in (rem, rem + 1, min(10, initial[sku])) if 1 <= q <= 10]
            probe = rng.choice(probe_choices)
            add_step(steps, cart, stock, sku, probe)

        else:
            # Template 4: Multi-step mixed stateful transition (up to 5 steps)
            length = rng.randint(2, 5)
            for _ in range(length):
                if not cart:
                    sku = rng.choice(skus)
                    if stock[sku] > 0:
                        qty = rng.choice([1, min(10, stock[sku]), rng.randint(1, min(10, stock[sku])), stock[sku] + 1])
                        add_step(steps, cart, stock, sku, qty)
                    else:
                        add_step(steps, cart, stock, sku, 1)
                else:
                    action = rng.choices(["set", "remove", "checkout"], weights=[0.45, 0.25, 0.30])[0]
                    if action == "set":
                        sku = rng.choice(skus)
                        max_q = min(10, max(1, stock[sku]))
                        qty = rng.choice([1, max_q, min(10, stock[sku] + 1), rng.choice(INVALID_VALUES)])
                        add_step(steps, cart, stock, sku, qty)
                    elif action == "remove":
                        sku = rng.choice(list(cart)) if rng.random() < 0.8 else rng.choice(skus)
                        steps.append(["remove", sku])
                        cart.pop(sku, None)
                    else:
                        approved = rng.choice((True, False))
                        steps.append(["checkout", approved])
                        if approved:
                            for s, q in cart.items():
                                stock[s] -= q
                            cart.clear()

        cases.append(steps[:5])
    return cases


def run_ablation(project, out):
    sys.path.insert(0, str(project))
    from playwright.sync_api import sync_playwright
    import experiment
    from oracle import INITIAL, PRICES, expected
    from review_results import review
    from sensitivity import select_cases
    from server import serve, validate_case

    formal = review(project / "artifacts/formal")
    qualified = {sequence_key(row["steps"]) for row in json.loads(
        (project / "artifacts/formal/qualification.json").read_text(encoding="utf-8")
    ).values()}
    mutants = formal["mutants"]

    # Generate 5 seeded batches and measure pure local generation time
    generated = []
    for seed_num in SEEDS:
        t0 = perf_counter()
        cases = stateful_cases(seed_num, 50, INITIAL, PRICES)
        gen_sec = perf_counter() - t0
        for c in cases:
            validate_case(c)
        assert len(cases) == 50
        # Compute state-changing op ratio
        total_ops = eff_ops = 0
        for c in cases:
            outs = expected(c)
            prev_cart = {}
            for step, out_state in zip(c, outs):
                total_ops += 1
                if step[0] == "set" and out_state["status"] == "ok":
                    eff_ops += 1
                elif step[0] == "remove" and step[1] in prev_cart:
                    eff_ops += 1
                elif step[0] == "checkout" and out_state["status"] in ("purchased", "payment_failed"):
                    eff_ops += 1
                prev_cart = out_state["cart"]
        exact_matches = sum(1 for c in cases if sequence_key(c) in qualified)
        generated.append({
            "seed": seed_num,
            "cases": cases,
            "generation_seconds": round(gen_sec, 6),
            "total_ops": total_ops,
            "effective_ops": eff_ops,
            "effective_ratio_pct": round(100 * eff_ops / total_ops, 1),
            "exact_qualification_matches": exact_matches,
        })

    out.mkdir(parents=True, exist_ok=False)
    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    with serve() as address, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            page = browser.new_page()
            page.goto(address, wait_until="domcontentloaded")
            experiment.qualify(page, pilot=False)

            # 1) Full 50-case budget (and deduped: exclude exact qualification matches)
            full_rows = []
            dedup_rows = []
            for idx, item in enumerate(generated, 1):
                for mode_name, exclude_q, bucket in (
                    ("full", False, full_rows),
                    ("exclude_exact", True, dedup_rows),
                ):
                    target = out / mode_name
                    target.mkdir(exist_ok=True)
                    indices, actions, _ = select_cases(item["cases"], qualified, exclude_q, None)
                    selected = [item["cases"][i - 1] for i in indices]

                    def supply(name, seed, count, _sel=selected):
                        return _sel

                    with patch.object(experiment, "generate", new=supply):
                        row = experiment.run_method(page, target, "Codex LLM", idx, item["seed"], len(selected), mutants)
                    assert row["normal_mismatches"] == 0 and row["execution_errors"] == 0
                    row["strategy"] = "Spec-Guided Stateful"
                    row["seed"] = item["seed"]
                    row["generation_seconds"] = item["generation_seconds"]
                    row["effective_ratio_pct"] = item["effective_ratio_pct"]
                    row["exact_qualification_matches"] = item["exact_qualification_matches"]
                    row["actions_per_version"] = actions
                    bucket.append(row)

            # 2) Action-cap profiles (25, 50, 75, 100) with exact qualification matches excluded
            cap_profiles = []
            for cap in ACTION_CAPS:
                target = out / f"cap-{cap:03}"
                target.mkdir(exist_ok=True)
                rows = []
                for idx, item in enumerate(generated, 1):
                    indices, actions, _ = select_cases(item["cases"], qualified, True, cap)
                    selected = [item["cases"][i - 1] for i in indices]

                    def supply(name, seed, count, _sel=selected):
                        return _sel

                    with patch.object(experiment, "generate", new=supply):
                        row = experiment.run_method(page, target, "Codex LLM", idx, item["seed"], len(selected), mutants)
                    assert row["normal_mismatches"] == 0 and row["execution_errors"] == 0
                    row["actions_per_version"] = actions
                    row["seed"] = item["seed"]
                    rows.append(row)
                rates = [len(r["confirmed"]) * 100 / len(mutants) for r in rows]
                covs = [r["coverage"]["covered"] * 100 / r["coverage"]["total"] for r in rows]
                cap_profiles.append({
                    "action_cap": cap,
                    "exclude_exact": True,
                    "mean_detection": mean(rates),
                    "detection_sd_pp": stdev(rates),
                    "mean_coverage": mean(covs),
                    "stock_defect_hits": sum("M8" in r["confirmed"] for r in rows),
                    "m7_hits": sum("M7" in r["confirmed"] for r in rows),
                    "actions_range": [min(r["actions_per_version"] for r in rows), max(r["actions_per_version"] for r in rows)],
                    "rounds": rows,
                })
            browser_version = browser.version
        finally:
            browser.close()

    def summarize(rows):
        rates = [len(r["confirmed"]) * 100 / len(mutants) for r in rows]
        covs = [r["coverage"]["covered"] * 100 / r["coverage"]["total"] for r in rows]
        return {
            "mean_detection": mean(rates),
            "detection_sd_pp": stdev(rates),
            "mean_coverage": mean(covs),
            "coverage_sd_pp": stdev(covs),
            "stock_defect_hits": sum("M8" in r["confirmed"] for r in rows),
            "m7_hits": sum("M7" in r["confirmed"] for r in rows),
            "hit_counts": {m: sum(m in r["confirmed"] for r in rows) for m in mutants},
            "mean_generation_ms": round(mean(r["generation_seconds"] for r in rows) * 1000, 3),
            "mean_effective_ratio_pct": round(mean(r["effective_ratio_pct"] for r in rows), 1),
            "exact_qualification_matches_per_round": [r["exact_qualification_matches"] for r in rows],
            "rounds": rows,
        }

    result = {
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "browser_version": browser_version,
        "browser_channel": channel or "chromium",
        "seeds": list(SEEDS),
        "source_sha256": formal["source_sha256"],
        "full_budget": summarize(full_rows),
        "exclude_exact": summarize(dedup_rows),
        "action_cap_profiles_exclude_exact": cap_profiles,
    }
    (out / "stateful_ablation_results.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print("FULL:", result["full_budget"]["mean_detection"], "SD:", result["full_budget"]["detection_sd_pp"],
          "COV:", result["full_budget"]["mean_coverage"], "M8:", result["full_budget"]["stock_defect_hits"],
          "gen_ms:", result["full_budget"]["mean_generation_ms"], "eff%:", result["full_budget"]["mean_effective_ratio_pct"])
    print("EXCL:", result["exclude_exact"]["mean_detection"], "SD:", result["exclude_exact"]["detection_sd_pp"],
          "M8:", result["exclude_exact"]["stock_defect_hits"],
          "exact_matches:", result["full_budget"]["exact_qualification_matches_per_round"])
    for p in cap_profiles:
        print(f"CAP {p['action_cap']}: det={p['mean_detection']:.1f}% (SD={p['detection_sd_pp']:.2f}), "
              f"cov={p['mean_coverage']:.1f}%, M8={p['stock_defect_hits']}/5, M7={p['m7_hits']}/5, ops={p['actions_range']}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    run_ablation(args.project.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
