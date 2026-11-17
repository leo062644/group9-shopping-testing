"""Qualification checks for the shop, the reference, and the browser entry point."""

import os

from playwright.sync_api import sync_playwright
import pytest

from experiment import confirms, execute
from mutants import DEFECTS, VARIANTS
from oracle import expected
from server import serve
from shop import Shop
from strategies import generate


@pytest.mark.parametrize("method", ("BVA/ECP", "Random", "PBT", "Codex LLM"))
def test_each_strategy_supplies_full_budget(method):
    cases = generate(method, 271, 50)
    assert len(cases) == 50
    assert all(1 <= len(case) <= 5 for case in cases)


@pytest.mark.parametrize("variant", list(DEFECTS))
def test_fixture_changes_the_specified_outcome(variant):
    _, _, steps = DEFECTS[variant]
    base = Shop()
    mutated = VARIANTS[variant]()
    assert [base.execute(step) for step in steps] == expected(steps)
    assert [mutated.execute(step) for step in steps] != expected(steps)


def test_base_reference_expected_values():
    outcomes = expected([["set", "hub", 2], ["checkout", False], ["checkout", True]])
    assert [step["total"] for step in outcomes] == [900, 900, 0]
    assert [step["stock"]["hub"] for step in outcomes] == [12, 12, 10]
    assert outcomes[-1]["cart"] == {}


def test_browser_shop_and_replay():
    with serve() as url, sync_playwright() as playwright:
        options = {"channel": os.environ["GROUP9_BROWSER_CHANNEL"]} if os.environ.get("GROUP9_BROWSER_CHANNEL") else {}
        browser = playwright.chromium.launch(**options)
        try:
            page = browser.new_page()
            page.goto(url)
            page.select_option("#sku", "hub")
            page.fill("#quantity", "2")
            page.click("#update")
            page.wait_for_function("document.getElementById('summary').textContent.includes('應付 900')")
            assert execute(page, [["set", "hub", 2]], "base") is None
            assert confirms(page, DEFECTS["M3"][2], "M3")[0]
        finally:
            browser.close()
