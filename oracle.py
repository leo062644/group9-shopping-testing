"""Reference calculation derived from SPEC.md, independent of the server code."""

import re

# Kept separate from the implementation so the reference can reveal catalog drift.
PRICES = dict(penny=1, cable=99, case=100, stand=499, hub=500, kit=1000, pro=1001)
INITIAL = dict(penny=20, cable=12, case=5, stand=3, hub=12, kit=10, pro=2)


def expected(steps):
    pending = {}
    sold = dict.fromkeys(INITIAL, 0)
    outcomes = []
    for step in steps:
        status = "ok"
        if step[0] == "checkout":
            if len(pending) == 0:
                status = "empty_cart"
            elif step[1] is False:
                status = "payment_failed"
            else:
                sold = {sku: bought + pending.get(sku, 0) for sku, bought in sold.items()}
                pending = {}
                status = "purchased"
        elif step[0] == "remove":
            pending = {sku: qty for sku, qty in pending.items() if sku != step[1]}
        else:
            sku, raw = step[1:]
            number = int(raw) if isinstance(raw, str) and re.fullmatch("[0-9]+", raw) else raw
            if type(number) is not int or number not in range(1, 11):
                status = "invalid_quantity"
            elif sold[sku] + number > INITIAL[sku]:
                status = "insufficient_stock"
            else:
                pending = {**pending, sku: number}
        subtotal = sum(PRICES[sku] * count for sku, count in pending.items())
        total = subtotal if subtotal < 1000 else subtotal - 100
        outcomes.append(dict(status=status, cart=dict(pending),
                             stock={sku: count - sold[sku] for sku, count in INITIAL.items()},
                             subtotal=subtotal, total=total, discount=subtotal - total))
    return outcomes


def difference(target, actual):
    if not isinstance(actual, list) or len(actual) != len(target):
        return {"kind": "execution_error", "detail": "Unexpected outcome count"}
    for index, (want, got) in enumerate(zip(target, actual), 1):
        if not isinstance(got, dict) or got.keys() != want.keys():
            return {"kind": "execution_error", "detail": "Unexpected state schema"}
        changes = {key: {"expected": value, "actual": got[key]}
                   for key, value in want.items() if got[key] != value}
        if changes:
            return {"kind": "mismatch", "step": index, "fields": changes}
    return None
