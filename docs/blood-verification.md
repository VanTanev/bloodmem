# Blood invariant verification

Use this guide when changing storage, locking, credential detection, query parsing, SQLite FTS5 indexing, WordPiece tokenization, or BERT inference in BloodMem.

## Core BloodMem invariants

1. **Byte-exact fixed-width store format.**
   `LOG.txt` uses `LOG_REC = 320` bytes per record (`#<id> YYYY-MM-DD <text>` padded with spaces plus `\n`), and `TREE/<size>` uses `TREE_REC = 288` bytes per record.
   Multi-byte UTF-8 characters are counted in bytes.
   Records are sliced as raw bytes before UTF-8 decoding.
   Stores written by Python OptMem (`memo`) and BloodMem (`bmem`) are interchangeable byte for byte, and `bmem` automatically reuses `~/.optmem/memory` when `~/.bloodmem/memory` does not exist.
2. **Crash-safe append and cross-process locking.**
   Every write (`log_append`, `tree_put`, `tree_drop`) acquires an exclusive lock on `<memory>/.lock` via `std.sys.Fs.with_lock`, measures target lengths through symlinks (`stat_follow_os` and `stat_fd` on the opened descriptor before truncating), truncates any partial trailing record (`len % rec != 0`), writes complete records, and calls `sync`.
   Concurrent `bmem note` processes assign contiguous, unique IDs with zero lost or interleaved records.
3. **Fail-closed credential refusal.**
   `check_memory_text` rejects empty inputs, multi-line inputs (including Unicode line separators matching Python `str.splitlines()`), inputs over `ENTRY_CHARS` bytes, and any text matching the 300 generated scanner rules or 6 extra rules.
   The 3 PCRE extra rules use fallible `regex.compile_pcre_with` and `try_captures_at` APIs.
   Any regex compile failure or backtracking budget exhaustion refuses the write rather than silently accepting a potential secret.
4. **Disposable search cache and non-blocking wake.**
   `.search/index.sqlite` syncs incrementally from `LOG.txt` by record count and last-record SHA-1 digest, re-reading `log_len` inside `BEGIN IMMEDIATE`.
   Vector table validation runs inside a single `BEGIN DEFERRED` snapshot against live `meta.n` so concurrent sessions advancing the index never trigger false corruption.
   Corrupt cache files, including negative FTS/vector rowids, out-of-range vector IDs, or wrong-length vector blobs, fail with `SQLITE_CORRUPT`, trigger deletion of `.search/index.sqlite`, and fall back to `:memory:` for the current call so the next call rebuilds cleanly.
   Read-only or locked cache directories fall back to `:memory:`.
   Missing or malformed ONNX model files fall back cleanly to SQLite FTS5 keyword search, and search errors never prevent `bmem wake` from waking a session.
5. **WordPiece and BERT numerical parity.**
   Pure-Blood WordPiece tokenization (`wordpiece.blood` + `wordpiece_unicode.blood`) preserves `added_tokens`, applies Unicode 16.0.0 NFD accent stripping (including algorithmic Hangul Jamo decomposition), strips `Cc` and `Cf` controls, splits on Unicode `P*` punctuation, and truncates at 126 content tokens.
   It tracks HuggingFace `tokenizers` closely on multilingual text, with minor differences on rare characters whose Unicode category differs across Unicode versions.
   Pure-Blood 6-layer 384-dim BERT embeddings (`bert.blood`, model tag `mdbr-leaf-ir-blood-v1:<size>`) use exact `i32` `MatMulInteger` accumulation via `std.simd.i16x16.madd`, matching Python `onnxruntime` within `>= 0.99` cosine similarity on x86-64 AVX2 (where ORT's own `vpmaddubsw` saturation shifts embeddings by ~0.005 cosine between optimization levels).
   Stored vectors outlive the binary that wrote them, so every kernel in `bert.blood` must keep the bits of its plain scalar form, on every target.
   Keep float sums in scalar order and use `fma` only where the code names it.
   A change that moves any bit needs a new model tag, which rebuilds all vectors.
6. **Zero leaked SQLite handles.**
   Every `SqliteDb`, `SqliteStmt`, and `SearchIndex` handle is `linear` and consumed via `defer` or explicit close on every normal and error exit path.

## Verification layers

- **Contracts (`requires` and `ensures`)** guard dyadic cover bounds and record padding alignment.
- **Native Blood tests (`bloodmem_tests.blood`, run via `blood test`)** verify cover tiling, compiling all 352 generated credential regexes in `pkg/regex`, URL credential password filtering (including anchored `true|false|null` placeholders), multibyte query parsing, `WordPiece` normalization/added-tokens/NFD/Hangul/truncation, ONNX protobuf `u64.MAX` overflow rejection, `layer_norm_inplace`, bit equality of `dyn_quantize`, `matmul_q8` and `multi_head_attention` with their scalar forms, `gelu_branchless` and `exp_nonpos_branchless` against `std` on a million `f32` patterns, `dot_i8_simd` SIMD vs scalar reference, partial-record repair, SQLite FTS5 sync/rebuild, typo correction, identifier, recency and score-floor ranking, `:memory:` fallback, and corrupt FTS/vector rowid rejection and cache deletion.
- **Black-box CLI suite (`python3 test.py --bin target/bmem`)** drives the compiled executable across every subcommand, error message, config knob, paging boundary, Antigravity handoff, concurrent 16-process locking stress, corrupt/read-only cache, `~/.bloodmem` and `~/.optmem` fallback precedence, symlinked `PATH` tool path (skipping directories and non-executable files), stdout write failure exit status, multibyte stdin truncation, Unicode/spaces paths, and real-model hybrid search when `BLOODMEM_MODELS` or `OPTMEM_MODELS` is set.
- **Generator checks** (`python3 tools/gen_credentials.py --check` and `python3 tools/gen_unicode_bert.py --check`) verify both generated Blood files match their pinned upstream definitions (`gen_unicode_bert.py` pins Unicode `16.0.0`, requiring Python 3.14+).

## Running checks

```sh
blood check --all-errors
blood lint
blood test --show-output
blood build --release -o target/bmem
python3 test.py --bin target/bmem
python3 tools/gen_credentials.py --check
python3 tools/gen_unicode_bert.py --check
```

After a change to `gelu_branchless` or `exp_nonpos_branchless`, compare all 2^32 `f32` patterns (two shards, about 2 minutes each on one core):

```sh
BLOOD_NO_VERDICT_CACHE=1 BLOODMEM_SWEEP=0/2 blood test --release --timeout 1800 -k 'std bits for every f32'
BLOOD_NO_VERDICT_CACHE=1 BLOODMEM_SWEEP=1/2 blood test --release --timeout 1800 -k 'std bits for every f32'
```

Report any target platform or optional check not directly executed (for example macOS, native Windows, Linux arm64, or `BLOODMEM_MODELS` when weights are absent in CI) as a verification gap.
