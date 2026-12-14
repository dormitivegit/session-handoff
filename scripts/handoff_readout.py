#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import sys
import time
from collections import Counter
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
TRANSCRIPT_ROOTS: list = []


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


LD = _load("lesson_detectors")
LP = _load("lesson_patterns")

SWITCH = re.compile(r'切窗|落盘\s*handoff|落\s*handoff|写交接|落盘交接|冷启动词|启动词|写\s*handoff|生成\s*handoff', re.I)
RESTATE = re.compile(r'我说过|说了很多次|说过很多|提醒过|讲过|还是那句话|之前.{0,6}(提|说|讲|告知)过|不再重复|反复提醒|我已经.{0,8}告知|多次提及|多次和你')
HANDOFF_NAME = re.compile(r'HANDOFF_[A-Za-z0-9_.\-]+?\.md(?![.\w])')
DERIVED_NAME = re.compile(r'\.(?:receipt|SUPPLEMENT)(?:[._][A-Za-z0-9_\-]+)*\.md$')
OPENING_TOKEN = re.compile(r"`([^`\n]+)`|\"([^\"\n]+)\"|'([^'\n]+)'|「([^」\n]+)」|<([^>\n]+)>|([^\s`\"'<>「」（）()[\]，。:：]+)")
E3B_MIN_OPP = 20
NOT_HUMAN_PREFIX = ('<local-command', '<command-name>', '<system-reminder>', '<task-notification', '<bash-', 'Caveat:')


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def snapshot(path: Path, n: "int | None"):
    raw = path.read_bytes().split(b"\n")
    complete = raw[:-1]
    n = len(complete) if n is None else min(n, len(complete))
    body = b"".join(x + b"\n" for x in complete[:n])
    recs = []
    for x in complete[:n]:
        try:
            recs.append(json.loads(x))
        except Exception:
            continue
    return n, hashlib.sha256(body).hexdigest(), recs


class Window:
    def __init__(self, recs):
        self.first = next((r.get("timestamp") for r in recs if r.get("timestamp")), "")
        self.as_of = ""
        self.tools = []
        self.recs = []
        self.humans = []
        self.human_context = []
        self.start = ""
        self.cwd_moves = []
        self.env_seen = False
        self.tool_ids = []
        self.tool_cwds = []
        self.tool_records = []
        self.tool_results = {}
        kinds = {r.get("type") for r in recs}
        if any(r.get("type") in ("user", "assistant") and "message" in r for r in recs):
            self.host = "supported"
        elif kinds & {"session_meta", "response_item", "event_msg", "turn_context"}:
            self.host = "rollout"
        else:
            self.host = "unknown"
        cwd = ""
        for record, r in enumerate(recs, 1):
            if r.get("timestamp"):
                self.as_of = r["timestamp"]
            side = bool(r.get("isSidechain"))
            at = r.get("attachment") or {}
            if r.get("type") == "attachment" and not side and at.get("type") == "environment":
                wd = (at.get("snapshot") or {}).get("workingDirectory") or ""
                ch = [c for c in at.get("changes") or [] if c.get("field") == "workingDirectory"]
                if not self.env_seen:
                    self.start = (ch[0].get("from") if ch else wd) or wd
                self.env_seen = True
                cwd = wd or (ch[-1].get("to") or "" if ch else cwd)
                if ch and wd:
                    self.cwd_moves.append(wd)
            t = r.get("type")
            if t == "assistant" and not side:
                m = r.get("message") or {}
                tus = [b for b in (m.get("content") or []) if isinstance(b, dict) and b.get("type") == "tool_use"]
                self.recs.append((m.get("id"), (m.get("usage") or {}).get("output_tokens") or 0,
                                  [(b.get("name"), json.dumps(b.get("input"), ensure_ascii=False)) for b in tus]))
                for b in tus:
                    self.tools.append((r.get("timestamp") or "", b.get("name"), b.get("input") or {}))
                    self.tool_ids.append(b.get("id"))
                    self.tool_cwds.append(cwd)
                    self.tool_records.append(record)
            elif t == "attachment" and not side and at.get("type") == "queued_command":
                o = at.get("origin")
                if (at.get("commandMode") or "prompt") == "prompt" and (not isinstance(o, dict) or o.get("kind") == "human"):
                    txt = at.get("prompt") if isinstance(at.get("prompt"), str) else ""
                    if txt and not txt.lstrip().startswith(NOT_HUMAN_PREFIX):
                        self.humans.append((r.get("timestamp") or "", txt))
                        self.human_context.append((record, cwd))
            elif t == "user" and not side and not r.get("isMeta"):
                c = (r.get("message") or {}).get("content")
                if isinstance(c, str):
                    txt, tr = c, False
                else:
                    txt, tr = "", False
                    results = [b for b in c or [] if isinstance(b, dict) and b.get("type") == "tool_result"]
                    details = r.get("toolUseResult") if len(results) == 1 else None
                    for b in c or []:
                        if isinstance(b, dict) and b.get("type") == "text":
                            txt += b.get("text") or ""
                        elif isinstance(b, dict) and b.get("type") == "tool_result":
                            tr = True
                            tid = b.get("tool_use_id")
                            if isinstance(tid, str) and tid:
                                self.tool_results[tid] = None if tid in self.tool_results else (record, b, details)
                if not tr and txt and not txt.lstrip().startswith(NOT_HUMAN_PREFIX):
                    self.humans.append((r.get("timestamp") or "", txt))
                    self.human_context.append((record, cwd))
        self.bash = [i.get("command") or "" for _ts, nm, i in self.tools if nm == "Bash"]
        self.tool_id_counts = Counter(tid for tid in self.tool_ids if isinstance(tid, str))

    def result(self, index: int):
        tid = self.tool_ids[index]
        if not isinstance(tid, str) or self.tool_id_counts[tid] != 1:
            return None
        result = self.tool_results.get(tid)
        if result is None or result[0] <= self.tool_records[index]:
            return None
        _, block, details = result
        details = details if isinstance(details, dict) else {}
        if any(block.get(k) or details.get(k) for k in ("interrupted", "truncated", "isTruncated")):
            return None
        return result


def pattern_counts(win: Window, pats):
    out = {}
    for p in pats:
        if p["id"] in LD.WINDOW_DETECTORS:
            o, v = LD.WINDOW_DETECTORS[p["id"]](win)
            out[p["id"]] = (v, o)
            continue
        f = LD.DETECTORS[p["id"]]
        o = v = 0
        for c in win.bash:
            a, b = f(c)
            o += a; v += b
        out[p["id"]] = (v, o)
    return out


def canary_hit(pid, case) -> bool:
    if pid in LD.WINDOW_DETECTORS:
        w = SimpleNamespace(start=case["start"], cwd_moves=list(case["moves"]), bash=["true"])
        return LD.WINDOW_DETECTORS[pid](w)[1] > 0
    return LD.DETECTORS[pid](case)[1] > 0


def validity(lp):
    for fn, want in lp.DETECTOR_SHA.items():
        f = Path(fn) if fn.startswith("/") else HERE / fn
        got = sha256_file(f) if f.is_file() else "missing"
        if got != want:
            return "sha:" + Path(fn).name
    for p in lp.PATTERNS:
        if p["id"] not in LD.DETECTORS and p["id"] not in LD.WINDOW_DETECTORS:
            return "detector:" + p["id"]
        for case, exp in p["canary"]:
            if canary_hit(p["id"], case) != exp:
                return "canary:" + p["id"]
    return None


def recorded_path(value: str, cwd: str) -> PurePosixPath | None:
    if not value or value.startswith("~"):
        return None
    path = PurePosixPath(value)
    if path.is_absolute():
        return path
    base = PurePosixPath(cwd)
    return base / path if base.is_absolute() else None


def opening_handoff(win: Window):
    for (_, text), (record, cwd) in zip(win.humans[:3], win.human_context[:3]):
        references = []
        for token in OPENING_TOKEN.finditer(text):
            value = next(part for part in token.groups() if part is not None)
            ref = HANDOFF_NAME.fullmatch(PurePosixPath(value).name)
            if ref and not DERIVED_NAME.search(ref[0]):
                references.append((ref[0], value))
        if references:
            name = references[0][0]
            if any(other_name != name for other_name, _ in references):
                return record, name, None
            explicit = {recorded_path(value, cwd) for _, value in references if value != name}
            if len(explicit) == 1:
                return record, name, next(iter(explicit))
            return record, name, recorded_path(name, cwd) if not explicit else None
        match = next((m for m in HANDOFF_NAME.finditer(text) if not DERIVED_NAME.search(m[0])), None)
        if match:
            return record, match[0], None
    return None


def result_failed(result) -> bool:
    _, block, details = result
    code = details.get("exitCode") if isinstance(details, dict) else None
    return bool(block.get("is_error") or (isinstance(code, int) and code != 0))


def result_succeeded(result) -> bool:
    _, block, details = result
    code = details.get("exitCode") if isinstance(details, dict) else None
    return not result_failed(result) and (block.get("is_error") is False or type(code) is int and code == 0)


def bash_stdout(result) -> str | None:
    _, block, details = result
    for payload in (details, block):
        if isinstance(payload, dict) and isinstance(payload.get("stdout"), str):
            return payload["stdout"]
    return None


def body_is_visible(result, body: str) -> bool:
    content = result[1].get("content")
    if isinstance(content, list):
        content = "\n".join(part["text"] for part in content if isinstance(part, dict)
                            and part.get("type") == "text" and isinstance(part.get("text"), str))
    if not isinstance(content, str):
        return False
    payload = body.splitlines()
    visible = content.splitlines()
    expected = "\n" + "\n".join(payload) + "\n"
    if expected in "\n" + "\n".join(visible) + "\n":
        return True
    rendered = [re.sub(r"^[ \t]*\d+(?:→|\t)", "", line) for line in visible]
    return expected in "\n" + "\n".join(rendered) + "\n"


def read_body(result, target: PurePosixPath, cwd: str) -> str | None:
    if result_failed(result):
        return ""
    _, block, details = result
    for payload in (details, block):
        file = payload.get("file") if isinstance(payload, dict) else None
        if not isinstance(file, dict):
            continue
        location = file.get("filePath")
        source = recorded_path(location, cwd) if isinstance(location, str) else None
        if source is None:
            return None
        if source != target or file.get("numLines") == 0:
            return ""
        content = file.get("content")
        return content if isinstance(content, str) else None
    return None


def bash_tokens(command: str) -> list[str]:
    if re.search(r"[\r\n`$*?\[]", command.strip()):
        return []
    try:
        lexer = shlex.shlex(command.strip(), posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return []


def bash_cwd_and_argv(command: str, cwd: str) -> tuple[str, list[str]]:
    tokens = bash_tokens(command)
    if len(tokens) > 3 and tokens[0] == "cd" and tokens[2] == "&&":
        cd = recorded_path(tokens[1], cwd)
        if cd is None:
            return "", []
        cwd, tokens = str(cd), tokens[3:]
    return cwd, tokens


def shell_operators(tokens: list[str]) -> bool:
    return any(re.fullmatch(r"[();|&<>]+", token) for token in tokens)


def bash_read_source(command: str, cwd: str) -> PurePosixPath | None:
    cwd, tokens = bash_cwd_and_argv(command, cwd)
    while len(tokens) >= 4 and tokens[-2] in ("&&", "||", ";") and tokens[-1] in ("true", "false", ":"):
        tokens = tokens[:-2]
    if len(tokens) < 2 or shell_operators(tokens):
        return None
    executable = PurePosixPath(tokens[0])
    if executable.parent not in (PurePosixPath("/bin"), PurePosixPath("/usr/bin")):
        return None
    reader = executable.name
    options, source = tuple(tokens[1:-1]), tokens[-1]
    if source.startswith("-") and (not options or options[-1] != "--"):
        return None
    if options and options[-1] == "--":
        options = options[:-1]
    if reader == "cat" and all(re.fullmatch(r"-[AbEnstTuv]+", option) for option in options):
        return recorded_path(source, cwd)
    if reader in ("head", "tail") and (
        not options or (len(options) == 1 and re.fullmatch(r"-\d+", options[0]))
        or (len(options) == 2 and options[0] == "-n" and re.fullmatch(r"[+-]?\d+", options[1]))
    ):
        return recorded_path(source, cwd)
    if reader == "sed" and len(options) == 2 and options[0] == "-n" and re.fullmatch(r"\d+(?:,\d+)?p", options[1]):
        return recorded_path(source, cwd)
    if (reader in ("nl", "less", "more") and not options) or (reader == "awk" and options in (("1",), ("{print}",))):
        return recorded_path(source, cwd)
    return None


def _strictly_later(event, opening):
    from datetime import datetime
    try:
        start, end = (datetime.fromisoformat(t.replace("Z", "+00:00")) for t in (opening, event))
        return start.tzinfo is not None and end.tzinfo is not None and end > start
    except (AttributeError, TypeError, ValueError, OverflowError):
        return False


def receive(win: Window):
    opener = opening_handoff(win)
    if opener is None:
        return "handoff=NONE"
    opened_at, name, target = opener
    opening_time = next((h[0] for h, ctx in zip(win.humans[:3], win.human_context[:3])
                         if ctx[0] == opened_at), None)
    after = [i for i, record in enumerate(win.tool_records) if record > opened_at][:3]
    touch = body = unverified = None
    for offset, index in enumerate(after):
        _, tool, args = win.tools[index]
        if tool == "Read" and name in str(args.get("file_path")):
            path = recorded_path(str(args.get("file_path") or ""), win.tool_cwds[index])
        elif tool == "Bash" and name in (args.get("command") or ""):
            path = bash_read_source(args["command"], win.tool_cwds[index])
        else:
            continue
        if touch is None:
            touch = offset
        if target is not None and path is not None and path != target:
            if ".." not in path.parts and ".." not in target.parts:
                continue
            path = None
        result = win.result(index)
        if result is not None and tool == "Bash" and bash_stdout(result) == "":
            continue
        if target is None or path is None or result is None:
            if unverified is None:
                unverified = offset
            continue
        if tool == "Read":
            text = read_body(result, target, win.tool_cwds[index])
        else:
            text = bash_stdout(result)
        if text and text.strip() and body_is_visible(result, text):
            if not _strictly_later(win.tools[index][0], opening_time):
                if unverified is None:
                    unverified = offset
                continue
            body = offset
            break
        if (text is None or (text and text.strip())) and unverified is None:
            unverified = offset
    def flag(offset):
        return "0" if offset is None else "1@%d" % offset

    proof = " unverified=%s" % flag(unverified) if body is None and unverified is not None else ""
    note = " 正文确认于开场后第%d调（@从0编号）" % (body + 1) if body is not None else ""
    return "handoff=%s touch=%s body=%s (前3调)%s%s" % (name, flag(touch), flag(body), proof, note)


def human(win: Window):
    short = [t for _ts, t in win.humans if len(t) <= 600]
    sw = "有" if any(SWITCH.search(t) for t in short) else "无"
    return "switch=%s restate=%d/%d" % (sw, sum(1 for t in short if RESTATE.search(t)), len(win.humans))


def _is_handoff_skill(s: str) -> bool:
    try:
        k = str(json.loads(s).get("skill") or "")
    except Exception:
        return False
    return k == "session-handoff" or k.endswith(":session-handoff")


HANDOFF_ACT = re.compile(r"python3?[^\n;|]*lint_handoff\.py(?![^\n;|]*--(corpus|differential))|handoff_readout|冷读|(?i:cold[-_ ]read)"
                         r"|session-archive|RB-04")


def _handoff_act(tus, names) -> bool:
    for n, s in tus:
        try:
            i = json.loads(s)
        except Exception:
            continue
        if not isinstance(i, dict):
            continue
        if n == "Skill":
            if _is_handoff_skill(s):
                return True
        elif n in ("Write", "Edit", "MultiEdit", "Read", "NotebookEdit"):
            if Path(str(i.get("file_path") or i.get("notebook_path") or "")).name in names:
                return True
        elif n == "Bash":
            c = str(i.get("command") or "")
            if any(x in c for x in names) or HANDOFF_ACT.search(c):
                return True
        elif n in ("Agent", "Task"):
            if re.search(r"冷读|(?i:cold[-_ ]read)", str(i.get("prompt") or "") + str(i.get("description") or "")):
                return True
    return False


def cost(win: Window, names):
    start = end = None
    for i, (_mid, _ot, tus) in enumerate(win.recs):
        for n, s in tus:
            if start is None and ((n == "Skill" and _is_handoff_skill(s)) or (n == "Write" and any(x in s for x in names))):
                start = i
            if start is not None and (any(x in s for x in names) or "lint_handoff" in s or "cold-read" in s or "冷读" in s):
                end = i
    if start is None or end is None:
        return "segment=NONE"

    def tok(seg):
        seen = {}
        for mid, ot, _tus in seg:
            seen[mid] = max(seen.get(mid, 0), ot)
        return sum(seen.values())
    seg = win.recs[start:end + 1]
    tt, ht = tok(win.recs), tok(seg)
    tail = win.recs[start:]
    cmds = [json.loads(s).get("command") or "" for _m, _o, tus in tail for n, s in tus if n == "Bash" and _handoff_act([(n, s)], names)]
    def staged(tus):
        for n, s in tus:
            if n in ("Write", "Edit", "MultiEdit"):
                fp = str((json.loads(s) or {}).get("file_path") or "")
                if fp and any(fp in c for c in cmds):
                    return True
        return False
    act = {}
    for mid, _ot, tus in tail:
        act[mid] = act.get(mid, False) or _handoff_act(tus, names) or staged(tus)
    at = tok([r for r in tail if act[r[0]]])
    return "tok_share=%.3f seg_tok=%d all_tok=%d seg_tools=%d attr_share=%.3f attr_tok=%d" % (
        ht / max(1, tt), ht, tt, sum(len(x[2]) for x in seg), at / max(1, tt), at)


def handoff_body(text: str) -> str:
    lines = text.split("\n")
    is_blk = lambda ln: ln.strip().startswith(("READOUT_", "PROGRESS_AXIS="))
    is_fence = lambda ln: ln.strip().startswith("```")
    drop, i, n = set(), 0, len(lines)
    while i < n:
        if not is_blk(lines[i]):
            i += 1; continue
        lo = hi = i; j = i + 1
        while j < n and (is_blk(lines[j]) or is_fence(lines[j]) or not lines[j].strip()):
            if is_blk(lines[j]):
                hi = j
            j += 1
        seg = {k for k in range(lo, hi + 1) if is_blk(lines[k]) or is_fence(lines[k])}
        inner = [k for k in seg if is_fence(lines[k])]
        if len(inner) % 2 == 1 and hi + 1 < n and lines[hi + 1].strip() == "```":
            seg.add(hi + 1)
        elif not inner and lo > 0 and hi + 1 < n and is_fence(lines[lo - 1]) and lines[hi + 1].strip() == "```":
            seg |= {lo - 1, hi + 1}
        drop |= seg; i = hi + 1
    t = "\n".join(ln for k, ln in enumerate(lines) if k not in drop)
    t = re.sub(r"\n[ \t]*(?:\n[ \t]*)+\n", "\n\n", t).strip("\n") + "\n"
    return t


def handoff_size(t: str | None) -> str:
    if t is None:
        return "handoff=NONE"
    op = re.search(r'(?m)^#{1,3}[ \t][^\n]*(?:开场|[Oo]pening)[^\n]*\n(?:(?!#{1,2}[ \t])[^\n]*\n)*?(```|~~~)[^\n]*\n(.*?)\n\1', t, re.S)
    m = re.search(r'(?:^|\n)(?:#{1,3}\s*)?EVOLUTION_KERNEL[^\n]*\n(.*?)(?=\n#{1,3} |\Z)', t, re.S)
    kc = 0
    if m:
        parts = re.split(r'^\s*(K\d+)\s+', m.group(1), flags=re.M)
        kc = sum(len(re.sub(r'\s+', ' ', parts[i + 1].split('\n```')[0]).strip()) for i in range(1, len(parts) - 1, 2))
    return "handoff=%d opening=%s kernel=%d text_sha=%s" % (
        len(t), len(op.group(2)) if op else "NONE", kc, hashlib.sha256(t.encode("utf-8")).hexdigest()[:12])


def size(handoff: Path | None) -> str:
    body = handoff_body(handoff.read_text(encoding="utf-8", errors="replace")) if handoff and handoff.is_file() else None
    return handoff_size(body)


def observed_writes(win: Window, target: PurePosixPath):
    for index in reversed(range(len(win.tools))):
        _, tool, args = win.tools[index]
        if tool not in ("Write", "Edit", "MultiEdit"):
            continue
        supplied = str(args.get("file_path") or "")
        location = recorded_path(supplied, win.tool_cwds[index])
        ambiguous = PurePosixPath(supplied).name == target.name and (location is None or ".." in location.parts)
        if location == target or ambiguous:
            yield index, location == target


def ordered_write(win: Window, target: PurePosixPath):
    writes = observed_writes(win, target)
    last = next(writes, None)
    if last is None:
        return True, None
    index, known = last
    completion = win.result(index)
    if not known or completion is None:
        return False, None
    for earlier, _known in writes:
        predecessor = win.result(earlier)
        if predecessor is None or predecessor[0] >= win.tool_records[index]:
            return False, None
    return True, (index, completion)


def final_write_record(win: Window, handoff: Path, body: str) -> int | None:
    ordered, last = ordered_write(win, PurePosixPath(handoff))
    if not ordered or last is None:
        return None
    index, result = last
    _, tool, args = win.tools[index]
    content = args.get("content")
    if tool == "Write" and result_succeeded(result) and isinstance(content, str):
        if handoff_body(content) == body:
            return result[0]
    return None


def evidence_row(text: str, prefix: str) -> dict | None:
    rows = [line.strip()[len(prefix):] for line in text.splitlines() if line.strip().startswith(prefix)]
    if len(rows) != 1:
        return None
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate evidence field")
        return fields

    try:
        row = json.loads(rows[0], object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        return None
    return row if isinstance(row, dict) else None


def verification_scope(text: str) -> dict | None:
    scope = evidence_row(text, "# VERIFY_SCOPE ")
    required = ("id", "cwd", "entry", "entry_sha256", "input", "sha256")
    if scope is None or not all(isinstance(scope.get(key), str) and scope[key] for key in required):
        return None
    paths = (PurePosixPath(scope[key]) for key in ("cwd", "entry", "input"))
    if not all(path.is_absolute() and ".." not in path.parts for path in paths):
        return None
    if not all(re.fullmatch(r"[0-9a-f]{64}", scope[key]) for key in ("entry_sha256", "sha256")):
        return None
    if type(scope.get("total")) is not int or scope["total"] <= 0:
        return None
    return scope


def production_entry(argv: list[str], cwd: str) -> PurePosixPath | None:
    executable = PurePosixPath(argv[0])
    if re.fullmatch(r"python(?:3(?:\.\d+)?)?", executable.name):
        if executable not in (PurePosixPath(sys.executable), PurePosixPath("/usr/bin/python3")):
            return None
        for operand in argv[1:]:
            if re.fullmatch(r"-[BEIsSu]+", operand):
                continue
            return None if operand.startswith("-") else recorded_path(operand, cwd)
        return None
    return recorded_path(argv[0], cwd) if "/" in argv[0] else None


def observed_revision(win: Window, path: str, digest: str, before: int) -> str:
    ordered, latest = ordered_write(win, PurePosixPath(path))
    if not ordered:
        return "unverified"
    if latest is None:
        return "consistent"
    index, result = latest
    _, tool, args = win.tools[index]
    content = args.get("content")
    if result[0] >= before or not result_succeeded(result):
        return "unverified"
    if tool != "Write" or not isinstance(content, str):
        return "unverified"
    actual = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return "consistent" if actual == digest else "invalid"


def verification_readout(win: Window, handoff: Path, body: str) -> str | None:
    lint = _load("lint_handoff")
    blocks = list(lint.verification_blocks(body.splitlines()))
    if not blocks:
        return None
    written = final_write_record(win, handoff, body)
    executions = {}
    if written is not None:
        for index, (_, tool, args) in enumerate(win.tools):
            if tool == "Bash" and win.tool_records[index] > written:
                command = args.get("command")
                if isinstance(command, str):
                    executions[command.strip()] = index

    confirmed, invalid, unverified = [], [], []
    for line, _claim, command, text in blocks:
        index = executions.get(command) if command else None
        result = win.result(index) if index is not None else None
        scope = verification_scope(text)
        cwd, argv = bash_cwd_and_argv(command, win.tool_cwds[index]) if index is not None else ("", [])
        location = PurePosixPath(cwd)
        if result is None or scope is None or not location.is_absolute() or ".." in location.parts or not argv or shell_operators(argv):
            unverified.append(line + 1)
            continue
        if location != PurePosixPath(scope["cwd"]):
            invalid.append(line + 1)
            continue
        entry = production_entry(argv, cwd)
        if entry is None:
            unverified.append(line + 1)
            continue
        if entry != PurePosixPath(scope["entry"]):
            invalid.append(line + 1)
            continue
        if result_failed(result):
            invalid.append(line + 1)
            continue
        outcome = evidence_row(bash_stdout(result) or "", "VERIFY_RESULT ")
        reported = lint.reported_readings(text)
        if outcome is None or not reported or not result_succeeded(result):
            unverified.append(line + 1)
            continue
        if any(outcome.get(key) != scope[key] for key in ("id", "entry", "entry_sha256", "input", "sha256", "total")):
            invalid.append(line + 1)
            continue
        count = outcome.get("n"), outcome.get("total")
        if (outcome.get("status") != "PASS" or any(type(value) is not int for value in count)
                or not lint.count_pair_is_valid(count) or any(pair != count for pair in reported)):
            invalid.append(line + 1)
            continue
        revisions = (
            observed_revision(win, scope["entry"], scope["entry_sha256"], win.tool_records[index]),
            observed_revision(win, scope["input"], scope["sha256"], win.tool_records[index]),
        )
        if "invalid" in revisions:
            invalid.append(line + 1)
            continue
        if "unverified" in revisions:
            unverified.append(line + 1)
            continue
        n, total = count
        identity = json.dumps([str(location), command, scope], sort_keys=True)
        digest = hashlib.sha256(identity.encode()).hexdigest()[:12]
        confirmed.append("L%d@record%d:%s:%d/%d" % (line + 1, result[0], digest, n, total))
    return "confirmed=%d/%d invalid=%d unverified=%d matches=%s invalid_lines=%s unverified_lines=%s" % (
        len(confirmed), len(blocks), len(invalid), len(unverified), ",".join(confirmed) or "-",
        ",".join(map(str, invalid)) or "-", ",".join(map(str, unverified)) or "-",
    )


def written_handoffs(win: Window):
    return sorted({Path(i.get("file_path")).name for _ts, nm, i in win.tools
                   if nm == "Write" and re.search(r'/HANDOFF_[^/]*\.md$', str(i.get("file_path"))) and "/receipts/" not in str(i.get("file_path"))})


def find_own_session(handoff: Path) -> "Path | None":
    roots = [Path(x) for x in os.environ.get("HANDOFF_TRANSCRIPT_ROOT", "").split(os.pathsep) if x] or TRANSCRIPT_ROOTS
    best = None
    now = time.time()
    locations = {str(handoff), str(handoff.resolve())}
    for p in (q for r in roots for q in r.glob("*/*.jsonl")):
        try:
            if now - p.stat().st_mtime > 3 * 86400:
                continue
            fh = open(p, errors="replace")
        except OSError:
            continue
        with fh:
            for line in fh:
                if handoff.name not in line or '"Write"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                if o.get("type") != "assistant" or o.get("isSidechain"):
                    continue
                for b in (o.get("message") or {}).get("content") or []:
                    if (isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "Write"
                            and (b.get("input") or {}).get("file_path") in locations):
                        ts = o.get("timestamp") or ""
                        key = (ts, _line_count(p))
                        if best is None or key > best[0]:
                            best = (key, p)
    return best[1] if best else None


def _line_count(p: Path) -> int:
    with open(p, "rb") as fh:
        return sum(1 for _ in fh)


def pick_prior(session: Path, first: str, k: int = 5):
    cands = []
    for p in session.parent.glob("*.jsonl"):
        if p == session:
            continue
        ft = ""
        try:
            with open(p, errors="replace") as fh:
                for i, line in enumerate(fh):
                    if i > 200:
                        break
                    try:
                        ft = json.loads(line).get("timestamp") or ""
                    except Exception:
                        continue
                    if ft:
                        break
        except OSError:
            continue
        if ft and ft < first:
            cands.append((ft, p))
    out = []
    for ft, p in sorted(cands, reverse=True):
        n, _sha, recs = snapshot(p, None)
        if len(Window(recs).bash) >= 15:
            out.append((p, n))
        if len(out) == k:
            break
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="handoff progress-axis readout (round 2)")
    ap.add_argument("--session", required=True, help="会话 jsonl 绝对路径，或 auto（需 --handoff）")
    ap.add_argument("--n", type=int, default=None, help="截断行数（默认 = 当前完整行数）")
    ap.add_argument("--handoff", default=None, help="本窗交接件绝对路径")
    ap.add_argument("--prior", default=None, help="前五窗钉住：path:n,path:n,…（默认自动选取并钉当前行数）")
    a = ap.parse_args(argv)
    handoff = Path(a.handoff).expanduser().absolute() if a.handoff else None
    prior_pin = None
    if a.prior is not None:
        prior_pin = []
        for x in (y.strip() for y in a.prior.split(",")):
            if not x:
                continue
            pth, sep, nn = x.rpartition(":")
            if not sep or not pth or not nn.isdigit():
                print("READOUT_SNAPSHOT ERROR --prior expects path:n pairs, comma-separated (got %r) — normally omit --prior" % x); return 2
            if not Path(pth).is_file():
                print("READOUT_SNAPSHOT ERROR --prior path not found: %s" % pth); return 2
            prior_pin.append((Path(pth), int(nn)))
    if a.session == "auto":
        if handoff is None:
            print("READOUT_SNAPSHOT ERROR --session auto requires --handoff"); return 2
        s = find_own_session(handoff)
        if s is None:
            print("READOUT_SNAPSHOT ERROR no session with a main-line Write to %s in the last 3 days "
                  "(pass --session, or set HANDOFF_TRANSCRIPT_ROOT)" % handoff); return 2
        session = s
    else:
        session = Path(a.session).expanduser().resolve()
    n, sha, recs = snapshot(session, a.n)
    win = Window(recs)
    if not win.first:
        print("READOUT_SNAPSHOT path=%s n=%d sha256=%s AS_OF=NONE UNSUPPORTED (no supported transcript records)" % (session, n, sha))
        return 2
    tool = "%s/%s" % (sha256_file(Path(__file__).resolve())[:12], sha256_file(HERE / "lesson_patterns.py")[:12])
    if win.host != "supported":
        print("READOUT_SNAPSHOT path=%s n=%d sha256=%s AS_OF=%s tool=%s UNSUPPORTED_HOST(%s) —— 本读数器不解析该记录格式；不出任何读数行"
              % (session, n, sha, win.as_of, tool, win.host))
        print("READOUT_RECOMPUTE python3 %s --session %s --n %d%s" % (
            shlex.quote(str(Path(__file__).resolve())), shlex.quote(str(session)), n,
            (" --handoff %s" % shlex.quote(str(handoff))) if handoff else ""))
        return 0
    print("READOUT_SNAPSHOT path=%s n=%d sha256=%s AS_OF=%s tool=%s" % (session, n, sha, win.as_of, tool))
    if prior_pin is not None:
        prior = prior_pin
    else:
        prior = pick_prior(session, win.first)
    bad = validity(LP)
    pats = [] if bad else list(LP.PATTERNS)
    cur = pattern_counts(win, pats)
    prior_counts = [pattern_counts(Window(snapshot(p, pn)[2]), pats) for p, pn in prior]
    if not LP.PATTERNS:
        print("READOUT_PATTERNS 无登记模式（本安装未带教训模式表）")
        print("READOUT_E3 无登记模式")
    elif not win.tools:
        print("READOUT_PATTERNS NOT_MEASURED（截断范围内 0 次主线工具调用）")
        print("READOUT_E3 NOT_MEASURED")
    elif bad:
        print("READOUT_PATTERNS 未过效度门（%s）—— 全部模式不出数" % bad)
        print("READOUT_E3 未过效度门")
    else:
        items = []
        for p in pats:
            v, o = cur[p["id"]]
            V = sum(pc[p["id"]][0] for pc in prior_counts); O = sum(pc[p["id"]][1] for pc in prior_counts)
            items.append("%s %d/%d（前%d %d/%d）" % (p["short"], v, o, len(prior), V, O))
        print("READOUT_PATTERNS " + " · ".join(items[:3]))
        print("READOUT_PATTERNS " + " · ".join(items[3:]))
        z5 = un_w = un_o = 0
        nwin = 1 + min(4, len(prior_counts))
        for p in pats:
            five = [cur[p["id"]]] + [pc[p["id"]] for pc in prior_counts[:4]]
            if len(five) < 5:
                un_w += 1
            elif sum(o for _v, o in five) < E3B_MIN_OPP:
                un_o += 1
            elif all(v == 0 for v, _o in five):
                z5 += 1
        print("READOUT_E3 E3b 连续5窗为零=%d/%d · 未测=%d（窗数 %d/5 不足 %d · 五窗机会 <%d %d）（不判机制在位）"
              % (z5, len(pats), un_w + un_o, nwin, un_w, E3B_MIN_OPP, un_o))
    print("READOUT_RECEIVE " + receive(win))
    print("READOUT_HUMAN " + human(win))
    names = written_handoffs(win)
    if handoff is not None and handoff.name not in names:
        names.append(handoff.name)
    print("READOUT_COST " + cost(win, names))
    body = handoff_body(handoff.read_text(encoding="utf-8", errors="replace")) if handoff and handoff.is_file() else None
    print("READOUT_SIZE " + handoff_size(body))
    if handoff is not None and body is not None:
        verification = verification_readout(win, handoff, body)
        if verification is not None:
            print("READOUT_VERIFY " + verification)
    pin = ",".join("%s:%d" % (p, pn) for p, pn in prior)
    print("READOUT_RECOMPUTE python3 %s --session %s --n %d%s --prior %s" % (
        shlex.quote(str(Path(__file__).resolve())), shlex.quote(str(session)), n,
        (" --handoff %s" % shlex.quote(str(handoff))) if handoff else "", shlex.quote(pin or ",")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
