"""Check the published simpleCart(js) cart behavior in an isolated Playwright page."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from importlib.metadata import version
import os
from pathlib import Path
from random import Random
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from experiment import write_json
from oracle import difference


COMMIT = "51a9a38d71ecf4c3f778467b4754c3e25a5c3d4d"
ASSETS = {
    "jquery-3.7.1.min.js": ("https://code.jquery.com/jquery-3.7.1.min.js",
                           "fc9a93dd241f6b045cbff0481cf4e1901becd0e12fb45166a8f17f95823f0b1a"),
    "simpleCart.js": (f"https://raw.githubusercontent.com/wojodesign/simplecart-js/{COMMIT}/simpleCart.js",
                      "286fdd44b7b5244b84811d3d516437f81795cc079f27edb1acce26bacaf0d9bf"),
}
PRICE_CENTS = {"A": 19, "B": 235}
SEEDS = (271, 433, 619, 877, 1069)
HTML = """<!doctype html><meta charset="utf-8"><title>simpleCart verification</title>
<script src="/jquery-3.7.1.min.js"></script><script src="/simpleCart.js"></script>
<script>simpleCart.ready(function () { window.cartReady = true; });</script>"""
STEP = """({step, prices}) => {
    const cart = window.simpleCart;
    const [op, sku, quantity] = step;
    if (op === 'add') {
        cart.add({item_number: sku, name: sku, price: prices[sku] / 100, quantity});
    } else if (op === 'decrement') {
        cart.find({item_number: sku})[0].decrement(quantity);
        cart.update();
    } else if (op === 'remove') {
        cart.find({item_number: sku})[0].remove();
    } else if (op === 'clear') {
        cart.empty();
    }
    const cents = (amount) => Math.round(amount * 100);
    return {
        lines: cart.items().map(item => [item.get('item_number'), item.quantity(), cents(item.total())])
            .sort((a, b) => a[0].localeCompare(b[0])),
        quantity: cart.quantity(),
        subtotal_cents: cents(cart.total()),
    };
}"""

REGRESSIONS = {
    "decimal_subtotal": [["add", "A", 3], ["add", "B", 2]],
    "merge_one_item": [["add", "A", 2], ["add", "A", 3]],
    "decrement_to_zero": [["add", "B", 2], ["decrement", "B", 2], ["reload"]],
    "remove_one_keep_other": [["add", "A", 2], ["add", "B", 2], ["remove", "A"], ["reload"]],
    "decrement_and_reload": [["add", "B", 3], ["decrement", "B", 1], ["reload"]],
    "clear_and_reload": [["add", "A", 3], ["add", "B", 2], ["clear"], ["reload"]],
}


def load_assets(directory):
    scripts = {}
    for name, (url, digest) in ASSETS.items():
        if directory:
            data = (directory / name).read_bytes()
        else:
            with urlopen(url, timeout=30) as response:
                data = response.read()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected checksum for {name}")
        scripts[name] = data
    return scripts


def apply(cart, step):
    op, *args = step
    if op == "add":
        sku, count = args
        cart[sku] = cart.get(sku, 0) + count
    elif op == "decrement":
        sku, count = args
        cart[sku] -= count
        if cart[sku] == 0:
            del cart[sku]
    elif op == "remove":
        del cart[args[0]]
    elif op == "clear":
        cart.clear()


def expected(steps):
    cart = {}
    snapshots = []
    for step in steps:
        apply(cart, step)
        lines = [[sku, count, PRICE_CENTS[sku] * count] for sku, count in sorted(cart.items())]
        snapshots.append({"lines": lines, "quantity": sum(cart.values()),
                          "subtotal_cents": sum(line[2] for line in lines)})
    return snapshots


def generated_cases(seed):
    rng = Random(seed)
    for _ in range(50):
        steps = []
        cart = {}
        for _ in range(rng.randint(1, 5)):
            op = rng.choice(("add", "reload", "clear", "remove", "decrement")) if cart else "add"
            if op == "add":
                step = [op, rng.choice(tuple(PRICE_CENTS)), rng.randint(1, 4)]
            elif op == "decrement":
                sku = rng.choice(tuple(cart))
                step = [op, sku, rng.randint(1, cart[sku])]
            elif op == "remove":
                step = [op, rng.choice(tuple(cart))]
            else:
                step = [op]
            apply(cart, step)
            steps.append(step)
        yield steps


def observe(page, identity, steps):
    page.evaluate("localStorage.clear()")
    page.reload()
    page.wait_for_function("window.cartReady === true")
    snapshots = []
    for step in steps:
        if step[0] == "reload":
            page.reload()
            page.wait_for_function("window.cartReady === true")
        snapshots.append(page.evaluate(STEP, {"step": step, "prices": PRICE_CENTS}))
    wanted = expected(steps)
    return {"case": identity, "steps": steps, "expected": wanted, "actual": snapshots,
            "first_difference": difference(wanted, snapshots)}


def run(output, assets):
    if output.exists():
        raise FileExistsError(f"Choose a new output file: {output}")
    scripts = load_assets(assets)
    origin = "http://simplecart.test"
    documents = {f"{origin}/": ("text/html; charset=utf-8", HTML.encode("utf-8")),
                 **{f"{origin}/{name}": ("application/javascript", data) for name, data in scripts.items()}}

    def serve(route):
        document = documents.get(route.request.url)
        if document is None:
            route.abort()
        else:
            content_type, content = document
            route.fulfill(body=content, content_type=content_type)

    channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
    options = {"channel": channel} if channel else {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(**options)
        browser_version = browser.version
        try:
            context = browser.new_context()
            context.route("**/*", serve)
            page = context.new_page()
            page.goto(origin)
            page.wait_for_function("window.cartReady === true")
            targeted = [observe(page, identity, steps) for identity, steps in REGRESSIONS.items()]
            rounds = []
            for seed in SEEDS:
                cases = [observe(page, index, steps) for index, steps in enumerate(generated_cases(seed), 1)]
                rounds.append({"seed": seed, "cases": cases})
        finally:
            browser.close()

    all_cases = targeted + [case for row in rounds for case in row["cases"]]
    counters = {"targeted_passed": sum(case["first_difference"] is None for case in targeted),
                "targeted_total": len(targeted),
                "generated_passed": sum(case["first_difference"] is None for row in rounds
                                        for case in row["cases"]),
                "generated_total": sum(len(row["cases"]) for row in rounds),
                "checked_steps": sum(len(case["steps"]) for case in all_cases)}
    control = expected([["add", "A", 2], ["reload"]])
    wrong_persistence = [control[0], {"lines": [], "quantity": 0, "subtotal_cents": 0}]
    control_difference = difference(control, wrong_persistence)
    if not control_difference or control_difference["step"] != 2:
        raise RuntimeError("The comparator failed the simulated persistence-error control")
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, {"completed_utc": datetime.now(timezone.utc).isoformat(),
                        "package": "simpleCart(js)", "version": "3.0.5", "commit": COMMIT,
                        "browser": browser_version, "playwright": version("playwright"),
                        "assets": {name: {"url": url, "sha256": digest}
                                   for name, (url, digest) in ASSETS.items()},
                        "price_cents": PRICE_CENTS, "summary": counters,
                        "simulated_persistence_error": control_difference,
                        "targeted": targeted, "rounds": rounds})
    print(counters)
    return counters["targeted_passed"] + counters["generated_passed"] == len(all_cases)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--assets", type=Path, help="Optional directory of the two pinned JavaScript files")
    args = cli.parse_args()
    raise SystemExit(0 if run(args.output, args.assets) else 1)
