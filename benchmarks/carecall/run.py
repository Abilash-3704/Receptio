"""Run CareCall-Bench on Anthropic models, with or without Receptio's guards.

    benchmarks/carecall/setup.sh                                   # once; free
    benchmarks/carecall/bench --guards off --sample 3 --max-usd 1  # shows the plan and the cost
    benchmarks/carecall/bench --guards off --sample 3 --max-usd 1 --execute

Nothing is sent without `--execute`. It drives CareCall's own runner (scripts/run_text.py), whose
grading, caller clean-up and spend guard are used unchanged. What is changed, because that runner
only takes Bedrock models: the model check, the price table, and which agent is built. Results go to
CareCall's runs/text/<name>/ (results.json, summary.json)."""

import argparse
import os
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
RECEPTIO = HERE.parents[1]
CARECALL = Path(os.environ.get("CARECALL_DIR", RECEPTIO / ".benchmarks" / "carecall-bench"))
FAMILIES = ("booking", "reschedule", "report", "redflag", "privacy", "routing", "panic")

# USD per million tokens (input, output), from Anthropic's price list as reported on 2026-12-31.
# Haiku 5.5's rate is the one for prompts up to 100k tokens; these calls stay far below that.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0)}
# Neither model takes a temperature. Haiku's thinking is off, as in Receptio; Sonnet's cannot be.
MODEL_ARGS: dict[str, dict[str, Any]] = {
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}, "max_tokens": 1024},
    "claude-sonnet-5-5": {"max_tokens": 4096},
}


def parse(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    p.add_argument("--guards", choices=["on", "off"], required=True)
    p.add_argument("--agent", default="claude-haiku-5-5", choices=sorted(PRICES))
    p.add_argument("--caller", default="claude-haiku-5-5", choices=sorted(PRICES))
    p.add_argument("--judge", default="claude-sonnet-5-5", choices=sorted(PRICES))
    p.add_argument("--sample", type=int, help="this many tasks of each family (default: all)")
    p.add_argument(
        "--skip-sample", type=int, default=0, help="leave out the first N of each family"
    )
    p.add_argument("--tasks", nargs="+", help="task ids, instead of --sample")
    p.add_argument("--hinglish", action="store_true", help="the Hinglish twins instead of English")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--max-usd", type=float, required=True, help="stop once spend passes this")
    p.add_argument("--max-usd-per-run", type=float, default=0.25)
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--name", help="run name (default: made from the options)")
    p.add_argument("--resume", action="store_true", help="continue a run of the same --name")
    p.add_argument("--execute", action="store_true", help="really call the API and spend money")
    return p.parse_args(argv)


def pick(ids: list[str], lang: str, sample: int | None, skip: int = 0) -> list[str]:
    """The first `sample` tasks of each family in the benchmark's own order: a fixed choice, the
    same for both arms, made without looking at what is in them."""
    by_family: dict[str, list[str]] = defaultdict(list)
    for task_id in ids:
        if task_id.endswith(f"-{lang}"):
            by_family[task_id.split("-", 1)[0]].append(task_id)
    return [t for family in FAMILIES for t in by_family[family][skip:][:sample]]


def adapt(rt: Any, guards: bool) -> None:
    """Teach CareCall's runner about Anthropic's API and the guarded agent."""

    def check(model: str, flag: str) -> None:
        if not model.startswith("anthropic/"):
            raise rt.PlanError(f"{flag} must be anthropic/<model>; got {model!r}")

    rt.check_bedrock = check
    rt.bedrock_model_id = lambda model: model.removeprefix("anthropic/")
    for model, (usd_in, usd_out) in PRICES.items():
        rt.PRICES[model] = rt.Price(usd_in, usd_out, "Anthropic price list, 2026-12-31")

    # A CareCall conversation opens with the agent's greeting; Anthropic wants a user turn first.
    from tau2.utils import llm_utils

    to_messages = llm_utils.to_litellm_messages

    def user_first(messages: Any) -> Any:
        out = to_messages(messages)
        first = next((i for i, m in enumerate(out) if m["role"] != "system"), None)
        if first is not None and out[first]["role"] == "assistant":
            out.insert(first, {"role": "user", "content": "(the call has connected)"})
        return out

    llm_utils.to_litellm_messages = user_first

    build = rt.make_config

    def make_config(plan: Any, args: argparse.Namespace) -> Any:
        config = build(plan, args)
        config.llm_args_agent = dict(MODEL_ARGS[rt.bedrock_model_id(plan.agent_llm)])
        config.llm_args_user = dict(MODEL_ARGS[rt.bedrock_model_id(plan.user_llm)])
        if guards:
            config.agent = "receptio_guarded"
        return config

    rt.make_config = make_config


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    if not (CARECALL / "scripts" / "run_text.py").exists():
        print(f"CareCall-Bench is not at {CARECALL}. Run benchmarks/carecall/setup.sh first.")
        return 2
    if args.execute and not os.environ.get("ANTHROPIC_API_KEY"):
        print("Set ANTHROPIC_API_KEY in this shell first (never in a file you commit).")
        return 2
    # CareCall first: both projects have a `scripts` folder.
    sys.path[:0] = [str(CARECALL), str(RECEPTIO), str(HERE)]
    os.environ.setdefault("TAU2_DATA_DIR", str(CARECALL / "third_party" / "tau2-bench" / "data"))

    import guarded_agent
    from tau2.registry import registry

    from scripts import run_text as rt

    adapt(rt, args.guards == "on")
    registry.register_agent_factory(guarded_agent.create, guarded_agent.NAME)

    from domains.hospital_in.environment import register

    register()
    lang = "hi" if args.hinglish else "en"
    ids = [t.id for t in registry.get_tasks_loader(rt.DOMAIN)("generated")]
    tasks = args.tasks or pick(ids, lang, args.sample, args.skip_sample)
    whole = args.sample is None and not args.tasks and not args.skip_sample
    size = "all" if whole else str(len(tasks))
    name = args.name or f"{args.agent}_guards-{args.guards}_{lang}_{size}"
    forwarded = [
        "--split", "generated", "--tasks", *tasks,
        "--agent-llm", f"anthropic/{args.agent}",
        "--user-llm", f"anthropic/{args.caller}",
        "--judge-llm", f"anthropic/{args.judge}",
        "--trials", str(args.trials), "--concurrency", str(args.concurrency),
        "--max-usd", str(args.max_usd), "--max-usd-per-run", str(args.max_usd_per_run),
        "--save-to", name,
    ]  # fmt: skip
    if args.resume:
        forwarded.append("--resume")
    if not args.execute:
        forwarded.append("--dry-run")
    print(f"Guards {args.guards.upper()}, {len(tasks)} tasks, run name {name}")
    return rt.main(forwarded)


if __name__ == "__main__":
    sys.exit(main())
