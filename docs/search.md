# Search

BloodMem supports two local retrieval commands over your full `LOG.txt`: `memo wake --for '<task>'` at session startup and `memo recall` during a session.
Search runs locally inside the `memo` binary and never blocks `memo wake`.

## Task-aware wake (`memo wake --for`)

`memo wake --for '<task>'` prints a cover of `FOR_LINES - FOR_HITS` lines (70 by default, or up to twice that while summaries are missing with compaction on), followed by up to `FOR_HITS` raw memories (20) that match the task.
A hit never repeats a memory that the cover already shows word for word.
The hits are the top matches by rank, listed oldest first so the last line is the newest match rather than the highest-scoring one.
When summaries are up to date, the default of 90 lines fits one output part, about 23 KB on a real store.
A bare `memo wake` does not run search.

## Searching with `memo recall`

`memo recall <words>` prints the best matches first, 20 to a page.
Every page reports the total, the rows shown, and the command that prints the next page.

- `--limit N` sets the rows per page.
- `--bytes N` caps the output of one page (also supported by `wake`).
- `--full` prints every row at once.
- `--since YYYY-MM-DD` limits results to memories dated that day or later in both search and regex modes.
- `--regex` forces regex matching and `--search` forces ranked search.

A continuation fails, with the command to restart, if a new memory or new ranking shifts the pages.
Each part of `wake` is verified against part 1 through a digest in `.search/`, and a stale part fails with the restart command.
Without that digest, such as in a read-only store, the part prints with a warning on stderr.
Two sessions running the same wake at the same time share one digest, so the later part 1 wins.

`recall` treats its argument as a regex when it contains regex syntax (`\ ^ $ * + [ ] { } |` or `(?`), or when it has no word of two letters, such as a date or an ID.
A query with an `http://` or `https://` URL always runs in search mode unless `--regex` is passed.
URL parsing drops scheme, TLD, and routing boilerplate (`https`, `www`, `user`, `posts`), keeps site names, path slugs, and query values as terms, and keeps normalized `host/path` and `owner/repo` strings as verbatim identifiers.

When a query names a number, such as a build or a ticket, and no memory holds it, the header states that no exact match exists and caps the first page of related rows at 3 (`--limit` still overrides the size).
When no memory clearly matches a hybrid search, `recall` and `wake --for` show at most 5 results and label them as weak suggestions that may be unrelated.

## Keyword search and hybrid search

Both `wake --for` and `recall` rank memories in one of two ways.

- **Keyword search** works out of the box with zero extra files.
  It uses statically linked SQLite 3.49.1 FTS5 (BM25 with Porter stemming) and adds an inverse-document-frequency bonus for each query identifier that a memory holds verbatim, such as `sync.py`, `#322`, or `GALLERY_LAYOUT`.
- **Hybrid search** adds a dense vector scan when the encoder weights are installed.
  The encoder is [`MongoDB/mdbr-leaf-ir`](https://huggingface.co/MongoDB/mdbr-leaf-ir) at revision `4262131b`.
  BloodMem parses the ONNX weight files and runs the 6-layer, 384-dimension quantized BERT forward pass and WordPiece tokenizer directly in Blood with SIMD instructions, with no Python, ONNX Runtime, or external shared libraries.
  Each memory stores a 384-dimension int8 vector, and search scans all vectors linearly without an approximate index.

Until every memory has a vector, a keyword match without one receives the similarity of the best match found so it loses no points for the missing vector.
Once every memory in scope has a vector, hybrid search checks each candidate for calibrated lexical and semantic evidence against the debiased store background.
When no candidate clears that check, it keeps at most the best 5 as weak suggestions.
A genuine paraphrase that clears that evidence check below the `0.55` floor still appears as a weak suggestion.
When a query has at least two distinct words and a top keyword hit contains all of them without an unmatched numeric or code-symbol anchor, its score reaches at least `0.55` so rare-word lookups stay visible.

If the model files are absent or unreadable, BloodMem falls back to keyword search automatically.

## Ranking details

- **Recency bonus.**
  Newer memories receive a cubic recency bonus (up to `0.10`) with newest-first tie breaking.
- **Correction promotion.**
  Once the full store is embedded, a hit moves ahead of the hit directly before it when it is at most 8 memories newer and scores at least 90% as high, because a later note in the same session often corrects an earlier one.
  The move stops at the first non-neighbor hit and never changes which hits pass the floor.
- **Typo replacement.**
  A plain ASCII word of five or more letters (not a stopword and not an identifier) with zero FTS5 or literal matches is replaced by the most frequent non-stopword in the log within one edit, seen at least twice, whose first letter (or second letter for words of six or more letters) matches the query word's first letter.
  In hybrid mode, typo replacement skips standalone WordPiece tokens so off-topic English words are not rewritten into store terms.
- **Identifiers and camelCase.**
  Identifiers stay verbatim across literal, keyword, phrase, and dense matching.
  When no memory in the searched dates matches a camelCase query word such as `checkoutFlow` literally or by stemmed search, keyword search also checks its split parts as the phrase `checkout flow`.

## Enable hybrid search

Download the three pinned files (~23 MB total) into `~/.bloodmem/models/mdbr-leaf-ir/`:

```sh
mkdir -p ~/.bloodmem/models/mdbr-leaf-ir/onnx
BASE="https://huggingface.co/MongoDB/mdbr-leaf-ir/resolve/4262131b32c3182bd06e67e92ae69d7bd66e0c5c"
curl -fsSL "$BASE/tokenizer.json" -o ~/.bloodmem/models/mdbr-leaf-ir/tokenizer.json
curl -fsSL "$BASE/onnx/model_quantized.onnx" -o ~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx
curl -fsSL "$BASE/onnx/model_quantized.onnx_data" -o ~/.bloodmem/models/mdbr-leaf-ir/onnx/model_quantized.onnx_data
```

BloodMem checks model directories in this order:

1. `$BLOODMEM_MODELS/mdbr-leaf-ir`
2. `$OPTMEM_MODELS/mdbr-leaf-ir`
3. `~/.bloodmem/models/mdbr-leaf-ir`
4. `~/.optmem/models/mdbr-leaf-ir`
5. `<exe_dir>/models/mdbr-leaf-ir`

## The search index cache

`.search/index.sqlite` is a disposable cache.
Each search indexes new memories incrementally and checks the SHA-1 digest of the last indexed record to detect a replaced log.
On a large existing store, the first hybrid searches embed the backlog in slices of up to 2 seconds, newest first, so recent memories gain dense vectors first while keyword search stays active.
You can delete `.search/` at any time and the next search rebuilds it.
On I/O errors, BloodMem falls back to an in-memory SQLite index rather than failing `wake`.
