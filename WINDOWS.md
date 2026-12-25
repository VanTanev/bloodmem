# Windows support

The prebuilt Windows `x86_64` binary is unsigned and requires an `x86-64-v3` CPU.
AVX2 alone is insufficient.
You can run `bmem.exe` without Python or ONNX Runtime.

## Install and usage

Download `bloodmem-windows-x86_64.zip` from GitHub Releases, verify its SHA-256 against `SHA256SUMS.txt`, extract `bmem.exe` to `%USERPROFILE%\.bloodmem\bmem.exe`, and run:

```bat
%USERPROFILE%\.bloodmem\bmem.exe init
```

If Windows reports a missing `VCRUNTIME140.dll`, install the [Microsoft Visual C++ x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe).

Cross-process locking uses Blood's `std.sys.Fs.with_lock` (`LockFileEx` on Windows).
The SQLite FTS5 cache and pure-Blood BERT encoder are compiled into `bmem.exe`.
[Background compaction](README.md#background-compaction) uses `%SystemRoot%\System32\curl.exe`, which Windows 10 and 11 include.

## Printed commands

On Windows, `bmem.exe` prints every command in PowerShell syntax and pipes memory text over UTF-8 stdin so both Windows PowerShell 5.1 and PowerShell 7 preserve quotes, backslashes, and Unicode verbatim.
Double each apostrophe inside the text:

```powershell
& "$env:USERPROFILE\.bloodmem\bmem.exe" wake
& "$env:USERPROFILE\.bloodmem\bmem.exe" recall --regex 'deepseek|opencode'
& "$env:USERPROFILE\.bloodmem\bmem.exe" note 'Keep the proxy''s managed identity.'
& "$env:USERPROFILE\.bloodmem\bmem.exe" nap 16-31 'The proxy uses managed identity.'
```

To pipe text in PowerShell 5.1, first set `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`, then run `'one memory line' | & "$env:USERPROFILE\.bloodmem\bmem.exe" note -`.

## Build and test on Windows

Requires Blood 0.0.22, Clang 16+, `lld-link`, Visual Studio Build Tools, and the Windows SDK:

```powershell
blood pkg fetch
blood load .
blood build --release -o target\bmem.exe
python test.py --bin target\bmem.exe
```

In `test.py`, POSIX permission checks (`chmod 0` / read-only directories) are skipped on Windows because `chmod` only sets the read-only attribute.
