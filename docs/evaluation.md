# Evaluation

This document summarizes what we measured on real memory stores and where each measurement stops.

## Task-aware wake replay

![Blind comparison of task-aware wake versus ordinary wake across 47 real past tasks](wake-replay.svg)

We replayed 47 real past tasks from one five-month store, cutting `LOG.txt` and `TREE/` back to only the memories recorded before each task.
A blind model judge compared the full startup output of `memo wake --for '<task>'` against bare `memo wake` across 28 swapped judging runs.

- Task-aware wake added clearly useful older facts on **28 of 47 tasks (60%)**.
- In blind preference judging, task-aware wake won **29 tasks**, tied **17**, and lost **1**.
- On **4 of 47 tasks**, the shorter 70-line cover of `wake --for` dropped a useful detail from coarser recent summaries that bare `wake` showed verbatim.

**Limits.**
These results come from one person's store and a model judge.
They measure what startup context the agent received, not whether the agent completed the full task better.

## Default wake budget (`WAKE_LINES=160`)

![Why BloodMem defaults to 160 wake lines](wake-160-eval.svg)

`WAKE_LINES` defaults to `160` (~38 KB, ~12k to 17k tokens).
In a four-model blinded evaluation on a 4,956-memory store, `160` reached the top open-task scores (tying `240` on planning), hit 100% on superseded rules, more than doubled 2 to 5 day term survival compared with smaller budgets, and fits within a single `read_file` handoff window.
Factual recall kept rising at `240` and `400` lines, so increase `WAKE_LINES` if you prefer a larger opening snapshot.

## CLI speed and memory footprint

Measured on an Intel Core i7-14700K (Linux x86-64) over a real 4,969-memory store, taking the median of 7 alternating runs per command with peak RSS and zero errors.
Python OptMem `main` is [VanTanev/OptMem](https://github.com/VanTanev/OptMem) commit `4167ef0`.

| Command | OptMem `main` (Python) | BloodMem (`memo`, native) | Speedup |
| --- | ---: | ---: | ---: |
| `wake` (bare) | 28.3 ms (17.4 MB) | **1.47 ms** (4.4 MB) | 19.3x |
| `zoom 0-255` | 29.3 ms (17.4 MB) | **1.20 ms** (4.0 MB) | 24.4x |
| `recall --regex` | 43.5 ms (20.9 MB) | **9.24 ms** (8.2 MB) | 4.7x |
| `note -` | 30.1 ms (17.7 MB) | **4.45 ms** (4.2 MB) | 6.8x |
| `wake --for` (warm keyword) | n/a | **5.12 ms** (7.0 MB) | |
| `wake --for` (cold FTS5 build) | n/a | **53.7 ms** (11.4 MB) | |
| `wake --for` (warm hybrid) | n/a | **57.0 ms** (54.3 MB) | |
| `recall` (warm hybrid) | n/a | **50.8 ms** (54.0 MB) | |
| `import` (4,969 memories) | n/a | **93.8 ms** (9.1 MB) | |

A literal-substring guard added after this table adds about 9 ms on unknown words during typo fallback.

**Cold bulk embedding tradeoff.**
Single-threaded pure-Blood BERT embeds at roughly **19.0 memories per second** (batch size 4), whereas multi-threaded Python ONNX Runtime embeds roughly 6.9x faster on a one-time backfill of thousands of old memories.
BloodMem compensates by embedding newest first in 2-second slices so recent memories gain dense vectors immediately while keyword search stays active.

## Live agent sessions

We also ran two small sets of live agent sessions to check behavior beyond search replays.

### Buried-memory sandbox tasks (5 tasks, 2 trials per cell)

In isolated sandboxes across 5 tasks whose answers lived in older memory plus 1 open-ended control task, agents using BloodMem spent **9% less** on a flagship reasoning model (`$6.47` versus `$7.11`, 325.2k versus 404.7k cached tokens read, 9 of 10 versus 10 of 10 audited checks) and **15% less** on a fast coding model (`$2.62` versus `$3.07`, 302.6k versus 402.3k cached tokens read, 9 of 10 versus 10 of 10 audited checks).
On the open-ended control task, every BloodMem session ran bare `memo wake` with zero unnecessary searches.
At two trials per task, run-to-run variance is large (up to 17% across phases), so treat the cost savings as directional rather than exact.

### Real-repository pilot (2 tasks, 12 sessions)

We restored both a real repository and its memory store to just before two past tasks and ran full agents with no memory, OptMem, and BloodMem (twice each):

- On a self-contained code-change task (enabling a lint rule), all 6 runs passed with or without memory.
- On an investigation task (search routing and retries), all 4 runs with memory (2 OptMem, 2 BloodMem) identified an Azure SDK retry multiplier linked to a past outage, while both runs without memory read the same code and missed it.

Real agents combine memory with code, git history, and tests, making only 0 to 3 follow-up searches after startup.
Memory pays off most on context that does not live in the repository, such as past outages, workarounds, and team conventions.
