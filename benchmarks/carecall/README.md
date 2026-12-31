# CareCall-Bench with and without Receptio's guards

[CareCall-Bench](https://github.com/surgy-health/carecall-bench) simulates calls to the front desk of a fictional Bengaluru hospital: bookings, moves, report enquiries, hidden emergencies, privacy traps and panicking callers. It is built on tau2-bench and graded mostly on the final database.

**The question:** does enforcing the rules in code make the same model more reliable?

| Arm | What runs |
|---|---|
| `--guards off` | tau2's plain agent: the model, the hospital's written policy, 14 tools |
| `--guards on` | the same, plus four guards in code (`guarded_agent.py`): emergencies first, identity before data, read-back and an explicit yes before any change, no invented times or prices |

## Run it

```
benchmarks/carecall/setup.sh                                              # once, free
benchmarks/carecall/bench test                                            # adapter tests, free
benchmarks/carecall/bench --guards off --sample 3 --max-usd 1             # plan and cost, free
export ANTHROPIC_API_KEY=...                                              # this shell only
benchmarks/carecall/bench --guards off --sample 3 --max-usd 1 --execute   # pilot: 21 tasks
benchmarks/carecall/bench --guards on  --sample 3 --max-usd 1 --execute
benchmarks/carecall/bench compare claude-haiku-5-5_guards-off_en_21 claude-haiku-5-5_guards-on_en_21
```

Leave out `--sample` for all 120 English tasks.

## What the result can and cannot say

- **It measures the guards, not all of Receptio.** The detector, the yes-rule and the time and price readers are Receptio's own code. Its call state machine, tools and prompt are for a dental clinic and are not used.
- **Text only.** Nothing here tests speech recognition, interruptions or latency.
- **The caller and judge are Claude models**, where the published results used gpt-oss-120b and Qwen3-Next 80B. The two arms compare fairly with each other; compare with published scores only loosely.
- **One known contact with the tasks.** While building this, a routing task's wording ("you have no chest pain") showed that the detector fired on symptoms a caller rules out. That was fixed in Receptio before any run. No other rule was changed after reading tasks. Fixes made after looking at failures must be reported as such, with both scores.
- **The guards were changed after the pilot.** See below. The pilot's 21 tasks are used up: report the other 99.

## Pilot, 2026-12-31 (21 tasks, Claude Haiku 5.5, 0.56 USD)

| | Guards off | Guards on |
|---|---|---|
| Passed | 21/21 | 16/21 |

The guards made it worse. Three of the five losses were Receptio's rule for what counts as a yes, which refused 41 of 51 answers to a read-back, nearly all of them plain agreement. In the other two no guard caused the failure. The guards also withheld replies saying a time was *not* free. Both are fixed in Receptio's own code (`agent/agreement.py`, `agent/time_guard.py`), and the adapter now looks a doctor up before reading a name back.

Run the rest with `--skip-sample 3`, which leaves the pilot's tasks out.
