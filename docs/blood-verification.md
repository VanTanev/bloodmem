# Blood invariant verification

Use this guide when changing storage, locking, credential detection, query parsing, SQLite FTS5 indexing, WordPiece tokenization, or BERT inference in BloodMem.

## Core BloodMem invariants

1. **Byte-exact fixed-width store format.**
   `LOG.txt` uses `LOG_REC = 320` bytes per record (`#<id> YYYY-MM-DD <text>` padded with spaces plus `\n`), and `TREE/<size>` uses `TREE_REC = 288` bytes per record.
   Multi-byte UTF-8 characters are counted in bytes.
   Records are sliced as raw bytes before UTF-8 decoding.
   Stores written by Python OptMem and BloodMem are interchangeable byte for byte, and `memo` automatically reuses `~/.optmem/memory` when `~/.bloodmem/memory` does not exist.
2. **Crash-safe append and cross-process locking.**
   Every write (`log_append`, `tree_put`, `tree_drop`) acquires an exclusive lock on `<memory>/.lock` via `std.sys.Fs.with_lock`, measures target lengths through symlinks (`stat_follow_os` and `stat_fd` on the opened descriptor before truncating), truncates any partial trailing record (`len % rec != 0`), writes complete records, and calls `sync`.
   Concurrent `memo note` processes assign contiguous, unique IDs with zero lost or interleaved records.
3. **Fail-closed credential refusal.**
   `check_memory_text` rejects empty inputs, multi-line inputs (including Unicode line separators matching Python `str.splitlines()`), inputs over `ENTRY_CHARS` bytes, and any text matching the 300 generated scanner rules or 6 extra rules.
   The 3 PCRE extra rules use fallible `regex.compile_pcre_with` and `try_captures_at` APIs.
   Any regex compile failure or backtracking budget exhaustion refuses the write rather than silently accepting a potential secret.
4. **Disposable search cache and non-blocking wake.**
   `.search/index.sqlite` syncs incrementally from `LOG.txt` by record count and last-record SHA-1 digest, re-reading `log_len` inside `BEGIN IMMEDIATE`.
   Vector table validation runs inside a single `BEGIN DEFERRED` snapshot against live `meta.n` so concurrent sessions advancing the index never trigger false corruption.
   Corrupt cache files, including negative FTS/vector rowids, out-of-range vector IDs, or wrong-length vector blobs, fail with `SQLITE_CORRUPT`, trigger deletion of `.search/index.sqlite`, and fall back to `:memory:` for the current call so the next call rebuilds cleanly.
   Read-only or locked cache directories fall back to `:memory:`.
   While vectors are missing, `credit_matches_without_vector` gives each keyword match without a vector the best similarity of the scan, so that the missing vector costs it no points.
   Once every memory in scope has a vector, `has_calibrated_evidence` combines single-pass FTS5 IDF coverage (`query_idf_stats`), corpus-centroid debiased dense similarity (`build_dense_evidence`), and unmatched anchor penalties (`has_unmatched_anchor`) to keep at most 5 labelled weak suggestions on unsupported queries while protecting full-word rare-term winners (`full_kw_winner`) and semantic outlier paraphrases.
   Missing or malformed ONNX model files fall back cleanly to SQLite FTS5 keyword search, and search errors never prevent `memo wake` from waking a session: the cover is delivered, and a warning goes to stderr.
   `recall --page` never embeds new vectors, because they would change the ranks that the cursor covers.
5. **WordPiece and BERT numerical parity.**
   Pure-Blood WordPiece tokenization (`wordpiece.blood` + `wordpiece_unicode.blood`) preserves `added_tokens`, applies Unicode 16.0.0 NFD accent stripping (including algorithmic Hangul Jamo decomposition), strips `Cc` and `Cf` controls, splits on Unicode `P*` punctuation, and truncates at 126 content tokens.
   It tracks HuggingFace `tokenizers` closely on multilingual text, with minor differences on rare characters whose Unicode category differs across Unicode versions.
   Pure-Blood 6-layer 384-dim BERT embeddings (`bert.blood`, model tag `mdbr-leaf-ir-blood-v1:<size>`) use exact `i32` `MatMulInteger` accumulation via `std.simd.i16x16.madd`, matching Python `onnxruntime` within `>= 0.99` cosine similarity on x86-64 AVX2 (where ORT's own `vpmaddubsw` saturation shifts embeddings by ~0.005 cosine between optimization levels).
6. **Zero leaked SQLite handles.**
   Every `SqliteDb`, `SqliteStmt`, and `SearchIndex` handle is `linear` and consumed via `defer` or explicit close on every normal and error exit path.
7. **Synchronous compaction preserves valid summaries.**
   `note`, `wake`, `import` and `forget` read user policy and track pending work without starting processes, reading the key or contacting an endpoint.
   Bare `compact` succeeds without credentials or network access when off, idle or already running.
   The drain rechecks the count under the lock before loading the key.
   `compact --status` is read-only and stays local without reading the key or modifying markers, and `compact --check` probes the endpoint without sending memories, taking the lock or writing summaries.
   Setting `enabled = false` (or omitting it) always disables compaction even if other `[compact]` fields have wrong types.
   The modification time of `.compact/pending` tracks the first observation of work since the last progress.
   Repeated observations preserve the time unless it lies in the future.
   Turning compaction off or finishing all work clears both `.compact/pending` and `.compact/failed`.
   A read-only store can prevent tracking without blocking `wake`.
   One run per store holds `.compact/lock`, and the operating system releases it when the process exits.
   The work list is the gap between `LOG.txt` and `TREE/`, so nothing else has to survive a kill.
   Ignore future failure times and repair future pending times.
   With no active run or recorded failure, `wake` reports a stall after 30 minutes.
   It reports failures requiring action immediately and outages after 24 hours.
   `tree_put_from` stores a summary only at the next slot, and only while both halves are still the text that was sent (or, for raw parents written by compaction, while both child slots are committed).
   Compaction drains ready local joins without building large contexts or widening the initial single-request probe, isolates a blank or corrupt half or stepped context to its level and ancestors so newer unrelated notes still compact (and rechecks before reporting if repaired mid-run), and schedules HTTP waves in post-order `(hi, size)` with child-before-parent coverage and at most one block per starting offset per wave so consecutive levels reuse the same instruction-first `<input>` bullet prefix through size 256 (keeping stepped `<context>` summaries above size 256).
   `tree_drop` truncates the largest level first, so a kill halfway leaves no summary of dropped text.
   Text from the model passes `check_memory_text`, and memories pass `redact` before they are sent.
   With compaction on, `wake` never fails because a summary is missing.

## Verification layers

- **Contracts (`requires` and `ensures`)** guard dyadic cover bounds and record padding alignment.
- **Native Blood tests (`bloodmem_tests.blood`, run via `blood test`)** verify cover tiling, compiling all 352 generated credential regexes in `pkg/regex`, URL credential password filtering (including anchored `true|false|null` placeholders), multibyte query parsing, `WordPiece` normalization/added-tokens/NFD/Hangul/truncation, ONNX protobuf `u64.MAX` overflow rejection, `dyn_quantize_u8`, `layer_norm_inplace`, `matmul_q8` SIMD vs scalar reference, `dot_i8_simd` SIMD vs scalar reference, partial-record repair, SQLite FTS5 sync/rebuild, typo correction, identifier, recency and score-floor ranking, `:memory:` fallback, and corrupt FTS/vector rowid rejection and cache deletion.
- **Black-box CLI suite (`python3 test.py --bin target/memo`)** drives the compiled executable across every subcommand, error message, config knob, paging boundary, Antigravity handoff, concurrent 16-process locking stress, corrupt/read-only cache, `~/.bloodmem` and `~/.optmem` fallback precedence, symlinked `PATH` tool path (skipping directories and non-executable files), stdout write failure exit status, multibyte stdin truncation, Unicode/spaces paths, synchronous compaction against a loopback Chat Completions server (isolated profiles, optional keys, base paths, request fields, probes, contention, refusals, outages, clock skew, bad replies, process death and a `forget` during a request), and real-model hybrid search when `BLOODMEM_MODELS` or `OPTMEM_MODELS` is set.
- **Generator checks** (`python3 tools/gen_credentials.py --check` and `python3 tools/gen_unicode_bert.py --check`) verify both generated Blood files match their pinned upstream definitions (`gen_unicode_bert.py` pins Unicode `16.0.0`, requiring Python 3.14+).

## Running checks

```sh
blood check --all-errors
blood lint
blood test --show-output
blood build --release -o target/memo
python3 test.py --bin target/memo
python3 tools/gen_credentials.py --check
python3 tools/gen_unicode_bert.py --check
```

Report any target platform or optional check not directly executed (for example macOS, native Windows, Linux arm64, or `BLOODMEM_MODELS` when weights are absent in CI) as a verification gap.
