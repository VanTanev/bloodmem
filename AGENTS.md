# Agent Instructions

## Blood codebase

- Before changing Blood interfaces, ownership, native calls, manifests, or packages, load the `blood` and `api-design` skills and read `docs/blood-standards.md`.
- Before changing storage records, locking, credential rules, search ranking, or the BERT encoder, read `docs/blood-verification.md`.
- Keep `blood-lint.json` enforced (`allow: []`, `affine: []`, `lexicon: true`).
- Use the control-plane Blood install (`blood` on PATH, pinned to `0d07ddcf89721ce27cff19f8a346029fc0f28937` reporting `blood 0.0.22`).
  Update `rev` pins in `package.blood` and rerun `blood pkg lock` only when the control plane bumps the Blood toolchain.
- Keep `LOG.txt` and `TREE/` byte-format compatible with existing OptMem and BloodMem stores: fixed-width `LOG_REC = 320`, `TREE_REC = 288`, UTF-8, append-only under `.lock`.
- Treat `.search/index.sqlite` as a disposable cache that rebuilds from `LOG.txt` and falls back to `:memory:` on I/O errors; search failures must never block `bmem wake`.
- Keep the credential scanner fail-closed: any PCRE budget exhaustion or compile error refuses the write rather than silently accepting a secret.

## Verification

Run the full check gate before pushing:

```sh
blood check --all-errors
blood lint
blood test
blood build --release -o target/bmem
python3 test.py --bin target/bmem
```

When changing credential rules or Unicode tokenizer tables, also verify `python3 tools/gen_credentials.py --check` and `python3 tools/gen_unicode_bert.py --check`.
Confirm every expected test executed with zero skips or refusals, and report any unrun target platform or optional model run as a gap.
