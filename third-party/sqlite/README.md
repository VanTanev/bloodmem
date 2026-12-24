# Vendored SQLite amalgamation

- Upstream: https://www.sqlite.org/2025/sqlite-amalgamation-3490100.zip
- Version: 3.49.1
- Archive SHA-256: `6cebd1d8403fc58c30e93939b246f3e6e58d0765a5cd50546f16c00fd805d2c3`
- License: Public domain (https://www.sqlite.org/copyright.html)

OptMem compiles `sqlite3.c` statically with `-DSQLITE_ENABLE_FTS5`, `-DSQLITE_OMIT_LOAD_EXTENSION`, and `-DSQLITE_THREADSAFE=1` so every release binary ships identical FTS5 and BM25 behavior with zero external shared library dependencies.
