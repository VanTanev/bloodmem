#!/usr/bin/env python3
"""Compare the search results of two memo builds, query by query.

Searches run on temporary copies of the store with an empty home directory, so
the store stays unchanged and compaction stays off. Run files hold memory IDs,
hashes, flags and notices, never memory text. Needs Python 3.11+.
"""

import argparse
from contextlib import closing
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from typing import NamedTuple


class Metric(NamedTuple):
    label: str
    key: str
    aggregate: str


SELF = os.path.abspath(__file__)
LOG_REC, TREE_REC = 320, 288
CASE_KEYS = ("id", "query", "kind", "prefix", "since", "gold", "stale")
ID_LISTS = {"recall": ("page_ids", "all_ids"), "wake": ("cover_ids", "outside_ids")}
METRICS = (
    Metric("Hit@10", "hit_at_10", "mean"), Metric("Recall@10", "recall_at_10", "mean"),
    Metric("Recall@20", "recall_at_20", "mean"), Metric("Paged recall", "paged_recall", "mean"),
    Metric("MRR", "mrr", "mean"), Metric("Stale before current", "stale_before_current", "sum"),
    Metric("Absent rows", "absent_rows", "sum"), Metric("Wake outside recall", "wake_outside_recall", "mean"),
    Metric("Wake stale outside", "stale_outside", "sum"))
EPILOG = f"""\
Cases file, one JSON object per line:
  {{"id": "proxy", "query": "proxy rotation", "gold": [91], "stale": [12]}}
  gold    memory IDs that answer, [] when none does    stale   optional, IDs of outdated or wrong memories
  kind    recall (default) or wake                     prefix  optional, search only the first N memories
  since   optional YYYY-MM-DD, recall only

Examples:
  {SELF} compare --before ./memo-old --after target/memo --store ~/.bloodmem/memory --cases cases.jsonl --mode keyword
  {SELF} record --bin target/memo --store ~/.bloodmem/memory --cases cases.jsonl --out after.json --mode hybrid --models ~/.bloodmem/models
  {SELF} diff before.json after.json --cases cases.jsonl

Exit status: 0 when the work is done, also when results got worse. 1 for invalid input or failed work, with the fix on stderr."""


class Problem(Exception):
    pass


def sha256_store(store):
    h = hashlib.sha256()
    for path in (os.path.join(store, "LOG.txt"), os.path.join(store, "config")):
        if os.path.isfile(path):
            with open(path, "rb") as f:
                while chunk := f.read(65536):
                    h.update(chunk)
        h.update(b"\x00")
    return h.hexdigest()


def case_fingerprint(case):
    payload = {"kind": case["kind"], "query": case["query"], "prefix": case["prefix"], "since": case.get("since")}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def parse_object(text, where, fix):
    try:
        value = json.loads(text)
    except (ValueError, RecursionError) as e:
        raise Problem(f"{where} is not valid JSON: {e}. {fix}") from None
    if not isinstance(value, dict):
        raise Problem(f"{where} must be a JSON object. {fix}")
    return value


def read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError:
        raise Problem(f"{path} is not UTF-8 text.") from None


def is_ids(value):
    return isinstance(value, list) and all(type(i) is int and i >= 0 for i in value)


def is_hex64(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[0-9a-f]{64}", value))


def is_date(value):
    try:
        return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", value) and datetime.date.fromisoformat(value))
    except (TypeError, ValueError):
        return False


def is_name(value):
    return isinstance(value, str) and bool(value.strip()) and value.isprintable()


def load_cases(path, store_len):
    cases = {}
    fix = f"For the format, run: {SELF} --help"
    for n, line in enumerate(read_text(path).split("\n"), 1):
        if not line.strip():
            continue
        case = {"kind": "recall", "stale": [], "prefix": store_len, **parse_object(line, f"{path} line {n}", fix)}
        size, ids = case["prefix"], [i for k in ("gold", "stale") if is_ids(case.get(k)) for i in case[k]]
        rules = (
            (set(case) <= set(CASE_KEYS), f"unknown field. Fields: {', '.join(CASE_KEYS)}"),
            ({"id", "query", "gold"} <= set(case), "id, query and gold are required"),
            (is_name(case.get("id")), "id must be a non-empty string on one line"),
            (case.get("id") not in cases if is_name(case.get("id")) else True, f"duplicate id {case.get('id')!r}"),
            (is_name(case.get("query")), "query must be a non-empty string on one line"),
            (case["kind"] in ("recall", "wake"), f"kind {case['kind']!r} must be recall or wake"),
            ("since" not in case or case["kind"] == "recall" and is_date(case["since"]),
             "since must be a real date like 2026-01-31, on a recall case"),
            (type(size) is int and 1 <= size <= store_len, f"prefix {size!r} must be a whole number from 1 to {store_len}"),
            (is_ids(case.get("gold")) and is_ids(case["stale"]), "gold and stale must be lists of memory IDs like [12, 91]"),
            (type(size) is int and all(i < size for i in ids), f"gold and stale IDs must be below {size}, the memories searched"),
        )
        for passed, fault in rules:
            if not passed:
                raise Problem(f"{path} line {n}: {fault}.")
        cases[case["id"]] = case
    if not cases:
        raise Problem(f"{path} holds no cases. {fix}")
    return cases


def valid_coverage(result, mode):
    engine, full_dense = result.get("engine"), result.get("full_dense")
    if type(full_dense) is not bool:
        return False
    if result["kind"] == "recall" and result["all_ids"][:len(result["page_ids"])] != result["page_ids"]:
        return False
    if engine is None:
        empty = not result["all_ids"] if result["kind"] == "recall" else not result["outside_ids"]
        return not full_dense and empty
    return engine == mode and full_dense == (mode == "hybrid")


def load_run(path):
    fix = f"To write a new run file, run: {SELF} record --help"
    run = parse_object(read_text(path), path, fix)
    meta, results = run.get("meta"), run.get("results")
    if not (isinstance(meta, dict) and meta.get("mode") in ("keyword", "hybrid") and isinstance(results, list)
            and type(meta.get("store_len")) is int and is_hex64(meta.get("store_sha256"))):
        raise Problem(f"{path} is not a run file. {fix}")
    by_id = {}
    for r in results:
        kind = r.get("kind") if isinstance(r, dict) else None
        if (kind not in ("recall", "wake") or not is_name(r.get("id"))
                or not all(is_ids(r.get(k)) for k in ID_LISTS[kind])
                or not is_hex64(r.get("input_sha256"))
                or not valid_coverage(r, meta["mode"])):
            raise Problem(f"{path} holds a malformed or incomplete result. {fix}")
        if r["id"] in by_id:
            raise Problem(f"{path} holds duplicate case {r['id']!r}. {fix}")
        by_id[r["id"]] = r
    return meta, by_id


def copy_head(src, dst, size):
    with open(src, "rb") as f, open(dst, "wb") as out:
        out.write(f.read(size))


def row_ids(lines):
    return [int(m[1]) for m in (re.match(r"#(\d+) ", line) for line in lines) if m]


class Recorder:
    def __init__(self, args, models, tmp):
        self.args, self.tmp = args, tmp
        self.models = models or os.path.join(tmp, "no-models")
        self.stores = {}

    def memo(self, prefix, what, *argv):
        env = dict(os.environ, HOME=self.tmp, USERPROFILE=self.tmp, MEMORY_DIR=self.stores[prefix],
                   BLOODMEM_MODELS=self.models, OPTMEM_MODELS=self.models)
        env.pop("ANTIGRAVITY_AGENT", None)
        try:
            r = subprocess.run([os.path.abspath(self.args.bin), *argv], stdin=subprocess.DEVNULL, capture_output=True,
                               env=env, timeout=300)
        except subprocess.TimeoutExpired as e:
            raise Problem(f"{self.args.bin} timed out after {e.timeout}s for {what}.") from None
        except (OSError, ValueError) as e:
            raise Problem(f"{self.args.bin} did not run for {what}: {e}") from None
        if r.returncode:
            why = r.stderr.decode("utf-8", "replace").strip() or f"exit status {r.returncode}"
            hint = " Run memo compact or memo nap on --store first." if "not compressed yet" in why else ""
            raise Problem(f"{self.args.bin} failed for {what}: {why.splitlines()[0]}{hint}")
        return r.stdout.decode("utf-8", "replace").split("\n")

    def embed_all(self, prefix, store):
        vectors = stalls = 0
        while vectors < prefix:
            self.memo(prefix, f"the warmup of {prefix} memories", "recall", "--search", "--limit", "1", "warmup")
            try:
                with closing(sqlite3.connect(os.path.join(store, ".search", "index.sqlite"))) as db:
                    count = db.execute("SELECT COUNT(*) FROM vec").fetchone()[0]
            except sqlite3.Error:
                count = 0
            stalls = 0 if count > vectors else stalls + 1
            vectors = count
            if stalls == 3:
                raise Problem(f"Only {vectors} of {prefix} memories got a vector, so hybrid results would be partial. "
                              f"Check the model files in {self.models}/mdbr-leaf-ir.")

    def prepare(self, prefix):
        store = self.stores[prefix] = os.path.join(self.tmp, f"store-{prefix}")
        os.makedirs(os.path.join(store, "TREE"))
        copy_head(os.path.join(self.args.store, "LOG.txt"), os.path.join(store, "LOG.txt"), prefix * LOG_REC)
        tree = os.path.join(self.args.store, "TREE")
        for name in os.listdir(tree) if os.path.isdir(tree) else ():
            if name.isdecimal() and 0 < int(name) <= prefix:
                copy_head(os.path.join(tree, name), os.path.join(store, "TREE", name), prefix // int(name) * TREE_REC)
        config = os.path.join(self.args.store, "config")
        if os.path.isfile(config):
            shutil.copyfile(config, os.path.join(store, "config"))
        if self.args.mode == "hybrid":
            self.embed_all(prefix, store)

    def coverage(self, engine_label, what):
        label = engine_label.lower() if engine_label else "unknown"
        if label != self.args.mode:
            raise Problem(f"{self.args.bin} used {label} search for {what}, not full {self.args.mode} search, "
                          "so the run is not comparable. Record it again.")
        return {"engine": label, "full_dense": label == "hybrid"}

    def parse_recall_header(self, line):
        if line.startswith("0 matches in 0 memories "):
            return None, True
        rest = line.rsplit('". ', 1)[1] if line.startswith("0 matches ") and '". ' in line else line.split(". ", 1)[-1]
        match = re.match(r"(Partial hybrid|Hybrid|Keyword) search,", rest)
        return (match[1] if match else None), False

    def recall(self, case, what):
        argv = ["recall", "--search"]
        argv += ["--limit", str(self.args.limit)] if self.args.limit is not None else []
        argv += ["--since", case["since"]] if "since" in case else []
        first, ranked, cursor, seen_cursors, cov = None, [], [], set(), None
        while first is None or cursor:
            lines = self.memo(case["prefix"], what, *argv, *cursor, "--", case["query"])
            engine_label, nothing_to_search = self.parse_recall_header(lines[0])
            page_cov = {"engine": None, "full_dense": False} if nothing_to_search else self.coverage(engine_label, what)
            cov = cov or page_cov
            first = first or lines
            ranked += row_ids(lines)
            pages = [re.match(r"Next page\. Run: .*? --page (\S+)", line) for line in lines]
            token = next((m[1] for m in pages if m), None)
            if token:
                if token in seen_cursors:
                    raise Problem(f"{self.args.bin} repeated page cursor {token} for {what}.")
                seen_cursors.add(token)
                cursor = ["--page", token]
            else:
                cursor = []
        notices = [re.match(r"No (?:memory|literal match) .*|Weak match\..*|\d+ memories hold the words as written\.", x) for x in first]
        return {**cov, "weak": bool(re.match(r"(?:\d+ of )?\d+ weak suggestion", first[0])), "page_ids": row_ids(first), "all_ids": ranked,
                "notices": [m[0] for m in notices if m]}

    def wake(self, case, what):
        all_lines, part_args, seen_parts = [], [], set()
        while True:
            lines = self.memo(case["prefix"], what, "wake", f"--for={case['query']}", *part_args)
            all_lines += lines
            if "You are awake." in lines:
                break
            cont = next((re.search(r"Not awake yet\. Run: .*? --plan (\S+) (\d+) (\d+)$", x) for x in lines
                         if re.search(r"Not awake yet\. Run: .*? --plan (\S+) (\d+) (\d+)$", x)), None)
            if cont is None:
                raise Problem(f"{self.args.bin} printed no complete task search for {what}.")
            key = (cont[1], cont[2], cont[3])
            if key in seen_parts:
                raise Problem(f"{self.args.bin} repeated wake part {cont[2]} for {what}.")
            seen_parts.add(key)
            part_args = ["--plan", cont[1], cont[2], cont[3]]
        split = next((i for i, x in enumerate(all_lines) if x.startswith("Memories that match your task")), None)
        if split is None:
            raise Problem(f"{self.args.bin} printed no complete task search for {what}.")
        all_shown = "(all in cover)" in all_lines[split]
        head = re.match(r"[^(]*\((partial hybrid|hybrid|keyword) search\)", all_lines[split])
        return {**({"engine": None, "full_dense": False} if all_shown else self.coverage(head[1] if head else None, what)),
                "cover_ids": row_ids(all_lines[:split]), "outside_ids": row_ids(all_lines[split:])}


def check_out_path(out_path, args, extra_protected=()):
    out_dir = os.path.dirname(os.path.abspath(out_path))
    if not os.path.isdir(out_dir):
        raise Problem(f"The directory of --out {out_path} does not exist. Create it first.")
    real_out = os.path.realpath(out_path)
    real_store = os.path.realpath(args.store)
    try:
        inside_store = os.path.commonpath([real_out, real_store]) == real_store
    except ValueError:
        inside_store = False
    if inside_store:
        raise Problem(f"--out {out_path} points inside --store {args.store}. Write the run file outside the store.")
    protected = [args.bin, args.cases, *extra_protected]
    if real_out in [os.path.realpath(p) for p in protected]:
        raise Problem(f"--out {out_path} aliases a protected input path. Choose a separate output path.")
    if os.path.exists(out_path):
        store_files = [os.path.join(args.store, "LOG.txt"), os.path.join(args.store, "config")]
        tree = os.path.join(args.store, "TREE")
        if os.path.isdir(tree):
            store_files += [os.path.join(tree, name) for name in os.listdir(tree)]
        for p in [*protected, *store_files]:
            if os.path.exists(p) and os.path.samefile(out_path, p):
                raise Problem(f"--out {out_path} aliases protected input {p}. Choose a separate output path.")


def check_record(args, extra_protected=()):
    if not os.path.isfile(args.bin) or not os.access(args.bin, os.X_OK):
        raise Problem(f"{args.bin} is not a memo binary. To build one, run: blood build --release -o target/memo")
    log = os.path.join(args.store, "LOG.txt")
    store_len = os.path.getsize(log) // LOG_REC if os.path.isfile(log) else 0
    if not store_len:
        raise Problem(f"No memories in {args.store}. Point --store at a directory with a LOG.txt that holds some.")
    check_out_path(args.out, args, extra_protected)
    models = None
    if args.mode == "hybrid":
        models = args.models or os.environ.get("BLOODMEM_MODELS") or os.environ.get("OPTMEM_MODELS") or ""
        models = os.path.abspath(os.path.expanduser(models)) if models else ""
        if not os.path.isdir(models):
            raise Problem(f"--mode hybrid needs a model directory, not {models!r}. Pass one, like --models ~/.bloodmem/models")
    return load_cases(args.cases, store_len), store_len, sha256_store(args.store), models


def record_checked(args, cases, store_len, store_sha256, models):
    results = []
    with tempfile.TemporaryDirectory(prefix="memo-compare-") as tmp:
        recorder = Recorder(args, models, tmp)
        for case in cases.values():
            if case["prefix"] not in recorder.stores:
                recorder.prepare(case["prefix"])
            found = getattr(recorder, case["kind"])(case, f"case {case['id']}")
            results.append({"id": case["id"], "kind": case["kind"], "input_sha256": case_fingerprint(case), **found})
    meta = {"bin": os.path.abspath(args.bin), "mode": args.mode, "limit": args.limit, "store_len": store_len,
            "store_sha256": store_sha256, "cases_count": len(cases)}
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "results": results}, f, indent=1)


def record(args):
    record_checked(args, *check_record(args))


def rank(ids, wanted):
    return next((n for n, i in enumerate(ids, 1) if i in wanted), None)


def score(case, r):
    gold, stale = set(case["gold"]), set(case["stale"])
    if case["kind"] == "wake":
        cover, outside = set(r["cover_ids"]), set(r["outside_ids"])
        wanted = gold - cover
        hits = wanted & outside
        visible_gold = gold & (cover | outside)
        return {"wake_outside_recall": len(hits) / len(wanted) if wanted else None, "outside_hit": bool(hits),
                "stale_outside": bool(stale & outside) and not visible_gold}
    page = r["page_ids"]
    if not gold:
        return {"absent_rows": len(page), "weak": r.get("weak", False), "notices": r.get("notices", [])}
    first, first_stale = rank(page, gold), rank(page, stale)
    top10, top20, paged = (len(gold & set(ids)) / len(gold) for ids in (page[:10], page[:20], r["all_ids"]))
    return {"first_rank": first, "first_paged_rank": rank(r["all_ids"], gold), "hit_at_10": top10 > 0,
            "recall_at_10": top10, "recall_at_20": top20, "paged_recall": paged, "mrr": 1 / first if first else 0.0,
            "stale_before_current": bool(first_stale) and (not first or first_stale < first)}


def reach(r, memory):
    n = rank(r["page_ids"], {memory})
    if n:
        return (4, "top 10", n) if n <= 10 else (3, "top 20", n) if n <= 20 else (2, "page 1", n)
    n = rank(r["all_ids"], {memory})
    return (1, "later pages", n) if n else (0, "", "not found")


def outcomes(case, b, a, sb, sa):
    gains, losses = [], []
    if case["kind"] == "wake":
        seen_b, seen_a = ({*r["cover_ids"], *r["outside_ids"]} for r in (b, a))
        gains += [f"wake gained #{g}" for g in case["gold"] if g in seen_a - seen_b]
        losses += [f"wake lost #{g}" for g in case["gold"] if g in seen_b - seen_a]
    elif case["gold"]:
        for g in dict.fromkeys(case["gold"]):
            (level_b, name_b, rank_b), (level_a, _, rank_a) = reach(b, g), reach(a, g)
            if level_a > level_b:
                gains.append(f"gained #{g} at rank {rank_a} (was {rank_b})")
            elif level_a < level_b:
                losses.append(f"lost #{g} from {name_b} (rank {rank_b} -> {rank_a})")
        first_b, first_a = (s["first_rank"] or s["first_paged_rank"] for s in (sb, sa))
        if first_b and first_a and first_a != first_b:
            side = gains if first_a < first_b else losses
            side += [] if side else [f"first gold rank {first_b} -> {first_a}"]
    elif sa["absent_rows"] != sb["absent_rows"]:
        side = gains if sa["absent_rows"] < sb["absent_rows"] else losses
        side.append(f"absent rows {sb['absent_rows']} -> {sa['absent_rows']}")
    key = "stale_outside" if case["kind"] == "wake" else "stale_before_current"
    if sb.get(key) != sa.get(key):
        r, text, side = (a, "new stale inversion", losses) if sa[key] else (b, "stale inversion fixed:", gains)
        stale_pool = r["outside_ids"] if case["kind"] == "wake" else r["page_ids"]
        gold_pool = [*r["cover_ids"], *r["outside_ids"]] if case["kind"] == "wake" else r["page_ids"]
        old = next((i for i in stale_pool if i in case["stale"]), None)
        current = next((i for i in gold_pool if i in case["gold"]), None)
        side.append(f"{text} #{old} " + ("with no current ID" if current is None else f"before #{current}"))
    return gains, losses


def row_changes(b, a):
    key = "outside_ids" if a["kind"] == "wake" else "all_ids"
    out = [f"{name} changed" for name in ("cover_ids", "weak", "notices") if b.get(name) != a.get(name)]
    for word, x, y in (("added", a, b), ("removed", b, a)):
        ids = [f"#{i}" for i in x[key] if i not in y[key]]
        if ids:
            out.append(f"{word} {len(ids)} rows: {', '.join(ids)}")
    moved = [f"rank {n}: #{x} -> #{y}" for n, (x, y) in enumerate(zip(b[key], a[key]), 1) if x != y]
    return ("other", out) if out else ("order_only", moved[:1] or ["page 1 size changed"])


def build_report(cases, mode, before, after):
    kinds = ["wake" if c["kind"] == "wake" else "recall_positive" if c["gold"] else "recall_absent" for c in cases.values()]
    report = {"mode": mode, "total": len(cases), **{k: kinds.count(k) for k in ("recall_positive", "recall_absent", "wake")},
              "changed": 0, "metrics": {}, "gains": [], "losses": [], "order_only": [], "other": [], "cases": []}
    for name, case in cases.items():
        b, a = before[name], after[name]
        sb, sa = score(case, b), score(case, a)
        report["cases"].append({"id": name, "kind": case["kind"], "before": sb, "after": sa})
        if all(b.get(k) == a.get(k) for k in (*ID_LISTS[case["kind"]], "weak", "notices")):
            continue
        report["changed"] += 1
        gains, losses = outcomes(case, b, a, sb, sa)
        for section, changes in (("gains", gains), ("losses", losses)) if gains or losses else (row_changes(b, a),):
            if changes:
                report[section].append({"id": name, "changes": changes})
    for metric in METRICS:
        sides = [[c[s][metric.key] for c in report["cases"] if c[s].get(metric.key) is not None] for s in ("before", "after")]
        b, a = (sum(v) / (len(v) if metric.aggregate == "mean" else 1) if v else None for v in sides)
        delta = None if b is None or a is None else round(a - b, 6)
        report["metrics"][metric.key] = {"before": b, "after": a, "delta": delta, "cases": [len(v) for v in sides]}
    return report


def format_change(text):
    m = re.match(r"^(added|removed) (\d+) rows: (.+)$", text)
    if not m or int(m[2]) <= 5:
        return text, False
    ids = m[3].split(", ")
    return f"{m[1]} {m[2]} rows: {', '.join(ids[:5])}, ...", True


def render(report):
    out = [f"{report['mode'].capitalize()} search, {report['total']} cases: {report['recall_positive']} recall positive, "
           f"{report['recall_absent']} recall absent, {report['wake']} wake.",
           f"{report['changed']} of {report['total']} cases changed.", ""]
    for metric in METRICS:
        m = report["metrics"][metric.key]
        digits = 3 if metric.aggregate == "mean" else 0
        b, a = ("n/a" if m[s] is None else f"{m[s]:.{digits}f}" for s in ("before", "after"))
        delta = "n/a" if m["delta"] is None else f"{m['delta']:+.{digits}f}"
        if any(m["cases"]):
            counts = " -> ".join(str(n) for n in dict.fromkeys(m["cases"]))
            out.append(f"{metric.label:<21} {b} -> {a} ({delta}), {metric.aggregate} over {counts}")
    truncated = False
    for title, key in (("Gains", "gains"), ("Losses", "losses"), ("Order-only changes", "order_only"),
                       ("Other changes, no gain or loss", "other")):
        out += ["", f"{title} ({len(report[key])})"]
        for c in report[key]:
            parts = []
            for ch in c["changes"]:
                shown, cut = format_change(ch)
                truncated = truncated or cut
                parts.append(shown)
            out.append(f"  {c['id']}: {'; '.join(parts)}")
    if truncated:
        out.append("Some changed row lists were shortened. Pass --json to print every ID.")
    return "\n".join(out)


def diff(args):
    (meta_b, before), (meta_a, after) = load_run(args.before), load_run(args.after)
    for key in ("mode", "limit", "store_len", "store_sha256"):
        if meta_b.get(key) != meta_a.get(key):
            raise Problem(f"{key} differs: {meta_b.get(key)} in {args.before}, {meta_a.get(key)} in {args.after}. "
                          f"Record both runs with the same {key}.")
    cases = load_cases(args.cases, meta_b["store_len"])
    for path, run in ((args.before, before), (args.after, after)):
        wrong = [i for i in {**cases, **run} if i not in run or i not in cases or run[i]["kind"] != cases[i]["kind"]
                 or run[i]["input_sha256"] != case_fingerprint(cases[i])]
        if wrong:
            cid = wrong[0]
            why = ("is missing" if cid not in run else "has extra" if cid not in cases
                   else "has another kind for" if run[cid]["kind"] != cases[cid]["kind"]
                   else "searched a different query, prefix, or since date for")
            raise Problem(f"{path} {why} case {cid!r} ({len(wrong)} cases differ from {args.cases}). "
                          "Record both runs with this cases file.")
    report = build_report(cases, meta_b["mode"], before, after)
    print(json.dumps(report, indent=1) if args.json else render(report))


def cmd_record(args):
    record(args)
    print(f"Recorded every case in {args.out}. To compare against a baseline run, run: "
          f"{shlex.quote(SELF)} diff BASELINE.json {shlex.quote(args.out)} --cases {shlex.quote(args.cases)}")


def cmd_compare(args):
    with tempfile.TemporaryDirectory(prefix="memo-compare-") as tmp:
        out_dir = args.out_dir or tmp
        os.makedirs(out_dir, exist_ok=True)
        runs = [argparse.Namespace(**{**vars(args), "bin": binary, "out": os.path.join(out_dir, f"{name}.json")})
                for name, binary in (("before", args.before), ("after", args.after))]
        checked = [check_record(runs[0], (args.after, runs[1].out)),
                   check_record(runs[1], (args.before, runs[0].out))]
        for run, info in zip(runs, checked):
            record_checked(run, *info)
        diff(argparse.Namespace(before=runs[0].out, after=runs[1].out, cases=args.cases, json=args.json))


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Problem(f"{message}. Options: {', '.join(self._option_string_actions)}. For help, run: {self.prog} --help")


def positive(text):
    if not re.fullmatch(r"[1-9][0-9]{0,8}", text):
        raise argparse.ArgumentTypeError(f"{text!r} must be a whole number from 1, like 20")
    return int(text)


def main(argv):
    shape = {"formatter_class": argparse.RawDescriptionHelpFormatter, "allow_abbrev": False, "epilog": EPILOG}
    root = Parser(prog=SELF, usage=f"{SELF} {{record,diff,compare}} [options]", description=__doc__, **shape)
    commands = root.add_subparsers(dest="command", required=True, metavar="{record,diff,compare}")
    subs = {}
    for name, action, about in (
            ("record", cmd_record, "run every case on one memo binary and save the IDs it returns"),
            ("diff", diff, "report what changed between two saved runs"),
            ("compare", cmd_compare, "record two memo binaries, then diff them")):
        sub = subs[name] = commands.add_parser(name, prog=f"{SELF} {name}", help=about, description=about, **shape)
        sub.set_defaults(action=action)
        if name == "record":
            sub.add_argument("--bin", required=True, metavar="MEMO", help="the memo binary to run")
            sub.add_argument("--out", required=True, metavar="RUN.json", help="the run file to write; replaced if it exists")
        elif name == "diff":
            sub.add_argument("before", metavar="BEFORE.json")
            sub.add_argument("after", metavar="AFTER.json")
        else:
            sub.add_argument("--before", required=True, metavar="MEMO", help="the memo binary to compare against")
            sub.add_argument("--after", required=True, metavar="MEMO", help="the memo binary to judge")
            sub.add_argument("--out-dir", metavar="DIR", help="keep before.json and after.json in this directory")
        sub.add_argument("--cases", required=True, metavar="CASES.jsonl", help="the queries and their answers, as below")
        if name != "record":
            sub.add_argument("--json", action="store_true", help="print the report as JSON, with the scores of every case")
        if name != "diff":
            sub.add_argument("--store", required=True, metavar="DIR", help="the memory directory; it is copied, never changed")
            sub.add_argument("--mode", required=True, choices=("keyword", "hybrid"), help="keyword uses no model")
            sub.add_argument("--models", metavar="DIR", help="hybrid only: holds mdbr-leaf-ir; default $BLOODMEM_MODELS")
            sub.add_argument("--limit", type=positive, default=None, metavar="N", help="rows per recall page, from 1; default memo's own")
    parser = subs.get(argv[0], root) if argv else root
    if len(argv) < 2 and (not argv or parser is not root):
        parser.print_help()
        return
    # argparse reports a missing option before a mistyped one, which hides the typo.
    for arg in argv:
        if arg == "--":
            break
        if arg.startswith("-") and arg.split("=")[0] not in parser._option_string_actions:
            parser.error(f"{arg} is not an option of {parser.prog}")
    args = root.parse_args(argv)
    args.action(args)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main(sys.argv[1:])
    except Problem as e:
        sys.exit(str(e))
    except OSError as e:
        sys.exit(f"{e.filename or 'I/O error'}: {e.strerror or e}. Check the path and its permissions.")
    except KeyboardInterrupt:
        sys.exit("Interrupted before the work was done.")
