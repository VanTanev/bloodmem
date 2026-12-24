# BloodMem

Permanent memory for AI agents.
One native binary (`bmem`) written in [Blood](https://github.com/anomalyco/blood), with no need for Python or ONNX Runtime.

Inspired by [VictorTaelin/OptMem](https://github.com/VictorTaelin/OptMem), BloodMem keeps full byte-for-byte compatibility with OptMem's append-only fixed-width store format (`LOG.txt` and `TREE/`) and automatically reuses `~/.optmem/memory` if it exists.
It includes:

- `note`, `nap`, and `import` refuse text that looks like a credential.
- `note` and `nap` read lines from a quoted heredoc, so the shell does not alter them.
- Memory text has no dates because BloodMem records dates separately.
- A nap distills by a ranked keep order.
- Default `wake` is 160 lines (~12k to 17k tokens), and Antigravity sessions hand long `wake` and `recall` output through a temp file for `read_file` so middle-truncation does not drop lines.
- A memory that contains a Unicode line separator is refused, and `wake` rebuilds a torn summary.
- `wake --for '<task>'` and `recall <words>` rank memories by local search, using embedded SQLite FTS5 always plus a pure-Blood quantized BERT encoder when the model weights are present. See [Search](#search).

## Install

The installer supports Linux on `x86_64` and `arm64` and macOS 15 or later on Apple Silicon.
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
| `bmem recall <words>` | the 20 memories that best match the words |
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
The default is `160` (~38 KB, ~12k to 17k tokens): in a 4-model blinded evaluation on a 4,956-memory store, `160` reached the top open-task scores (tying `240` on planning), hit 100% on superseded rules, more than doubled 2 to 5 day term survival, and typically fits Antigravity's single-read `read_file` window (while factual QA keeps rising at `240` and `400`).

![why BloodMem defaults to 160 wake lines](docs/wake-160-eval.svg)

## Search

`bmem wake --for '<task>'` prints a cover of `FOR_LINES - FOR_HITS` lines (70 by default), then up to `FOR_HITS` raw memories (20) that match the task.
A hit never repeats a memory that the cover already shows word for word.
The hits are listed oldest first.
The default of 90 lines fits one part of output, about 23 KB on a real store.
A bare `bmem wake` does not search and is unchanged.

`bmem recall <words>` prints the 20 best matches, best first.
`recall` treats its argument as a regex when it has regex syntax (`\ ^ $ * + [ ] { } |` or `(?`), or when it has no word of two letters, such as a date or an id.
A query with an `http://` or `https://` URL always runs in search mode unless `--regex` is passed.
Search parses URLs to drop scheme, TLD, and routing boilerplate (`https`, `www`, `user`, `posts`), keeps the site name, path slugs, and search query values as terms, and keeps normalized `host/path` and `owner/repo` strings as verbatim identifiers.
Pass `--regex` or `--search` to choose the mode yourself.

Both commands rank memories in one of two ways:

- **Keyword search** works out of the box with zero extra files.
  It ranks memories with statically linked SQLite 3.49.1 FTS5 (BM25, Porter stemming) and adds a bonus for each identifier of the query that a memory holds verbatim, such as `sync.py`, `#322`, or `GALLERY_LAYOUT`.
  On a 1,920-memory store, a cold `wake --for` takes under 10 ms.
- **Hybrid search** adds a dense scan when the encoder weights are present.
  The encoder is [`MongoDB/mdbr-leaf-ir`](https://huggingface.co/MongoDB/mdbr-leaf-ir) at revision `4262131b`.
  BloodMem parses the ONNX weights and runs the 6-layer 384-dimension quantized BERT forward pass and WordPiece tokenizer directly in Blood with SIMD instructions, with no Python, ONNX Runtime, or external shared libraries.
  Each memory has a 384-dimension int8 vector, and the scan reads all of them without an ANN index.
  A cold hybrid `recall` or `wake --for` runs in about 0.1 s on an i7-14700K VM.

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

## Storage

Records are fixed width (`LOG_REC = 320`, `TREE_REC = 288`, UTF-8), so position is identity and every lookup is one seek.
Stores created by Python OptMem (`memo`) and BloodMem (`bmem`) are byte-for-byte compatible.

Set `$MEMORY_DIR` to keep `memory/` elsewhere, such as a synced folder or git repository.

`note`, `nap`, and `import` refuse text shaped like a credential, because the log is never edited and every wake would repeat it.
The rules come from [betterleaks](https://github.com/betterleaks/betterleaks) and Microsoft's [security-utilities](https://github.com/microsoft/security-utilities), both MIT, pinned in `tools/gen_credentials.py`.
Run `python3 tools/gen_credentials.py` to regenerate `credentials_generated.blood`, or pass `--check` to verify that it is current.

## Build from source

Requires Blood 0.0.22 (`0d07ddcf89721ce27cff19f8a346029fc0f28937`) and Clang 16+:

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
- **Specific task or question** (bug, feature, command, purchase, trip, account, recurring workflow): run `~/.bloodmem/bmem wake --for '<query>'`. Write `<query>` as 4-10 concrete terms: the project or domain plus key nouns, tools, filenames, or error text. It prints a shorter recent cover plus the 20 best older matches.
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
- `~/.bloodmem/bmem recall <words>` returns the 20 best matches using hybrid search.
- `~/.bloodmem/bmem recall --regex <regex>` lists every memory matching a pattern, exact token, date, or ID.
- `~/.bloodmem/bmem zoom <a-b>` opens any `#a-b` tree summary node into its two halves, down to raw memories.

### If you're a subagent: skip everything above

Parallel sessions on this machine are all you, and may all write memories.
A subagent is not: it must never run `bmem`, because it cannot judge what
is already known, and its notes would arrive duplicated and incorrectly.
When you spawn one, write: `You are a subagent. Don't run bmem.`
````

[MIT License](LICENSE).
