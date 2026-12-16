"""Zero-knowledge automated differential fuzzing and shrinking against cart-localstorage.

Runs a black-box random/stateful case generator (5 seeds x 50 cases) against real published
npm tarballs cart-localstorage 1.1.3 and 1.1.4 using the shared oracle.difference comparator,
automatically discovers failures without hand-crafted inputs, and delta-minimizes each witness.
"""

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import random
import sys

from playwright.sync_api import sync_playwright

SEEDS = (271, 433, 619, 877, 1069)


def generate_cart_cases(seed_number, count):
    """Black-box stateful generator for cart-localstorage API (add, quantity, remove, reload)."""
    rng = random.Random(seed_number)
    skus = ("A", "B")
    cases = []
    for _ in range(count):
        cart = {}
        steps = []
        for _ in range(rng.randint(1, 5)):
            if not cart:
                sku = rng.choice(skus)
                qty = rng.randint(1, 3)
                steps.append(["add", sku, qty])
                cart[sku] = cart.get(sku, 0) + qty
            else:
                op = rng.choices(["add", "quantity", "remove", "reload"], weights=[0.25, 0.45, 0.15, 0.15])[0]
                if op == "add":
                    sku = rng.choice(skus)
                    qty = rng.randint(1, 2)
                    steps.append(["add", sku, qty])
                    cart[sku] = cart.get(sku, 0) + qty
                elif op == "quantity":
                    sku = rng.choice(list(cart))
                    cur = cart[sku]
                    delta = rng.choice((-cur, -cur - 1, -1, 0, 1))
                    steps.append(["quantity", sku, delta])
                    if cur + delta > 0:
                        cart[sku] = cur + delta
                    else:
                        del cart[sku]
                elif op == "remove":
                    sku = rng.choice(list(cart))
                    steps.append(["remove", sku])
                    del cart[sku]
                else:
                    steps.append(["reload"])
        cases.append(steps)
    return cases


def shrink_case(browser, bundle, steps, expected_fn, observe_fn, difference_fn):
    """Greedy 1-step deletion shrinking while preserving a verified oracle mismatch."""
    current = list(steps)
    attempts = 0
    changed = True
    while changed and len(current) > 1:
        changed = False
        for i in range(len(current)):
            candidate = current[:i] + current[i + 1:]
            # Ensure candidate doesn't call quantity on a non-existent SKU (API precondition)
            cart = {}
            valid = True
            for step in candidate:
                if step[0] == "add":
                    cart[step[1]] = cart.get(step[1], 0) + step[2]
                elif step[0] == "quantity":
                    if step[1] not in cart:
                        valid = False
                        break
                    if cart[step[1]] + step[2] > 0:
                        cart[step[1]] += step[2]
                    else:
                        del cart[step[1]]
                elif step[0] == "remove":
                    cart.pop(step[1], None)
            if not valid:
                continue
            attempts += 1
            want = expected_fn(candidate)
            got = observe_fn(browser, bundle, candidate)
            if difference_fn(want, got) is not None:
                current = candidate
                changed = True
                break
    return current, attempts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--budget", type=int, default=50)
    args = parser.parse_args()
    project = args.project.resolve()
    sys.path.insert(0, str(project))
    from cart_localstorage_replay import PACKAGES, expected, load_bundle, observe
    from oracle import difference

    bundles = {rel: load_bundle(rel, None) for rel in PACKAGES}
    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    rounds = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **({"channel": channel} if channel else {}))
        try:
            browser_version = browser.version
            for idx, seed_num in enumerate(SEEDS, 1):
                cases = generate_cart_cases(seed_num, args.budget)
                round_entry = {"round": idx, "seed": seed_num, "budget": args.budget, "releases": {}}
                for rel, bundle in bundles.items():
                    failing_indices = []
                    first_witness = None
                    for case_idx, steps in enumerate(cases, 1):
                        want = expected(steps)
                        got = observe(browser, bundle, steps)
                        diff = difference(want, got)
                        if diff is not None:
                            failing_indices.append(case_idx)
                            if first_witness is None:
                                shrunk, shrink_attempts = shrink_case(
                                    browser, bundle, steps, expected, observe, difference
                                )
                                shrunk_want = expected(shrunk)
                                shrunk_got = observe(browser, bundle, shrunk)
                                shrunk_diff = difference(shrunk_want, shrunk_got)
                                first_witness = {
                                    "first_failing_case_id": case_idx,
                                    "original": steps,
                                    "minimized": shrunk,
                                    "shrink_attempts": shrink_attempts,
                                    "expected": shrunk_want,
                                    "actual": shrunk_got,
                                    "first_difference": shrunk_diff,
                                }
                    round_entry["releases"][rel] = {
                        "total_cases": len(cases),
                        "failing_cases": len(failing_indices),
                        "detected": len(failing_indices) > 0,
                        "first_witness": first_witness,
                    }
                rounds.append(round_entry)
                r113 = round_entry["releases"]["1.1.3"]
                r114 = round_entry["releases"]["1.1.4"]
                print(
                    f"Seed {seed_num}: v1.1.3 fails={r113['failing_cases']}/{args.budget} "
                    f"(first #{r113['first_witness']['first_failing_case_id']}, "
                    f"shrunk={r113['first_witness']['minimized']}); "
                    f"v1.1.4 fails={r114['failing_cases']}/{args.budget}"
                )
        finally:
            browser.close()

    report = {
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "browser": browser_version,
        "channel": channel or "chromium",
        "playwright": version("playwright"),
        "seeds": list(SEEDS),
        "budget_per_round": args.budget,
        "package_sha256": dict(PACKAGES),
        "oracle_sha256": hashlib.sha256((project / "oracle.py").read_bytes()).hexdigest(),
        "summary": {
            rel: {
                "rounds_detected": sum(r["releases"][rel]["detected"] for r in rounds),
                "total_rounds": len(rounds),
                "total_cases": sum(r["releases"][rel]["total_cases"] for r in rounds),
                "total_failing_cases": sum(r["releases"][rel]["failing_cases"] for r in rounds),
            }
            for rel in PACKAGES
        },
        "rounds": rounds,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("SUMMARY:", json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
