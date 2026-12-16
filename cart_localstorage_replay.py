"""Replay eight quantity cases against two published cart-localstorage builds."""

import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tarfile
from urllib.request import urlopen

from playwright.sync_api import sync_playwright


PACKAGES = {
    "1.1.3": "96f56b92ba537a2cea6c6fc85d3519eff59a8be58c438f23b8c5503869365c13",
    "1.1.4": "2b0d2814c4ac35d5bcf9097c48715e5e6455f64b8ad05ef9cba3a41af9a4b655",
}
PACKAGE_URL = "https://registry.npmjs.org/cart-localstorage/-/cart-localstorage-{release}.tgz"
ORIGIN = "http://127.0.0.1:41713/"
PRICES = {"A": 100, "B": 70}
CASES = {
    "last_unit": [["add", "A", 1], ["quantity", "A", -1]],
    "last_two_units": [["add", "A", 2], ["quantity", "A", -2]],
    "other_item_retained": [["add", "A", 1], ["add", "B", 2], ["quantity", "A", -1]],
    "local_storage_reload": [["add", "A", 1], ["quantity", "A", -1], ["reload"]],
    "one_unit_left": [["add", "A", 2], ["quantity", "A", -1]],
    "below_zero": [["add", "A", 1], ["quantity", "A", -2]],
    "no_quantity_change": [["add", "A", 2], ["quantity", "A", 0]],
    "explicit_remove": [["add", "A", 1], ["remove", "A"]],
}
SNAPSHOT = """() => ({
    cart: Object.fromEntries(cartLS.list().map(item => [item.id, item.quantity])),
    total: cartLS.total(),
})"""
PERFORM = """({step: [action, id, quantity], prices}) => {
    if (action === 'add') cartLS.add({id, price: prices[id]}, quantity);
    if (action === 'quantity') cartLS.quantity(id, quantity);
    if (action === 'remove') cartLS.remove(id);
}"""


def load_bundle(release, local_packages):
    if local_packages is not None:
        payload = (local_packages / f"cart-localstorage-{release}.tgz").read_bytes()
    else:
        with urlopen(PACKAGE_URL.format(release=release), timeout=20) as response:
            payload = response.read()
    if hashlib.sha256(payload).hexdigest() != PACKAGES[release]:
        raise RuntimeError(f"Package checksum mismatch for {release}")
    with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as package:
        entry = package.extractfile("package/dist/cart-localstorage.min.js")
        return entry.read().decode("utf-8")


def expected(steps):
    cart = {}
    states = []
    for action, *arguments in steps:
        if action == "add":
            sku, quantity = arguments
            cart[sku] = cart.get(sku, 0) + quantity
        elif action == "quantity":
            sku, change = arguments
            if cart[sku] + change > 0:
                cart[sku] += change
            else:
                del cart[sku]
        elif action == "remove":
            cart.pop(arguments[0], None)
        states.append({"cart": dict(cart), "total": sum(PRICES[sku] * n for sku, n in cart.items())})
    return states


def observe(browser, bundle, steps):
    context = browser.new_context()
    try:
        context.add_init_script(script=bundle + "\n;globalThis.cartLS = cartLS;\n")
        page = context.new_page()
        page.route(ORIGIN, lambda route: route.fulfill(content_type="text/html", body="<!doctype html>"))
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(ORIGIN)
        states = []
        for step in steps:
            if step[0] == "reload":
                page.reload()
            else:
                page.evaluate(PERFORM, {"step": step, "prices": PRICES})
            states.append(page.evaluate(SNAPSHOT))
        if errors:
            raise RuntimeError(errors)
        return states
    finally:
        context.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="Group 9 checkout containing oracle.py")
    parser.add_argument("output", type=Path, help="Path for the JSON results")
    parser.add_argument("--packages", type=Path, help="Directory with the two npm tarballs")
    parser.add_argument("--release", choices=PACKAGES,
                        help="Check one release and return exit code 1 when a case fails")
    args = parser.parse_args()
    sys.path.insert(0, str(args.project.resolve()))
    from oracle import difference

    releases = [args.release] if args.release else list(PACKAGES)
    bundles = {release: load_bundle(release, args.packages) for release in releases}
    results = []
    with sync_playwright() as playwright:
        channel = os.environ.get("GROUP9_BROWSER_CHANNEL")
        browser = playwright.chromium.launch(**({"channel": channel} if channel else {}))
        try:
            browser_version = browser.version
            for release, bundle in bundles.items():
                for name, steps in CASES.items():
                    want, got = expected(steps), observe(browser, bundle, steps)
                    results.append({"release": release, "case": name, "steps": steps,
                                    "expected": want, "actual": got, "first_difference": difference(want, got)})
        finally:
            browser.close()
    report = {"completed_utc": datetime.now(timezone.utc).isoformat(), "browser": browser_version,
              "channel": channel or "chromium", "playwright": version("playwright"),
              "package_sha256": {release: PACKAGES[release] for release in releases},
              "oracle_sha256": hashlib.sha256((args.project / "oracle.py").read_bytes()).hexdigest(),
              "results": results}
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    for release in releases:
        rows = [row for row in results if row["release"] == release]
        failed = [row["case"] for row in rows if row["first_difference"] is not None]
        print(release, f"{len(rows) - len(failed)}/{len(rows)} pass", ", ".join(failed))
    if args.release and any(row["first_difference"] is not None for row in results):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
