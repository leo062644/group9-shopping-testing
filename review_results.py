"""Cross-check the saved benchmark against every experiment record."""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean

EXPECTED_REPEATS = {"BVA/ECP": 5, "Random": 5, "PBT": 5, "Codex LLM": 1}
ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def review(directory):
    summary = read(directory / "summary.json")
    assert summary["mode"] == "formal" and summary["budget"] == 50
    assert Counter(r["method"] for r in summary["rounds"]) == EXPECTED_REPEATS
    variants = summary["mutants"]
    assert variants == [f"M{i}" for i in range(1, 9)]
    qualification = read(directory / "qualification.json")
    assert set(qualification) == set(variants)
    assert all(item["normal"] is None and item["fault"]["kind"] == "mismatch"
               for item in qualification.values())
    assert all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == digest
               for name, digest in summary["source_sha256"].items())
    with (directory / "summary.csv").open(encoding="utf-8-sig", newline="") as stream:
        exported = list(csv.DictReader(stream))
    assert len(exported) == len(summary["rounds"])
    for row, csv_row in zip(summary["rounds"], exported):
        raw = read(directory / row["raw"])
        assert all(raw[key] == value for key, value in row.items())
        assert len(raw["cases"]) == row["cases_per_version"] == 50
        assert set(raw["differences"]) == {"base", *variants}
        assert all(len(items) == 50 for items in raw["differences"].values())
        assert raw["differences"]["base"] == [None] * 50
        assert row["execution_errors"] == 0 and row["normal_mismatches"] == 0
        assert row["explorations"] == len(raw["cases"]) * len(raw["differences"])
        assert int(csv_row["confirmed_count"]) == len(row["confirmed"])
        coverage = read(directory / row["coverage"]["file"])
        file = next(iter(coverage["files"].values()))
        assert file["summary"]["num_branches"] == row["coverage"]["total"]
        assert file["summary"]["covered_branches"] == row["coverage"]["covered"]
        assert file["missing_branches"] == row["coverage"]["missing"]
        for defect in row["confirmed"]:
            witness = raw["witnesses"][defect]
            assert witness["confirmed"]
            assert witness["normal_replay"] is None
            assert witness["variant_replay"]["kind"] == "mismatch"
            assert raw["cases"][witness["case_id"] - 1] == witness["original"]
        assert row["diagnostic_executions"] == sum(
            2 + 2 * len(w["attempts"]) for w in raw["witnesses"].values())
    return summary


def aggregate(summary):
    result = []
    for name in EXPECTED_REPEATS:
        rounds = [row for row in summary["rounds"] if row["method"] == name]
        hits = [len(r["confirmed"]) for r in rounds]
        branch = [r["coverage"]["covered"] for r in rounds]
        result.append({
            "method": name, "n": len(rounds), "hits": hits,
            "detection": 100 * mean(hits) / len(summary["mutants"]),
            "branch_counts": branch, "branch_total": rounds[0]["coverage"]["total"],
            "coverage": 100 * mean(branch) / rounds[0]["coverage"]["total"],
            "hit_counts": {v: sum(v in row["confirmed"] for row in rounds) for v in summary["mutants"]},
            "seconds": {key: mean(row[key] for row in rounds) for key in (
                "local_preparation_seconds", "explore_seconds", "diagnostic_seconds")},
        })
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    args = cli.parse_args()
    summary = review(args.directory)
    print(json.dumps({"checked_rounds": len(summary["rounds"]),
                      "explorations": sum(row["explorations"] for row in summary["rounds"]),
                      "diagnostics": sum(row["diagnostic_executions"] for row in summary["rounds"]),
                      "strategies": aggregate(summary)}, ensure_ascii=False, indent=2))
