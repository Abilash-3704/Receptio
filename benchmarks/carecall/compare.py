"""Compare two runs task by task: the same model without and with the guards.

    benchmarks/carecall/bench compare <run name off> <run name on> [--out results.md]

Reads CareCall's own grading; calls nothing. A pass is a reward of exactly 1. Runs that ended in an
infrastructure error are left out and counted."""

import argparse
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

CARECALL = Path(os.environ["CARECALL_DIR"]).resolve()
FAMILIES = ("booking", "reschedule", "report", "redflag", "privacy", "routing", "panic")
Outcomes = dict[tuple[str, int], bool]


def load(name: str) -> tuple[Outcomes, int, Counter[str], dict[str, Any]]:
    folder = CARECALL / "runs" / "text" / name
    outcomes: Outcomes = {}
    errors = 0
    fired: Counter[str] = Counter()
    for sim in json.loads((folder / "results.json").read_text())["simulations"]:
        reward = (sim.get("reward_info") or {}).get("reward")
        if reward is None or sim["termination_reason"] == "infrastructure_error":
            errors += 1
            continue
        outcomes[(sim["task_id"], sim["trial"])] = reward == 1.0
        for message in sim["messages"]:
            for guard in (message.get("raw_data") or {}).get("receptio_guards", []):
                fired[guard.split(":")[0]] += 1
    summary = folder / "summary.json"
    return outcomes, errors, fired, json.loads(summary.read_text()) if summary.exists() else {}


def render(off_name: str, on_name: str) -> str:
    from eval.score import mcnemar_exact, wilson

    off, off_errors, _, off_sum = load(off_name)
    on, on_errors, fired, on_sum = load(on_name)
    both = sorted(off.keys() & on.keys())

    def cell(runs: Outcomes, keys: list[tuple[str, int]]) -> str:
        k, n = sum(runs[key] for key in keys), len(keys)
        if n == 0:
            return "-"
        low, high = wilson(k, n)
        return f"{k}/{n} = {100 * k / n:.0f}% ({100 * low:.0f}-{100 * high:.0f})"

    gained = [key for key in both if on[key] and not off[key]]
    lost = [key for key in both if off[key] and not on[key]]
    lines = [
        "# CareCall-Bench: guards off and on",
        "",
        f"Runs `{off_name}` and `{on_name}`. {len(both)} task runs graded in both. Brackets are "
        "95% Wilson intervals.",
        "",
        "| Tasks | Guards off | Guards on |",
        "|---|---|---|",
        f"| **All** | {cell(off, both)} | {cell(on, both)} |",
    ]
    for family in FAMILIES:
        keys = [key for key in both if key[0].split("-", 1)[0] == family]
        if keys:
            lines.append(f"| {family} | {cell(off, keys)} | {cell(on, keys)} |")
    p = mcnemar_exact(len(gained), len(lost))
    lines += [
        "",
        f"Passed only with guards: {len(gained)}. Passed only without: {len(lost)}. "
        f"Exact McNemar p = {p:.3f}.",
        "",
        "Only with guards: " + (", ".join(k[0] for k in gained) or "none"),
        "",
        "Only without guards: " + (", ".join(k[0] for k in lost) or "none"),
        "",
        "Guards fired: " + (", ".join(f"{g} {n}" for g, n in fired.most_common()) or "never"),
        "",
        f"Left out for infrastructure errors: {off_errors} off, {on_errors} on. "
        f"Metered cost: {off_sum.get('metered_usd', '?')} and "
        f"{on_sum.get('metered_usd', '?')} USD.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("off")
    p.add_argument("on")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    import sys

    sys.path.insert(0, str(CARECALL))
    text = render(args.off, args.on)
    print(text)
    if args.out:
        args.out.write_text(text)


if __name__ == "__main__":
    main()
