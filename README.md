# BloodMem

Permanent memory for AI agents.
One native binary (`bmem`) written in [Blood](https://github.com/anomalyco/blood), with no need for Python or ONNX Runtime.

Inspired by [OptMem](https://github.com/VictorTaelin/OptMem), BloodMem keeps full byte-for-byte compatibility with OptMem's append-only fixed-width store format (`LOG.txt` and `TREE/`) and automatically reuses `~/.optmem/memory` if it exists.
It includes:

- `note`, `nap`, and `import` refuse text that looks like a credential.
- `note` and `nap` read lines from a quoted heredoc, so the shell does not alter them.
- Memory text has no dates because BloodMem records dates separately.
- A nap distills by a ranked keep order.
- Default `wake` is 160 lines (~12k to 17k tokens), and Antigravity sessions hand long `wake` and `recall` output through a temporary file for `read_file` so middle-truncation does not drop lines.
- A memory that contains a Unicode line separator is refused, and `wake` rebuilds a torn summary.
- `wake --for '<task>'` and `recall <words>` rank memories by local search, using embedded SQLite FTS5 always plus a pure-Blood quantized BERT encoder when the model weights are present. See [Search](#search) and [Why BloodMem (vs OptMem)](#why-bloodmem-vs-optmem).

## Install

The installer supports Linux on `x86_64` and `arm64` and Apple Silicon macOS (see [install.sh](install.sh) for the minimum macOS requirement).
The Linux `x86_64` binary requires `x86-64-v3`.
AVX2 alone is insufficient.

```sh
curl -fsSL https://raw.githubusercontent.com/VanTanev/bloodmem/main/install.sh | sh
```

Or with Homebrew (once published to `VanTanev/homebrew-tap`):

```sh
brew install VanTanev/tap/bloodmem
bmem init
```

The prebuilt macOS `arm64` binary has an ad-hoc signature.
Apple has not notarized it.

`bmem init` prints a `## Memory` block.
Paste that block at the top of your agent's `AGENTS.md` (or `CLAUDE.md`), and you are done.
Run the install command again to update.

The installer puts the binary at `~/.bloodmem/bmem`.
Put `~/.bloodmem` on `PATH` to type `bmem`.
For native Windows, see [WINDOWS.md](WINDOWS.md).

## Commands

| | |
|---|---|
| `bmem wake` | read the memory, the first command of every session |
| `bmem wake --for '<task>'` | a shorter wake, plus the old memories that match the task |
| `bmem note - <<'MEMO'` | record one memory: one line, up to 280 bytes, then `MEMO` |
| `bmem nap` | answer the merges that came due |
| `bmem recall <words>` | up to 20 memories that best match the words |
| `bmem recall --regex <regex>` | every memory that matches the regex, case ignored |
| `bmem zoom <lo>-<hi>` | open a tree node into its two halves |
| `bmem forget <lo>-<hi>` | drop a bad summary so the next nap rebuilds it |

Merges arrive one at a time in the output of `note`.
Nothing runs in the background.

## Files

```
~/.bloodmem/
  bmem          the native binary (embedded SQLite FTS5 + pure-Blood BERT)
  memory/
    LOG.txt     every memory, one per line, append-only, never edited
    TREE/       the summaries: a cache, rebuildable from the log alone
    .search/    the search index: a cache, rebuilt from the log when it differs
    config      the sizes, written by `bmem config`
  models/       optional: mdbr-leaf-ir weights and tokenizer for hybrid search
```

When `$MEMORY_DIR` is unset, `bmem` uses `~/.bloodmem/memory` if it exists, otherwise `~/.optmem/memory` if an existing OptMem store is present, and otherwise creates `~/.bloodmem/memory` on `bmem init`.

```sh
bmem config                  # show the sizes
bmem config WAKE_LINES=300   # how many lines wake prints (160 by default)
bmem config WAKE_LINES=      # back to the default
```

`WAKE_LINES` is the only size worth touching, and it is a reading budget, not a storage budget.
Change it in either direction and nothing is recomputed.
The default is `160` (~38 KB, ~12k to 17k tokens).
In a 4-model blinded evaluation on a 4,956-memory store, `160` reached the top open-task scores (tying `240` on planning), hit 100% on superseded rules, and more than doubled 2 to 5 day term survival.
It also typically fits Antigravity's single-read `read_file` window, while factual QA keeps rising at `240` and `400`.

![why BloodMem defaults to 160 wake lines](docs/wake-160-eval.svg)

## Search

`bmem wake --for '<task>'` prints a cover of `FOR_LINES - FOR_HITS` lines (70 by default), then up to `FOR_HITS` raw memories (20) that match the task.
A hit never repeats a memory that the cover already shows word for word.
The hits are listed oldest first.
The default of 90 lines fits one part of output, about 23 KB on a real store.
A bare `bmem wake` does not search and is unchanged.

`bmem recall <words>` prints up to 20 best matches, best first.
`recall` treats its argument as a regex when it has regex syntax (`\ ^ $ * + [ ] { } |` or `(?`), or when it has no word of two letters, such as a date or an id.
A query with an `http://` or `https://` URL always runs in search mode unless `--regex` is passed.
Search parses URLs to drop scheme, TLD, and routing boilerplate (`https`, `www`, `user`, `posts`), keeps the site name, path slugs, and search query values as terms, and keeps normalized `host/path` and `owner/repo` strings as verbatim identifiers.
Pass `--regex` or `--search` to choose the mode yourself.

Both commands rank memories in one of two ways:

- **Keyword search** works out of the box with zero extra files.
  It ranks memories with statically linked SQLite FTS5 (BM25, Porter stemming) and adds a bonus for each identifier of the query that a memory holds verbatim, such as `sync.py`, `#322`, or `GALLERY_LAYOUT`.
  The fewer memories hold the identifier, the larger its bonus.
  On a 1,920-memory store, a cold `wake --for` takes under 10 ms.
- **Hybrid search** adds a dense scan when the encoder weights are present.
  Get [the encoder files](https://huggingface.co/MongoDB/mdbr-leaf-ir).
  BloodMem parses the ONNX weights and runs the 6-layer 384-dimension quantized BERT forward pass and WordPiece tokenizer directly in Blood with SIMD instructions, with no Python, ONNX Runtime, or external shared libraries.
  Each memory has a 384-dimension int8 vector, and the scan reads all of them without an ANN index.
  A cold hybrid `recall` or `wake --for` runs in about 0.1 s on an i7-14700K VM.

  Hybrid search drops weak matches once the full store is embedded, always keeping the top hit, so it can print fewer than 20.

In both ways, newer memories receive a cubic recency bonus (up to `0.10`) with newest-first tie breaking.
A plain ASCII query word of five or more letters (not a stopword and not part of an identifier) that matches no memory by FTS5 or literal substring is replaced by the most frequent non-stopword in the log within one edit, seen at least twice, whose first letter (or second letter for query words of six or more letters) matches the query word's first letter.
Identifiers stay verbatim across literal, keyword, phrase, and dense matching.

If the model files are absent or unreadable, search falls back to keywords.
Search never stops a `wake --for`.

To enable hybrid search, place the encoder files under `~/.bloodmem/models` (or `~/.optmem/models`), set `$BLOODMEM_MODELS` (or `$OPTMEM_MODELS`) to a folder with the same layout, or put them in a `models/` directory beside the `bmem` binary:

```
~/.bloodmem/models/mdbr-leaf-ir/tokenizer.json
~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx
~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx_data
```

`.search/index.sqlite` holds the index.
A search adds each new memory to the index and checks the SHA-1 digest of the last indexed record to catch a log that was replaced.
The first hybrid searches on a large store embed the backlog in slices of up to 2 seconds, newest first (single-threaded pure-Blood encoding is slower per bulk slice than multi-threaded ONNX Runtime, so embedding newest first ensures recent memories gain dense vectors first).
Delete `.search/` at any time because the next search rebuilds it.

## Why BloodMem (vs OptMem)

On a store of 4,969 memories, BloodMem ran bare `wake` **19.3× faster** than our OptMem fork ([VanTanev/OptMem](https://github.com/VanTanev/OptMem)).
With a warm hybrid index, `wake --for` took **57 ms** and used about **half the peak RAM** of that fork's experimental hybrid branch.

![Median command times and peak RAM for BloodMem and OptMem. Warm hybrid wake used 54.3 MB versus 106.3 MB.](docs/bloodmem-cli.svg)

**OptMem wins the one-time bulk backfill.**
OptMem's multithreaded ONNX Runtime branch was **6.9× faster** at 130.7 memories per second versus 19.0 for BloodMem.
BloodMem embeds the newest memories first and takes 51 to 57 ms per warm hybrid query without typos.

BloodMem scored highest on the 22 holdout queries and returned fewer irrelevant rows than hybrid OptMem when the store lacked an answer.
Live sessions cost **9.0% less** with BloodMem in the flagship comparison and **10.7% less** across separate fast-tier batches.
On each tier, BloodMem passed **9 of 10** audited trials and OptMem passed **10 of 10**.
With two trials per task, treat the savings as directional.

![BloodMem scored 0.5532 on holdout versus 0.5272 for OptMem with ONNX Runtime. Agent sessions cost 9.0% less on the flagship tier and 10.7% less across separate fast-tier batches.](docs/bloodmem-retrieval-sessions.svg)

<details>
<summary>Benchmark results, methods, and when to pick each tool</summary>

### Command time and peak RAM

The test ran on Linux x86-64 with an Intel Core i7-14700K and 16 logical CPUs.
Each command ran seven times per tool in alternating order without errors.
The table shows median time and peak resident memory (RSS).
All runs used the same 4,969 memories.
Speedups use default OptMem for the first four commands and its experimental hybrid branch for the rest.

| Command | OptMem default | OptMem hybrid branch | BloodMem | Speedup |
|---|---:|---:|---:|---:|
| `wake` (bare) | 28.3 ms (17.4 MB) | 31.6 ms (19.2 MB) | **1.47 ms** (4.4 MB) | **19.3×** |
| `zoom 0-255` | 29.3 ms (17.4 MB) | 35.0 ms (19.2 MB) | **1.20 ms** (4.0 MB) | **24.4×** |
| `recall --regex` | 43.5 ms (20.9 MB) | 51.8 ms (22.4 MB) | **9.24 ms** (8.2 MB) | **4.7×** |
| `note -` | 30.1 ms (17.7 MB) | 36.0 ms (19.4 MB) | **4.45 ms** (4.2 MB) | **6.8×** |
| `wake --for` (warm keyword) | n/a | 37.8 ms (26.9 MB) | **5.12 ms** (7.0 MB) | **7.4×** |
| `wake --for` (cold FTS5 build) | n/a | 85.5 ms (31.5 MB) | **53.7 ms** (11.4 MB) | **1.6×** |
| `wake --for` (warm hybrid, clean query) | n/a | 214.0 ms (106.3 MB) | **57.0 ms** (54.3 MB) | **3.8×** |
| `wake --for` (warm hybrid, typo query) | n/a | 224.9 ms (106.5 MB) | **~86 ms** (54.6 MB) | **~2.6×** |
| `recall` (warm hybrid) | n/a | 217.7 ms (106.1 MB) | **50.8 ms** (54.0 MB) | **4.3×** |
| `import` (4,969 memories) | n/a | 395.9 ms (22.8 MB) | **93.8 ms** (9.1 MB) | **4.2×** |

For unknown words, BloodMem checks for a literal substring before it tries to correct a typo.
That check adds about 9 ms to the 76.6 ms measured without it.
The typo row gives the approximate time and speedup in alternating runs.

On a cold index, OptMem used two ONNX Runtime threads and batches of 32, oldest first.
It embedded all 4,969 memories in 17 calls over 38.0 seconds.
BloodMem used one thread and batches of four, newest first.
It embedded 2,276 memories in 56 calls over 120.1 seconds.
Keyword search stays available throughout the backfill.

### Offline retrieval quality

Each of the 55 queries came from a real session.
The test searched only the part of the log that existed before each query.
Tuning used 33 development queries and excluded all 22 holdout queries.

Default OptMem treats the query as a regex.
The experimental branch uses keywords without ML packages and adds hybrid search with Python and ONNX Runtime (ORT).
BloodMem runs hybrid search without a Python environment.

| Set | Search | Composite | Hit@10 | Recall@10 | MRR | Absent rows |
|---|---|---:|---:|---:|---:|---:|
| Dev | OptMem regex | 0.1000 | 0.000 | 0.000 | 0.000 | 0.00 |
| Dev | OptMem without ML packages | 0.2823 | 0.500 | 0.237 | 0.368 | 17.22 |
| Dev | OptMem with Python + ORT | 0.3105 | 0.625 | 0.269 | 0.400 | 17.78 |
| Dev | BloodMem | **0.3660** | 0.667 | 0.287 | 0.413 | 11.00 |
| Holdout | OptMem regex | 0.1000 | 0.000 | 0.000 | 0.000 | 0.00 |
| Holdout | OptMem without ML packages | 0.5154 | 0.813 | 0.496 | 0.675 | 20.00 |
| Holdout | OptMem with Python + ORT | 0.5272 | 0.875 | 0.524 | 0.669 | 20.00 |
| Holdout | BloodMem | **0.5532** | 0.813 | 0.535 | 0.700 | 16.17 |

`Composite = 0.40 × Recall@10 + 0.30 × MRR + 0.20 × Recall@20 + 0.10 × (1 − AbsentRows / 20)`

Hit@10 measures how often the first ten results include a relevant memory on queries with answers.
Recall@10 measures what fraction of all relevant memories appear in the first ten results.
MRR is the mean reciprocal rank of the first relevant result.
The absent rows column shows the mean result count when the store has no answer.
Verbatim natural queries matched zero regex lines, so regex earned points only for returning no irrelevant rows on those queries.

Against OptMem with ORT, BloodMem improved holdout Recall@10 and MRR but missed some matches.
Hit@10 fell from 0.875 to 0.813 and Recall@20 fell from 0.585 to 0.551.
Fewer absent rows accounted for about 0.019 of the 0.026 composite gain.

### Live agent sessions

Each blinded trial used a separate `bubblewrap` sandbox with a warm store.
No file paths leaked between tools.
Five tasks required older memories for policy lookup, CI authentication triage, a design audit, a location comparison, and a calendar draft.
Each tool ran each task twice per model tier (`k = 2`), plus two open-ended control trials.

Spend and cache reads cover the ten positive trials per tool and tier.
Turns cover the full session.
The last column reports both control trials together, separate from the positive totals.

| Tier | Tool | Spend | Cache reads | Mean turns | Audited passes | Control spend |
|---|---|---:|---:|---:|---:|---:|
| Flagship reasoning | OptMem | $7.108 | 404.7k | 16.3 | 10/10 | $0.441 |
| Flagship reasoning | BloodMem | $6.466 | 325.2k | 16.7 | 9/10 | $0.440 |
| Fast-tier coding | OptMem | $3.069 | 402.3k | 13.1 | 10/10 | $0.245 |
| Fast-tier coding | BloodMem | $2.742 | 309.8k | 13.3 | 9/10 | $0.235 |

**Flagship reasoning.**
In the direct comparison, BloodMem cost 9.0% less and read 19.6% fewer cached tokens.
Median spend was `$0.568` for OptMem and `$0.433` for BloodMem.
BloodMem took a median of 14.5 turns.

**Fast-tier coding.**
The fast-tier rows compare the OptMem baseline and BloodMem results from separate blinded batches.
BloodMem cost 10.7% less, read 23.0% fewer cached tokens, and took a median of 11.5 turns.
Run-to-run variation matters with two trials per task, so treat the savings as directional.

**Controls and replay.**
Every open-ended BloodMem trial ran bare `wake` without extra searches.
The tested prompt included one extra sentence that discouraged repeated wake queries.
The current prompt omits that sentence.
The current binary reproduced identical output for all 45 distinct non-regex `wake --for` and `recall` queries from the evaluated BloodMem sessions.
The replay checked command output only.

### When to pick each tool

- Pick BloodMem (`bmem`) for fast startup and ranked search without Python packages.
- Pick OptMem (`memo`) for a single Python script if bare `wake` and regex search cover your needs.
  Its experimental hybrid branch suits large imports when the initial embedding time matters most.

</details>

## Storage

Records are fixed width (`LOG_REC = 320`, `TREE_REC = 288`, UTF-8), so position is identity and every lookup is one seek.
Stores created by Python OptMem (`memo`) and BloodMem (`bmem`) are byte-for-byte compatible.

Set `$MEMORY_DIR` to keep `memory/` elsewhere, such as a synced folder or git repository.

`note`, `nap`, and `import` refuse text shaped like a credential, because the log is never edited and every wake would repeat it.
The rules come from [betterleaks](https://github.com/betterleaks/betterleaks) and [security-utilities](https://github.com/microsoft/security-utilities), both MIT, pinned in `tools/gen_credentials.py`.
Run `python3 tools/gen_credentials.py` to regenerate `credentials_generated.blood`, or pass `--check` to verify that it is current.

## Build from source

Requires the Blood compiler (pinned in `.github/workflows/ci.yml`) and Clang:

```sh
blood pkg fetch
blood load .
blood check --all-errors
blood lint
blood test
blood build --release -o target/bmem
python3 test.py --bin target/bmem
```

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
