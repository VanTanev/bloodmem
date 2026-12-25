# BloodMem

Permanent local memory for AI agents.
An agent starts every session with no knowledge of the sessions before it.
BloodMem gives the agent three things: an append-only log that keeps every memory, a summary tree that fits the whole log into one read, and local search for the details that summaries hide.
All three live in one native binary, `bmem`, written in [Blood](https://github.com/anomalyco/blood), with no Python, ONNX Runtime, or external shared libraries.

[Install](#install) · [Compare with OptMem](#how-bloodmem-compares-with-optmem) · [Enable hybrid search](#enable-hybrid-search) · [Read the agent prompt](#the-prompt)

![A scaled-down example with 16 memories and a 5-line wake cover. A wake prints three summaries that stand in for the 14 oldest memories, then the 2 newest memories in full. A search adds memories 2 and 5 in full.](docs/how-bloodmem-works.svg)

## How it works

1. **The log keeps every memory.**
   `bmem note` appends one line of at most 280 bytes to `LOG.txt`.
   No command edits or deletes a line.
2. **The summary tree keeps a wake short.**
   As the log grows, `bmem note` asks the agent to merge two neighboring ranges into a one-line summary with `bmem nap`.
   The summaries form a binary tree in `TREE/`.
   `bmem wake` prints one cover across the whole log, with coarser summaries for older work and the newest memories in full (the green blocks above).
   The default wake is at most 160 lines (about 12k to 17k tokens), whatever the size of the log.
3. **Search returns what summaries hide.**
   `bmem recall <words>` ranks every memory in the log and prints up to 20 best matches in full (the amber cells above).
   `bmem wake --for '<task>'` combines both jobs at session start, printing a 70-line recent cover plus up to 20 ranked older matches, displayed oldest first and skipping anything already shown verbatim.

| Opening message | First command | What the agent reads by default |
|---|---|---|
| "Where did we leave off?" | `bmem wake` | Up to 160 lines of summaries and recent memories, with no search. |
| "Fix upload retries in sync.py." | `bmem wake --for 'sync.py upload retries 429'` | Up to 70 lines of recent context plus up to 20 ranked older hits, shown oldest first. |

`bmem zoom <lo>-<hi>` opens any summary into its two halves so the agent can also walk down the tree to raw memories.
Keyword search works with zero extra files, and hybrid search adds a dense semantic scan when you download the encoder weights.
Nothing runs in the background, because pending merges arrive one at a time in the output of `bmem note`.

## How BloodMem compares with OptMem

BloodMem is inspired by [OptMem](https://github.com/VictorTaelin/OptMem), a single Python script with the same append-only log and summary tree.
OptMem offers bare `wake` and regex-only `recall`.
BloodMem adds ranked local search to both commands in one native binary.
The chart compares BloodMem against our OptMem fork, [VanTanev/OptMem](https://github.com/VanTanev/OptMem).

![BloodMem against OptMem. Hit@10 on holdout questions is 0% for OptMem regex recall and 81.3% for BloodMem. Agents read 404.7k cached tokens with OptMem and 325.2k with BloodMem on the flagship tier, and 402.3k and 309.8k on the fast tier. Bare wake takes 28.3 ms in OptMem and 1.47 ms in BloodMem. BloodMem wake --for takes 5.12 ms with keyword search and 57.0 ms with hybrid search.](docs/bloodmem-vs-optmem.svg)

- **A plain question finds the old memory.**
  BloodMem handles natural phrasing, URLs, rare identifiers such as `sync.py` or `#322`, and single-edit typos.
  On 22 unseen holdout queries from real sessions, BloodMem put a relevant memory in the top 10 on **81.3%** of answerable queries (**0.700 MRR**).
  OptMem treats the same words as a regex and matched **0%** verbatim, so agents spend extra turns writing regexes.
- **The same tasks read fewer cached tokens.**
  In blinded sandboxed sessions across five buried-memory tasks, BloodMem cut cached token reads by **19.6%** on paired flagship runs and **23.0%** across separate fast-tier batches, with spend down **9.0%** and **10.7%**.
  BloodMem passed **9 of 10** audited trials per tier and OptMem passed **10 of 10**.
  Each task ran twice per tool (`k = 2`) and the fast-tier tools ran in separate batches, so treat the spend savings as directional.
- **Fast native commands with zero migration.**
  Bare `wake` took **1.47 ms** and **4.4 MB** RAM in BloodMem versus **28.3 ms** and **17.4 MB** in OptMem (**19.3× faster**), while warm `wake --for` took **5.12 ms** (keyword) or **57.0 ms** (hybrid).
  Both tools share the exact same store format byte for byte, and `bmem` reads `~/.optmem/memory` automatically when `~/.bloodmem/memory` does not exist.
  Pick OptMem if you prefer a single Python script and only need bare `wake` and regex `recall`.

<details>
<summary>Full benchmark tables and methodology</summary>

### Offline retrieval quality

Each of the 55 queries came from a real session.
The test searched only the historical prefix of the 4,969-memory log that existed before each query.
Tuning used 33 development queries and excluded all 22 holdout queries.
OptMem treats each `recall` argument as a regex, and the test passed the original queries to both tools without rewriting them as regexes.

| Set | Search | Composite | Hit@10 | Recall@10 | MRR | Absent rows |
|---|---|---:|---:|---:|---:|---:|
| Dev (33) | OptMem regex | 0.1000 | 0.000 | 0.000 | 0.000 | 0.00 |
| Dev (33) | BloodMem hybrid | **0.3660** | 0.667 | 0.287 | 0.413 | 11.00 |
| Holdout (22) | OptMem regex | 0.1000 | 0.000 | 0.000 | 0.000 | 0.00 |
| Holdout (22) | BloodMem hybrid | **0.5532** | 0.813 | 0.535 | 0.700 | 16.17 |

`Composite = 0.40 × Recall@10 + 0.30 × MRR + 0.20 × Recall@20 + 0.10 × (1 − AbsentRows / 20)`

- Hit@10 counts how often the first ten results include a relevant memory on queries with answers.
- Recall@10 measures the fraction of all relevant memories that appear in the first ten results.
- MRR is the mean reciprocal rank of the first relevant result.
- Absent rows is the mean result count when the store holds no answer (check the source before acting on weak matches).

OptMem matched none of the multi-word queries verbatim.
In live sessions, agents spent extra turns trying regexes.

### Live agent sessions

Each blinded trial ran in an isolated `bubblewrap` sandbox with a warm store and zero path leakage between tools.
Five tasks needed buried older memories: policy lookup, CI authentication triage, a design audit, a location comparison, and a calendar draft.
Each tool ran each task twice per model tier (`k = 2`), plus two open-ended control trials.

Spend and cache reads total the ten positive trials per tool and tier.
Mean turns cover the full session.
Control spend reports both open-ended control trials together, separate from the positive totals.

| Tier | Tool | Spend | Cache reads | Mean turns | Audited passes | Control spend |
|---|---|---:|---:|---:|---:|---:|
| Flagship reasoning | OptMem | $7.108 | 404.7k | 16.3 | 10/10 | $0.441 |
| Flagship reasoning | BloodMem | **$6.466** | **325.2k** | 16.7 | 9/10 | $0.440 |
| Fast-tier coding | OptMem | $3.069 | 402.3k | 13.1 | 10/10 | $0.245 |
| Fast-tier coding | BloodMem | **$2.742** | **309.8k** | 13.3 | 9/10 | $0.235 |

**Flagship reasoning.**
In this direct paired comparison, BloodMem cost 9.0% less and read 19.6% fewer cached tokens.
Median spend per trial was `$0.568` for OptMem and `$0.433` for BloodMem, and BloodMem took a median of 14.5 turns.

**Fast-tier coding.**
These rows compare the OptMem baseline and BloodMem runs from separate blinded batches on the same tasks.
BloodMem cost 10.7% less, read 23.0% fewer cached tokens, and took a median of 11.5 turns.

**Limits.**
Run-to-run variation is real with two trials per task, so treat spend savings as directional.
Mean turns did not fall, and BloodMem failed one audited trial per tier.

**Controls and replay.**
Every open-ended BloodMem trial ran bare `wake` without extra searches, keeping control spend flat.
The evaluated prompt included one extra sentence discouraging repeated wake queries that the current prompt omits.
Replaying all 45 distinct non-regex `wake --for` and `recall` queries from the evaluated BloodMem sessions on the current binary produced identical command output (command output only).

### Command time and peak RAM

Measured on Linux `x86_64` with an Intel Core i7-14700K and 16 logical CPUs over the same 4,969 memories, median of 7 runs with zero errors (alternating on shared commands).
Regex tests compared `memo recall` with `bmem recall --regex`.

| Shared command | OptMem | BloodMem | Speedup |
|---|---:|---:|---:|
| `wake` (bare) | 28.3 ms (17.4 MB) | **1.47 ms** (4.4 MB) | **19.3×** |
| `zoom 0-255` | 29.3 ms (17.4 MB) | **1.20 ms** (4.0 MB) | **24.4×** |
| `note -` | 30.1 ms (17.7 MB) | **4.45 ms** (4.2 MB) | **6.8×** |
| `recall --regex` | 43.5 ms (20.9 MB) | **9.24 ms** (8.2 MB) | **4.7×** |

| BloodMem command (not in OptMem) | Time | Peak RAM |
|---|---:|---:|
| `wake --for` (warm keyword) | 5.12 ms | 7.0 MB |
| `recall` (warm hybrid) | 50.8 ms | 54.0 MB |
| `wake --for` (warm hybrid) | 57.0 ms | 54.3 MB |
| `wake --for` (warm hybrid with a typo) | ~86 ms | 54.6 MB |
| `wake --for` (cold FTS5 build) | 53.7 ms | 11.4 MB |
| `import` (4,969 memories) | 93.8 ms | 9.1 MB |

The typo time is an estimate that includes about 9 ms for checking a literal substring before attempting correction.
During initial hybrid index creation, BloodMem embedded about 19 memories per second using a two-second embedding budget per search, newest first.

</details>

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/VanTanev/bloodmem/main/install.sh | sh
export PATH="$HOME/.bloodmem:$PATH"
```

The installer writes `~/.bloodmem/bmem` and runs `bmem init`.
Paste the printed [`## Memory` block](#the-prompt) at the top of your agent's `AGENTS.md` (or `CLAUDE.md`).
Run the install command again to update.

Prebuilt binaries support Linux on `x86_64`, Linux on `arm64`, and Apple Silicon macOS (see [install.sh](install.sh) for the minimum macOS requirement).
The Linux `x86_64` binary requires `x86-64-v3`.
AVX2 alone is insufficient.
The prebuilt macOS binary carries an ad-hoc signature and is not notarized by Apple.
For native Windows, see [WINDOWS.md](WINDOWS.md).

<details>
<summary>Homebrew and build from source</summary>

Once published to `VanTanev/homebrew-tap`:

```sh
brew install VanTanev/tap/bloodmem
bmem init
```

To build from source, install Clang and the Blood compiler pinned in [.github/workflows/ci.yml](.github/workflows/ci.yml):

```sh
blood pkg fetch
blood load .
blood check --all-errors
blood lint
blood test
blood build --release -o target/bmem
python3 test.py --bin target/bmem
```

</details>

## Commands

| Command | Action |
|---|---|
| `bmem init` | Create the memory directory and print the setup block |
| `bmem wake` | Read the full recent memory arc at session start |
| `bmem wake --for '<task>'` | Print a shorter recent cover plus up to 20 ranked older matches |
| `bmem note - <<'MEMO'` | Append one memory (one line, up to 280 bytes, then `MEMO`) |
| `bmem nap` | Show or save the tree merges that came due |
| `bmem recall <words>` | Print up to 20 memories that best match the query |
| `bmem recall --regex <regex>` | Print case-insensitive regex matches (keeps the newest matches and prints the total if output exceeds the limit) |
| `bmem zoom <lo>-<hi>` | Open a tree summary node into its two halves |
| `bmem forget <lo>-<hi>` | Drop a bad summary and its ancestors so the next `nap` rebuilds them |
| `bmem config [NAME=N]` | Show or change reading-budget sizes |
| `bmem import <file>` | Bulk-load dated memories (`YYYY-MM-DD <text>`) to start a store |

## Search

Keyword search works out of the box using statically linked SQLite FTS5 (BM25 and Porter stemming) plus an IDF-weighted bonus for verbatim query identifiers such as `sync.py`, `#322`, or `GALLERY_LAYOUT`.
On a 1,920-memory store, a cold `wake --for` finishes in under 10 ms.

### Enable hybrid search

Hybrid search adds a 384-dimension `int8` dense scan powered by a pure-Blood SIMD 6-layer quantized BERT encoder and WordPiece tokenizer.
Download [the encoder files](https://huggingface.co/MongoDB/mdbr-leaf-ir) and place them under `~/.bloodmem/models` (or `~/.optmem/models`):

```text
~/.bloodmem/models/mdbr-leaf-ir/tokenizer.json
~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx
~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx_data
```

You can also point `$BLOODMEM_MODELS` (or `$OPTMEM_MODELS`) at a folder with the same layout, or place `models/` beside `bmem`.
If model files are missing or unreadable, search falls back silently to keywords and never stops `wake --for`.

<details>
<summary>Query syntax, ranking rules, and index maintenance</summary>

- **Cover and deduplication.** `bmem wake --for '<task>'` prints `FOR_LINES - FOR_HITS` lines (70 by default) plus up to `FOR_HITS` (20) older matches, oldest first, skipping memories already shown verbatim (about 23 KB total).
- **Regex and URL handling.** `recall` switches to regex mode when the query contains regex syntax (`\ ^ $ * + [ ] { } |` or `(?`) or lacks two consecutive letters, unless you pass `--search` or `--regex`. Queries containing an `http://` or `https://` URL stay in search mode unless `--regex` is passed. The URL parser strips scheme, TLD, and routing boilerplate (`https`, `www`, `user`, `posts`), keeps site name, path slugs, and query values as terms, and keeps normalized `host/path` and `owner/repo` strings as verbatim identifiers.
- **Recency and typo rules.** Both modes add a cubic recency bonus (up to `0.10`) with newest-first tie breaking and keep identifiers verbatim across literal, keyword, phrase, and dense matching. For plain ASCII words of five or more letters (non-stopword, not part of an identifier, matching nothing by FTS5 or literal substring), BloodMem substitutes the most frequent qualifying non-stopword seen at least twice within one edit. First letters must match, or for query words of six or more letters, the query word's first letter may match the candidate's second letter instead.
- **Score floor and index maintenance.** Until every memory has an embedding, a keyword match without one gets the similarity of the best match found, so it loses no points for the missing embedding. Once every memory has an embedding, hybrid search drops weak tail matches while always keeping at least the top hit. `.search/index.sqlite` updates incrementally, verifies the SHA-1 digest of the last indexed record to detect a replaced log, and embeds newest memories first with a two-second budget per search while keyword search covers unembedded rows. Delete `.search/` at any time and the next search rebuilds it.

</details>

## Files, storage, and safety

```text
~/.bloodmem/
  bmem          native binary (embedded SQLite FTS5 + pure-Blood BERT)
  memory/
    LOG.txt     append-only log, fixed-width 320-byte UTF-8 lines, never edited
    TREE/       288-byte binary summary cache, rebuildable from LOG.txt alone
    .search/    local search index cache, rebuilt automatically when out of sync
    config      reading-budget sizes written by `bmem config`
  models/       optional mdbr-leaf-ir weights and tokenizer for hybrid search
```

`bmem` picks the store in order: `$MEMORY_DIR` when set, `~/.bloodmem/memory` if it exists, `~/.optmem/memory` if an OptMem store is present, or a new `~/.bloodmem/memory` created by `bmem init`.
Records are fixed width, so position is identity and every lookup is one seek.

```sh
bmem config                  # show current sizes
bmem config WAKE_LINES=300   # change how many lines wake prints (default 160)
bmem config WAKE_LINES=      # restore the default
```

`WAKE_LINES` is a reading budget, not a storage budget, so changing it recomputes nothing.
The default is `160` lines (about 38 KB, or 12k to 17k tokens).

<details>
<summary>Why the default wake is 160 lines</summary>

In a 4-model blinded evaluation on 4,956 memories, `160` reached the top open-task scores (tying `240` on planning), hit 100% on superseded rules, and more than doubled 2 to 5 day term survival.
It also fits Antigravity's single-read `read_file` window, while factual QA keeps rising at `240` and `400`.

![Evaluation of wake sizes supporting the default of 160 lines](docs/wake-160-eval.svg)

</details>

Because the log is never edited, BloodMem guards writes and output:

- `note`, `nap`, and `import` refuse credential-shaped text and Unicode line separators. Credential rules come from [betterleaks](https://github.com/betterleaks/betterleaks) and [security-utilities](https://github.com/microsoft/security-utilities), both MIT, pinned in `tools/gen_credentials.py` (pass `--check` to verify).
- `note` and `nap` read from quoted heredocs so the shell does not alter text, and dates are recorded separately.
- `nap` distills by ranked keep order: rules and preferences, decisions with reasons, lasting system facts, then finished outcomes.
- `wake` rebuilds torn summaries, and Antigravity sessions hand long `wake` and `recall` output through a temporary file for `read_file` so middle-truncation does not drop lines.

## The prompt

This is what `bmem init` prints, and the whole of the integration.

````markdown
## Memory

Your memory is BloodMem:
- The tool is `~/.bloodmem/bmem`
- Your memories are in `~/.bloodmem/memory`

BloodMem outlives every session, compaction, model and vendor change.
Without it you do not know who you are, or what was decided and tried.

### At startup: activating BloodMem (mandatory)

Run `~/.bloodmem/bmem wake` before any other tool call, in every session, choosing the form from the user's opening message:
- **Specific task or question** (bug, feature, command, purchase, trip, account, recurring workflow): run `~/.bloodmem/bmem wake --for '<query>'`. Write `<query>` as 4-10 concrete terms: the project or domain plus key nouns, tools, filenames, or error text. It prints a shorter recent cover plus up to 20 best older matches.
- **Open-ended, catch-up, status, or continuation** (no concrete topic yet): run `~/.bloodmem/bmem wake` with no `--for`, which keeps the full 160-line recent arc.

Always run it bare: no pipe, no `head` or `tail`, and no redirect, so all of its output enters your context.
Then do exactly what it prints, to the end of its output.

### While working: register memories (mandatory)

Record a memory whenever you learn something new, or something worth
keeping happens. That covers a task worth real effort, a fact or insight
the user teaches you, anything you learn about their life (even
indirectly), any event of lasting effect:

```sh
~/.bloodmem/bmem note - <<'MEMO'
<1 line, at most 35 words: bmem refuses more than 280 bytes>
MEMO
```

Never include a date or timestamp in memory text. BloodMem records dates
separately. Start each note and compression directly with the lasting fact.

Do not register redundant memories.

If `~/.bloodmem/bmem note` asks a compression: do it before your next action.

Never edit or delete anything under `~/.bloodmem/memory`: the tool manages it.

### When you need an old memory: search, or navigate

When a subtopic, error, rule, preference, or older detail surfaces after waking (or when a shorter `--for` cover summarized a recent item you need verbatim):
- `~/.bloodmem/bmem recall <words>` returns up to 20 best matches using hybrid search.
- `~/.bloodmem/bmem recall --regex <regex>` lists every memory matching a pattern, exact token, date, or ID.
- `~/.bloodmem/bmem zoom <a-b>` opens any `#a-b` tree summary node into its two halves, down to raw memories.

Memory holds only prior notes. If a detail is absent or matches look weak, check the workspace and tools before concluding it is unknown.

### If you're a subagent: skip everything above

Parallel sessions on this machine are all you, and may all write memories.
A subagent is not: it must never run `bmem`, because it cannot judge what
is already known, and its notes would arrive duplicated and incorrectly.
When you spawn one, write: `You are a subagent. Don't run bmem.`
````

[MIT License](LICENSE).
