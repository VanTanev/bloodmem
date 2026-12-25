#!/usr/bin/env python3
"""BloodMem black-box CLI test suite.

Runs every command, invariant, error message, locking race, crash recovery,
credential guard, Antigravity handoff, and search path against the compiled
`bmem` binary (`python3 test.py --bin target/bmem`).
"""

import argparse
import datetime
import os
import random
import re
import shlex
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile

# memo speaks UTF-8 on every pipe; text=True pipes here must too. Windows
# defaults them to the ANSI code page, so rerun in UTF-8 mode.
if os.name == "nt" and not sys.flags.utf8_mode:
    sys.exit(subprocess.call([sys.executable, "-X", "utf8"] + sys.argv))

HERE = os.path.dirname(os.path.realpath(__file__))
DEFAULT_BIN = os.path.join(HERE, "target", "bmem.exe" if os.name == "nt" else "bmem")

ap = argparse.ArgumentParser(description="BloodMem black-box CLI verification suite")
ap.add_argument("--bin", default=DEFAULT_BIN, help="path to compiled bmem binary")
ARGS = ap.parse_args()
MEMO_BIN = os.path.abspath(ARGS.bin)
if not os.path.isfile(MEMO_BIN):
    sys.exit("bmem binary not found at %s; run `blood build --release -o target/bmem` first" % MEMO_BIN)
memo = [MEMO_BIN]

MODELS_ENV = os.environ.get("BLOODMEM_MODELS") or os.environ.get("OPTMEM_MODELS")
NO_MODELS = os.path.join(tempfile.gettempdir(), "bloodmem-test-no-models")

WAKE_LINES = 160
PART_CHARS = 25000
AGY_STDOUT_CHARS = 8500
RECALL_HITS = 20
LOG_REC = 320
TREE_REC = 288
CAP_CHARS, CAP_LINES = 30000, 2000

ok, fail = 0, 0


def check(cond, msg):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL: " + msg)


def complete(T):
    out, size = [], 2
    while size <= T:
        out += [(i * size, (i + 1) * size) for i in range(T // size)]
        size *= 2
    return out


def pad_rec(text, rec):
    b = text.encode("utf-8")
    assert len(b) <= rec - 1
    return b + b" " * (rec - 1 - len(b)) + b"\n"


def write_synthetic_store(path, n_records, fill_tree=True):
    """Build a valid fixed-width store directly so 2000-record wake/zoom/recall
    tests run in milliseconds."""
    os.makedirs(os.path.join(path, "TREE"), exist_ok=True)
    day = datetime.date(2020, 1, 1)
    with open(os.path.join(path, "LOG.txt"), "wb") as f:
        for i in range(n_records):
            dstr = (day + datetime.timedelta(days=i // 5)).isoformat()
            txt = (
                "memory number %d, a thing that happened, was weighed against "
                "the rest of the week, turned out to matter more than anyone "
                "guessed at the time, and left a mark on every plan that followed it"
                % i
            )
            f.write(pad_rec("#%d %s %s" % (i, dstr, txt), LOG_REC))
    if fill_tree:
        size = 2
        while size <= n_records:
            with open(os.path.join(path, "TREE", str(size)), "wb") as f:
                for k in range(n_records // size):
                    lo, hi = k * size, (k + 1) * size
                    f.write(pad_rec("summary of %d-%d" % (lo, hi - 1), TREE_REC))
            size *= 2


d = tempfile.mkdtemp(prefix="bloodmem-test-")


def make_env(store=None, antigravity=False, models=None, extra=None):
    env = dict(os.environ)
    env.pop("ANTIGRAVITY_AGENT", None)
    env.pop("OPTMEM_MODELS", None)
    if antigravity:
        env["ANTIGRAVITY_AGENT"] = "1"
    env["MEMORY_DIR"] = store or d
    env["BLOODMEM_MODELS"] = NO_MODELS if models is None else models
    if extra:
        env.update(extra)
    return env


def run(*args, store=None, antigravity=False, models=None, stdin_text=None, extra_env=None):
    return subprocess.run(
        memo + list(args),
        input=stdin_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=make_env(store=store, antigravity=antigravity, models=models, extra=extra_env),
    )


def read_handoff(stdout, kind):
    m = re.search(r"^\s+(\S+bloodmem-%s-\S+\.txt)$" % kind, stdout, re.M)
    check(bool(m), "antigravity %s did not print a handoff file:\n%s" % (kind, stdout))
    if not m:
        return None
    p = m.group(1)
    if os.name != "nt":
        check((os.stat(p).st_mode & 0o777) == 0o600,
              "handoff file mode is not 0600: %o" % (os.stat(p).st_mode & 0o777))
    text = open(p, encoding="utf-8").read()
    os.unlink(p)
    return text


MEMO_NAME_RE = re.escape(os.path.basename(MEMO_BIN))


def nap_id(out):
    m = re.search(r"%s nap (\d+)-(\d+)" % MEMO_NAME_RE, out)
    return "%s-%s" % m.groups() if m else None


def offered(out):
    return [l for l in out.splitlines() if re.search(r"%s (?:nap|wake) " % MEMO_NAME_RE, l)]


# ---- CLI entry, help, init, and shell orders -------------------------

help_r = subprocess.run(memo + ["--help"], capture_output=True, text=True, encoding="utf-8")
check(help_r.returncode == 0 and "BloodMem:" in help_r.stdout and not help_r.stderr,
      "--help failed: " + help_r.stdout + help_r.stderr)
sub_help = run("note", "--help")
check(sub_help.returncode == 0 and "BloodMem:" in sub_help.stdout
      and not os.path.exists(os.path.join(d, "LOG.txt")),
      "subcommand --help failed or touched store: " + sub_help.stdout + sub_help.stderr)
smoke = run("wake")
check(smoke.returncode == 0 and "No memories yet" in smoke.stdout,
      "the bmem CLI does not run: " + smoke.stdout + smoke.stderr)

# a typo in MEMORY_DIR must not silently open a second, empty identity
ghost = run("wake", store=d + "-typo")
check(ghost.returncode == 1 and "No memory at" in ghost.stderr,
      "a missing MEMORY_DIR was created instead of reported")
check(not os.path.exists(d + "-typo"), "a missing MEMORY_DIR was created")

with tempfile.TemporaryDirectory() as parent:
    store = os.path.join(parent, "bloodmem path é")
    entry = "lavender grows beside the gate"
    r = run("init", store=store)
    check(r.returncode == 0 and os.path.isfile(os.path.join(store, "config")),
          "init failed in Unicode MEMORY_DIR: " + r.stdout + r.stderr)
    r = run("note", entry, store=store)
    check(r.returncode == 0 and os.path.isfile(os.path.join(store, "LOG.txt")),
          "note failed in Unicode MEMORY_DIR: " + r.stdout + r.stderr)
    r = run("wake", store=store)
    check(r.returncode == 0 and entry in r.stdout,
          "wake failed in Unicode MEMORY_DIR: " + r.stdout + r.stderr)
    r = run("recall", "lavender", store=store)
    check(r.returncode == 0 and entry in r.stdout
          and os.path.isfile(os.path.join(store, ".search", "index.sqlite")),
          "recall failed in Unicode MEMORY_DIR: " + r.stdout + r.stderr)

# fresh user path: no MEMORY_DIR -> wake refuses, init creates ~/.bloodmem/memory, idempotent
fresh = {k: v for k, v in os.environ.items() if k not in ("MEMORY_DIR", "ANTIGRAVITY_AGENT", "OPTMEM_MODELS")}
fresh["HOME"] = tempfile.mkdtemp(prefix="bloodmem-home-")
fresh["BLOODMEM_MODELS"] = NO_MODELS
noenv = subprocess.run(memo + ["wake"], capture_output=True, text=True, encoding="utf-8", env=fresh)
check(noenv.returncode == 1 and "init" in noenv.stderr,
      "with no MEMORY_DIR and no memory, wake must point at init")
init = subprocess.run(memo + ["init"], capture_output=True, text=True, encoding="utf-8", env=fresh)
check(init.returncode == 0 and "## Memory" in init.stdout
      and "You are a" in init.stdout, "init must print the AGENTS.md block")
check("Never include a date or timestamp in memory text" in init.stdout,
      "init must keep date metadata out of memory text")
check(os.path.exists(os.path.join(fresh["HOME"], ".bloodmem", "memory", "config")),
      "init must create ~/.bloodmem/memory with its config")
again = subprocess.run(memo + ["init"], capture_output=True, text=True, encoding="utf-8", env=fresh)
check(again.returncode == 0 and "Found" in again.stdout, "init must be idempotent")
woke = subprocess.run(memo + ["wake"], capture_output=True, text=True, encoding="utf-8", env=fresh)
check(woke.returncode == 0 and "You are awake." in woke.stdout,
      "after init, wake must work with zero configuration")

# OptMem coexistence: if only ~/.optmem/memory exists, bmem uses it automatically;
# if both ~/.bloodmem/memory and ~/.optmem/memory exist, ~/.bloodmem/memory wins.
coex_home = tempfile.mkdtemp(prefix="bloodmem-coex-")
coex_env = {k: v for k, v in os.environ.items() if k not in ("MEMORY_DIR", "ANTIGRAVITY_AGENT", "OPTMEM_MODELS")}
coex_env["HOME"] = coex_home
coex_env["BLOODMEM_MODELS"] = NO_MODELS
optmem_store = os.path.join(coex_home, ".optmem", "memory")
write_synthetic_store(optmem_store, 1, fill_tree=False)
r_coex1 = subprocess.run(memo + ["init"], capture_output=True, text=True, encoding="utf-8", env=coex_env)
check(r_coex1.returncode == 0 and "Found ~/.optmem/memory: 1 memory." in r_coex1.stdout,
      "bmem should reuse existing ~/.optmem/memory when ~/.bloodmem/memory is absent:\n" + r_coex1.stdout + r_coex1.stderr)
r_coex_w1 = subprocess.run(memo + ["wake"], capture_output=True, text=True, encoding="utf-8", env=coex_env)
check(r_coex_w1.returncode == 0 and "memory number 0" in r_coex_w1.stdout
      and not os.path.exists(os.path.join(coex_home, ".bloodmem", "memory")),
      "bmem wake should read ~/.optmem/memory without creating ~/.bloodmem/memory:\n" + r_coex_w1.stdout)
bloodmem_store = os.path.join(coex_home, ".bloodmem", "memory")
os.makedirs(os.path.join(bloodmem_store, "TREE"))
open(os.path.join(bloodmem_store, "LOG.txt"), "wb").close()
r_coex2 = subprocess.run(memo + ["init"], capture_output=True, text=True, encoding="utf-8", env=coex_env)
check(r_coex2.returncode == 0 and "Found ~/.bloodmem/memory: 0 memories." in r_coex2.stdout,
      "~/.bloodmem/memory should take precedence when both exist:\n" + r_coex2.stdout + r_coex2.stderr)
shutil.rmtree(coex_home)

# printed orders must run with nothing on PATH and must never expand shell syntax
bare = dict(fresh, PATH="/usr/bin:/bin")
SH = ["/bin/sh", "-c"]
if os.name == "nt":
    SH = [shutil.which("sh"), "-c"]
    bare = dict(fresh)
subprocess.run(memo + ["note", "the first thing that happened"], env=bare, capture_output=True)
asked = subprocess.run(memo + ["note", "the second thing that happened"],
                       env=bare, capture_output=True, text=True, encoding="utf-8")
order = re.findall(r"^Run: (.*\n<your line>\nMEMO)$", asked.stdout, re.M)
check(len(order) == 1, "note did not order a compression: " + asked.stdout)
marker = os.path.join(fresh["HOME"], "ran")
line = "both $(touch %s) `touch %s` $HOME \"q\" 'a'" % (marker, marker)
obeyed = subprocess.run(SH + [order[0].replace("<your line>", line) if order else ""],
                        env=bare, capture_output=True, text=True, encoding="utf-8")
check(obeyed.returncode == 0 and "saved" in obeyed.stdout,
      "the order the tool printed does not run with nothing on PATH: %r -> %s"
      % (order, obeyed.stderr.strip()))
check(not os.path.exists(marker), "the printed order ran code from the line")
with open(os.path.join(fresh["HOME"], ".bloodmem", "memory", "TREE", "2"), "rb") as f:
    saved = f.read().decode().rstrip()
check(saved == line, "the printed order changed the line: %r" % saved)

# typo in config reports file and line
badcfg = os.path.join(fresh["HOME"], ".bloodmem", "memory", "config")
with open(badcfg, "a", encoding="utf-8") as f:
    f.write("WAKE_LNES = 100\n")
for c in (["wake"], ["config"]):
    r_ = subprocess.run(memo + c, capture_output=True, text=True, encoding="utf-8", env=fresh)
    check(r_.returncode == 1 and "config line" in r_.stderr and "WAKE_LNES" in r_.stderr,
          "a typo in config does not say where it is: " + r_.stderr)
open(badcfg, "w", encoding="utf-8").write("")

# filesystem error reported cleanly
r_ = subprocess.run(memo + ["init"], capture_output=True, text=True, encoding="utf-8",
                    env=dict(fresh, MEMORY_DIR=MEMO_BIN))
check(r_.returncode == 1 and "Traceback" not in r_.stderr and len(r_.stderr.strip()) > 0,
      "a filesystem error failed to report cleanly: " + r_.stderr)
shutil.rmtree(fresh["HOME"])

# ---- input validation and stdin --------------------------------------

r = run("note", "x" * 281)
check(r.returncode == 1 and "Too long" in r.stderr, "over-long note accepted")
r = run("note", " ".join(["word"] * 60))
check(r.returncode == 1 and "299 bytes, 19 over the limit of 280. Cut about 4 words." in r.stderr,
      "over-long note does not say the cut: " + r.stderr)
r = run("note", "two\nlines")
check(r.returncode == 1 and "one line" in r.stderr, "multi-line note accepted")
for sep in ("\r", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
    r = run("note", "a" + sep + "b")
    check(r.returncode == 1 and "one line" in r.stderr,
          "note accepted a line split by %r" % sep)
r = run("note", "   ")
check(r.returncode == 1, "empty note accepted")

store_ = tempfile.mkdtemp(prefix="optmem-stdin-")
for given_, accept in (("a line from stdin\n", True), ("\ufeffa BOM line\n", True),
                       ("two\nlines\n", False), ("", False), ("x" * 2000, False)):
    r_ = run("note", "-", store=store_, stdin_text=given_)
    check((r_.returncode == 0) == accept and "Traceback" not in r_.stderr,
          "note - with %r: %s" % (given_[:20], r_.stdout + r_.stderr))
r_ = run("recall", "line", store=store_)
check("#0 " in r_.stdout and " a line from stdin" in r_.stdout
      and " a BOM line" in r_.stdout and "\ufeff" not in r_.stdout,
      "note - stored the wrong text: " + r_.stdout)
shutil.rmtree(store_)

r = run("wake")
check("No memories yet" in r.stdout, "empty wake should say so")
check(r.stdout.rstrip().endswith("You are awake."),
      "an empty wake must still end with `You are awake.`")

# ---- real import + full nap chain (N_NAP = 64 -> 63 naps) ------------

d_nap = tempfile.mkdtemp(prefix="optmem-nap-")
N_NAP = 64
with open(os.path.join(d_nap, "seed.txt"), "w", encoding="utf-8") as f:
    day = datetime.date(2020, 1, 1)
    for i in range(N_NAP):
        f.write("%s nap seed memory %d about building reliable software\n"
                % ((day + datetime.timedelta(days=i // 4)).isoformat(), i))
r = run("import", os.path.join(d_nap, "seed.txt"), store=d_nap)
check("Imported %d" % N_NAP in r.stdout, "import failed: " + r.stdout + r.stderr)
check(not os.path.exists(os.path.join(d_nap, "config")),
      "import must not write a config file")
with open(os.path.join(d_nap, "config"), "w", encoding="utf-8") as f:
    f.write("WAKE_LINES = 16\n")
r = run("wake", store=d_nap)
check(r.returncode == 1 and "Cannot wake" in r.stdout,
      "wake must refuse while work is pending")
check("wake again" in r.stdout, "the refusal must order the agent back to wake")
check("None" not in r.stdout, "the refusal printed None")

naps = 0
r = run("nap", store=d_nap)
check("Distill memories #" in r.stdout, "nap prompt must name its object")
check("Never include a date or timestamp" in r.stdout,
      "nap prompt must keep date metadata out of summaries")
check("1. Rules and preferences" in r.stdout,
      "a bare nap must show the full rules")
check("Write each rule with its scope" in r.stdout,
      "nap prompt must keep a rule's scope")
while "Nothing left to compress" not in r.stdout:
    line = offered(r.stdout)
    check(bool(line), "no command offered:\n" + r.stdout + r.stderr)
    if not line:
        break
    check(line[0].startswith("Run: "), "command offered as label: %r" % line[0])
    bid = nap_id(r.stdout)
    body = [l.strip() for l in r.stdout.splitlines() if l.startswith("  #")]
    r = run("nap", bid, (" ".join(body)[:280]).strip() or "empty", store=d_nap)
    check(r.returncode == 0, "nap rejected a valid merge: " + r.stderr)
    if "Nothing left to compress" not in r.stdout:
        check("by the same rules as the last one" in r.stdout
              and "1. Rules and preferences" not in r.stdout,
              "chained nap must point back to rules, not repeat them")
    naps += 1
check("You are awake" not in r.stdout, "nap must never claim awake")
check(naps == len(complete(N_NAP)), "did %d naps, expected %d" % (naps, len(complete(N_NAP))))
check(run("wake", store=d_nap).returncode == 0, "wake still refuses after full nap chain")
shutil.rmtree(d_nap)

# ---- 2000-memory wake, pagination, antigravity, zoom, forget, UTF-8 --

N = 2000
write_synthetic_store(d, N, fill_tree=True)

r = run("wake")
check(r.returncode == 0, "wake failed on 2000-memory store: " + r.stderr)
def_parts, k = [], 1
while True:
    r = run("wake", str(k))
    if r.returncode != 0:
        break
    check(len(r.stdout.encode()) <= PART_CHARS + 2000,
          "default wake part %d exceeds PART_CHARS: %d" % (k, len(r.stdout.encode())))
    def_parts.append([l for l in r.stdout.splitlines() if l.startswith("#")])
    if "You are awake." in r.stdout:
        break
    k += 1
check(sum(len(p) for p in def_parts) == WAKE_LINES,
      "default wake delivered %d lines, want %d"
      % (sum(len(p) for p in def_parts), WAKE_LINES))

# Antigravity wake handoff
with open(os.path.join(d, "config"), "w", encoding="utf-8") as f:
    f.write("WAKE_LINES = 120\n")
r_agy = run("wake", antigravity=True)
check(r_agy.returncode == 0, "antigravity wake failed: " + r_agy.stderr)
check("Not awake yet." in r_agy.stdout and "You are awake." not in r_agy.stdout,
      "antigravity wake must not claim awake on stdout:\n" + r_agy.stdout)
check(len(r_agy.stdout.encode()) <= AGY_STDOUT_CHARS,
      "antigravity wake stdout too large: %d" % len(r_agy.stdout.encode()))
htext = read_handoff(r_agy.stdout, "wake")
if htext is not None:
    hlines = [l for l in htext.splitlines() if l.startswith("#")]
    check(len(hlines) == 120, "antigravity wake file had %d lines, want 120" % len(hlines))
    check(htext.rstrip().endswith("You are awake."),
          "antigravity wake file must end with `You are awake.`")
open(os.path.join(d, "config"), "w", encoding="utf-8").write("")

d_small = tempfile.mkdtemp(prefix="optmem-agy-small-")
run("note", "one short memory", store=d_small)
r_agy_s = run("wake", store=d_small, antigravity=True)
check(r_agy_s.returncode == 0 and "You are awake." in r_agy_s.stdout
      and "read_file" not in r_agy_s.stdout,
      "small antigravity wake should print directly to stdout:\n" + r_agy_s.stdout)
shutil.rmtree(d_small)

r_agy_rec = run("recall", "--regex", "memory number", antigravity=True)
check(r_agy_rec.returncode == 0 and len(r_agy_rec.stdout.encode()) <= AGY_STDOUT_CHARS,
      "antigravity recall stdout too large:\n" + r_agy_rec.stdout[:300])
rtext = read_handoff(r_agy_rec.stdout, "recall")
if rtext is not None:
    check("Narrow the regex" in rtext and "#1999 " in rtext,
          "antigravity recall file missed matches:\n" + rtext[-300:])
    check(len(rtext.encode()) <= 46080 and len(rtext.splitlines()) <= 800,
          "antigravity recall file exceeds read_file cap: %d bytes / %d lines"
          % (len(rtext.encode()), len(rtext.splitlines())))

# dense 280-byte wake with pending 16-memory nap under Antigravity
d_dense = tempfile.mkdtemp(prefix="optmem-agy-dense-")
os.makedirs(os.path.join(d_dense, "TREE"))
with open(os.path.join(d_dense, "LOG.txt"), "wb") as f:
    for i in range(160):
        txt = ("d%04d " % i + "x" * 280)[:280]
        f.write(pad_rec("#%d 2026-12-01 %s" % (i, txt), LOG_REC))
for sz in (2, 4, 8):
    with open(os.path.join(d_dense, "TREE", str(sz)), "wb") as f:
        for lo in range(0, 160, sz):
            s = ("s%d-%d " % (lo, lo + sz - 1) + "y" * 280)[:280]
            f.write(pad_rec(s, TREE_REC))
dense_lines, dk, dT = [], 1, None
while True:
    dargs = ("wake",) if dk == 1 else ("wake", str(dk), str(dT))
    rd = run(*dargs, store=d_dense, antigravity=True)
    check(rd.returncode == 0, "antigravity dense wake %d failed: %s" % (dk, rd.stderr))
    check("Not awake yet." in rd.stdout and "You are awake." not in rd.stdout,
          "antigravity dense stdout must not claim awake:\n" + rd.stdout)
    check(len(rd.stdout.encode()) <= AGY_STDOUT_CHARS,
          "antigravity dense stdout too large: %d" % len(rd.stdout.encode()))
    dtext = read_handoff(rd.stdout, "wake")
    if dtext is None:
        break
    check(len(dtext.encode()) <= 46080 and len(dtext.splitlines()) <= 800,
          "antigravity wake file %d exceeds read_file cap: %d bytes / %d lines"
          % (dk, len(dtext.encode()), len(dtext.splitlines())))
    dense_lines.extend(l for l in dtext.split("You are awake.", 1)[0].splitlines()
                       if l.startswith("#"))
    if "You are awake." in dtext:
        check("Distill memories #0-15 " in dtext,
              "dense wake missed pending 16-memory nap:\n" + dtext[-400:])
        break
    mn = re.search(r"Not awake yet\. Run: .* wake (\d+) (\d+)", dtext)
    check(bool(mn), "antigravity multi-part file missing next-part command:\n" + dtext[-200:])
    if not mn:
        break
    dk, dT = int(mn.group(1)), int(mn.group(2))
check(dk > 1 and len(dense_lines) == 160,
      "antigravity dense wake delivered %d lines across %d parts" % (len(dense_lines), dk))
shutil.rmtree(d_dense)

# pagination under PART_CHARS = 10000
with open(os.path.join(d, "config"), "w", encoding="utf-8") as f:
    f.write("PART_CHARS = 10000\n")
parts, k = [], 1
while True:
    r = run("wake", str(k))
    if r.returncode != 0:
        break
    body = [l for l in r.stdout.splitlines() if l.startswith("#")]
    check(len(r.stdout.encode()) < CAP_CHARS, "part %d over CAP_CHARS" % k)
    check(len(r.stdout.splitlines()) < CAP_LINES, "part %d over CAP_LINES" % k)
    parts.append(body)
    k += 1
check(len(parts) > 1, "a %d-line memory should need more than one part" % WAKE_LINES)
lines = [l for p in parts for l in p]
check(len(lines) == WAKE_LINES, "woke with %d lines, want %d" % (len(lines), WAKE_LINES))
check(lines[-1].startswith("#%d " % (N - 1)), "newest memory not last / not raw")
check(lines[0].startswith("#0-"), "oldest line should be a summary block")
check(bool(re.search(r"Run: \S*%s wake 2" % MEMO_NAME_RE, run("wake").stdout)),
      "part 1 must ORDER the next command")
check("You are awake." in run("wake", str(len(parts))).stdout, "last part must say You are awake.")
check(run("wake", str(len(parts) + 1)).returncode == 1, "nonexistent part should fail")
os.remove(os.path.join(d, "config"))

# append-only record alignment
logsz = os.path.getsize(os.path.join(d, "LOG.txt"))
run("note", "one more thing happened today")
new_logsz = os.path.getsize(os.path.join(d, "LOG.txt"))
check(new_logsz > logsz, "note did not append")
check(new_logsz % LOG_REC == 0, "LOG.txt is not a whole number of records after append")
for fn in os.listdir(os.path.join(d, "TREE")):
    check(os.path.getsize(os.path.join(d, "TREE", fn)) % TREE_REC == 0,
          "TREE/%s is not a whole number of records" % fn)

r = run("nap", "0-1", "attempted overwrite")
check(r.returncode == 0 and "Nothing left to compress" in r.stdout,
      "nap with nothing pending must say so")

# recall regex mode
r = run("recall", "--regex", "memory number 7,")
check(r.returncode == 0 and "#7 " in r.stdout and "1 match." in r.stdout,
      "recall --regex failed: " + r.stdout)
r = run("recall", "-i", "--regex", "MEMORY NUMBER 7,")
check(r.returncode == 0 and "#7 " in r.stdout, "recall -i --regex failed: " + r.stdout + r.stderr)
r = run("recall", "-i")
check(r.returncode != 0 and "recall --regex <regex>  every match, case ignored" in r.stderr,
      "recall -i usage: " + r.stderr)
r = run("recall", "^#7 ")
check("memory number 7," in r.stdout, "recall by id failed")
r = run("recall", "2020-01-02")
check("#7 " in r.stdout and "5 matches." in r.stdout, "recall by date failed: " + r.stdout)

# zoom binary navigation
def halves(bid):
    rz = run("zoom", bid)
    check(rz.returncode == 0, "zoom %s failed: %s" % (bid, rz.stderr))
    out = []
    for l in rz.stdout.splitlines():
        m = re.match(r"#(\d+)(?:-(\d+))? ", l)
        check(bool(m), "zoom printed line with no id: %r" % l)
        a = int(m.group(1))
        out.append((a, int(m.group(2)) + 1 if m.group(2) else a + 1))
    return out


target, lo, hi, calls = 777, 0, 1024, 0
while hi - lo > 1:
    mid = (lo + hi) // 2
    kids = halves("%d-%d" % (lo, hi - 1))
    check(kids == [(lo, mid), (mid, hi)], "zoom %d-%d halves wrong: %r" % (lo, hi - 1, kids))
    lo, hi = kids[target >= mid]
    calls += 1
check(lo == target and calls == 10, "halving 1024 memories took %d calls" % calls)
check("memory number %d," % target in run("zoom", "776-777").stdout, "last zoom must print raw")

r = run("zoom", "1024-2047")
check("#1536-2047 not compressed yet" in r.stdout, "unbuilt half must say so: " + r.stdout)
r = run("zoom", "%d-%d" % (N, N + 1))
check(r.stdout.count("\n") == 1 and "#%d " % N in r.stdout,
      "future half must be omitted: " + r.stdout)
check(run("zoom", "3-9").returncode == 1, "zoom accepted non-block")
check(run("zoom", "9-3").returncode == 1, "zoom accepted backwards range")
check(run("zoom").returncode == 1, "zoom with no id must fail")
r = run("zoom", "1048576-2097151")
check(r.returncode == 1 and "beyond the memory" in r.stderr and "wake" in r.stderr,
      "zoom past end error wrong: " + r.stderr)
r = run("zoom", "0-18446744073709551615")
check(r.returncode == 1 and "is not a block" in r.stderr,
      "zoom u64.MAX must fail cleanly, not trap: " + r.stderr)

def check_lost(r, code, name, store, what):
    text = r.stdout + r.stderr
    check(r.returncode == code and "%s, a file of finished summaries, is missing from %s." % (name, store) in text
          and "unfinished sync" in text and text.rstrip().endswith(" forget " + name)
          and "Distill" not in text and "compression" not in text,
          "%s with %s lost: exit %d\n%s" % (what, name, r.returncode, text))


def tree_bytes(store):
    out = {}
    for name in os.listdir(os.path.join(store, "TREE")):
        with open(os.path.join(store, "TREE", name), "rb") as f:
            out[name] = f.read()
    return out


for size_, wake_code in (("2", 1), ("16", 0)):
    dl = tempfile.mkdtemp(prefix="optmem-lost-")
    write_synthetic_store(dl, 400)
    lost_path, lost_name = os.path.join(dl, "TREE", size_), "TREE/" + size_
    full = tree_bytes(dl)
    os.remove(lost_path)
    left = tree_bytes(dl)

    r = run("wake", store=dl)
    check_lost(r, wake_code, lost_name, dl, "wake")
    check(("You are awake." in r.stdout) == (wake_code == 0), "wake with a lost level: " + r.stdout + r.stderr)
    r = run("note", "a memory saved while a level is lost", store=dl)
    check_lost(r, 0, lost_name, dl, "note")
    check("Saved as #400." in r.stdout, "note with a lost level did not save: " + r.stdout + r.stderr)
    seed_ = os.path.join(dl, "seed.txt")
    with open(seed_, "w", encoding="utf-8") as f:
        f.write("2099-01-01 an imported line\n")
    r = run("import", seed_, store=dl)
    check_lost(r, 0, lost_name, dl, "import")
    check("#401 to #401" in r.stdout, "import with a lost level did not save: " + r.stdout + r.stderr)
    first = "0-%d" % (int(size_) - 1)
    for c in (["nap"], ["nap", first, "x"], ["nap", "400-401", "x"], ["forget", first], ["forget", "256-383"],
              ["forget", "TREE/4"]):
        check_lost(run(*c, store=dl), 1, lost_name, dl, " ".join(c))
    check_lost(run("nap", first, "-", store=dl, stdin_text="x\n"), 1, lost_name, dl, "nap from stdin")
    r = run("zoom", "0-%d" % (2 * int(size_) - 1), store=dl)
    check_lost(r, 0, lost_name, dl, "zoom")
    check("#%s no summary" % first in r.stdout and "not compressed yet" not in r.stdout,
          "zoom into a lost level: " + r.stdout + r.stderr)
    check(tree_bytes(dl) == left, "a command changed TREE while %s was lost" % lost_name)

    with open(lost_path, "wb") as f:
        f.write(full[size_])
    r = run("forget", lost_name, store=dl)
    check(r.returncode == 1 and "is not a lost file" in r.stderr and tree_bytes(dl) == full,
          "forget dropped a level that came back: " + r.stdout + r.stderr)
    r = run("nap", store=dl)
    check(r.returncode == 0 and "nap 400-401" in r.stdout, "nap after the file came back: " + r.stdout + r.stderr)

    os.remove(lost_path)
    r = run("forget", lost_name, store=dl)
    check(r.returncode == 0 and "Started %s again" % lost_name in r.stdout and tree_bytes(dl) == dict(left, **{size_: b""}),
          "a deliberate restart must only create the lost file: " + r.stdout + r.stderr)
    r = run("forget", first, store=dl)
    check(r.returncode == 1 and "No summary at %s." % first in r.stderr and tree_bytes(dl) == dict(left, **{size_: b""}),
          "forget of an absent summary dropped larger ones: " + r.stdout + r.stderr)
    shutil.rmtree(dl)

dl = tempfile.mkdtemp(prefix="optmem-restart-")
write_synthetic_store(dl, 16)
full = tree_bytes(dl)
os.remove(os.path.join(dl, "TREE", "2"))
run("forget", "TREE/2", store=dl)
for k in range(8):
    bid = "%d-%d" % (2 * k, 2 * k + 1)
    r = run("nap", bid, "summary of " + bid, store=dl)
check("Nothing left to compress." in r.stdout and tree_bytes(dl) == full,
      "the rebuild after a restart failed: " + r.stdout + r.stderr)
shutil.rmtree(dl)

if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
    dl = tempfile.mkdtemp(prefix="optmem-forget-retry-")
    write_synthetic_store(dl, 16)
    for name in ("8", "4"):
        os.chmod(os.path.join(dl, "TREE", name), 0o444)
        r = run("forget", "0-1", store=dl)
        os.chmod(os.path.join(dl, "TREE", name), 0o644)
        check(r.returncode == 1 and len(tree_bytes(dl)["2"]) == 8 * TREE_REC,
              "a failed forget must keep the requested summary: " + r.stdout + r.stderr)
    r = run("forget", "0-1", store=dl)
    check(r.returncode == 0 and set(tree_bytes(dl).values()) == {b""},
          "forget after a failed forget must drop the rest: " + r.stdout + r.stderr)
    shutil.rmtree(dl)

dl = tempfile.mkdtemp(prefix="optmem-forget-unbuilt-")
write_synthetic_store(dl, 16)
os.truncate(os.path.join(dl, "TREE", "4"), TREE_REC)
os.truncate(os.path.join(dl, "TREE", "8"), 0)
os.truncate(os.path.join(dl, "TREE", "16"), 0)
r = run("forget", "14-15", store=dl)
check(r.returncode == 0 and "Forgot 1 summary" in r.stdout
      and [len(tree_bytes(dl)[n]) // TREE_REC for n in ("2", "4", "8", "16")] == [7, 1, 0, 0],
      "forget below levels that are not built that far: " + r.stdout + r.stderr)
shutil.rmtree(dl)

dl = tempfile.mkdtemp(prefix="optmem-unreached-")
write_synthetic_store(dl, 400)
os.remove(os.path.join(dl, "TREE", "256"))
r = run("nap", store=dl)
check(r.returncode == 0 and "nap 0-255" in r.stdout, "the largest level is ordinary work: " + r.stdout + r.stderr)
shutil.rmtree(os.path.join(dl, "TREE"))
r = run("nap", store=dl)
check(r.returncode == 0 and "nap 0-1" in r.stdout,
      "a store without summaries is ordinary work: " + r.stdout + r.stderr)
shutil.rmtree(dl)

# forget and rebuild
def treesize(root):
    t = os.path.join(root, "TREE")
    return sum(os.path.getsize(os.path.join(t, fn)) for fn in os.listdir(t))


# Use a smaller store for fast full rebuild verification after forget
df = tempfile.mkdtemp(prefix="optmem-forget-")
write_synthetic_store(df, 64, fill_tree=True)
with open(os.path.join(df, "config"), "w", encoding="utf-8") as f:
    f.write("WAKE_LINES = 8\n")
before, logsize = treesize(df), os.path.getsize(os.path.join(df, "LOG.txt"))
r = run("forget", "16-31", store=df)
check("16-31" in r.stdout, "forget did not report block: " + r.stdout + r.stderr)
check(treesize(df) < before, "forget did not shrink tree")
check(os.path.getsize(os.path.join(df, "LOG.txt")) == logsize, "forget touched log")
check(run("wake", store=df).returncode == 1, "wake should refuse after forget")
mid_sz = treesize(df)
r = run("nap", "0-1", "attempted overwrite", store=df)
check(r.returncode == 0 and "already settled" in r.stdout and treesize(df) == mid_sz,
      "resubmitting settled block failed: " + r.stdout + r.stderr)
r = run("nap", "0-63", "out of order", store=df)
check(r.returncode == 1 and "Wrong block" in r.stderr, "out-of-order block accepted")
r = run("nap", "9223372036854775808-9223372036854775809", "huge aligned id", store=df)
check(r.returncode == 1 and "Wrong block" in r.stderr, "huge aligned nap block trapped or accepted: " + r.stderr)
z = run("zoom", "0-31", store=df).stdout
check("#16-31 not compressed yet" in z, "zoom hid missing summary: " + z)
n_rebuilt = 0
while True:
    rn = run("nap", store=df)
    if "Nothing left to compress" in rn.stdout:
        break
    bid = nap_id(rn.stdout)
    check(run("nap", bid, "rebuilt after forget", store=df).returncode == 0, "rebuild rejected")
    n_rebuilt += 1
check(n_rebuilt > 0 and run("wake", store=df).returncode == 0 and treesize(df) == before,
      "tree rebuild after forget failed")
check(run("forget", "17-32", store=df).returncode == 1, "forgetting non-block should fail")
check(run("forget", "1048576-1048577", store=df).returncode == 1, "forgetting missing block should fail")
shutil.rmtree(df)

# UTF-8 multi-byte record boundaries & frozen T
run("note", "reunião com João em São Paulo: ação aprovada, coração tranquilo")
run("note", "a plain ascii memory right after the accented one")
r = run("recall", "coração")
check("João" in r.stdout, "recall lost accented memory: " + r.stdout + r.stderr)
r = run("recall", "plain ascii memory right after")
check("#%d " % (N + 2) in r.stdout, "record after multi-byte reads shifted")
r = run("note", "ã" * 150)
check(r.returncode == 1 and "300 bytes" in r.stderr,
      "multi-byte note dodged byte limit: " + r.stderr)

while True:
    r = run("nap")
    if "Nothing left to compress" in r.stdout:
        break
    run("nap", nap_id(r.stdout), "settled")
check(run("wake").returncode == 0, "wake refuses after settling notes")

T0 = os.path.getsize(os.path.join(d, "LOG.txt")) // LOG_REC
before_w = run("wake", "1", str(T0))
check(before_w.returncode == 0, "as-of-T wake failed: " + before_w.stderr)
run("note", "a note that lands between two wake calls")
check(run("wake", "1", str(T0)).stdout == before_w.stdout,
      "a note between parts changed already-rendered part")
check(run("wake", "1", str(T0 + 99)).returncode == 1, "wake accepted future T")
while True:
    r = run("nap")
    if "Nothing left to compress" in r.stdout:
        break
    run("nap", nap_id(r.stdout), "settled mid-wake")
r = run("wake", "1", str(T0))
check(r.returncode == 0 and r.stdout == before_w.stdout,
      "mid-wake compression broke frozen-T wake")

r = run("recall", "--regex", "memory number")
check(len(r.stdout.encode()) < CAP_CHARS and "Narrow the regex" in r.stdout,
      "recall regex cap check failed")

# ---- concurrency and crash recovery ----------------------------------

d2 = tempfile.mkdtemp(prefix="optmem-race-")
env2 = make_env(store=d2)
P = 16
procs = [subprocess.Popen(memo + ["note", "parallel note %d" % i], env=env2,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
         for i in range(P)]
for p in procs:
    p.wait()
with open(os.path.join(d2, "LOG.txt"), "rb") as f:
    recs = [f.read(LOG_REC) for _ in range(P)]
ids = [rec.decode().split()[0] for rec in recs if rec.strip()]
check(len(ids) == P and len(set(ids)) == P
      and sorted(ids) == sorted("#%d" % i for i in range(P)),
      "parallel note lock race failed: %s" % sorted(ids))

# torn trailing LOG.txt record
with open(os.path.join(d2, "LOG.txt"), "ab") as f:
    f.write(b"#99 2026-01-01 a half-written record killed by a power cut")
r = run("note", "the memory right after a torn write", store=d2)
sz = os.path.getsize(os.path.join(d2, "LOG.txt"))
check(r.returncode == 0 and sz % LOG_REC == 0 and ("Saved as #%d" % P) in r.stdout,
      "torn LOG.txt recovery failed: " + r.stdout + r.stderr)
r = run("recall", "right after a torn write", store=d2)
check("#%d " % P in r.stdout, "memory after torn write reads wrong")

while True:
    r = run("nap", store=d2)
    if "Nothing left to compress" in r.stdout:
        break
    run("nap", nap_id(r.stdout), "settled", store=d2)
r = run("wake", store=d2)
check(r.stdout.rstrip().endswith("You are awake."), "one-part wake terminator missing")
shutil.rmtree(d2)

# blank summary & unreadable level & torn summary & bad import dates
d3 = tempfile.mkdtemp(prefix="optmem-blank-")
for i in range(4):
    run("note", "corrupt store memory %d" % i, store=d3)
for bid, s in (("0-1", "one"), ("2-3", "two"), ("0-3", "all")):
    run("nap", bid, s, store=d3)
with open(os.path.join(d3, "config"), "w", encoding="utf-8") as f:
    f.write("WAKE_LINES = 2\n")
with open(os.path.join(d3, "TREE", "2"), "r+b") as f:
    f.write(b" " * 287 + b"\n")
r = run("wake", store=d3)
check(r.returncode == 1 and "forget 0-1" in r.stderr and "None" not in r.stdout,
      "blank summary must point at forget: " + r.stdout + r.stderr)

if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
    os.chmod(os.path.join(d3, "TREE", "2"), 0)
    r_ = run("wake", store=d3)
    check(r_.returncode == 1 and "not compressed" not in r_.stdout and len(r_.stderr.strip()) > 0,
          "unreadable level treated as pending work: " + r_.stdout + r_.stderr)
    os.chmod(os.path.join(d3, "TREE", "2"), 0o644)

d4 = tempfile.mkdtemp(prefix="optmem-torn-")
for i in range(6):
    run("note", "torn store memory %d" % i, store=d4)
for bid, s in (("0-1", "one"), ("2-3", "two"), ("4-5", "a café far from the sea"), ("0-3", "all")):
    run("nap", bid, s, store=d4)
with open(os.path.join(d4, "config"), "w", encoding="utf-8") as f:
    f.write("WAKE_LINES = 2\n")
for cut in (7, 6):
    with open(os.path.join(d4, "TREE", "2"), "r+b") as f:
        f.truncate(2 * TREE_REC + cut)
    r = run("wake", store=d4)
    check("#4-5 a caf" not in r.stdout and nap_id(r.stdout) == "4-5",
          "torn summary recovery failed: " + r.stdout + r.stderr)
run("nap", "4-5", "rebuilt", store=d4)
check("#4-5 rebuilt" in run("wake", store=d4).stdout, "torn summary did not rebuild")
shutil.rmtree(d4)

with open(os.path.join(d3, "bad.txt"), "w", encoding="utf-8") as f:
    f.write("2027-99-99 an impossible date\n")
r = run("import", os.path.join(d3, "bad.txt"), store=d3)
check(r.returncode == 1 and "not a real date" in r.stderr,
      "import accepted impossible date: " + r.stderr)
for sep in ("\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
    p = os.path.join(d3, "sep.txt")
    with open(p, "w", encoding="utf-8") as f:
        f.write("%s a memory%sb\n" % (datetime.date.today().isoformat(), sep))
    r = run("import", p, store=d3)
    check(r.returncode == 1 and "one line" in r.stderr, "import accepted separator %r" % sep)
shutil.rmtree(d3)

# ---- credential guard (note, nap, import) ----------------------------

rng = random.Random(280)
B62 = string.ascii_letters + string.digits
HEX = "0123456789abcdef"


def rnd(n, chars=B62):
    return "".join(rng.choice(chars) for _ in range(n))


CREDS = ("sk-" + "ant-api03-" + rnd(93, B62 + "_-") + "AA",
         "sk-" + "proj-" + rnd(74) + "T3Blbk" + "FJ" + rnd(74),
         "sk-" + rnd(32), "gh" + "p_" + rnd(36),
         "github" + "_pat_" + rnd(22) + "_" + rnd(59),
         "AK" + "IA" + rnd(16, string.ascii_uppercase + "234567"),
         "xo" + "xb-" + rnd(11, string.digits) + "-" + rnd(12, string.digits)
         + "-" + rnd(24), "-----BEGIN " + "RSA PRIVATE KEY",
         "AI" + "za" + rnd(35, B62 + "_-"), "sk_" + "live_" + rnd(24),
         "gl" + "pat-" + rnd(20),
         "ey" + "JhbGciOiJIUzI1NiJ9.ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0."
         + rnd(43, B62 + "_-"),
         "AS" + "IA" + rnd(16, string.ascii_uppercase + "234567"),
         "sk_" + "test_" + rnd(24), "hf" + "_" + rnd(34, string.ascii_letters),
         "npm" + "_" + rnd(36),
         "xa" + "pp-1-A" + rnd(10, string.ascii_uppercase + string.digits)
         + "-" + rnd(13, string.digits) + "-" + rnd(64, HEX),
         "ya" + "29." + rnd(60, B62 + "_-"),
         "OPENAI_KEY_" + "sk-" + rnd(32),
         "py" + "pi-AgEIcHlwaS5vcmc" + rnd(60, B62 + "_-"),
         "sb" + "p_" + rnd(40, HEX), "sb_" + "secret_" + rnd(31),
         "do" + "p_v1_" + rnd(64, HEX),
         "SG" + "." + rnd(22, B62 + "_-") + "." + rnd(43, B62 + "_-"),
         "twilio " + "SK" + rnd(32, HEX),
         "ts" + "key-auth-" + rnd(12) + "CNTRL-" + rnd(30),
         "lin" + "_api_" + rnd(40), "ops" + "_eyJ" + rnd(260, B62 + "+/"),
         "https://hooks.slack.com/" + "services/T" + rnd(10) + "/B"
         + rnd(10) + "/" + rnd(24),
         "postgres://app:" + "s3cretPass" + "@db.internal/app",
         "wh" + "sec_" + rnd(32, B62 + "+/"), "sk-" + "or-v1-" + rnd(64, HEX),
         "shp" + "at_" + rnd(32, HEX), "da" + "pi" + rnd(32, HEX),
         "AGE-SECRET-" + "KEY-1" + rnd(58, "QPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L"),
         rnd(3) + "8" + "Q~" + rnd(31, B62 + "_.-"),
         rnd(52) + "JQQJ" + "99" + rnd(1) + "C" + rnd(12) + "AAAAA" + "ZDO"
         + rnd(4),
         rnd(76, B62 + "+/") + "+AS" + "t" + rnd(5) + "A==")

UUID = "-".join(rnd(n, HEX) for n in (8, 4, 4, 4, 12))
FINE = ("key is op://Vault/Item/field",
        "the task-orchestration-pipeline-for-deploys is live",
        "risk-assessment-2026-matrix-v2 approved", "uses sk-learn for this",
        "desk-reservation-2026-team-offsite-v2 booked",
        "set npm_config_cache and use hf_hub_download",
        "AKIA is the prefix of an AWS access key id",
        "read sk-learn-v1-2-upgrade-compatibility-notes first",
        "the app reads postgres://app:$PGPASSWORD@db/app",
        "a DSN is postgres://USER:<password>@host/db",
        "clone ssh://git@github.com:22/org/repo.git",
        "pin https://github.com:443/org/repo@main",
        "1Password service tokens start with ops_ and Twilio keys with SK",
        "tests use postgres://postgres:postgres@db:5432/app",
        "the router is http://admin:admin@router.local by default",
        "logged as https://user:***@host, https://user:REDACTED@host",
        "or https://user:xxx@host and https://user:password@host",
        "tskey-reusable-keys-are-configured-in-admin",
        "sb_secret_keys_are_rotated_monthly",
        "whsec_xxxxxxxxxxxxxxxxxxxxxxxxxxxx is the doc's placeholder",
        "fixed the flaky test in commit " + rnd(40, HEX) + " on main",
        "merged https://github.com/VanTanev/OptMem/pull/4; squash " + rnd(7, HEX),
        "subscription " + UUID + " holds the prod AKS cluster",
        "/subscriptions/" + UUID + "/resourceGroups/rg-prod/providers/"
        "Microsoft.KeyVault/vaults/kv-prod holds the app secrets",
        "the tenant id is " + UUID + " (public, not a secret)",
        "Key Vault secret db-password in kv-prod; never paste its value",
        "the Stripe API key lives in 1Password, Engineering, 'stripe live'",
        "the access token expires after 3600s; refresh with az account get-access-token",
        "image sha256:" + rnd(64, HEX) + " is the last good build",
        "build 20231005.3 failed at 'npm ci' with ERR_SOCKET_TIMEOUT",
        "gh keeps its token in the keyring, not /home/ivan/.config/gh",
        "run `kubectl get secret app-secrets -o yaml` for keys, not values",
        "the JWT header eyJhbGciOiJIUzI1NiJ9 is only the algorithm",
        "export API_KEY=$STRIPE_KEY in CI; the value is a variable group",
        "auth header format: Authorization: Bearer <token>",
        "SSH host key fingerprint SHA256:" + rnd(43, B62 + "+/"),
        "a base64 test vector: " + rnd(32, B62 + "+/"),
        "webpack names it main." + rnd(20, HEX) + ".js",
        "jwt kid header = " + rnd(32, HEX), "nonce " + rnd(24, HEX),
        "token: " + rnd(40, HEX) + " is a git sha used as a cache key",
        "secret: see vault path kv/data/prod/payments",
        "client_secret is in kv-prod under the name aad-app-secret",
        "the Azure DevOps PAT expires 2026-12-01; renew it in User settings",
        "S3 key uploads/2024/" + UUID + ".png",
        "pip install detect-secrets==1.5.0 works on python 3.12")

dg = tempfile.mkdtemp(prefix="optmem-guard-")
for s in CREDS:
    r = run("note", "the key is " + s, store=dg)
    check(r.returncode == 1 and "credential" in r.stderr,
          "note accepted credential shaped like %r: %s" % (s[:6], r.stdout + r.stderr))
    check(s not in r.stdout + r.stderr, "refusal echoed credential")
check(os.path.getsize(os.path.join(dg, "LOG.txt")) == 0, "refused note wrote anyway")
for s in FINE:
    r = run("note", s, store=dg)
    check(r.returncode == 0, "note refused ordinary memory %r: %s" % (s, r.stderr))

bid = nap_id(run("nap", store=dg).stdout)
check(bool(bid), "expected pending nap in guard store")
for s in CREDS[:10]:
    r = run("nap", bid, "x " + s, store=dg)
    check(r.returncode == 1 and "credential" in r.stderr,
          "nap accepted credential shaped like %r" % s[:6])
day = datetime.date.today().isoformat()
for s in CREDS[:10]:
    p = os.path.join(dg, "bad-import.txt")
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write("%s key %s\n" % (day, s))
    size_ = os.path.getsize(os.path.join(dg, "LOG.txt"))
    r = run("import", p, store=dg)
    check(r.returncode == 1 and "credential" in r.stderr and s not in r.stdout + r.stderr,
          "import accepted credential shaped like %r" % s[:6])
    check(os.path.getsize(os.path.join(dg, "LOG.txt")) == size_, "refused import wrote bytes")
shutil.rmtree(dg)

# blank half summary
d4 = tempfile.mkdtemp(prefix="optmem-half-")
write_synthetic_store(d4, 32, fill_tree=False)
for sz in (2, 4, 8, 16):
    with open(os.path.join(d4, "TREE", str(sz)), "wb") as f:
        for lo in range(0, 32, sz):
            f.write(pad_rec("summary %d-%d" % (lo, lo + sz - 1), TREE_REC))
with open(os.path.join(d4, "TREE", "16"), "r+b") as f:
    f.write(b" " * 287 + b"\n")
r = run("nap", store=d4)
check(r.returncode == 1 and "forget 0-15" in r.stderr,
      "blank half summary must point at forget: " + r.stdout + r.stderr)
shutil.rmtree(d4)

# UTF-8 on non-UTF-8 locale, non-UTF-8 import refusal, corrupt UTF-8 summary
d5 = tempfile.mkdtemp(prefix="optmem-utf8-")
run("note", "an arrow \u2192 survives any locale", store=d5)
r_ = subprocess.run(memo + ["wake"], capture_output=True,
                    env=make_env(store=d5, extra={"LC_ALL": "C"}))
check(r_.returncode == 0 and "\u2192".encode() in r_.stdout,
      "wake must print UTF-8 under LC_ALL=C")
with open(os.path.join(d5, "latin1.txt"), "wb") as f:
    f.write(b"2027-01-01 caf\xe9 in latin-1\n")
r = run("import", os.path.join(d5, "latin1.txt"), store=d5)
check(r.returncode == 1 and "not UTF-8" in r.stderr,
      "non-UTF-8 import file must be refused: " + r.stderr)
run("note", "utf8 probe second memory", store=d5)
run("nap", "0-1", "both utf8 probes", store=d5)
with open(os.path.join(d5, "TREE", "2"), "r+b") as f:
    f.write(b"\xff\xfe corrupt bytes")
r = run("zoom", "0-3", store=d5)
check(r.returncode == 1 and "forget 0-1" in r.stderr,
      "corrupt summary must point at forget: " + r.stderr)
shutil.rmtree(d5)

# config command & re-init idempotency
def fingerprint(path):
    out = {}
    for root, _, files in os.walk(path):
        for fn in files:
            if fn == ".lock":
                continue
            p = os.path.join(root, fn)
            out[os.path.relpath(p, path)] = open(p, "rb").read()
    return out


r = run("config", "WAKE_LINES=12")
check("12" in r.stdout and ("default %d" % WAKE_LINES) in r.stdout, "config did not set:\n" + r.stdout)
check(len(run("wake").stdout.splitlines()) <= 13, "wake ignored new size")
r = run("config", "WAKE_LINES=")
check("default" not in r.stdout, "empty value did not restore default")
check(len(run("wake").stdout.splitlines()) > 13, "default did not come back")
for bad in ("WAKE_LINES=0", "WAKE_LINES=x", "ENTRY_CHARS=999", "NOPE=1", "WAKE_LINES"):
    check(run("config", bad).returncode == 1, "config accepted %s" % bad)

with open(os.path.join(d, "config"), "a", encoding="utf-8") as f:
    f.write("WAKE_LINES=12\n")
before_fp = fingerprint(d)
check(len(before_fp) > 3 and before_fp["LOG.txt"], "store under test is empty")
for _ in range(3):
    r = run("init")
    check(r.returncode == 0 and "Found" in r.stdout, "init on live store failed")
check(fingerprint(d) == before_fp, "init modified an existing memory")
check(run("wake").stdout.rstrip().endswith("You are awake."), "wake broke after re-init")

# ---- search: recall <words> and wake --for ---------------------------

ds = tempfile.mkdtemp(prefix="optmem-search-")
topics = ["The cull sync needs a 3,072 MB node heap or it runs out of memory",
          "pkill -f matches its own shell, so kill by PID instead",
          "Night downloads failed: run_night.sh had no uv on cron PATH (spawn uv ENOENT)",
          "Ivan prefers Opus as the code reviewer for pull requests",
          "Patreon cancel: decline the offers and switch off the free membership",
          "C++ build needs -O2 before the benchmark means anything"]
rnd_ = random.Random(5)
vocab = ["apple", "river", "stone", "cloud", "piano", "tiger", "lemon",
         "harbor", "violet", "copper", "meadow", "lantern", "falcon"]
rows = topics + ["filler %d about %s" % (k, " ".join(rnd_.sample(vocab, 4))) for k in range(60)]
rows += ["same phrase here, copy %d" % k for k in range(25)]
with open(os.path.join(ds, "seed.txt"), "w", encoding="utf-8") as f:
    for k, text in enumerate(rows):
        f.write("2021-03-%02d %s\n" % (1 + k // 4 % 28, text))
r = run("import", os.path.join(ds, "seed.txt"), store=ds)
check(r.returncode == 0, "search store import failed: " + r.stderr)
while "Nothing left" not in run("nap", store=ds).stdout:
    bid = nap_id(run("nap", store=ds).stdout)
    run("nap", bid, "summary of " + bid, store=ds)
TS = len(rows)

r = run("wake", store=ds)
check(not os.path.exists(os.path.join(ds, ".search")), "bare wake must not build search index")

r = run("recall", "the cron job could not find uv: spawn ENOENT", store=ds)
check(r.returncode == 0 and r.stdout.startswith("#2 "),
      "recall by words should rank #2 first:\n" + r.stdout)
check("best first (keyword search)" in r.stdout, "recall search footer:\n" + r.stdout)
check(os.path.isfile(os.path.join(ds, ".search", "index.sqlite")),
      "search should cache index in .search/")
r = run("recall", "same phrase here", store=ds)
check(len([l for l in r.stdout.splitlines() if l.startswith("#")]) == RECALL_HITS
      and "25 memories hold the words as written" in r.stdout
      and "recall --regex" in r.stdout,
      "recall must point at --regex when literal matches overflow:\n" + r.stdout[-400:])
r = run("recall", "--regex", "kill by PID", store=ds)
check(r.stdout.startswith("#1 ") and "1 match." in r.stdout, "recall --regex:\n" + r.stdout)
r = run("recall", "kill|nothing-like-this", store=ds)
check(r.stdout.startswith("#1 ") and "1 match." in r.stdout, "auto regex:\n" + r.stdout)
r = run("recall", "-O2 [benchmark", store=ds)
check(r.returncode == 0 and r.stdout.startswith("#5 "),
      "invalid regex of plain words must search:\n" + r.stdout + r.stderr)
r = run("recall", "--regex", "-O2 [benchmark", store=ds)
check(r.returncode == 1 and "bad regex" in r.stderr, "--regex must not guess")
r = run("recall", "cull", "heap", store=ds)
check(r.stdout.startswith("#0 "), "recall words unquoted:\n" + r.stdout)
r = run("recall", "--search", "zzzqqq", store=ds)
check(r.stdout.strip() == "No match.", "no match:\n" + r.stdout)

# wake --for
run("config", "FOR_LINES=14", "FOR_HITS=5", store=ds)
task = "Night downloads broke: cron could not spawn uv (ENOENT)"
r = run("wake", "--for", task, store=ds)
out = r.stdout.splitlines()
check(r.returncode == 0 and out[-1] == "You are awake.", "wake --for:\n" + r.stdout)
head = [l for l in out if l.startswith("Memories that match your task")]
check(len(head) == 1 and "(keyword search)" in head[0], "wake --for header:\n" + r.stdout)
cut = out.index(head[0])
cover_ids = {int(l.split()[0][1:]) for l in out[:cut] if re.match(r"#\d+ ", l)}
hit_ids = [int(l.split()[0][1:]) for l in out[cut + 1:-1]]
check(0 < len(hit_ids) <= 5 and 2 in hit_ids, "wake --for missed #2: %r" % hit_ids)
check(not cover_ids & set(hit_ids), "hit repeats cover line: %r" % (cover_ids & set(hit_ids)))
check(hit_ids == sorted(hit_ids), "hits must read oldest first: %r" % hit_ids)
check(cut <= 14 - 5, "cover overran budget: %d" % cut)
check(len(out) <= 14 + 2, "wake --for overran FOR_LINES: %d" % len(out))
check(run("wake", "--for=" + task, store=ds).stdout == r.stdout, "--for= form differs")
for bad in (["--for", "  "], ["--for", task, "x"], ["--for", task, "1", str(TS + 1)]):
    check(run("wake", *bad, store=ds).returncode == 1, "wake accepted %r" % bad)
run("config", "FOR_HITS=14", store=ds)
r = run("wake", "--for", task, store=ds)
check(r.returncode == 1 and "FOR_HITS" in r.stderr, "FOR_HITS >= FOR_LINES must be refused")
run("config", "FOR_HITS=5", store=ds)

# paged wake --for with multiline task + shell metacharacters
run("config", "PART_CHARS=200", store=ds)
task2 = "it's $HOME's `uv` problem: spawn ENOENT\nsecond line"
whole, k_, parts_ = [], 1, 0
while True:
    r = run("wake", "--for", task2, str(k_), str(TS), store=ds)
    check(r.returncode == 0, "paged wake --for part %d failed: %s" % (k_, r.stderr))
    lines_ = r.stdout.splitlines()
    parts_ += 1
    if lines_[-1] == "You are awake.":
        whole += lines_[1:-1] if lines_[0].startswith("Your memory, part") else lines_[:-1]
        break
    again = lines_[-1]
    check(again.startswith("Not awake yet. Run: "), "part footer: " + again)
    argv = shlex.split(again[len("Not awake yet. Run: "):])
    check(argv[1:3] == ["wake", "--for"] and argv[3] == " ".join(task2.split())
          and argv[4:] == [str(k_ + 1), str(TS)],
          "footer must re-run same task: %r" % argv)
    whole += lines_[1:-1]
    k_ += 1
    if k_ > 50:
        break
run("config", "PART_CHARS=", store=ds)
one = run("wake", "--for", task2, store=ds).stdout.splitlines()
check(parts_ > 1 and whole == one[:-1], "paged wake --for differs from one part")

# `--for -` reads task from stdin
run("config", "FOR_LINES=", "FOR_HITS=", store=ds)
r_ = run("wake", "--for", "-", store=ds, stdin_text=task)
check(r_.returncode == 0 and "\n#2 " in r_.stdout, "wake --for - failed: " + r_.stdout + r_.stderr)

# incremental sync, log swap, corrupt cache, read-only store, read-only cache, parallel recalls
run("note", "a zebra crossed the server room", store=ds)
check(run("recall", "zebra", store=ds).stdout.startswith("#%d " % TS), "new memory not indexed")

ds2 = tempfile.mkdtemp(prefix="optmem-search2-")
with open(os.path.join(ds2, "seed.txt"), "w", encoding="utf-8") as f:
    for k in range(TS + 1):
        f.write("2022-01-01 other life %d, nothing about zebras\n" % k)
run("import", os.path.join(ds2, "seed.txt"), store=ds2)
shutil.copy(os.path.join(ds2, "LOG.txt"), os.path.join(ds, "LOG.txt"))
r = run("recall", "--search", "zebra crossed server", store=ds)
check("other life" in r.stdout and "zebra crossed" not in r.stdout,
      "swapped log kept stale index:\n" + r.stdout)
shutil.rmtree(ds2)

with open(os.path.join(ds, ".search", "index.sqlite"), "wb") as f:
    f.write(b"not a database" * 100)
r = run("recall", "other life 7", store=ds)
check(r.returncode == 0 and "#7 " in r.stdout, "corrupt index must rebuild: " + r.stdout + r.stderr)

if os.name != "nt" and hasattr(os, "geteuid") and os.geteuid() != 0:
    shutil.rmtree(os.path.join(ds, ".search"))
    os.chmod(ds, 0o555)
    try:
        r = run("recall", "other life 9", store=ds)
        check(r.returncode == 0 and "#9 " in r.stdout, "read-only store must still search")
    finally:
        os.chmod(ds, 0o755)

    run("recall", "other life 5", store=ds)
    db_ = os.path.join(ds, ".search", "index.sqlite")
    run("note", "a memory the read-only index lacks", store=ds)
    os.chmod(db_, 0o444)
    os.chmod(os.path.dirname(db_), 0o555)
    try:
        r = run("recall", "read-only index lacks", store=ds)
        check(r.returncode == 0 and "read-only index lacks" in r.stdout.splitlines()[0],
              "read-only index must not hide new memories: " + r.stdout + r.stderr)
    finally:
        os.chmod(os.path.dirname(db_), 0o755)
        os.chmod(db_, 0o644)

shutil.rmtree(os.path.join(ds, ".search"))
procs = [subprocess.Popen(memo + ["recall", "other life 3"], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8",
                          env=make_env(store=ds)) for _ in range(4)]
outs = [p_.communicate() for p_ in procs]
check(all(p_.returncode == 0 for p_ in procs) and len({o for o, _ in outs}) == 1,
      "parallel recalls disagreed: %r" % [e for _, e in outs])

# corrupt model directory falls back cleanly to keyword search
bad_m = tempfile.mkdtemp(prefix="optmem-bad-models-")
os.makedirs(os.path.join(bad_m, "mdbr-leaf-ir", "onnx"))
for rel in ("tokenizer.json", "onnx/model_quantized.onnx", "onnx/model_quantized.onnx_data"):
    with open(os.path.join(bad_m, "mdbr-leaf-ir", rel), "wb") as f:
        f.write(b"corrupt garbage bytes")
r = run("recall", "other life 13", store=ds, models=bad_m)
check(r.returncode == 0 and "#13 " in r.stdout and "keyword search" in r.stdout,
      "corrupt models must fall back to keywords: " + r.stdout + r.stderr)
shutil.rmtree(bad_m)

# real pure-Blood BERT hybrid search when OPTMEM_MODELS is provided
if MODELS_ENV:
    dh = tempfile.mkdtemp(prefix="optmem-hybrid-")
    for text in topics:
        run("note", text, store=dh)
    r = run("recall", "a background task cannot locate the python package manager",
            store=dh, models=MODELS_ENV)
    check(r.returncode == 0 and "hybrid search" in r.stdout and r.stdout.startswith("#2 "),
          "real pure-Blood BERT hybrid search failed: " + r.stdout + r.stderr)
    n_vec = sqlite3.connect(os.path.join(dh, ".search", "index.sqlite")).execute(
        "SELECT count(*) FROM vec").fetchone()[0]
    check(n_vec == len(topics), "backlog not embedded: %d != %d" % (n_vec, len(topics)))
    shutil.rmtree(dh)

    # Partial-backfill regression: unembedded older keyword matches survive while newest rows embed
    dp = tempfile.mkdtemp(prefix="optmem-partial-hybrid-")
    run("init", store=dp)
    with open(os.path.join(dp, "seed.txt"), "w", encoding="utf-8") as f:
        f.write("2026-01-01 quokka enclosure gate needs the zirconium hinge replaced\n")
        f.write("2026-01-02 quokka gate hinge inspection scheduled before spring\n")
        for idx in range(2, 500):
            f.write("2026-02-01 filler memory number %d recorded for backfill test\n" % idx)
    check(run("import", os.path.join(dp, "seed.txt"), store=dp).returncode == 0, "partial hybrid import failed")
    rp = run("recall", "quokka enclosure", store=dp, models=MODELS_ENV)
    p_vec = sqlite3.connect(os.path.join(dp, ".search", "index.sqlite")).execute(
        "SELECT count(*) FROM vec").fetchone()[0]
    check(rp.returncode == 0 and 0 < p_vec < 500 and "hybrid search" in rp.stdout
          and "#0 " in rp.stdout and "The 20 best matches" in rp.stdout,
          "partial hybrid backfill (vecs=%d) applied floor prematurely:\n%s%s" % (p_vec, rp.stdout, rp.stderr))
    shutil.rmtree(dp)

    # Substring preservation under hybrid search: "graph" matches GraphQL and must not rewrite to "grape"
    dg = tempfile.mkdtemp(prefix="optmem-sub-hybrid-")
    run("init", store=dg)
    run("note", "GraphQL outage broke schema traffic on port 4000", store=dg)
    run("note", "green grape harvest started early in autumn", store=dg)
    run("note", "purple grape varieties stored in cellar", store=dg)
    rg = run("recall", "graph outage", store=dg, models=MODELS_ENV)
    check(rg.returncode == 0 and "hybrid search" in rg.stdout and rg.stdout.startswith("#0 ")
          and "#1 " not in rg.stdout and "#2 " not in rg.stdout,
          "hybrid substring query rewrote graph to grape:\n" + rg.stdout + rg.stderr)
    shutil.rmtree(dg)

# URL parsing in search queries
du = tempfile.mkdtemp(prefix="optmem-url-")
with open(os.path.join(du, "seed.txt"), "w", encoding="utf-8") as f:
    url_rows = [
        "Artist alpha is archived at patreon.com/c/Alpha_Art via discord channel only",
        "TuftBox paid feed lives at https://subscribestar.adult/tufty for two paid months",
        "Download rule: never add furaffinity scraps, use camoufox for cloudflare",
    ] + ["Show-me dashboard %d live at https://agents.tailnet.ts.net/page-%d/" % (k, k)
         for k in range(15)]
    for k, text in enumerate(url_rows):
        f.write("2021-04-%02d %s\n" % (1 + k % 28, text))
run("import", os.path.join(du, "seed.txt"), store=du)
r = run("recall", "https://www.patreon.com/c/Alpha_Art", store=du)
check(r.returncode == 0 and r.stdout.startswith("#0 "),
      "normalized URL lookup should rank #0 first:\n" + r.stdout)
r = run("recall", "https://www.furaffinity.net/user/newartist/ best download", store=du)
check(r.returncode == 0 and r.stdout.startswith("#2 "),
      "URL query drowned by https:// memories:\n" + r.stdout)
r = run("recall", "https://e621.net/posts?tags=tufty+hd", store=du)
check(r.returncode == 0 and "#1 " in r.stdout and "keyword search" in r.stdout,
      "URL with + must use search mode:\n" + r.stdout + r.stderr)
# Regression checks: multibyte queries with 'h'/'H', Cyrillic 1-letter stopwords,
# URL credential with 1-letter username, multibyte stdin truncation, /dev/full stdout,
# relative MEMORY_DIR, and symlinked PATH invocation (Homebrew layout)
dreg = tempfile.mkdtemp(prefix="optmem-regress-")
for msg in (
    "hello wörld multicast test entry",
    "how to настройка systemd user unit",
    "проверка диска на ошибки smartctl",
    "простой текст без нужного слова",
    "второй текст в архиве и логе",
):
    check(run("note", msg, store=dreg).returncode == 0, "regression note failed: " + msg)
r = run("recall", "hello wörld", store=dreg)
check(r.returncode == 0 and "#0 " in r.stdout, "recall 'hello wörld' failed: " + r.stdout + r.stderr)
r = run("recall", "how to настройка", store=dreg)
check(r.returncode == 0 and "#1 " in r.stdout, "recall 'how to настройка' failed: " + r.stdout + r.stderr)
r = run("recall", "в и диска", store=dreg)
check(r.returncode == 0 and "#2 " in r.stdout and "#4 " not in r.stdout,
      "Cyrillic 1-letter words leaked into BM25:\n" + r.stdout)
r = run("note", "db postgres://a:s3cr3tP4ss!@db.internal/app", store=dreg)
check(r.returncode == 1 and "credential" in r.stderr,
      "URL credential with 1-letter username must be refused: " + r.stdout + r.stderr)
# Overlong multibyte stdin to `note -` must report Too long, not invalid UTF-8
r = run("note", "-", store=dreg, stdin_text="x" + ("é" * 3000))
check(r.returncode == 1 and "Too long" in r.stderr and "not valid UTF-8" not in r.stderr,
      "overlong multibyte note - error wrong: " + r.stderr)
# Over-64KiB multibyte stdin to `wake --for -` must truncate cleanly and wake
r = run("wake", "--for", "-", store=dreg, stdin_text="x" + ("é" * 40000))
check(r.returncode == 0 and "You are awake." in r.stdout,
      "large multibyte wake --for - failed: " + r.stdout + r.stderr)
# Year 0000 in import must be rejected
with open(os.path.join(dreg, "year0.txt"), "w", encoding="utf-8") as f:
    f.write("0000-01-01 impossible year zero\n")
r = run("import", os.path.join(dreg, "year0.txt"), store=dreg)
check(r.returncode == 1 and "not a real date" in r.stderr, "import accepted year 0000: " + r.stderr)
# Helper matching Blood's pretty_path() for comparing displayed paths even when TMPDIR is under $HOME
def expected_pretty(path_str):
    norm = os.path.normpath(path_str).replace("\\", "/")
    home = os.path.expanduser("~").replace("\\", "/").rstrip("/")
    if home and norm.startswith(home + "/"):
        return "~" + norm[len(home):]
    return norm

# Relative MEMORY_DIR prints resolved absolute (or ~/...) path in `init`
rel_parent = tempfile.mkdtemp(prefix="optmem-rel-")
r_rel = subprocess.run(memo + ["init"], cwd=rel_parent, capture_output=True, text=True, encoding="utf-8",
                       env=make_env(store="relmem"))
expected_rel = expected_pretty(os.path.join(rel_parent, "relmem"))
check(r_rel.returncode == 0 and expected_rel in r_rel.stdout,
      "relative MEMORY_DIR did not print resolved path (%s):\n%s" % (expected_rel, r_rel.stdout))
shutil.rmtree(rel_parent)
# POSIX-only checks: /dev/full stdout failure exits non-zero; PATH symlink preserves symlink spelling
# and skips earlier directories or non-executable files named `memo`.
if os.name != "nt":
    if os.path.exists("/dev/full"):
        with open("/dev/full", "wb") as full_f:
            r_full = subprocess.run(memo + ["wake"], stdout=full_f, stderr=subprocess.PIPE,
                                    text=True, encoding="utf-8", env=make_env(store=dreg))
        check(r_full.returncode == 1, "wake to /dev/full must exit 1, got %d" % r_full.returncode)
    sym_root = tempfile.mkdtemp(prefix="bloodmem-sym-")
    decoy_dir_parent = os.path.join(sym_root, "p1")
    os.makedirs(os.path.join(decoy_dir_parent, "bmem"))
    decoy_file_parent = os.path.join(sym_root, "p2")
    os.makedirs(decoy_file_parent)
    decoy_file = os.path.join(decoy_file_parent, "bmem")
    with open(decoy_file, "w", encoding="utf-8") as f:
        f.write("not executable\n")
    os.chmod(decoy_file, 0o644)
    sym_dir = os.path.join(sym_root, "p3")
    os.makedirs(sym_dir)
    sym_bin = os.path.join(sym_dir, "bmem")
    os.symlink(MEMO_BIN, sym_bin)
    sym_env = make_env(store=dreg)
    sym_env["PATH"] = os.pathsep.join([decoy_dir_parent, decoy_file_parent, sym_dir, sym_env.get("PATH", "")])
    r_sym = subprocess.run(["bmem", "init"], capture_output=True, text=True, encoding="utf-8", env=sym_env)
    expected_sym = expected_pretty(sym_bin)
    check(r_sym.returncode == 0 and expected_sym in r_sym.stdout,
          "PATH symlink did not keep symlink spelling (%s) in init:\n%s" % (expected_sym, r_sym.stdout))
    shutil.rmtree(sym_root)

    # Regression B1: symlinked MEMORY_DIR and symlinked LOG.txt must preserve all records (never lstat-truncate)
    sl_root = tempfile.mkdtemp(prefix="optmem-symlog-")
    real_store = os.path.join(sl_root, "real_store")
    os.makedirs(os.path.join(real_store, "TREE"))
    real_log = os.path.join(sl_root, "actual_LOG.txt")
    open(real_log, "wb").close()
    os.symlink(real_log, os.path.join(real_store, "LOG.txt"))
    real_cfg = os.path.join(sl_root, "actual_config")
    open(real_cfg, "wb").close()
    cfg_link = os.path.join(real_store, "config")
    os.symlink(real_cfg, cfg_link)
    link_store = os.path.join(sl_root, "link_store")
    os.symlink(real_store, link_store)
    r_sl_init = run("init", store=link_store)
    check(r_sl_init.returncode == 0 and "Found " in r_sl_init.stdout and "Created " not in r_sl_init.stdout,
          "symlinked MEMORY_DIR init should recognize existing dir:\n" + r_sl_init.stdout + r_sl_init.stderr)
    r_sl_cfg = run("config", "WAKE_LINES=99", store=link_store)
    check(r_sl_cfg.returncode == 0 and os.path.islink(cfg_link) and "99" in open(real_cfg, encoding="utf-8").read(),
          "config replaced symlink instead of updating target:\n" + r_sl_cfg.stdout + r_sl_cfg.stderr)
    # Dangling config symlink: wake works with defaults, and config creates the target while keeping the link
    os.remove(real_cfg)
    r_dangling_wake = run("wake", store=link_store)
    check(r_dangling_wake.returncode == 0 and "You are awake." in r_dangling_wake.stdout,
          "dangling config symlink broke wake:\n" + r_dangling_wake.stdout + r_dangling_wake.stderr)
    r_dangling_cfg = run("config", "WAKE_LINES=77", store=link_store)
    check(r_dangling_cfg.returncode == 0 and os.path.islink(cfg_link) and "77" in open(real_cfg, encoding="utf-8").read(),
          "dangling config symlink did not create target cleanly:\n" + r_dangling_cfg.stdout + r_dangling_cfg.stderr)
    check(run("note", "first symlinked memory entry", store=link_store).returncode == 0, "symlink note 0 failed")
    check(run("note", "second symlinked memory entry", store=link_store).returncode == 0, "symlink note 1 failed")
    # Append a partial crash tail to the target log and confirm next note repairs only the tail, preserving #0 and #1
    with open(real_log, "ab") as f:
        f.write(b"partial-tail")
    check(run("note", "third symlinked memory entry", store=link_store).returncode == 0, "symlink note 2 failed")
    r_sl_wake = run("wake", store=link_store)
    check(
        r_sl_wake.returncode == 0
        and "#0 " in r_sl_wake.stdout and "first symlinked memory entry" in r_sl_wake.stdout
        and "#1 " in r_sl_wake.stdout and "second symlinked memory entry" in r_sl_wake.stdout
        and "#2 " in r_sl_wake.stdout and "third symlinked memory entry" in r_sl_wake.stdout,
        "symlinked LOG.txt lost records on append/repair:\n" + r_sl_wake.stdout + r_sl_wake.stderr,
    )
    shutil.rmtree(sl_root)
shutil.rmtree(dreg)

shutil.rmtree(du)
shutil.rmtree(ds)
shutil.rmtree(d)

print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
