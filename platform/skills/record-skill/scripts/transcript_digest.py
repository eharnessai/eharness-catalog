#!/usr/bin/env python3
"""transcript_digest.py — compress a coding-agent session transcript into a short, skill-ready digest.

  transcript_digest.py list [--all] [--limit N]
      Sessions for the current project (newest first): id, start, end, prompts, first prompt.
      --all lists sessions of every project.
  transcript_digest.py digest <latest|SESSION_ID|path.jsonl> [--since ISO] [--until ISO]
                              [--from-marker TEXT] [--to-marker TEXT] [--sidechains]
                              [--max-chars N] [--no-text]
      Prints a markdown digest: user prompts, tool calls (one line each), failures,
      short assistant notes, and a summary of files touched and commands run.
      Secrets (API keys, tokens, passwords) are redacted.

Runtime sources, picked with --runtime claude-code|opencode|codex:
  claude-code  transcripts in ~/.claude/projects/<project-dir-with-dashes>/<session>.jsonl
               (override with CLAUDE_TRANSCRIPTS_DIR)
  opencode     SQLite store ~/.local/share/opencode/opencode.db (override with OPENCODE_DB);
               read-only access, only the session/message/part tables are read;
               profile opencode-v1-sqlite (opencode <=1.x), V2 storage is refused
  codex        rollout JSONL files under $CODEX_HOME/sessions (default ~/.codex);
               profile codex-rollout v1: main CLI sessions, plain jsonl only,
               unknown record types are skipped but counted in the digest header
  kilo         SQLite store ~/.local/share/kilo/kilo.db (override with KILO_DB);
               profile kilocode-v1-sqlite — same V1 family as opencode, shared adapter
With exactly one source present it is auto-detected; with several present --runtime is
required (fail fast — a silent default would digest the wrong session).
Python 3 standard library only.
"""
import glob
import json
import os
import re
import sqlite3
import sys
from collections import Counter, OrderedDict
from datetime import datetime, timezone

BASE = os.environ.get("CLAUDE_TRANSCRIPTS_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "projects")
OPENCODE_DB = os.environ.get("OPENCODE_DB") or os.path.join(os.path.expanduser("~"), ".local", "share", "opencode", "opencode.db")
KILO_DB = os.environ.get("KILO_DB") or os.path.join(os.path.expanduser("~"), ".local", "share", "kilo", "kilo.db")
CD_PREFIX = re.compile(r"^(cd\s+\S+\s*(&&|;)\s*)+")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
TAGS = re.compile(r"</?(command-name|command-message|command-args|local-command-stdout)[^>]*>")
SECRETS = [
    (re.compile(r"\b(sk-[A-Za-z0-9_-]{16,}|sk-ant-[A-Za-z0-9_-]{16,})"), "<redacted-key>"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), "<redacted-token>"),
    (re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b"), "<redacted-aws-key>"),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), "<redacted-slack-token>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{16,}"), r"\1 <redacted>"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token|client[_-]?secret)(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|\S+)"),
     r"\1\2<redacted>"),
    (re.compile(r"(?i)(://[^/\s:@]+:)[^@\s/]+@"), r"\1<redacted>@"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"), "<redacted-jwt>"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), "<redacted-private-key>"),
]


def redact(s):
    for rx, rep in SECRETS:
        s = rx.sub(rep, s)
    return s


def project_dir_for(path):
    return os.path.join(BASE, re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path)))


def parse_ts(s):
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def read_jsonl(path, skipped=None):
    with open(path, encoding="utf-8", errors="replace") as fh:
        for n, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                if skipped is not None:
                    skipped.append(n)
                continue
            if isinstance(o, dict):
                yield o


def user_text(msg):
    """Text a human typed in a user message (not tool results), with system reminders removed."""
    c = msg.get("content") if isinstance(msg, dict) else None
    parts = []
    if isinstance(c, str):
        parts.append(c)
    elif isinstance(c, list):
        for b in c:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(b.get("text", ""))
    t = TAGS.sub("", REMINDER.sub("", "\n".join(parts))).strip()
    return t


def session_files(all_projects=False):
    if all_projects:
        files = glob.glob(os.path.join(BASE, "*", "*.jsonl"))
    else:
        d = project_dir_for(os.getcwd())
        files = glob.glob(os.path.join(d, "*.jsonl"))
        if not files:      # unusual dir naming: fall back to matching the cwd field
            cwd = os.path.abspath(os.getcwd())
            for f in glob.glob(os.path.join(BASE, "*", "*.jsonl")):
                for o in read_jsonl(f):
                    if "cwd" in o:
                        if os.path.abspath(o["cwd"]) == cwd:
                            files.append(f)
                        break
    return sorted(files, key=os.path.getmtime, reverse=True)


# ------------------------------------------------------------------ runtime resolution
def cc_present():
    return bool(glob.glob(os.path.join(BASE, "*", "*.jsonl")))


def oc_present():
    return os.path.isfile(OPENCODE_DB)


def kilo_present():
    return os.path.isfile(KILO_DB)


def resolve_runtime(explicit):
    """Pick the session source. Fail fast instead of silently digesting the wrong one."""
    sources = {"claude-code": cc_present(), "opencode": oc_present(), "codex": codex_present(), "kilo": kilo_present()}
    if explicit:
        if explicit not in sources:
            raise ValueError(f"unknown --runtime {explicit} (claude-code|opencode|codex|kilo)")
        if not sources[explicit]:
            raise ValueError(f"--runtime {explicit}: no sessions found")
        return explicit
    found = [name for name, ok in sources.items() if ok]
    if not found:
        raise ValueError("no sessions found for any runtime (claude-code|opencode|codex|kilo)")
    if len(found) > 1:
        raise ValueError(f"several runtimes have sessions ({', '.join(found)}); pass --runtime claude-code|opencode|codex|kilo")
    return found[0]


# ------------------------------------------------------------------ opencode adapter
# Normalizes opencode's SQLite store into the Claude-Code-shaped records the digest
# loop consumes, so the timeline pipeline below stays single-format. Read-only.
OC_TOOLS = {"bash": "Bash", "read": "Read", "edit": "Edit", "write": "Write",
            "grep": "Grep", "glob": "Glob", "task": "Task", "webfetch": "WebFetch",
            "skill": "Skill", "todowrite": "TodoWrite"}


# Shared V1-family adapter config: opencode and kilo use the same store schema,
# so both go through these functions — no runtime-specific parser copies.
OC_ADAPTERS = {
    "opencode": {"db": OPENCODE_DB, "profile": "opencode-v1-sqlite", "part_service": set()},
    "kilo": {"db": KILO_DB, "profile": "kilocode-v1-sqlite", "part_service": {"step-start", "step-finish"}},
}


def oc_connect(db):
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True)


OC_EXPECTED = {"session": {"id", "parent_id", "directory", "title", "time_updated"},
               "message": {"id", "session_id", "time_created", "data"},
               "part": {"id", "message_id", "data"}}


def oc_schema_guard(con, profile):
    """This reader is the opencode-v1-sqlite profile (opencode <=1.x): V1 tables
    session/message/part. V2 storage (session_message/session_v2) can coexist with
    stale-looking V1 tables — reading them would silently yield partial history."""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "session_v2" in tables:
        raise ValueError(f"V2 storage detected (session_v2 table): this reader is the "
                         f"{profile} profile; pin the runtime to its 1.x line or extend the adapter")
    if "session_message" in tables and con.execute("SELECT COUNT(*) FROM session_message").fetchone()[0] > 0:
        raise ValueError(f"V2 storage detected (session_message has rows): this reader is the "
                         f"{profile} profile; pin the runtime to its 1.x line or extend the adapter")
    for t, expected in OC_EXPECTED.items():
        if t not in tables:
            raise ValueError(f"schema drift: table {t} missing (profile {profile})")
        cols = {c[1] for c in con.execute(f"PRAGMA table_info({t})")}
        missing = expected - cols
        if missing:
            raise ValueError(f"schema drift: {t} missing columns {sorted(missing)} (profile {profile})")


def ms_iso(ms):
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def oc_sessions(rt, all_projects=False, sidechains=False):
    """(id, directory, title, time_updated) newest first; top-level only by default."""
    cfg = OC_ADAPTERS[rt]
    con = oc_connect(cfg["db"])
    try:
        oc_schema_guard(con, cfg["profile"])
        q = "SELECT id, directory, title, time_updated FROM session"
        if not sidechains:
            q += " WHERE parent_id IS NULL"
        q += " ORDER BY time_updated DESC"
        rows = con.execute(q).fetchall()
    finally:
        con.close()
    if not all_projects:
        cwd = os.path.abspath(os.getcwd())
        rows = [r for r in rows if r[1] and os.path.abspath(r[1]) == cwd]
    return rows


def oc_record(role, ts, blocks):
    return {"type": role, "timestamp": ts, "message": {"content": blocks},
            "isMeta": False, "isSidechain": False}


def oc_load_records(rt, session_id):
    """CC-shaped records + (root, stats) for one V1-family session (by exact id)."""
    cfg = OC_ADAPTERS[rt]
    con = oc_connect(cfg["db"])
    try:
        oc_schema_guard(con, cfg["profile"])
        row = con.execute("SELECT directory FROM session WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise ValueError(f"no {rt} session {session_id}")
        root = row[0] or ""
        recs = []
        stats = {"service_parts": 0, "unknown_parts": Counter()}
        for mid, mts, mdata in con.execute(
                "SELECT id, time_created, data FROM message WHERE session_id = ? ORDER BY time_created", (session_id,)):
            m = json.loads(mdata)
            parts = con.execute(
                "SELECT data FROM part WHERE message_id = ? ORDER BY time_created", (mid,)).fetchall()
            texts, tools, errors = [], [], []
            for (pdata,) in parts:
                p = json.loads(pdata)
                ptype = p.get("type")
                if ptype == "text" and not p.get("synthetic"):
                    texts.append({"type": "text", "text": p.get("text", "")})
                elif ptype in cfg["part_service"]:
                    stats["service_parts"] += 1
                elif ptype == "tool":
                    st = p.get("state") or {}
                    inp = dict(st.get("input") or {})
                    for k, v in list(inp.items()):  # opencode camelCase → CC snake_case
                        if k.endswith("Path"):
                            inp[k[:-4] + "_path"] = v
                    tools.append({"type": "tool_use", "id": p.get("callID"),
                                  "name": OC_TOOLS.get(str(p.get("tool", "?")).lower(), str(p.get("tool", "?")).capitalize()),
                                  "input": inp})
                    if st.get("status") == "error":
                        err = st.get("error") or st.get("output") or st.get("metadata") or "error"
                        errors.append((p.get("callID"), str(err)))
                elif ptype is not None:
                    stats["unknown_parts"][str(ptype)] += 1
            ts = ms_iso(mts)
            role = m.get("role", "user")
            if role == "assistant":
                if texts or tools:
                    recs.append(oc_record("assistant", ts, texts + tools))
                for err_id, err in errors:  # synthesized tool_result: reuses the existing failure path
                    recs.append(oc_record("user", ts, [{"type": "tool_result", "tool_use_id": err_id,
                                                        "is_error": True, "content": err}]))
            else:
                if texts:
                    recs.append(oc_record("user", ts, texts))
        return root, recs, stats
    finally:
        con.close()



# ------------------------------------------------------------------ codex adapter
# codex-rollout profile v1: plain JSONL rollouts of main CLI sessions from
# $CODEX_HOME/sessions. Compressed rollouts, archived_sessions and reference-based
# histories are refused, not guessed. Unknown record types are skipped but counted
# in the digest header — partial coverage stays visible, never silent.
CODEX_HOME = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
CX_NAME_MAP = {"exec_command": "Bash", "update_plan": "TodoWrite", "spawn_agent": "Agent",
               "write_stdin": "Stdin", "web_search_call": "WebSearch"}
CX_SERVICE = {"event_msg", "turn_context", "world_state"}
# injected user-message wrappers (env context, AGENTS.md, aborted turns) — not human prompts
CX_SKIP_PREFIXES = ("<environment_context>", "<turn_aborted>", "<subagent_notification>",
                    "<recommended_plugins>", "<user_instructions>", "# AGENTS.md instructions",
                    "# Context from my IDE setup:")
CX_ROLLOUT_RX = re.compile(r"rollout-(\d{4}-\d{2}-\d{2})T(\d{2})-(\d{2})-(\d{2})-([0-9a-f-]{36})\.jsonl$")


def codex_present():
    return bool(glob.glob(os.path.join(CODEX_HOME, "sessions", "**", "*.jsonl"), recursive=True))


def cx_rollout_files():
    files = sorted(glob.glob(os.path.join(CODEX_HOME, "sessions", "**", "*.jsonl"), recursive=True))
    zst = len(glob.glob(os.path.join(CODEX_HOME, "sessions", "**", "*.jsonl.zst"), recursive=True))
    return files, zst


def cx_first_meta(path):
    """Identity = the FIRST session_meta of a file; later metas are inherited copies.
    Trap (seen live): a child rollout's first meta carries the PARENT session_id;
    the child's own id is the `id` field, equal to the filename uuid."""
    for o in read_jsonl(path):
        if o.get("type") == "session_meta":
            return o.get("payload") or {}
    return None


def cx_identity(path):
    """(meta, is_child, sid, stem). sid: own filename uuid for children, else
    meta session_id — never the inherited parent id."""
    meta = cx_first_meta(path)
    m = CX_ROLLOUT_RX.search(os.path.basename(path))
    stem = m.group(5) if m else os.path.splitext(os.path.basename(path))[0]
    is_child = bool(meta and (meta.get("parent_thread_id") or meta.get("forked_from_id")
                              or meta.get("thread_source") == "subagent"))
    sid = stem if is_child else ((meta or {}).get("session_id") or (meta or {}).get("id") or stem)
    return meta or {}, is_child, sid, stem


def cx_strip_cmd(argv):
    argv = [str(a) for a in argv]
    while argv and argv[0] in ("bash", "sh", "-lc", "-cu", "-c"):
        argv.pop(0)
    return " ".join(argv)


def cx_load_records(path):
    """CC-shaped records + (identity, root, stats) for one codex rollout file."""
    stats = {"unknown": Counter(), "compacted": 0, "unpaired": 0, "later_metas": 0, "service": 0}
    identity, root, recs = None, "", []
    pending, dropped, err_pairs = {}, set(), set()
    for o in read_jsonl(path):
        t = o.get("type")
        ts = o.get("timestamp")
        p = o.get("payload") or {}
        if t == "session_meta":
            if identity is None:
                identity, root = p, p.get("cwd") or ""
            else:
                stats["later_metas"] += 1
            continue
        if t == "compacted":
            stats["compacted"] += 1
            continue
        if t in CX_SERVICE:
            stats["service"] += 1
            continue
        if t != "response_item":
            stats["unknown"][str(t)] += 1
            continue
        pt = p.get("type")
        if pt == "message":
            role = p.get("role")
            blocks = [b.get("text", "") for b in (p.get("content") or [])
                      if isinstance(b, dict) and b.get("type") in ("input_text", "text")]
            blocks = [b for b in blocks if b]
            if role == "user":
                kept = [b for b in blocks if not b.lstrip().startswith(CX_SKIP_PREFIXES)]
                if kept:
                    blocks = kept  # real prompt often rides after an injected context block
                else:
                    stats["service"] += 1
                    continue
            if role in ("user", "assistant") and blocks:
                recs.append(oc_record(role, ts, [{"type": "text", "text": "\n".join(blocks)}]))
            else:
                stats["service"] += 1
        elif pt == "reasoning":
            stats["service"] += 1
        elif pt == "function_call":
            name, call_id = str(p.get("name", "?")), p.get("call_id")
            try:
                inp = json.loads(p["arguments"]) if isinstance(p.get("arguments"), str) else (p.get("arguments") or {})
            except ValueError:
                stats["unknown"]["arguments:" + name] += 1
                inp = {}
            mapped = CX_NAME_MAP.get(name, name.capitalize())
            if mapped == "Bash":
                argv = inp.get("cmd") or []
                wd = inp.get("workdir")
                inp = {"command": cx_strip_cmd(argv if isinstance(argv, list) else [argv])}
                if wd:
                    inp["workdir"] = wd
            if mapped == "TodoWrite" or describe_call(mapped, inp) is None:
                dropped.add(call_id)
                continue
            d = redact(describe_call(mapped, inp))
            if call_id:
                pending[call_id] = d
            recs.append(oc_record("assistant", ts, [{"type": "tool_use", "id": call_id,
                                                     "name": mapped, "input": inp}]))
        elif pt == "custom_tool_call":
            call_id, name = p.get("call_id"), str(p.get("name", "?"))
            if str(p.get("status", "completed")) != "completed":
                err_pairs.add(call_id)
            d = redact(describe_call(name.capitalize(), p.get("input") or {}))
            if d is None:
                dropped.add(call_id)
                continue
            if call_id:
                pending[call_id] = d
            recs.append(oc_record("assistant", ts, [{"type": "tool_use", "id": call_id,
                                                     "name": name.capitalize(), "input": p.get("input") or {}}]))
        elif pt in ("function_call_output", "custom_tool_call_output", "tool_search_output"):
            call_id = p.get("call_id") or p.get("id")
            if call_id in dropped:
                continue
            if call_id not in pending:
                stats["unpaired"] += 1
                continue
            if call_id in err_pairs:  # only structurally marked failures render as ✗
                out = p.get("output")
                out = out if isinstance(out, str) else json.dumps(out)
                recs.append(oc_record("user", ts, [{"type": "tool_result", "tool_use_id": call_id,
                                                    "is_error": True, "content": str(out)[:2000]}]))
        elif pt in ("web_search_call", "tool_search_call"):
            recs.append(oc_record("assistant", ts, [{"type": "tool_use", "id": p.get("id"),
                                                     "name": CX_NAME_MAP.get(pt, pt.capitalize()),
                                                     "input": {}}]))
        else:
            stats["unknown"][str(pt)] += 1
    return identity, root, recs, stats


def cx_coverage(stats):
    parts = []
    for k in ("compacted", "unpaired", "later_metas", "service"):
        if stats.get(k):
            parts.append(f"{k}={stats[k]}")
    if stats.get("unknown"):
        kinds = ", ".join(sorted(stats["unknown"]))
        parts.append(f"unknown={sum(stats['unknown'].values())} ({kinds})")
    return "Coverage: " + " ".join(parts) if parts else ""


# ------------------------------------------------------------------ list
def cmd_list(argv, runtime):
    all_p = "--all" in argv
    sidechains = "--sidechains" in argv
    limit = 20
    if "--limit" in argv:
        limit = int(argv[argv.index("--limit") + 1])
    if runtime in OC_ADAPTERS:
        return cmd_list_oc_adapter(runtime, all_p, limit, sidechains)
    if runtime == "codex":
        return cmd_list_codex(all_p, limit, sidechains)
    files = session_files(all_p)[:limit]
    if not files:
        print(f"no sessions found under {BASE} for {'any project' if all_p else os.getcwd()}")
        return 1
    for f in files:
        first, start, end, prompts, skipped = "", None, None, 0, []
        for o in read_jsonl(f, skipped):
            ts = parse_ts(o.get("timestamp"))
            if ts:
                start = start or ts
                end = ts
            if o.get("type") == "user" and not o.get("isMeta") and not o.get("isSidechain"):
                t = user_text(o.get("message"))
                if t:
                    prompts += 1
                    first = first or t.splitlines()[0][:80]
        sid = os.path.splitext(os.path.basename(f))[0]
        fmt = lambda d: d.strftime("%Y-%m-%d %H:%M") if d else "?"
        proj = f"  [{os.path.basename(os.path.dirname(f))}]" if all_p else ""
        print(f"{sid}  {fmt(start)} → {fmt(end)}  prompts={prompts}  \"{redact(first)}\"{proj}")
    return 0


def cmd_list_oc_adapter(rt, all_p, limit, sidechains=False):
    cfg = OC_ADAPTERS[rt]
    rows = oc_sessions(rt, all_p, sidechains)[:limit]
    if not rows:
        print(f"no {rt} sessions found in {cfg['db']} for {'any project' if all_p else os.getcwd()}")
        return 1
    fmt = lambda d: datetime.fromtimestamp(d / 1000, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
    for sid, directory, title, t_updated in rows:
        _, recs, _stats = oc_load_records(rt, sid)
        prompts, first = 0, ""
        for o in recs:
            if o["type"] == "user":
                t = user_text(o["message"])
                if t:
                    prompts += 1
                    first = first or t.splitlines()[0][:80]
        proj = f"  [{directory}]" if all_p else ""
        print(f"{sid}  {fmt(t_updated)}  prompts={prompts}  \"{redact(first or title)[:80]}\"{proj}")
    return 0


def cmd_list_codex(all_p, limit, sidechains=False):
    files, zst = cx_rollout_files()
    cwd = os.path.abspath(os.getcwd())
    rows = []
    for f in files:
        meta, is_child, sid, stem = cx_identity(f)
        if is_child and not sidechains:
            continue
        if not all_p and meta.get("cwd") and os.path.abspath(meta["cwd"]) != cwd:
            continue
        rows.append((f, sid, meta, stem))
    rows = rows[-limit:]
    if not rows:
        print(f"no codex sessions found under {CODEX_HOME}/sessions for {'any project' if all_p else cwd}")
        return 1
    for f, sid, meta, stem in rows:
        _, root, recs, _ = cx_load_records(f)
        prompts, first = 0, ""
        for o in recs:
            if o["type"] == "user":
                t = user_text(o["message"])
                if t:
                    prompts += 1
                    first = first or t.splitlines()[0][:80]
        date = (CX_ROLLOUT_RX.search(os.path.basename(f)) or [None, "?"])[1]
        proj = f"  [{meta.get('cwd') or root or '?'}]" if all_p else ""
        print(f"{sid}  {date}  prompts={prompts}  \"{redact(first or meta.get('originator', ''))[:80]}\"{proj}")
    if zst:
        print(f"({zst} compressed rollout(s) skipped — .zst unsupported in codex-rollout v1)")
    return 0


# ------------------------------------------------------------------ digest
def describe_call(name, inp):
    if not isinstance(inp, dict):
        return name
    g = inp.get
    if name == "Bash":
        cmd = str(g("command", "")).strip()
        first = cmd.splitlines()[0] if cmd else ""
        more = f"  (+{cmd.count(chr(10))} lines)" if "\n" in cmd else ""
        bg = " [background]" if g("run_in_background") else ""
        wd = f"  [in {g('workdir')}]" if g("workdir") else ""
        return f"Bash{bg}: {first[:180]}{more}{wd}"
    if name in ("Read",):
        rng = f":{g('offset')}+{g('limit')}" if g("offset") or g("limit") else ""
        return f"Read {g('file_path')}{rng}"
    if name == "Write":
        n = str(g("content", "")).count("\n") + 1
        return f"Write {g('file_path')} ({n} lines)"
    if name in ("Edit", "MultiEdit"):
        return f"Edit {g('file_path')}"
    if name == "NotebookEdit":
        return f"NotebookEdit {g('notebook_path')}"
    if name == "Grep":
        return f"Grep '{g('pattern')}' in {g('path') or '.'}" + (f" ({g('glob')})" if g("glob") else "")
    if name == "Glob":
        return f"Glob {g('pattern')}" + (f" in {g('path')}" if g("path") else "")
    if name in ("WebFetch",):
        return f"WebFetch {g('url')}"
    if name == "WebSearch":
        return f"WebSearch '{g('query')}'"
    if name in ("Agent", "Task"):
        return f"Agent[{g('subagent_type') or 'general'}]: {g('description') or str(g('prompt', ''))[:80]}"
    if name == "Skill":
        return f"Skill {g('skill')}" + (f" {g('args')}" if g("args") else "")
    if name in ("TodoWrite", "TaskCreate", "TaskUpdate"):
        return None   # bookkeeping, not part of the procedure
    keys = ", ".join(f"{k}={str(v)[:40]}" for k, v in list(inp.items())[:3])
    return f"{name}({keys})"


def result_error(block, tool_use_result):
    if block.get("is_error"):
        c = block.get("content")
        if isinstance(c, list):
            c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
        return str(c or "error").strip()
    if isinstance(tool_use_result, dict) and tool_use_result.get("interrupted"):
        return "interrupted"
    return None


def cmd_digest(argv, runtime="claude-code"):
    opts = {"since": None, "until": None, "from-marker": None, "to-marker": None, "max-chars": "12000"}
    flags = {"--sidechains": False, "--no-text": False}
    pos, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a in flags:
            flags[a] = True
        elif a.startswith("--") and a[2:] in opts:
            opts[a[2:]] = argv[i + 1]
            i += 1
        else:
            pos.append(a)
        i += 1
    if len(pos) != 1:
        print("usage: transcript_digest.py digest <latest|SESSION_ID|path.jsonl> [options]", file=sys.stderr)
        return 2
    target = pos[0]
    path = None
    root, label, coverage_note = "", "", ""
    if runtime in OC_ADAPTERS:
        if target == "latest":
            rows = oc_sessions(runtime, sidechains=flags["--sidechains"])
            if not rows:
                print(f"no {runtime} sessions for this project in {OC_ADAPTERS[runtime]['db']}", file=sys.stderr)
                return 1
            sid = rows[0][0]
        elif os.path.isfile(target):
            print(f"{runtime} digests sessions by id, not transcript files", file=sys.stderr)
            return 2
        else:
            hits = [r[0] for r in oc_sessions(runtime, all_projects=True, sidechains=True) if r[0].startswith(target)]
            if len(hits) != 1:
                print(f"{'no' if not hits else 'ambiguous'} {runtime} session match for {target}", file=sys.stderr)
                return 1
            sid = hits[0]
        root, recs, oc_stats = oc_load_records(runtime, sid)
        label = sid
        cov = []
        if oc_stats.get("service_parts"):
            cov.append(f"service_parts={oc_stats['service_parts']}")
        if oc_stats.get("unknown_parts"):
            kinds = ", ".join(sorted(oc_stats["unknown_parts"]))
            cov.append(f"unknown_parts={sum(oc_stats['unknown_parts'].values())} ({kinds})")
        if cov:
            coverage_note = "Coverage: " + " ".join(cov)
    elif runtime == "codex":
        files, zst = cx_rollout_files()
        coverage_note = ""
        if os.path.isfile(target) or target.endswith(".zst"):
            if target.endswith(".zst"):
                print("compressed rollouts are unsupported in codex-rollout v1", file=sys.stderr)
                return 2
            path = target
        elif target == "latest":
            path = None
            for f in files:  # sorted chronological → last match is newest
                meta, is_child, _sid, _stem = cx_identity(f)
                if is_child and not flags["--sidechains"]:
                    continue
                if meta.get("cwd") and os.path.abspath(meta["cwd"]) != os.path.abspath(os.getcwd()):
                    continue
                path = f
            if not path:
                print(f"no codex sessions for this project under {CODEX_HOME}/sessions", file=sys.stderr)
                return 1
        else:
            hits = []
            for f in files:
                meta, is_child, sid, stem = cx_identity(f)
                if sid.startswith(target) or stem.startswith(target):
                    hits.append((f, meta, sid))
            if not hits:
                for zf in glob.glob(os.path.join(CODEX_HOME, "sessions", "**", "*.jsonl.zst"), recursive=True):
                    zm = CX_ROLLOUT_RX.search(os.path.basename(zf))
                    if (zm and zm.group(5).startswith(target)) or target in os.path.basename(zf):
                        print(f"{os.path.basename(zf)} is a compressed rollout — unsupported in codex-rollout v1", file=sys.stderr)
                        return 2
            if len(hits) != 1:
                hint = " (archived_sessions are not scanned in codex-rollout v1)" if not hits else ""
                print(f"{'no' if not hits else 'ambiguous'} codex session match for {target}{hint}", file=sys.stderr)
                return 1
            path, meta, sid = hits[0]
        identity, root, recs, stats = cx_load_records(path)
        _meta, _child, sid, _stem = cx_identity(path)
        label = sid
        coverage_note = cx_coverage(stats)
    else:
        if target == "latest":
            files = session_files()
            if not files:
                print("no sessions for this project", file=sys.stderr)
                return 1
            path = files[0]
        elif os.path.isfile(target):
            path = target
        else:
            hits = glob.glob(os.path.join(BASE, "*", f"{target}*.jsonl"))
            if len(hits) != 1:
                print(f"{'no' if not hits else 'ambiguous'} session match for {target}", file=sys.stderr)
                return 1
            path = hits[0]

    since, until = parse_ts(opts["since"]), parse_ts(opts["until"])
    if runtime == "claude-code":
        skipped = []
        recs = list(read_jsonl(path, skipped))
        root = next((o["cwd"] for o in recs if isinstance(o.get("cwd"), str)), "")
        label = os.path.splitext(os.path.basename(path))[0]
        if skipped:
            label += f" (skipped {len(skipped)} corrupt lines)"

    def short(p):
        p = str(p)
        if root and p.startswith(root.rstrip("/") + "/"):
            return p[len(root.rstrip("/")) + 1:]
        return p

    # marker window: from the LAST user prompt containing from-marker
    start_i, end_i = 0, len(recs)
    if opts["from-marker"]:
        idx = [k for k, o in enumerate(recs) if o.get("type") == "user"
               and opts["from-marker"].lower() in user_text(o.get("message")).lower()]
        if not idx:
            print(f"marker not found: {opts['from-marker']}", file=sys.stderr)
            return 1
        start_i = idx[-1]
    if opts["to-marker"]:
        for k in range(start_i + 1, len(recs)):
            o = recs[k]
            if o.get("type") == "user" and opts["to-marker"].lower() in user_text(o.get("message")).lower():
                end_i = k + 1
                break

    lines, pending = [], {}
    files_written, files_edited, files_read = OrderedDict(), OrderedDict(), Counter()
    commands, failures, prompts = Counter(), 0, 0
    last_kind, run_tool, run_count = None, None, 0

    def flush_run():
        nonlocal run_tool, run_count
        if run_tool and run_count > 1:
            lines.append(f"   (… {run_count - 1} more {run_tool} calls)")
        run_tool, run_count = None, 0

    for o in recs[start_i:end_i]:
        ts = parse_ts(o.get("timestamp"))
        if since and ts and ts < since:
            continue
        if until and ts and ts > until:
            continue
        if o.get("isSidechain") and not flags["--sidechains"]:
            continue
        if o.get("isMeta"):
            continue
        t, msg = o.get("type"), o.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None

        if t == "user":
            t_txt = user_text(msg)
            if t_txt:
                flush_run()
                prompts += 1
                tag = "U" if last_kind in (None, "user") else "U (after actions)"
                body = redact(t_txt)
                if len(body) > 600:
                    body = body[:600] + " …"
                lines.append(f"\n**{tag}:** {body}")
                last_kind = "user"
            if isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        err = result_error(b, o.get("toolUseResult"))
                        if err:
                            flush_run()
                            failures += 1
                            call = pending.get(b.get("tool_use_id"), "?")
                            el = [x.strip() for x in err.splitlines() if x.strip()]
                            first = redact(" | ".join(el[:2]) if el else err)[:200]
                            lines.append(f"   ✗ failed ({call[:60]}): {first}")
        elif t == "assistant" and isinstance(content, list):
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and not flags["--no-text"]:
                    txt = b.get("text", "").strip()
                    if txt:
                        flush_run()
                        first = txt.splitlines()[0]
                        lines.append(f"   _A: {redact(first[:200])}{' …' if len(txt) > len(first) else ''}_")
                elif b.get("type") == "tool_use":
                    name, inp = b.get("name", "?"), b.get("input") or {}
                    d = describe_call(name, inp)
                    if d is None:
                        continue
                    d = redact(d)
                    pending[b.get("id")] = d
                    if isinstance(inp, dict):
                        fp = inp.get("file_path") or inp.get("notebook_path")
                        if name == "Write" and fp:
                            files_written[fp] = 1
                        elif name in ("Edit", "MultiEdit", "NotebookEdit") and fp:
                            files_edited[fp] = 1
                        elif name == "Read" and fp:
                            files_read[fp] += 1
                        if name == "Bash":
                            c = str(inp.get("command", "")).strip().splitlines()
                            if c:
                                c0 = CD_PREFIX.sub("", c[0])
                                commands[redact(c0)[:90]] += 1
                    if name in ("Read", "Grep", "Glob") and run_tool == name:
                        run_count += 1
                        continue
                    flush_run()
                    if name in ("Read", "Grep", "Glob"):
                        run_tool, run_count = name, 1
                    lines.append(f"   → {d}")
                    last_kind = "tool"
    flush_run()

    head = [f"# Session digest — {label}" + (f" (cwd {root})" if root else ""),
            f"prompts={prompts} failures={failures} files_written={len(files_written)} "
            f"files_edited={len(files_edited)} distinct_commands={len(commands)}"]
    if files_written:
        head.append("**Created:** " + ", ".join(short(f) for f in files_written))
    if files_edited:
        head.append("**Edited:** " + ", ".join(short(f) for f in files_edited))
    if commands:
        head.append("**Commands (count):** " + " · ".join(f"`{c}`×{n}" if n > 1 else f"`{c}`"
                                                         for c, n in commands.most_common(15)))
    if files_read:
        head.append("**Most read:** " + ", ".join(f"{short(f)}×{n}" for f, n in files_read.most_common(8)))
    if coverage_note:
        head.append(coverage_note)
    head.append("\n## Timeline")
    out = "\n".join(head + lines)
    limit = int(opts["max-chars"])
    if len(out) > limit:
        keep = limit // 2
        out = out[:keep] + f"\n\n… [{len(out) - limit} chars cut from the middle; narrow with --since/--from-marker] …\n\n" + out[-keep:]
    print(out)
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 2
    runtime, rest, i = None, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--runtime":
            if i + 1 >= len(argv):
                print("--runtime needs a value (claude-code|opencode|codex|kilo)", file=sys.stderr)
                return 2
            runtime = argv[i + 1]
            i += 2
            continue
        if a.startswith("--runtime="):
            runtime = a.split("=", 1)[1]
            i += 1
            continue
        rest.append(a)
        i += 1
    try:
        runtime = resolve_runtime(runtime)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        if rest and rest[0] == "list":
            return cmd_list(rest[1:], runtime)
        if rest and rest[0] == "digest":
            return cmd_digest(rest[1:], runtime)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(f"unknown command {rest[0] if rest else '?'}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
