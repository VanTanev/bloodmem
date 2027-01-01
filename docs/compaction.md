# Compaction

By default, `memo note` prompts your coding agent to write due summaries one at a time with `memo nap`.
You can instead offload summarization to `memo compact`, either on demand or on a host schedule, so your main agent stays focused on your task.

Only `memo compact` sends memory text to a model.
It can send older memories with missing summaries, including context for merging two summaries.
Review the endpoint's privacy terms and costs before enabling it.
BloodMem orders its compaction requests to reuse the endpoint's prompt cache, which lifted prefix cache hits from 50% to 62% in our DeepSeek test.
BloodMem redacts text that looks like a credential before sending a request, but the scanner can miss secrets.

## Configure a Chat Completions endpoint

On Linux and macOS, create `$HOME/.config/bloodmem/config.toml` under an absolute `HOME`.
BloodMem ignores `XDG_CONFIG_HOME`.
On [native Windows](../WINDOWS.md#schedule-compaction), use `%USERPROFILE%\.bloodmem\config.toml`.
These settings apply to every store you use with that profile, including stores selected by `MEMORY_DIR`.
Keep the store's existing `config` file for sizes.

Here is a tested DeepSeek configuration:

```toml
[compact]
enabled = true
url = "https://api.deepseek.com"
model = "deepseek-flash"
# reasoning_effort = "high"  # optional; omit to use the model default
```

For another OpenAI-compatible service, set `url` to its API base, such as `https://api.openai.com/v1` or `https://openrouter.ai/api/v1/`, and use a model ID available to your account.
For a local server such as llama-server, oMLX, or Ollama, use its listening port and model name:

```toml
[compact]
enabled = true
url = "http://127.0.0.1:8080/v1"
model = "my-local-model"
```

BloodMem preserves the base path and appends `/chat/completions` unless the URL already ends with it.
Use lowercase `https://` with a DNS name, IPv4 address, or `[::1]`, or lowercase loopback `http://` on `127.0.0.1`, `localhost`, or `[::1]`.
For loopback HTTP, BloodMem maps `localhost` to `127.0.0.1` and bypasses proxies.
Omit credentials, queries, fragments, dot segments, whitespace, and curl globs from the URL.
Both `url` and `model` are required when enabled.
BloodMem forwards any nonempty `reasoning_effort` string to the endpoint, which validates it.

Save valid UTF-8 TOML in a regular file of at most 64 KiB.
One leading UTF-8 BOM is allowed.
BloodMem ignores unknown settings and reports malformed TOML, or wrong types for known settings when compaction is enabled.
To pause compaction and resume manual summaries, set `enabled = false` or remove the setting, table, or file.
If the native home path is missing or relative, local commands keep working with manual summaries without clearing compaction markers, `memo compact` and `memo compact --check` exit with status 1, and `memo compact --status` reports the missing path.

## Install the key and test the connection

HTTPS requires `compact.key` beside `config.toml`.
For keyless loopback HTTP, remove the key file before switching endpoints.
**If the file exists, BloodMem validates it and sends the key to the local server too.**
Keep both files private and outside version control.
Anyone who can change the URL can redirect the key and memories.

```sh
mkdir -p "$HOME/.config/bloodmem"
chmod 700 "$HOME/.config/bloodmem"
# Save the key with a trusted editor or secret manager, then restrict access.
chmod 600 "$HOME/.config/bloodmem/compact.key"
```

Use a regular file of at most 4,096 bytes with one printable ASCII token, no spaces, an optional leading UTF-8 BOM, and at most one final LF or CRLF.
BloodMem refuses symbolic links for both files and group or other permissions on the key on Linux and macOS.
Replace the key file atomically to rotate it.
Each drain reads it once and passes it to the system's `curl -q --config -` through stdin.

Run `memo compact --check` to send a small live request without writing summaries or taking the store lock.
It exits with status 1 if compaction is off, the configuration is invalid, or the probe fails.
When ready, run `memo compact` to write the summaries.
With compaction enabled, `note`, `wake`, `import`, and `forget` leave the work for `memo compact`.
Those commands never launch a process, read the key, or contact the endpoint.

## Schedule a host job

Run `memo compact` every five minutes under the profile that owns the key.
The command waits for its own work to finish.
It prints a status line and exits with status 0 when compaction is off, no work is due, or another run holds the lock.
None of those cases reads the key or sends a request.
Configuration and drain failures exit with status 1.

Use absolute paths to the binary and the intended store.
Replace the example paths below, especially if your store is under `~/.optmem`.
Use a trusted working directory, `PATH`, proxy, and CA settings.
Protect the job and the binary.
An unrestricted agent with the same user account can read private files and change user jobs.

### Linux (systemd)

Save `~/.config/systemd/user/bloodmem.service`:

```ini
[Service]
Type=oneshot
Environment=MEMORY_DIR=%h/.bloodmem/memory
ExecStart=%h/.bloodmem/memo compact
```

Save `~/.config/systemd/user/bloodmem.timer`:

```ini
[Timer]
OnStartupSec=1min
OnUnitInactiveSec=5min

[Install]
WantedBy=timers.target
```

Run `systemctl --user daemon-reload` and then `systemctl --user enable --now bloodmem.timer`.
The user manager must stay active for the timer to run after logout.

For faster updates, also save `~/.config/systemd/user/bloodmem.path` and enable it with `systemctl --user enable --now bloodmem.path` after reloading the units.
Keep the timer for retries after outages and changes that leave `LOG.txt` untouched, such as `forget`.

```ini
[Path]
PathChanged=%h/.bloodmem/memory/LOG.txt

[Install]
WantedBy=paths.target
```

### macOS (launchd)

Save `~/Library/LaunchAgents/local.bloodmem.plist` with your own paths:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>Label</key><string>local.bloodmem</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/me/.bloodmem/memo</string>
    <string>compact</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>MEMORY_DIR</key><string>/Users/me/.bloodmem/memory</string></dict>
  <key>StartInterval</key><integer>300</integer>
</dict>
</plist>
```

Load the agent with `launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/local.bloodmem.plist"`.
The agent runs while you are logged in.

### Windows

On Windows, see [Schedule compaction](../WINDOWS.md#schedule-compaction) to register a Task Scheduler job.

## Check progress

Run `memo compact --status` from the host or sandbox.
It shows the configuration state, resolved endpoint URL and model when enabled, due count, active run, local pending time, and last failure without reading the key or contacting the endpoint.
Only one run at a time holds `.compact/lock`.
If a run is interrupted, the next run finds the remaining work in `LOG.txt` and `TREE/`.

While work is pending, `wake` uses smaller summaries or the original memories.
It reports a rejected key or an empty account immediately and an outage after 24 hours.
If no run holds the lock and no failure was recorded, `wake` warns after 30 minutes without progress.
The modification time of the empty `.compact/pending` file records the first observation of work since the last progress.
New notes and repeated launches leave that time unchanged.
When BloodMem sees that compaction is off or all summaries are complete, it clears the timer and the last failure.
