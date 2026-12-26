# Blood coding standards

Use this standard when you write or review Blood code, manifests, or the C SQLite seam in BloodMem.

## Lint policy and compiler pin

BloodMem enforces `blood-lint.json` in CI and local checks:

```json
{
  "allow": [],
  "affine": [],
  "lexicon": true
}
```

- Keep `allow` and `affine` empty.
  Record the reason and removal condition for any temporary exception.
- Pin `package.blood` and `package.lock` to the control-plane Blood commit (`0d07ddcf89721ce27cff19f8a346029fc0f28937`, reporting `blood 0.0.22`).
  Do not run `blood update` or override `BLOOD_TOOLCHAIN`.
- Preview lint fixes with `blood lint --fix --dry-run` before applying them.
  Run `blood lint --dead --entry bloodmem.main` periodically to catch unused helpers.

## Modules, types, and naming

1. **Keep one namespace.**
   Group BloodMem modules under `bloodmem` (`main`, `shell`, `cli`, `handoff`, `wake`, `recall`, `cover`, `store`, `compact`, `compact_config`, `credentials`, `query`, `sqlite`, `wordpiece`, `bert`, `search`).
   Mark exported declarations and fields `pub` and internal helpers `priv`.
2. **Decode once at the boundary.**
   Parse CLI arguments, config knobs, block IDs (`lo-hi`), fixed-width records, and ONNX tensor metadata into checked domain types on entry.
   Use closed enums for mutually exclusive states (`RecallMode`, `SearchEngine`), `Option` for absence, and `fails` for recoverable errors.
3. **Follow the Blood Lexicon.**
   Use `UpperCamel` for types and variants, `snake_case` for functions and fields, and `SCREAMING_SNAKE_CASE` for constants.
   Name borrows `as_*`, separate representations `to_*`, consuming conversions `into_*`, and constructors `from_*`.
   Use `Owner.Error` for type-specific failures and `Error` for module failures.

## Ownership, handles, and cleanup

4. **Keep large buffers owned in one place.**
   Borrow slices (`[u8]`, `[f32]`, `[i8]`) for reads, scoring, and matrix multiplies.
   Reuse scratch buffers across transformer layers and tokens instead of allocating inside inner loops.
   Use `get_view` or `view_of()` instead of cloning elements when reading.
5. **Give each native handle a consuming operation.**
   Wrap `bm_sqlite_*` raw handles (`Db`, `Stmt`) in `linear` structs with private `raw: u64` fields constructed only in `sqlite.blood`.
   Borrow the wrapper for queries and consume it on `close` or `finalize`.
6. **Choose cleanup by outcome.**
   Register `defer` immediately for unconditional handle disposal and `errdefer` for cleanup on failure paths before ownership transfer.
   Remember that traps skip deferred cleanup, so validate indices and bounds explicitly instead of relying on traps.

## Effects, native seams, and cryptography

7. **Keep the C seam tiny and safe.**
   Confine all FFI to `c/bm_sqlite.c` (`bm_sqlite_*`) and the vendored SQLite amalgamation in `third-party/sqlite/`.
   Never expose raw C pointers or require `std.Unsafe` in Blood modules.
   Pass opaque `u64` handles and `[u8]` or `mut [u8]` slices across the boundary.
   Document ownership, lifetime, and return codes on every `extern service` function.
8. **Keep `mdbr-leaf-ir` inference pure Blood.**
   Parse `model_quantized.onnx` and `model_quantized.onnx_data` directly in Blood and run the 6-layer 384-dim BERT forward pass and WordPiece tokenizer without external shared libraries.
   This guarantees true static musl Linux binaries, macOS arm64 builds, and single-binary Windows executables.
9. **Use `std.crypto.sha1` only for cache sync.**
   The last-record SHA-1 digest in `.search/index.sqlite` detects log replacement and carries no security authority.
   Do not use unaudited Blood crypto or TLS primitives for authentication, encryption, or signing.
   Only a due `compact` run and `compact --check` may read `compact.key` and invoke the system's `curl`.
   Pass URL, headers and body on stdin, with curl's default configuration disabled.
10. **Separate user settings from the memory store.**
    Read `[compact]` from the native profile's `config.toml` and require both a URL and a model before sending memory text.
    Open both settings files without following links or blocking on FIFOs and check the opened descriptors.
    Require a private key for HTTPS and send it on loopback HTTP only when present.
    Keep local commands synchronous and let the host schedule bare `compact`.
