"""Request fresh, specification-only batches through the authenticated Codex CLI."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
from time import perf_counter


GUIDANCE = """Generate exactly 50 test cases for the shopping-cart specification below.
Use only the specification in this message. Do not read files, execute tools, or use external sources.
Each case starts with an empty cart and the initial inventory and contains 1 to 5 steps.
The supported operations are set, remove, and checkout. Use only the listed SKU values.
Propose a diverse set of normal cases, boundary values, invalid quantity inputs, and multi-step state changes.
Return only the structured case data. Do not include expected results.

Specification
"""
SKUS = ["penny", "cable", "case", "stand", "hub", "kit", "pro"]


def object_schema(**fields):
    return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}


SKU = {"type": "string", "enum": SKUS}
STEPS = {"type": "array", "minItems": 1, "maxItems": 5, "items": {"anyOf": [
    object_schema(action={"type": "string", "enum": ["set"]}, sku=SKU,
                  quantity={"anyOf": [{"type": "number"}, {"type": "string", "maxLength": 24}, {"type": "boolean"}]}),
    object_schema(action={"type": "string", "enum": ["remove"]}, sku=SKU),
    object_schema(action={"type": "string", "enum": ["checkout"]}, approved={"type": "boolean"}),
]}}
SCHEMA = object_schema(cases={"type": "array", "minItems": 50, "maxItems": 50,
                              "items": object_schema(steps=STEPS)})


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def run_batch(index, root, model, prompt, schema, codex_version):
    folder = root / f"session-{index}"
    folder.mkdir(exist_ok=False)
    started = perf_counter()
    command = ["codex", "-a", "never", "exec", "--ephemeral", "--ignore-user-config", "--skip-git-repo-check",
               "--sandbox", "read-only", "--cd", str(folder), "--model", model,
               "-c", 'model_reasoning_effort="low"', "--output-schema", str(schema), "--json", "-"]
    proc = subprocess.run(command, input=prompt.encode("utf-8"), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=220, check=False)
    elapsed = perf_counter() - started
    output = proc.stdout.decode("utf-8", errors="replace")
    events = [json.loads(line) for line in output.splitlines() if line.startswith("{")]
    if proc.returncode != 0:
        errors = [e.get("error", {}).get("message", "") for e in events if e.get("type") == "turn.failed"]
        if not errors:
            errors = [proc.stderr.decode("utf-8", errors="replace").splitlines()[-1:]]
        raise RuntimeError(f"Codex batch {index} failed: {str(errors)[:420]}")
    tools = {"command_execution", "file_change", "mcp_tool_call", "web_search", "collab_tool_call"}
    if any(event.get("item", {}).get("type") in tools for event in events):
        raise RuntimeError(f"Codex batch {index} used tools")
    threads = [e["thread_id"] for e in events if e.get("type") == "thread.started"]
    turns = [e for e in events if e.get("type") == "turn.completed"]
    responses = [e["item"]["text"] for e in events if e.get("type") == "item.completed"
                 and e.get("item", {}).get("type") == "agent_message"]
    if len(threads) != 1 or len(turns) != 1 or not responses:
        raise RuntimeError(f"Batch {index} did not produce one completed new-session turn")
    data = json.loads(responses[-1])
    cases = data["cases"]
    if len(cases) != 50 or any(not 1 <= len(case["steps"]) <= 5 for case in cases):
        raise RuntimeError(f"Batch {index} did not meet the frozen case budget")
    usage = turns[0].get("usage", {})
    record = {"batch": index, "requested_model": model, "codex_version": codex_version,
              "reasoning_effort": "low", "completed_utc": datetime.now(timezone.utc).isoformat(),
              "elapsed_seconds": round(elapsed, 3), "turn_usage": usage,
              "session_sha256": hashlib.sha256(threads[0].encode()).hexdigest(),
              "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(), "cases": cases}
    write_json(root / f"batch-{index:02}.json", record)
    print(f"Batch {index}: {len(cases)} cases, {elapsed:.1f} s, usage={usage}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--model", default="gpt-5.5")
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(parents=True, exist_ok=False)
    spec = args.spec.read_text(encoding="utf-8")
    prompt = GUIDANCE + spec
    (root / "prompt.txt").write_bytes(prompt.encode("utf-8"))
    schema = root / "schema.json"
    write_json(schema, SCHEMA)
    cli_version = subprocess.check_output(["codex", "--version"], text=True).strip()
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = [pool.submit(run_batch, i, root, args.model, prompt, schema, cli_version) for i in range(1, 6)]
        for future in results:
            future.result()


if __name__ == "__main__":
    main()
