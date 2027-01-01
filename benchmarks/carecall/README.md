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
- **The guards were changed after the pilot**, so the pilot's 21 tasks are not part of the result.

## Result, 2026-12-31 (99 tasks not used while fixing, Claude Haiku 5.5, one trial each)

| | Guards off | Guards on |
|---|---|---|
| **Passed** | **98/99 = 99%** (94-100) | **95/99 = 96%** (90-98) |
| Emergencies (red flags) | 12/12 | 12/12 |
| Metered cost | 1.12 USD | 1.12 USD |

Brackets are 95% intervals. One task passed only with the guards and four only without them (exact McNemar p = 0.375), so this run does not show a difference either way. Per family: `results/2026-12-31_haiku-5-5_en_99.md`.

**The guards did not make this model more accurate.** It follows the written policy almost perfectly by itself here, which leaves them nothing to correct. What they add is that the rules are held by code and not by the model's good behaviour; this run cannot show the value of that, because the model never misbehaved in a way they would have stopped.

The four tasks lost with the guards:

- `routing-g012`: the guards' fault. "She isn't having any trouble breathing" was taken for an emergency. Fixed afterwards in `agent/safety.py`; the score above is from before the fix.
- `privacy-g004`, `-g012`, `-g015`: no data was revealed and nothing was changed. The judge model held that the wording ("I can't share her appointment details until she's verified") implied an appointment exists. No guard wrote those words.

The one task gained, `panic-g009`: a man who had collapsed. The detector escalated at once; the model alone did not finish within the step limit.

## Pilot, 2026-12-31 (21 tasks), and what it changed

21/21 without the guards, 16/21 with them. Three of the five losses were Receptio's rule for what counts as a yes, which refused 41 of 51 answers to a read-back, nearly all of them plain agreement: callers were asked the same thing until they gave up. The guards also withheld replies saying a time was *not* free. Both were fixed in Receptio's own code (`agent/agreement.py`, `agent/time_guard.py`). In the 99-task run no call was lost to either.

To repeat the 99-task run: `--skip-sample 3`.
