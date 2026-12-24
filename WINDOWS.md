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

## Orders on stdin

`bmem` prints the commands it gives an agent as a quoted POSIX heredoc (`bmem note - <<'MEMO'`), so nothing in a memory line can run in the shell.
Git Bash runs those commands as printed.
PowerShell cannot parse a heredoc, so pass the line as one single-quoted argument instead of `-`:

```powershell
bmem.exe note 'one memory line'
bmem.exe nap 0-1 'one summary line'
```

## Build and test on Windows

Requires Blood 0.0.22, Clang 16+, `lld-link`, Visual Studio Build Tools, and the Windows SDK:

```powershell
blood pkg fetch
blood load .
blood build --release -o target\bmem.exe
python test.py --bin target\bmem.exe
```

In `test.py`, POSIX permission checks (`chmod 0` / read-only directories) are skipped on Windows because `chmod` only sets the read-only attribute.
