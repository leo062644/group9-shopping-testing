"""Archive the holdout benchmark inputs before implementing the new faults."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from evaluation_replay import convert_batch
from oracle import INITIAL, PRICES
from sensitivity import select_cases
from server import validate_case
from stateful_ablation import SEEDS, stateful_cases


ROOT = Path(__file__).resolve().parent
ACTION_CAP = 50


def freeze(output):
    source_hashes = {}

    def load(relative):
        data = (ROOT / relative).read_bytes()
        source_hashes[relative] = sha256(data).hexdigest()
        return json.loads(data)

    batches = []

    def add(method, round_number, seed, cases):
        if len(cases) != 50:
            raise ValueError(f"Expected 50 cases in {method} batch {round_number}")
        for case in cases:
            validate_case(case)
        indices, actions, _ = select_cases(cases, set(), False, ACTION_CAP)
        batches.append({"method": method, "round": round_number, "seed": seed, "cases": cases,
                        "capped_case_count": len(indices), "capped_actions": actions})

    for method_index, count in ((1, 1), (2, 5), (3, 5), (4, 1)):
        for round_number in range(1, count + 1):
            row = load(f"artifacts/formal/round-{method_index}-{round_number}.json")
            add(row["method"], row["round"], row["seed"], row["cases"])

    for batch in load("artifacts/evaluation/evaluation_inputs.json")["batches"]:
        add("GPT-6.2 Sol", batch["batch"], None, convert_batch(batch, validate_case))

    for round_number, seed in enumerate(SEEDS, 1):
        add("State-aware", round_number, seed, stateful_cases(seed, 50, INITIAL, PRICES))

    for relative in ("SPEC.md", "shop.py", "oracle.py", "mutants.py", "strategies.py",
                     "stateful_ablation.py", "experiment.py", "server.py", "web/index.html",
                     "sensitivity.py", "evaluation_replay.py"):
        source_hashes[relative] = sha256((ROOT / relative).read_bytes()).hexdigest()

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as file:
        json.dump({"frozen_utc": datetime.now(timezone.utc).isoformat(),
                   "action_cap": ACTION_CAP,
                   "protocol": "Fixed case order; one run per archived batch; run all cases and "
                               "score the preselected prefix under the operation cap; "
                               "use a separate activation check for each holdout variant; "
                               "require clean baseline and browser replay of each detected fault.",
                   "source_sha256": source_hashes, "batches": batches},
                  file, ensure_ascii=False, separators=(",", ":"))
        file.write("\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    freeze(cli.parse_args().output)
