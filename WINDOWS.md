# Windows support

The prebuilt Windows `x86_64` binary is unsigned and requires an `x86-64-v3` CPU.
AVX2 alone is insufficient.
You can run `memo.exe` without Python or ONNX Runtime.

## Install and usage

Download `bloodmem-windows-x86_64.zip` from GitHub Releases, verify its SHA-256 against `SHA256SUMS.txt`, extract `memo.exe` to `%USERPROFILE%\.bloodmem\memo.exe`, and run:

```bat
%USERPROFILE%\.bloodmem\memo.exe init
```

Then follow [Set up your agent](README.md#set-up-your-agent) to paste the `## Memory` block that `memo.exe init` prints and to turn off your agent's built-in memory.
On Windows, `~` in those paths is `%USERPROFILE%`.

Upgrades from releases that shipped `bmem.exe` do not remove the old binary.
Replace the `## Memory` block from `memo.exe init`, update `compact.ps1` to call `memo.exe`, and delete `%USERPROFILE%\.bloodmem\bmem.exe`.

If Windows reports a missing `VCRUNTIME140.dll`, install the [Microsoft Visual C++ x64 runtime](https://aka.ms/vc14/vc_redist.x64.exe).

Cross-process locking uses Blood's `std.sys.Fs.with_lock` (`LockFileEx` on Windows).
The SQLite FTS5 cache and pure-Blood BERT encoder are compiled into `memo.exe`.
[Compaction](docs/compaction.md) uses `%SystemRoot%\System32\curl.exe`, which Windows 10 and 11 include.

## Schedule compaction

Save `%USERPROFILE%\.bloodmem\config.toml` as UTF-8.
Here is the tested DeepSeek example.

```toml
[compact]
enabled = true
url = "https://api.deepseek.com"
model = "deepseek-flash"
# reasoning_effort = "high"  # optional; omit to use the model default
```

For an OpenAI-compatible service, use its API base such as `https://api.openai.com/v1` and a model available to your account.
For a local server, use its model name and a URL such as `http://127.0.0.1:8080/v1`.
See [endpoint settings](docs/compaction.md#configure-a-chat-completions-endpoint) for URL rules.

For HTTPS, save the API key in `%USERPROFILE%\.bloodmem\compact.key` as one printable ASCII token without spaces.
For keyless loopback HTTP, remove the file.
BloodMem sends an existing key to the local server too.
Native Windows looks for both files under `USERPROFILE`.
If that variable is unset or empty, it combines `HOMEDRIVE` and `HOMEPATH`.
The result must be an absolute path.
Native Windows ignores `HOME` even under Git Bash.
WSL uses its Linux home.
Avoid UTF-16 output from Windows PowerShell.
Restrict both files' NTFS permissions to the task user and trusted administrators or SYSTEM.
BloodMem rejects final reparse points but does not check the ACL.

Run `memo.exe compact --check` to test the connection without sending memories.
Run `memo.exe compact` directly or schedule it under the same user profile.
It exits successfully when disabled, idle or already running.

Save this script as `%USERPROFILE%\.bloodmem\compact.ps1`.
Set `MEMORY_DIR` to the absolute path of the intended store.

```powershell
$env:MEMORY_DIR = "$env:USERPROFILE\.bloodmem\memory"
& "$env:USERPROFILE\.bloodmem\memo.exe" compact
exit $LASTEXITCODE
```

Run these commands in PowerShell to register a task for the current user.

```powershell
$script = "$env:USERPROFILE\.bloodmem\compact.ps1"
$action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
Register-ScheduledTask -TaskName BloodMem -Action $action -Trigger $trigger
```

The execution policy override applies only to the scheduled PowerShell process.
Keep the script writable only by trusted users.
Use `memo.exe compact --status` to check progress.
Set `enabled = false` to pause the task’s work and resume manual summaries.

## Printed commands

On Windows, `memo.exe` prints every command in PowerShell syntax and pipes memory text over UTF-8 stdin so both Windows PowerShell 5.1 and PowerShell 7 preserve quotes, backslashes, and Unicode verbatim.
Double each apostrophe inside the text:

```powershell
& "$env:USERPROFILE\.bloodmem\memo.exe" wake
& "$env:USERPROFILE\.bloodmem\memo.exe" recall --regex 'deepseek|opencode'
& "$env:USERPROFILE\.bloodmem\memo.exe" note 'Keep the proxy''s managed identity.'
& "$env:USERPROFILE\.bloodmem\memo.exe" nap 16-31 'The proxy uses managed identity.'
```

To pipe text in PowerShell 5.1, first set `$OutputEncoding = [System.Text.UTF8Encoding]::new($false)`, then run `'one memory line' | & "$env:USERPROFILE\.bloodmem\memo.exe" note -`.

## Build and test on Windows

Requires Blood 0.0.23, Clang 16+, `lld-link`, Visual Studio Build Tools, and the Windows SDK:

```powershell
blood pkg fetch
blood load .
blood build --release -o target\memo.exe
python test.py --bin target\memo.exe
```

In `test.py`, POSIX permission checks (`chmod 0` / read-only directories) are skipped on Windows because `chmod` only sets the read-only attribute.
