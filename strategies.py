"""Candidate generation. This module sees the specification inputs only."""

import json
from pathlib import Path
import random

from hypothesis import Phase, given, seed, settings, strategies as st

from oracle import INITIAL
from server import validate_case

ROOT = Path(__file__).resolve().parent
SKUS = tuple(INITIAL)
VALUES = [-1, 0, 1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, "2", "2.5", "", "x", True]


def boundaries():
    cases = [[["set", "hub", value]] for value in VALUES]
    for sku in ("case", "stand", "pro"):
        stock = INITIAL[sku]
        cases.extend([[["set", sku, qty]] for qty in (stock - 1, stock, stock + 1)])
    cases.extend([
        [["set", "stand", 1], ["set", "hub", 1]],
        [["set", "hub", 2]],
        [["set", "pro", 1]],
        [["set", "kit", 2]],
        [["checkout", True]],
    ])
    for sku, quantity in (("pro", 1), ("case", 5), ("hub", 2), ("kit", 2)):
        initial = ["set", sku, quantity]
        cases.extend([
            [initial, ["checkout", False]],
            [initial, ["checkout", True]],
            [initial, ["remove", sku]],
            [initial, ["set", sku, 0]],
        ])
    cases.extend([
        [["set", "case", 3], ["checkout", True], ["set", "case", 3]],
        [["set", "stand", 2], ["set", "penny", 2], ["remove", "penny"]],
    ])
    return cases


def random_cases(seed_number, count):
    rng = random.Random(seed_number)
    cases = []
    for _ in range(count):
        steps = []
        for _ in range(rng.randint(1, 5)):
            operation = rng.choice(["set", "remove", "checkout"])
            if operation == "set":
                steps.append([operation, rng.choice(SKUS), rng.choice(VALUES)])
            elif operation == "remove":
                steps.append([operation, rng.choice(SKUS)])
            else:
                steps.append([operation, rng.choice([True, False])])
        cases.append(steps)
    return cases


def property_cases(seed_number, count):
    sku = st.sampled_from(SKUS)
    step = st.one_of(
        st.tuples(st.just("set"), sku, st.sampled_from(VALUES)),
        st.tuples(st.just("remove"), sku),
        st.tuples(st.just("checkout"), st.booleans()),
    )
    cases = []

    @seed(seed_number)
    @settings(max_examples=count, database=None, deadline=None, phases=(Phase.generate,))
    @given(st.lists(step, min_size=1, max_size=5))
    def collect(steps):
        cases.append([list(item) for item in steps])

    collect()
    return cases


def generate(name, seed_number, count):
    if name == "BVA/ECP":
        cases = boundaries()
    elif name == "Random":
        cases = random_cases(seed_number, count)
    elif name == "PBT":
        cases = property_cases(seed_number, count)
    elif name == "Codex LLM":
        cases = json.loads((ROOT / "cases/codex_batch.json").read_text(encoding="utf-8"))["cases"]
    else:
        raise ValueError(name)
    for case in cases:
        validate_case(case)
    return cases[:count]
