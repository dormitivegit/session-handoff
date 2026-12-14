#!/usr/bin/env python3

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

CARRIER_VERSION = "2.12.0"

SKILL_ROOT = Path(__file__).resolve().parent.parent
SKILL_ROOT_TOKEN = "$SKILL_ROOT"
PATH_ROOT_ALT = r"(?:\$SKILL_ROOT/|~/|/)"


def resolve_path_token(raw: str, base_dir: "Path | None" = None) -> Path:
    if raw.startswith(SKILL_ROOT_TOKEN + "/"):
        return SKILL_ROOT / raw[len(SKILL_ROOT_TOKEN) + 1:]
    p = Path(raw).expanduser()
    if p.is_absolute() or base_dir is None:
        return p
    return base_dir / p

PLACEHOLDER_PATTERNS: list[tuple[str, str]] = [
    ("angle-slot", r"<[^>\n]{1,120}>"),
    ("marker-TBD", r"\bTBD\b"),
    ("marker-TODO", r"\bTODO\b"),
    ("marker-FIXME", r"\bFIXME\b"),
    ("marker-待补", r"待补"),
    ("noun-占位", r"占位"),
]
MARKER_PATTERN_IDS = {"marker-TBD", "marker-TODO", "marker-FIXME", "marker-待补"}
NOUN_PATTERN_IDS = {"noun-占位"}

PHENOMENON_NOUN_RE = re.compile(r"占位符|占位|placeholder|TBD|TODO|FIXME|待补", re.IGNORECASE)
DISCUSSION_VERB_RE = re.compile(
    r"残留|不得|未替换|检查|登记|leftover|residual|unresolved|do\s+not|must\s+not"
    r"|should\s+not|check|register",
    re.IGNORECASE,
)
VALUE_POSITION_LEFT_RE = re.compile(r"[=:\[【（(]\s*$")

SECRET_PATTERNS = [
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
    r"\bAKIA[0-9A-Z]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
    r"\bsk-[A-Za-z0-9_-]{20,}\b",
    r"(?i)\b(?:access[_-]?token|api[_-]?key|password)\s*[:=]\s*[\"']?[A-Za-z0-9_./+\-=]{12,}",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    r"(?i)\bbearer[ \t]+[A-Za-z0-9._~+/=-]{20,}",
    r"(?i)https?://hooks\.[a-z0-9.-]+/services/[A-Za-z0-9/_-]{16,}",
]

ENUM_CLOSED_SETS: dict[str, tuple[str, ...]] = {
    "RECEIVER_MODE": ("EXECUTE_FIRST_ACTION", "AWAIT_USER_DECISION"),
    "NEXT_GATE_AUTHORIZATION": ("AUTHORIZED", "NOT_AUTHORIZED", "USER_DECISION_REQUIRED"),
    "L_CARRY": ("L0", "L1", "L2", "L3"),
    "NEXT_FLOOR": ("L0", "L1", "L2", "L3"),
}
ENUM_CHUNK_RE = re.compile(r"[A-Za-z_0-9| ]*")

DIMENSION_HINTS = {
    "summary": [r"总结", r"发生了什么", r"what happened", r"summary"],
    "technical": [r"技术路线", r"架构", r"实现", r"technical", r"architecture", r"method"],
    "state": [r"当前状态", r"\bSOT\b", r"已完成", r"current state", r"completed"],
    "task": [r"下一", r"任务", r"第一.*步", r"next session", r"first .*action", r"task"],
    "development": [r"发展方向", r"未来方向", r"后续方向", r"future direction", r"development"],
    "facts_evidence": [r"证据", r"事实", r"SHA256", r"commit", r"receipt", r"evidence", r"verified"],
}

RECEIPT_DUTY_SIGNALS = [
    r"receiver outcome receipt",
    r"outcome[_ ]receipt",
    r"回执",
]

UNSUPPORTED_SCOPE_CLAIMS = [
    r"(?i)\ball account history (?:was |has been )?scanned\b",
    r"(?i)\ball session history (?:was |has been )?scanned\b",
    r"已扫描全部账号历史",
    r"已读取全部会话历史",
]

FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})")
INLINE_SPAN_RE = re.compile(r"`+[^`]+`+")


@dataclass
class RuleRead:

    rule_id: str
    searched: list[str]
    hits: list[dict] = field(default_factory=list)
    corpus: str = ""
    decision: str = ""

    def to_dict(self) -> dict:
        return {
            "rule_id": self.rule_id,
            "searched": self.searched,
            "hits": self.hits,
            "corpus": self.corpus,
            "decision": self.decision,
        }


def _hit(line_no: int, col: int, match: str, context: str) -> dict:
    return {"line": line_no + 1, "col": col + 1, "match": match[:80], "context": context}


def fenced_line_set(lines: list[str]) -> set[int]:
    fenced: set[int] = set()
    opener: tuple[str, int] | None = None
    for i, line in enumerate(lines):
        if opener is None:
            m = FENCE_OPEN_RE.match(line)
            if m:
                fence = m.group(1)
                opener = (fence[0], len(fence))
                fenced.add(i)
        else:
            ch, ln = opener
            if re.match(rf"^\s*{ch}{{{ln},}}\s*$", line):
                fenced.add(i)
                opener = None
            else:
                fenced.add(i)
    return fenced


def inline_span_spans(line: str) -> list[tuple[int, int]]:
    return [m.span() for m in INLINE_SPAN_RE.finditer(line)]


def angle_span_spans(line: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(PLACEHOLDER_PATTERNS[0][1], line)]


def _covered(spans: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(a <= start and end <= b for a, b in spans)


HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
REDACTED_OR_ENVELOPE_RE = re.compile(
    r"^</?(?:REDACTED|redacted|已脱敏|system-reminder|task-notification|pasted_content|command-name|command-message|"
    r"command-args|local-command-stdout|local-command-stderr|user-prompt-submit-hook)(?:\s[^>]*)?>$")


def html_comment_spans(lines: list[str]) -> dict[int, list[tuple[int, int]]]:
    import bisect
    starts, pos = [], 0
    for l in lines:
        starts.append(pos)
        pos += len(l) + 1
    out: dict[int, list[tuple[int, int]]] = {}
    for m in HTML_COMMENT_RE.finditer("\n".join(lines)):
        a, b = m.span()
        la, lb = bisect.bisect_right(starts, a) - 1, bisect.bisect_right(starts, b - 1) - 1
        for ln in range(la, lb + 1):
            out.setdefault(ln, []).append((a - starts[ln] if ln == la else 0,
                                           b - starts[ln] if ln == lb else len(lines[ln])))
    return out


_CJK = re.compile(r"[\u4e00-\u9fff]")


def corpus_note(lines: list[str]) -> str:
    fenced = fenced_line_set(lines)
    has_cjk = any(_CJK.search(line) for line in lines)
    lang = "CJK+latin" if has_cjk else "latin"
    return f"{len(lines)} lines, {len(fenced)} fenced lines, {lang}"


def placeholder_rule(
    lines: list[str], corpus: str
) -> tuple[list[str], RuleRead]:
    fenced = fenced_line_set(lines)
    comments = html_comment_spans(lines)
    errors: list[str] = []
    hits: list[dict] = []
    action_counts: dict[str, int] = {}
    action_lines: dict[str, list[int]] = {}

    for pid, pattern in PLACEHOLDER_PATTERNS:
        rx = re.compile(pattern, re.IGNORECASE)
        for line_no, line in enumerate(lines):
            if line_no in fenced:
                hits.extend(_hit(line_no, m.start(), m.group(0), "fenced-code-block")
                            for m in rx.finditer(line))
                continue
            spans = None
            for m in rx.finditer(line):
                if spans is None:
                    spans = inline_span_spans(line)
                    angles = angle_span_spans(line)
                start, end = m.span()
                if _covered(spans, start, end):
                    hits.append(_hit(line_no, start, m.group(0), "inline-code-span"))
                    continue
                if _covered(comments.get(line_no, []), start, end):
                    hits.append(_hit(line_no, start, m.group(0), "html-comment"))
                    continue
                if pid == "angle-slot" and REDACTED_OR_ENVELOPE_RE.match(m.group(0)):
                    hits.append(_hit(line_no, start, m.group(0), "redacted-or-envelope"))
                    continue
                if pid in NOUN_PATTERN_IDS:
                    if not _covered(angles, start, end):
                        left = line[:start].rstrip()
                        if not VALUE_POSITION_LEFT_RE.search(left[-2:]):
                            hits.append(_hit(line_no, start, m.group(0), "prose-mention"))
                            continue
                if pid in ("angle-slot",) or pid in NOUN_PATTERN_IDS:
                    outside = line[:start] + line[end:]
                    noun_nearby = bool(PHENOMENON_NOUN_RE.search(outside)) or (
                        pid in NOUN_PATTERN_IDS
                    )
                    if noun_nearby and DISCUSSION_VERB_RE.search(line):
                        hits.append(_hit(line_no, start, m.group(0), "discussion-line"))
                        continue
                hits.append(_hit(line_no, start, m.group(0), "action"))
                action_counts[pid] = action_counts.get(pid, 0) + 1
                action_lines.setdefault(pid, []).append(line_no + 1)

    for pid, pattern in PLACEHOLDER_PATTERNS:
        if action_counts.get(pid):
            ln = action_lines.get(pid, [])
            errors.append(f"unresolved placeholder detected: {pattern} (line {', '.join(map(str, ln[:8]))}"
                          f"{' …' if len(ln) > 8 else ''})")

    action_total = sum(action_counts.values())
    suppressed = len(hits) - action_total
    if action_total:
        decision = (
            f"ERROR emitted: {action_total} hit(s) at value position "
            f"({', '.join(f'{pid}={n}' for pid, n in action_counts.items())})"
        )
    elif hits:
        decision = f"no ERROR: all {len(hits)} hit(s) are mentions ({suppressed} suppressed)"
    else:
        decision = "no ERROR: no hits found (searched, not seen — a read, not a pass)"

    read = RuleRead(
        rule_id="placeholder-action-vs-mention",
        searched=[f"{pid}: /{pat}/i" for pid, pat in PLACEHOLDER_PATTERNS],
        hits=hits,
        corpus=corpus + "; per-hit context classification",
        decision=decision,
    )
    return errors, read


def secret_rule(text: str, corpus: str) -> tuple[list[str], RuleRead]:
    errors: list[str] = []
    hits: list[dict] = []
    lines = text.splitlines()
    for pattern in SECRET_PATTERNS:
        rx = re.compile(pattern)
        for line_no, line in enumerate(lines):
            for m in rx.finditer(line):
                hits.append(_hit(line_no, m.start(), "[redacted]", "credential-syntax"))
                errors.append(f"possible exposed secret detected at line {line_no + 1}, column {m.start() + 1}")
    if errors:
        decision = f"ERROR emitted: {len(errors)} credential-syntax hit(s)"
    elif hits:
        decision = "no ERROR"
    else:
        decision = "no ERROR: no hits found (searched, not seen — a read, not a pass)"
    read = RuleRead(
        rule_id="exposed-secret",
        searched=[f"/{p}/" for p in SECRET_PATTERNS],
        hits=hits,
        corpus=corpus + "; value-position credential syntax, case flags per pattern",
        decision=decision,
    )
    return errors, read


def enum_rule(lines: list[str], key: str, allowed: tuple[str, ...], corpus: str) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    active = set()
    line_re = re.compile(rf"\b{key}\s*[=:]\s*(.*)")
    for line_no, line in enumerate(lines):
        m = line_re.search(line)
        if not m:
            continue
        chunk = ENUM_CHUNK_RE.match(m.group(1).strip()).group(0).strip()
        tokens = [t.strip() for t in chunk.split("|") if t.strip()] if chunk else []
        if not tokens:
            hits.append(_hit(line_no, m.start(1), m.group(1).strip()[:80], "empty-value"))
            warnings.append(
                f"enum field {key} has an empty value; closed set is {{{', '.join(allowed)}}}"
            )
            continue
        if key in ("RECEIVER_MODE", "NEXT_GATE_AUTHORIZATION") and not line[:m.start()].strip(" -*\t"):
            active.update(t for t in tokens if t in allowed)
        for token in tokens:
            in_set = token in allowed
            hits.append(_hit(line_no, m.start(1), token, "in-set" if in_set else "OUT-OF-SET"))
            if not in_set:
                warnings.append(
                    f"enum field {key} value '{token}' is outside the closed set "
                    f"{{{', '.join(allowed)}}}; review whether this is adapted wording "
                    "or an unreadable receiver mode / gate state"
                )
    if len(active) > 1:
        warnings.append(f"conflicting {key} declarations: choose one current value, label historical examples")
        decision = f"WARN emitted: {len(warnings)} invalid or conflicting declaration(s)"
    elif warnings:
        decision = f"WARN emitted: {len(warnings)} out-of-set/empty value(s)"
    elif hits:
        decision = f"no warning: {len(hits)} value(s), all inside the closed set"
    else:
        decision = "no warning: field absent (searched, not seen — a read, not a pass)"
    read = RuleRead(
        rule_id=f"enum-{key}",
        searched=[f"line matching /\\b{key}\\s*[=:]/ (canonical name, case-sensitive)",
                  f"closed set {{{', '.join(allowed)}}}"],
        hits=hits,
        corpus=corpus,
        decision=decision,
    )
    return warnings, read


_KEYWORD_FLAGS = re.IGNORECASE | re.MULTILINE


def keyword_rule(
    rule_id: str,
    searched: list[str],
    patterns: list[str],
    lines: list[str],
    corpus: str,
    warn_if_absent: bool,
    warning: str,
) -> tuple[list[str], RuleRead]:
    hits: list[dict] = []
    present = False
    for pattern in patterns:
        rx = re.compile(pattern, _KEYWORD_FLAGS)
        for line_no, line in enumerate(lines):
            m = rx.search(line)
            if m:
                present = True
                hits.append(_hit(line_no, m.start(), m.group(0)[:80], f"signal /{pattern}/"))
    if warn_if_absent and not present:
        warnings = [warning]
        decision = f"WARN emitted: no signal found for any of {len(patterns)} pattern(s) (searched, not seen)"
    else:
        warnings = []
        decision = (
            f"no warning: signal present ({len(hits)} hit(s))"
            if present
            else "no warning required for this rule's direction"
        )
    read = RuleRead(rule_id=rule_id, searched=searched, hits=hits, corpus=corpus, decision=decision)
    return warnings, read



ALTITUDE_SCOPE_SIGNALS = [
    r"双通道",
    r"dual[- ]channel",
    r"\bL_CARRY\b",
    r"\bL2_MECHANISMS\b",
    r"\bNEXT_FLOOR\b",
]
ALTITUDE_LEVELS: dict[str, int] = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}

FIELD_KEY_LINE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{2,}\s*[=:]")
FIELD_RECORD_LINE_RE = re.compile(
    r"^\s*(\[(?:enumerated|manual)\]|checked\s*:|not\s*checked\s*:|未检索|未查)",
    re.IGNORECASE,
)
FIELD_RECORD_LINE_RE = re.compile(
    r"^\s*(checked\s*:|not\s*checked\s*:|未检索|未查)",
    re.IGNORECASE,
)


_UNLANDED_BULLET_RE = re.compile(r"^\s*[-*]\s+\S")

def _coalesce_unlanded_entries(block):
    out, cur, mode = [], [], None
    for raw in block:
        if FIELD_RECORD_LINE_RE.match(raw):
            if mode == "entry" and cur:
                out.append(" ".join(cur))
            cur, mode = [], "record"
            continue
        if _UNLANDED_BULLET_RE.match(raw):
            if mode == "entry" and cur:
                out.append(" ".join(cur))
            cur, mode = [raw.strip()], "entry"
            continue
        if mode == "entry":
            cur.append(raw.strip())
    if mode == "entry" and cur:
        out.append(" ".join(cur))
    return out


_ENTRY_LEAD_RE = re.compile(r"^(?:M\d+|[-*\u2022]|\d+[.)])\s+\S")

def _coalesce_by_indent(block):
    out, cur, mode = [], [], None
    for raw in block:
        line = raw.strip()
        if not line:
            continue
        if FIELD_RECORD_LINE_RE.match(line):
            if mode == "entry" and cur:
                out.append(" ".join(cur))
            cur, mode = [], "record"
            continue
        if _ENTRY_LEAD_RE.match(line):
            if mode == "entry" and cur:
                out.append(" ".join(cur))
            cur, mode = [line], "entry"
            continue
        if mode == "entry":
            cur.append(line)
    if mode == "entry" and cur:
        out.append(" ".join(cur))
    return out

_ANCHOR_PATH_RUN_RE = re.compile(r"([^\s（）()【】\[\]「」|,，;；:]+)$")
_ANCHOR_PATH_LINE_RE = re.compile(r"(\S+?):(\d{1,6})$")
_UNLANDED_ANCHOR_RE = re.compile(
    r"(?P<file>[^\s@]+)\s*@\s*"
    r"(?P<ts>\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?)"
)
_UNLANDED_QUOTE_RE = re.compile(r"[「\"]([^「\"]{6,})[」\"]")
_HONEST_SCOPE_RECORD_RE = re.compile(
    r"not\s*checked|未检索|未查|未做全量|未全量|unindexed", re.IGNORECASE
)


def _field_block(lines: list[str], key: str) -> tuple[str | None, list[str]]:
    key_re = re.compile(rf"^\s*{re.escape(key)}\s*[=:]\s*(.*)$")
    for i, line in enumerate(lines):
        m = key_re.match(line)
        if not m:
            continue
        inline = m.group(1).strip()
        entries: list[str] = [inline] if inline else []
        for nxt in lines[i + 1:]:
            if not nxt.strip():
                break
            if FENCE_OPEN_RE.match(nxt):
                break
            if FIELD_KEY_LINE_RE.match(nxt) or re.match(r"^\s*#{1,6}\s", nxt):
                break
            entries.append(nxt.strip())
        return inline, entries
    return None, []


def _level_token(lines: list[str], key: str) -> str:
    key_re = re.compile(rf"\b{re.escape(key)}\s*[=:]\s*(.*)")
    for line in lines:
        m = key_re.search(line)
        if m:
            return ENUM_CHUNK_RE.match(m.group(1).strip()).group(0).strip()
    return ""


def _resolve_anchor_target(raw: str, base_dir: Path) -> Path | None:
    candidates = [resolve_path_token(raw, base_dir)]
    for c in candidates:
        try:
            resolved = c.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved
    return None


def _heading_in_file(target: Path, heading: str) -> bool:
    try:
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    want = heading.strip().strip("`*_").strip().lower()
    if not want:
        return False
    for ln in text.splitlines():
        m = re.match(r"^\s*#{1,6}\s+(.*?)\s*$", ln)
        if m and m.group(1).strip().lower() == want:
            return True
    return False


def _mechanism_anchor(entry: str) -> tuple[str, str, str] | None:
    line = entry.strip()
    if not line:
        return None
    if "#" in line:
        idx = line.rfind("#")
        heading = line[idx + 1:].strip().strip("`*_（）()【】「」,，.;。: ").strip()
        path_m = _ANCHOR_PATH_RUN_RE.search(line[:idx])
        if path_m and heading:
            return ("heading", path_m.group(1), heading)
        return None
    tokens = line.split()
    if not tokens:
        return None
    tok = tokens[-1].strip("()[]，,;。；.")
    tok = tokens[-1].lstrip("([（【").rstrip(")）]】，,;；.")
    m = _ANCHOR_PATH_LINE_RE.match(tok)
    if m:
        return ("line", m.group(1), m.group(2))
    return None


def altitude_scope_rule(lines: list[str], corpus: str) -> tuple[bool, RuleRead]:
    hits: list[dict] = []
    for pattern in ALTITUDE_SCOPE_SIGNALS:
        rx = re.compile(pattern, re.IGNORECASE)
        for line_no, line in enumerate(lines):
            m = rx.search(line)
            if m:
                hits.append(_hit(line_no, m.start(), m.group(0), f"scope /{pattern}/"))
    in_scope = bool(hits)
    decision = (
        f"in scope: {len(hits)} altitude signal hit(s)"
        if in_scope
        else "out of scope: no altitude signal (searched, not seen — a read, not a pass)"
    )
    read = RuleRead(
        rule_id="altitude-scope-gate",
        searched=[f"/{p}/i" for p in ALTITUDE_SCOPE_SIGNALS],
        hits=hits,
        corpus=corpus,
        decision=decision,
    )
    return in_scope, read


def altitude_fields_rule(
    lines: list[str], base_dir: Path, corpus: str, in_scope: bool
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    carry = _level_token(lines, "L_CARRY")
    floor = _level_token(lines, "NEXT_FLOOR")
    for key, value in (("L_CARRY", carry), ("NEXT_FLOOR", floor)):
        hits.append({"field": key, "value": value or "ABSENT"})
        if in_scope and not value:
            warnings.append(
                f"altitude field {key} absent; per the window-altitude protocol a window round missing the "
                "altitude trio is recorded as not closed (advisory — candidate protocol, "
                "WARN tier only)"
            )
    _, mechanism_entries = _field_block(lines, "L2_MECHANISMS")
    _mech_coalesced = _coalesce_by_indent(mechanism_entries)
    mechanism_entries = _mech_coalesced if _mech_coalesced else mechanism_entries
    hits.append({"field": "L2_MECHANISMS", "entries": len(mechanism_entries)})
    if in_scope and not mechanism_entries:
        warnings.append(
            "altitude field L2_MECHANISMS absent/empty; per the window-altitude protocol a window round missing "
            "the altitude trio is recorded as not closed (advisory — candidate protocol, "
            "WARN tier only)"
        )
    if carry in ("L2", "L3"):
        if not mechanism_entries:
            warnings.append(
                f"L_CARRY={carry} with no L2_MECHANISMS entries: an altitude claim without "
                "mechanism anchors is a bare self-report (window-altitude cross-field gate)"
            )
        else:
            for entry in mechanism_entries:
                if FIELD_RECORD_LINE_RE.match(entry):
                    continue
                anchor = _mechanism_anchor(entry)
                if anchor is None:
                    warnings.append(
                        "L2_MECHANISMS entry carries no machine-resolvable anchor; required "
                        "syntax is <path>#<markdown heading> or <path>:<line-number> — a "
                        "bare semantic event id (E5/A6b/M1) does not resolve"
                    )
                    hits.append({"entry": entry[:80], "anchor": "UNPARSEABLE"})
                    continue
                kind, raw_path, detail = anchor
                target = _resolve_anchor_target(raw_path, base_dir)
                if target is None:
                    warnings.append(
                        f"L2_MECHANISMS anchor target not resolvable from this handoff: "
                        f"{raw_path} (path must exist relative to this handoff file, or "
                        "be absolute)"
                    )
                    hits.append({"entry": entry[:80], "anchor": f"TARGET-MISSING:{raw_path}"})
                    continue
                if kind == "heading":
                    if _heading_in_file(target, detail):
                        hits.append({"entry": entry[:80], "anchor": f"heading-ok:{detail}"})
                    else:
                        warnings.append(
                            f"L2_MECHANISMS anchor heading not found in {target.name}: "
                            f"'{detail}'"
                        )
                        hits.append({"entry": entry[:80], "anchor": f"HEADING-MISSING:{detail}"})
                else:
                    line_no = int(detail)
                    total = len(
                        target.read_text(encoding="utf-8", errors="replace").splitlines()
                    )
                    if 1 <= line_no <= max(total, 1):
                        hits.append({"entry": entry[:80], "anchor": f"line-ok:{line_no}"})
                    else:
                        warnings.append(
                            f"L2_MECHANISMS anchor line out of range in {target.name}: "
                            f"{line_no} (file has {total} lines)"
                        )
                        hits.append(
                            {"entry": entry[:80], "anchor": f"LINE-OUT-OF-RANGE:{line_no}"}
                        )
    if carry in ALTITUDE_LEVELS and floor in ALTITUDE_LEVELS:
        if ALTITUDE_LEVELS[floor] > ALTITUDE_LEVELS[carry]:
            warnings.append(
                f"NEXT_FLOOR={floor} is above L_CARRY={carry}: demanding the next window "
                "start higher than what this window carried makes every next-window output "
                "a regression round by definition (window-altitude protocol)"
            )
    if warnings:
        decision = f"WARN emitted: {len(warnings)} altitude finding(s)"
    elif in_scope:
        decision = "no warning: altitude trio present and consistent"
    else:
        decision = "no warning: out of scope (scope read recorded by altitude-scope-gate)"
    read = RuleRead(
        rule_id="altitude-fields-dcmp-s8",
        searched=[
            "L_CARRY / NEXT_FLOOR tokens (enum membership via enum-L_CARRY / enum-NEXT_FLOOR)",
            "L2_MECHANISMS entry block; anchor syntax <path>#<heading> | <path>:<line>",
            "cross-field: L_CARRY>=L2 => >=1 resolvable anchor; NEXT_FLOOR<=L_CARRY",
        ],
        hits=hits,
        corpus=corpus,
        decision=decision,
    )
    return warnings, read


def landed_index_rule(
    lines: list[str], corpus: str, in_scope: bool
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    present = any(re.search(r"\bLANDED_PROTOCOLS_INDEX\s*[=:]", ln) for ln in lines)
    hits.append({"field": "LANDED_PROTOCOLS_INDEX", "present": present})
    if not present:
        if in_scope:
            warnings.append(
                "no LANDED_PROTOCOLS_INDEX field; an in-scope handoff should list what the "
                "system has already built from a mechanical enumeration source (motivating "
                "failure: the dispatcher nearly re-invented an already-landed protocol)"
            )
        decision = (
            "WARN emitted: field absent in an in-scope handoff"
            if in_scope
            else "no warning: field absent, out of scope (a read, not a pass)"
        )
    else:
        _, entries = _field_block(lines, "LANDED_PROTOCOLS_INDEX")
        content = [e for e in entries if not FIELD_RECORD_LINE_RE.match(e)]
        labeled = any(
            re.search(r"\[enumerated\]|枚举源|enumeration", e, re.IGNORECASE) for e in entries
        )
        hits.append({"entries": len(entries), "content_lines": len(content),
                     "enumeration_labeled": labeled})
        if not content:
            warnings.append(
                "LANDED_PROTOCOLS_INDEX present but empty; list the built protocols / "
                "mechanisms / task roots with pointer + when-to-read, or write NONE "
                "explicitly"
            )
        elif not labeled:
            warnings.append(
                "LANDED_PROTOCOLS_INDEX carries no enumeration-source marker ([enumerated]/"
                "[manual]); a recall-only list degenerates and cannot list unknown-unknowns "
                ""
            )
        decision = (
            f"WARN emitted: {len(warnings)} landed-index finding(s)"
            if warnings
            else f"no warning: {len(content)} content line(s) with an enumeration marker"
        )
    read = RuleRead(
        rule_id="landed-protocols-index",
        searched=[
            "LANDED_PROTOCOLS_INDEX field block",
            "[enumerated]/[manual] source markers or 枚举源",
        ],
        hits=hits,
        corpus=corpus,
        decision=decision,
    )
    return warnings, read


VOLATILE_SET_TOKENS = (
    r"恒脏",
    r"tracked\s*改动",
    r"tracked\s+changes?",
    r"未提交",
    r"uncommitted",
    r"工作区",
    r"working\s+tree",
    r"在飞",
    r"未闭项",
    r"dirty",
    r"登记面",
)

VOLATILE_ADJACENCY_MAX = 10
VOLATILE_QUOTE_PAIRS = (("\u300c", "\u300d"), ("\u300e", "\u300f"),
                        ("\u201c", "\u201d"), ("`", "`"))

COUNT_LITERAL_RE = re.compile(r"(?:[0-9]+|[一二两三四五六七八九十])\s*(?:个|类|条|项|张|份|处)")

RECOMPUTE_TOKENS = (
    r"git\s+status",
    r"git\s+log",
    r"git\s+diff",
    r"git\s+ls-files",
    r"shasum",
    r"sha256sum",
    r"grep\s+-[a-zA-Z]*c",
    r"grep\s+-[a-zA-Z]*l",
    r"wc\s+-l",
    r"\bfind\s+/",
    r"\bls\s+-",
    r"\[enumerated\]",
    r"\[manual\]",
    r"枚举源",
    r"复算",
)

VOLATILE_EXEMPTION_RADIUS = 2


def volatile_enumeration_rule(
    lines: list[str], corpus: str
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []

    set_rx = [re.compile(p, re.IGNORECASE) for p in VOLATILE_SET_TOKENS]
    recompute_rx = [re.compile(p, re.IGNORECASE) for p in RECOMPUTE_TOKENS]

    def _has_recompute(idx: int) -> bool:
        lo = max(0, idx - VOLATILE_EXEMPTION_RADIUS)
        hi = min(len(lines), idx + VOLATILE_EXEMPTION_RADIUS + 1)
        window = "\n".join(lines[lo:hi])
        return any(rx.search(window) for rx in recompute_rx)

    def _quoted(line: str, start: int, end: int) -> bool:
        for op, cl in VOLATILE_QUOTE_PAIRS:
            before = line.rfind(op, 0, start)
            if before == -1:
                continue
            closing = line.find(cl, end)
            if closing != -1:
                return True
        return False

    def _gap(a: tuple[int, int], b: tuple[int, int]) -> int:
        if a[1] <= b[0]:
            return b[0] - a[1]
        if b[1] <= a[0]:
            return a[0] - b[1]
        return 0

    for idx, line in enumerate(lines):
        matched = None
        for count_m in COUNT_LITERAL_RE.finditer(line):
            if count_m.start() > 0 and line[count_m.start() - 1] == "\u7b2c":
                continue
            if _quoted(line, count_m.start(), count_m.end()):
                continue
            for rx in set_rx:
                for set_m in rx.finditer(line):
                    if _quoted(line, set_m.start(), set_m.end()):
                        continue
                    if _gap(count_m.span(), set_m.span()) <= VOLATILE_ADJACENCY_MAX:
                        matched = (count_m, set_m)
                        break
                if matched:
                    break
            if matched:
                break
        if not matched:
            continue
        count_m, set_m = matched
        exempt = _has_recompute(idx)
        hits.append(
            _hit(idx, count_m.start(), count_m.group(0), line.strip()[:120])
            | {"set_token": set_m.group(0), "recompute_within_radius": exempt}
        )
        if not exempt:
            warnings.append(
                "volatile enumeration at line %d: '%s' counts a live object set (%s) with no "
                "recompute command within %d lines; the count is false as soon as the set "
                "changes — give the receiver the command, not the number"
                % (idx + 1, count_m.group(0), set_m.group(0), VOLATILE_EXEMPTION_RADIUS)
            )

    unexempt = sum(1 for h in hits if not h["recompute_within_radius"])
    read = RuleRead(
        rule_id="volatile-enumeration",
        searched=[
            "count literal (numeral + Chinese classifier) within %d chars of a live-object-set "
            "token, excluding ordinals and quoted counts" % VOLATILE_ADJACENCY_MAX,
            "recompute command or enumeration-source marker within +/-%d lines"
            % VOLATILE_EXEMPTION_RADIUS,
        ],
        hits=hits,
        corpus=corpus,
        decision=(
            "WARN emitted: %d counted claim(s) about a live object set with no adjacent "
            "recompute command (%d exempt)" % (unexempt, len(hits) - unexempt)
            if unexempt
            else "no WARN: %d counted claim(s) found, all with an adjacent recompute command "
            "(searched, not seen)" % len(hits)
        ),
    )
    return warnings, read


METHOD_ENTRY_RE = re.compile(r"^\s*(?:(新增|新立|继承|退役)\s+)?([A-Z]-?\d+)(?=\s|$|[:：.、])")
CONCRETIZATION_CARRIER_RE = re.compile(r"(?:\$SKILL_ROOT/)?[~/\w.\-]+\.(?:py|sh)\b")
CONCRETIZATION_SECTION_RE = re.compile(r"(?<![A-Z0-9_])METHOD_INCREMENT(?![A-Z0-9_])")
MD_HEADING_RE = re.compile(r"^(#{1,6})\s*\S")


def _method_increment_span(lines: list[str]) -> "tuple[int, int] | None":
    start = next((i for i, line in enumerate(lines)
                  if re.match(r"^\s*METHOD_INCREMENT\s*=", line)
                  or (line.startswith("#") and CONCRETIZATION_SECTION_RE.search(line))), None)
    if start is None:
        return None
    head = MD_HEADING_RE.match(lines[start])
    start_level = len(head.group(1)) if head else 2
    end, closed_by = len(lines), "end-of-file"
    for idx in range(start + 1, len(lines)):
        if re.match(r"^(?!METHOD_INCREMENT\s*=)[A-Z][A-Z0-9_]{3,}\s*=", lines[idx]):
            end, closed_by = idx, "next field: " + lines[idx].split("=", 1)[0]
            break
        m = MD_HEADING_RE.match(lines[idx])
        if not m or CONCRETIZATION_SECTION_RE.search(lines[idx]):
            continue
        level = len(m.group(1))
        if level <= start_level:
            end, closed_by = idx, "heading-level-%d: %s" % (level, lines[idx].strip()[:40])
            break
    return start, end, start_level, closed_by

CARRIER_STATE_ENV = "HANDOFF_ACTION_POINTS"


def _action_point_match(raw_written: str, resolved: "Path") -> str:
    patterns = os.environ.get(CARRIER_STATE_ENV, "").strip()
    if not patterns:
        return "NOT_CHECKED"
    forms = {f for f in (raw_written, str(resolved)) if f}
    basename = resolved.name
    best = "NONE"
    surfaces_seen = 0
    for pattern in patterns.split(":"):
        pattern = pattern.strip()
        if not pattern:
            continue
        expanded = glob.glob(os.path.expanduser(pattern), recursive=True)
        surfaces_seen += len(expanded)
        for surface in expanded:
            try:
                text = Path(surface).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for line in text.splitlines():
                full = any(f in line for f in forms)
                if full and not line.strip().startswith("#"):
                    return "COMMAND"
                if full:
                    best = "COMMENT_ONLY"
                elif basename and basename in line and best == "NONE":
                    best = "BASENAME_ONLY"
    if best == "NONE" and surfaces_seen == 0:
        return "NO_SURFACE_MATCHED"
    return best


def _carrier_facts(carrier: str, base_dir: "Path | None") -> dict:
    raw = resolve_path_token(carrier)
    candidates: list[Path] = [raw] if raw.is_absolute() else []
    if not raw.is_absolute():
        if base_dir is not None:
            candidates.append(resolve_path_token(carrier, base_dir))
        candidates.append(Path.cwd() / raw)
    found = next((c for c in candidates if c.exists()), None)
    match = "NOT_CHECKED" if found is None else _action_point_match(carrier, found)
    return {
        "carrier": carrier,
        "carrier_resolved": str(found) if found is not None else None,
        "carrier_present": found is not None,
        "action_point_match": match,
        "native_event": "NOT_OBSERVED",
        "carrier_state": ("MISSING" if found is None
                          else "TEXT_REFERENCED" if match == "COMMAND"
                          else "EXISTS"),
    }


def concretization_rate_rule(
    lines: list[str], corpus: str, in_scope: bool, base_dir: "Path | None" = None
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    if not in_scope:
        return warnings, RuleRead(
            rule_id="concretization-rate",
            searched=["METHOD_INCREMENT entries (skipped: handoff not in altitude scope)"],
            hits=[], corpus=corpus, decision="SKIP: out of scope",
        )

    span = _method_increment_span(lines)
    if span is None:
        return warnings, RuleRead(
            rule_id="concretization-rate",
            searched=["METHOD_INCREMENT section marker"],
            hits=[], corpus=corpus,
            decision="SKIP: no METHOD_INCREMENT section",
        )
    start, end, _start_level, closed_by = span

    blocks: list[tuple[str, list[str]]] = []
    current_id = None
    current: list[str] = []
    for line in lines[start:end]:
        m = METHOD_ENTRY_RE.match(line)
        if m:
            if current_id is not None:
                blocks.append((current_id, current))
            current_id = m.group(2)
            current = [line]
        elif current_id is not None:
            if line.startswith((" ", "\t")) or not line.strip():
                current.append(line)
            else:
                blocks.append((current_id, current))
                current_id = None
                current = []
    if current_id is not None:
        blocks.append((current_id, current))

    total = len(blocks)
    anchored = 0
    missing_names: list[str] = []
    wired = 0
    abs_spellings = [m.group(0) for m in CONCRETIZATION_CARRIER_RE.finditer("\n".join(lines))
                     if m.group(0).startswith(("/", "~/"))]
    for entry_id, block in blocks:
        names = [m.group(0) for m in CONCRETIZATION_CARRIER_RE.finditer("\n".join(block))]
        carrier = None
        for name in names:
            facts = _carrier_facts(name, base_dir)
            if facts["carrier_state"] != "MISSING":
                carrier = name
                break
        if carrier is None:
            for name in names:
                if name.startswith(("/", "~", "$")):
                    continue
                tail = "/" + name.lstrip("./")
                alt = next((a for a in abs_spellings if a.endswith(tail)
                            and _carrier_facts(a, base_dir)["carrier_state"] != "MISSING"), None)
                if alt:
                    carrier, facts = alt, _carrier_facts(alt, base_dir)
                    break
        if carrier is None and names:
            carrier, facts = names[0], _carrier_facts(names[0], base_dir)
        if not carrier:
            hits.append({"entry": entry_id, "carrier": None, "carrier_state": "NONE",
                         "carrier_resolved": None, "carrier_present": False,
                         "action_point_match": "NOT_CHECKED", "native_event": "NOT_OBSERVED"})
            continue
        anchored += 1
        if facts["carrier_state"] == "MISSING":
            missing_names.append(carrier)
        elif facts["carrier_state"] == "TEXT_REFERENCED":
            wired += 1
        hits.append({"entry": entry_id, **facts})
    missing = len(missing_names)

    if total == 0:
        decision = "SKIP: section present but no numbered method entries parsed"
    else:
        rate = anchored / total
        wiring_checked = bool(os.environ.get(CARRIER_STATE_ENV, "").strip())
        decision = (
            "carrier reference %d/%d entries name an executable carrier; of those "
            "%d MISSING, %d EXISTS, %d TEXT_REFERENCED%s"
            % (anchored, total, missing, anchored - missing - wired, wired,
               "" if wiring_checked else " (wiring not checked: %s unset)" % CARRIER_STATE_ENV)
        )
        if missing:
            warnings.append(
                "METHOD_INCREMENT: %d of %d referenced carriers do not exist on disk (%s) — "
                "a named-but-absent carrier reads as mechanized and fires nowhere. Fix the "
                "path, or record the entry as text. This is also the 'carrier disappeared' "
                "retirement trigger for the entry that names it."
                % (missing, anchored, ", ".join(missing_names[:3]))
            )
        if anchored == 0:
            warnings.append(
                "METHOD_INCREMENT: 0 of %d entries name an executable carrier (.py/.sh). "
                "Text entries are not invalid — local n>=2 measurement puts their "
                "effective-consumption rate at 47%%-83%% — but none fires on its own, so "
                "each depends on the next window actually reading it." % total
            )
        elif rate < 0.5:
            warnings.append(
                "METHOD_INCREMENT: %d of %d entries name an executable carrier; the rest "
                "are text that fires only when read. Say which of the two channels this "
                "window relied on; entry count alone is not progress." % (anchored, total)
            )

    return warnings, RuleRead(
        rule_id="concretization-rate",
        searched=[
            "METHOD_INCREMENT entry lines matching [新增|新立|继承|退役] <ID>",
            "an executable carrier path (.py/.sh) inside each entry block",
            "each carrier resolved into independent facts: carrier_resolved / "
            "carrier_present / action_point_match / native_event, summarised conservatively "
            "as NONE/MISSING/EXISTS/TEXT_REFERENCED. native_event is always NOT_OBSERVED: "
            "no local event-registration surface exists, so wiring is never asserted "
            "(action-point text is read only when %s is set)" % CARRIER_STATE_ENV,
        ],
        hits=hits, corpus=corpus, decision=decision,
    )


STATE_BLOCK_BOUNDS = (
    ("NEW_SINCE_PREDECESSOR=", "AUTHORITY_OR_STATE_CHANGED="),
    ("UNLANDED_DIRECTIONS=", "  Checked:"),
)
STATE_ANCHOR_RE = tuple(
    re.compile(p) for p in (
        r"git\s+(?:status|log|diff|ls-files|show|check-ignore)",
        r"shasum|sha256sum",
        r"\bgrep\s+-|\brg\s+",
        r"[/\w.\-]+\.(?:py|sh)\b",
        r"[/\w.\-]+\.md\b",
        r"\b[0-9a-f]{7,}\b",
        r"--[a-z][a-z\-]{3,}",
        r"\bF-\d{4}-\d+\b",
    )
)
STATE_CLAIM_LEAD = ("·", "-", "\U0001f534")
STATE_ANCHOR_MIN_RATE = 0.5


def state_anchor_rate_rule(
    lines: list[str], corpus: str
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    total = anchored = 0

    for start_tok, end_tok in STATE_BLOCK_BOUNDS:
        inside = False
        for idx, line in enumerate(lines):
            if line.startswith(start_tok):
                inside = True
                continue
            if not inside:
                continue
            if line.startswith(end_tok) or (
                line[:1].strip() and re.match(r"^[A-Z][A-Z0-9_]*=", line)
            ):
                inside = False
                continue
            claim = line.strip()
            if not claim.startswith(STATE_CLAIM_LEAD):
                continue
            total += 1
            has_anchor = any(rx.search(line) for rx in STATE_ANCHOR_RE)
            if has_anchor:
                anchored += 1
            else:
                hits.append(_hit(idx, 0, claim[:60], claim[:120]) | {"anchored": False})

    if total == 0:
        decision = "SKIP: no NEW_SINCE_PREDECESSOR / UNLANDED_DIRECTIONS state claims parsed"
        return warnings, RuleRead(
            rule_id="state-anchor-rate",
            searched=["state claim lines inside NEW_SINCE_PREDECESSOR / UNLANDED_DIRECTIONS"],
            hits=hits, corpus=corpus, decision=decision,
        )

    rate = anchored / total
    decision = "state-anchor %d/%d claims carry a recompute anchor" % (anchored, total)
    if rate < STATE_ANCHOR_MIN_RATE:
        warnings.append(
            "state claims: only %d of %d carry a recompute anchor (path / commit / --selftest "
            "/ finding id). The rest are bare snapshots that expire silently — the receiver "
            "cannot re-derive them at consumption time. This handoff's own rule is "
            "「不登记易变读数，只给复算命令」."
            % (anchored, total)
        )

    return warnings, RuleRead(
        rule_id="state-anchor-rate",
        searched=[
            "state claim lines (leading · / - / \U0001f534) inside "
            "NEW_SINCE_PREDECESSOR and UNLANDED_DIRECTIONS",
            "a recompute anchor on each: path(.py/.sh/.md) | commit hex | --selftest | F-YYYY-N",
        ],
        hits=hits, corpus=corpus, decision=decision,
    )


ALTITUDE_CEILING = "L3"
ALTITUDE_VALUE_RE = re.compile(
    r"^[ \t]*(L_CARRY|NEXT_FLOOR)[ \t]*[=:：][ \t]*[\"'\u300c\u300e]?[ \t]*(L\d+)", re.M
)


RECURSION_PRED_RE = re.compile(r"(?m)^[ \t]*PREDECESSOR_HANDOFF_ID[ \t]*=[ \t]*(\S+)")
RECURSION_VOID = ("NOT_APPLICABLE", "NONE", "UNKNOWN", "N/A", "-")
RECURSION_INHERIT_PTR_RE = re.compile(
    r"(?m)^[ \t]*UNCHANGED_CRITICAL_ANCHORS_CARRIED_BY_REFERENCE[ \t]*=[ \t]*(.*)$")


CROSSREF_DIR_RE = re.compile(r"(?<![\w/~.$])(\d{2}_[A-Z][A-Z0-9_]+)/(?=[A-Za-z0-9_])")
CROSSREF_ROOTED_RE = re.compile(r"[/~$][\w./$-]*$")



MI_CATEGORY_RE = re.compile(r"^\s*[ABC][ \t\u3000]+\S")
MI_BULLET_RE = re.compile(r"^\s*[·•\-][ \t]+\S")
MI_LANDING_OUT_RE = re.compile(r"\u21d2[ \t]*(?:G\.(\d+)|NOT_LANDED[ \t]*=[ \t]*(\S))")
MI_LANDING_ENTRIES_ENV = "SESSION_HANDOFF_ENTRIES"
MI_LANDING_ENTRIES_DEFAULT = ""
MI_LEDGER_ID_RE = re.compile(r"(?m)^#{1,6}[ \t]+G\.(\d+)\b")
MI_LANDING_FLOOR = "20260920"
MI_RULING_ANCHOR_FLOOR = "20260923"


def method_increment_landing_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    rid = "method-increment-landing"
    _d = _PA_DATE_RE.search(getattr(path, "name", "") or "")
    if not _d:
        return warnings, RuleRead(
            rule_id=rid, searched=["METHOD_INCREMENT entries: landing declaration"], hits=[], corpus=corpus,
            decision="NOT_RUN(no-filename-date): the landing floor is keyed on the filename date, which this file lacks")
    if _d.group(1) < MI_LANDING_FLOOR:
        return warnings, RuleRead(
            rule_id=rid, searched=["METHOD_INCREMENT entries: landing declaration"], hits=[], corpus=corpus,
            decision="SKIP: below landing floor %s by filename date — 存量件不追溯（同 CHK-7）" % MI_LANDING_FLOOR)
    span = _method_increment_span(lines)
    if span is None:
        return warnings, RuleRead(
            rule_id=rid, searched=["METHOD_INCREMENT section"], hits=[], corpus=corpus,
            decision="SKIP: no METHOD_INCREMENT section in this handoff")
    s, e, _lvl, _closed = span
    entries: list[tuple[str, int, list[str]]] = []
    for i in range(s + 1, e):
        m = METHOD_ENTRY_RE.match(lines[i])
        if m:
            entries.append((m.group(2), i, [lines[i]]))
        elif entries:
            entries[-1][2].append(lines[i])
    _raw = os.environ.get(MI_LANDING_ENTRIES_ENV)
    ledger = (MI_LANDING_ENTRIES_DEFAULT if _raw is None else _raw).strip()
    hits: list[dict] = []
    known_ids: "set[str] | None" = None
    if not ledger:
        dangling_face = "NOT_RUN"
    else:
        try:
            _ledger_text = resolve_path_token(ledger).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            dangling_face = "NOT_RUN(unreadable)"
            warnings.append(
                "$%s is set but the registry could not be opened (%s) — the dangling-id check did not run; "
                "it is reported NOT_RUN, not RUN" % (MI_LANDING_ENTRIES_ENV, exc.__class__.__name__))
        else:
            known_ids = set(MI_LEDGER_ID_RE.findall(_ledger_text))
            if known_ids:
                dangling_face = "RUN"
            else:
                known_ids = None
                dangling_face = "NOT_RUN(no G.N heading parsed)"
                warnings.append(
                    "$%s points at a file with no `### G.N` heading — 0 registry ids parsed, so the dangling-id "
                    "check did not run (an opened-but-empty face is reported, not read as green)"
                    % MI_LANDING_ENTRIES_ENV)
    without = 0
    ruling_on = _d.group(1) >= MI_RULING_ANCHOR_FLOOR
    rulings = rulings_anchored = 0
    for label, line_no, body in entries:
        if ruling_on and label.startswith("A"):
            rulings += 1
            if _UNLANDED_ANCHOR_RE.search("\n".join(body)):
                rulings_anchored += 1
            else:
                hits.append(_hit(line_no, 0, label, "no source anchor"))
                warnings.append(
                    "METHOD_INCREMENT ruling %s carries no verbatim-source anchor (<transcript> @ <timestamp>) — "
                    "the next window can read only this producer's paraphrase, which is where the principle "
                    "behind the instance gets lost" % label)
        if MI_LANDING_OUT_RE.search("\n".join(body)):
            hits.append(_hit(line_no, 0, label, "exit declared"))
            if known_ids is not None:
                for _m in MI_LANDING_OUT_RE.finditer("\n".join(body)):
                    if _m.group(1) and _m.group(1) not in known_ids:
                        hits.append(_hit(line_no, 0, label + " G." + _m.group(1), "dangling ledger id"))
                        warnings.append(
                            "METHOD_INCREMENT entry %s declares landing at G.%s, which is not a heading in $%s — "
                            "the declared exit does not exist" % (label, _m.group(1), MI_LANDING_ENTRIES_ENV))
            continue
        without += 1
        hits.append(_hit(line_no, 0, label, "no exit declaration"))
        warnings.append(
            "METHOD_INCREMENT entry %s has no landing declaration — value produced this window "
            "has no exit (declare where it lands, or declare explicitly that it does not)" % label)
    if not entries:
        bullets: list[list[str]] = []
        in_cat = False
        for i in range(s + 1, e):
            ln = lines[i]
            if MI_CATEGORY_RE.match(ln):
                in_cat = True; continue
            if in_cat and MI_BULLET_RE.match(ln):
                bullets.append([ln]); continue
            if bullets and ln.strip() and not ln.lstrip().startswith("```"):
                bullets[-1].append(ln)
        if bullets:
            declared = sum(1 for b_ in bullets if MI_LANDING_OUT_RE.search("\n".join(b_)))
            warnings.append(
                "METHOD_INCREMENT has %d bullet-form entries without IDs (%d/%d carry a landing declaration) — "
                "ID-based checks (dangling ledger id, ruling source anchor) cannot run on them; number the entries "
                "(A1 / B1 / C1 …) as in SKILL.md's template" % (len(bullets), declared, len(bullets)))
            decision = ("WARN emitted: %d bullet-form entries without IDs, %d/%d with a landing declaration; "
                        "ID-based checks NOT_RUN" % (len(bullets), declared, len(bullets)))
        else:
            decision = "SKIP: section present but no entries parsed"
    else:
        decision = ("%d/%d entries carry a landing declaration; dangling-id check=%s"
                    % (len(entries) - without, len(entries), dangling_face))
        decision += ("; rulings with source anchor %d/%d" % (rulings_anchored, rulings) if ruling_on
                     else "; ruling-anchor check SKIP (below floor %s)" % MI_RULING_ANCHOR_FLOOR)
        if dangling_face == "NOT_RUN":
            decision += (" (set $%s to a registry file to enable it — "
                         "an unchecked face is reported, not silently passed)"
                         % MI_LANDING_ENTRIES_ENV)
    return warnings, RuleRead(
        rule_id=rid, searched=["METHOD_INCREMENT entries: landing declaration"],
        hits=hits, corpus=corpus, decision=decision)


EVOLUTION_KERNEL_FLOOR = "20260923"
EVOLUTION_KERNEL_MAX_ITEMS = 12
EK_INTEGRAL_FLOOR = "20261018"
EK_HEAD_RE = re.compile(r"^\s*(?:#{1,6}\s*)?EVOLUTION_KERNEL\b")
EK_ITEM_RE = re.compile(r"^\s*(K\d+)[\s:：.]")
EK_RANGE_LINE_RE = re.compile(r"^\s*(?:[-*+]\s*)?K(\d+)[ \t]*(?:[–—~～-]|到|至|\.\.\.?|…)[ \t]*K(\d+)")
EK_RANGE_CARRY_RE = re.compile(r"同前代|前代|继承|保留|carried|inherit", re.IGNORECASE)
EK_POINTER_RE = re.compile(r"(?<![\w/$])(" + PATH_ROOT_ALT + r"[\w./~-]+\.(?:py|sh))(?::[A-Za-z_][\w-]*)?")


def _ek_pointer_ok(text: str) -> bool:
    for m in EK_POINTER_RE.finditer(text):
        if resolve_path_token(m.group(1)).is_file():
            return True
    return False


REQ_BLOCK_RE = re.compile(r"^\s*USER_REQUIREMENTS_VERBATIM\s*=")
REQ_CANON_RE = re.compile(r"^\s*USER_REQUIREMENTS_CANONICAL\s*=\s*(\S+)\s+sha256=([0-9a-f]{64})\s*$")
REQ_PREFIX = re.compile(r"^\s*(?:[-*+]\s+)?(?:[A-Z]{1,3}\d+[a-z]?\s+)?「")
REQ_CONT = re.compile(r"^\s*[—–]{1,2}\s+(\S.*?)\s*$")
REQ_SEPARATOR = re.compile(r"\s*(?:—{2,}|─{2,}|-{3,})\s*")
REQ_LABELED_SEP = re.compile(r"^\s*(?:—{2,}|─{2,}|-{3,}).*?(?:—{2,}|─{2,}|-{3,})\s*$")
REQ_NOTE_LINE = re.compile(r"^\s*(?:[-*+]\s+)?[（(][^「」]*[）)]\s*$")
REQ_FORMAT_KINDS = ("unparsed requirement or deletion record", "missing requirement source")
REQ_DROP = re.compile(r"^\s*(?:[-*+]\s+)?删除[:：]\s*「(.+?)」\s*⇐\s*「(.+)」\s*[—–-]\s*(\S.*)$")


def _balanced_end(text, pos, pairs):
    stack = []
    for i in range(pos, len(text)):
        ch = text[i]
        if ch in pairs:
            stack.append(pairs[ch])
        elif ch in pairs.values():
            if not stack or ch != stack.pop():
                return None
            if not stack:
                return i + 1
    return None


def _quote_record(line):
    prefix = REQ_PREFIX.match(line)
    if not prefix:
        return None
    start = prefix.end()
    end = _balanced_end(line, start - 1, {"「": "」"})
    if not end or not line[start:end - 1].strip():
        return None
    tail = line[end:].strip()
    rest = tail
    if rest.startswith(("（", "(")):
        stop = _balanced_end(rest, 0, {"（": "）", "(": ")"})
        if not stop or not rest[1:stop - 1].strip():
            return None
        rest = rest[stop:].lstrip()
    if rest.startswith("+"):
        note = re.match(r"\+\s*粘贴件《([^《》]+)》\s*", rest)
        if not note or not note[1].strip():
            return None
        rest = rest[note.end():]
    if rest and rest[0] not in "—–-@":
        return None
    source = (rest if rest[0] == "@" else rest[1:]).strip() if rest else ""
    if not source or not source.strip("—–- "):
        return line[start:end - 1], None
    return line[start:end - 1], (tail[:-len(rest)].strip(), source)


def _predecessor_names(value):
    if value.count("`") % 2:
        return []
    parts = re.finditer(r"`([^`\n]+)`|[^\s（）()\[\]`<>,，;；|=]+", value)
    names = []
    for part in parts:
        name = (part[1] or part[0]).strip()
        if not name.endswith(".md"):
            continue
        if re.search(r"(?i)(?:^|[._-])(?:receipt|supplement|seal)(?:[._][a-z0-9_-]+)*\.md$", Path(name).name):
            continue
        left = value[:part.start()].rstrip()
        if (part[1] is None and left and left[-1] not in "（([`<,，;；|="
                and not left.endswith((".md", ".sha256")) and not name.startswith(("/", "~/", "$SKILL_ROOT/"))):
            return []
        if name not in names:
            names.append(name)
            if len(names) > 1:
                break
    return names


def _requirements(lines, path, issues, *, prior=False, verified_sha=None, unchanged=None, fmt=None):
    body, pointers = [], []
    inside = seen = gap = False
    for lno, line in enumerate(lines, 1):
        if "USER_REQUIREMENTS_CANONICAL" in line and re.match(r"^\s*USER_REQUIREMENTS_CANONICAL\s*=", line):
            pointers.append(REQ_CANON_RE.fullmatch(line))
        if REQ_BLOCK_RE.match(line):
            rest = REQ_BLOCK_RE.sub("", line).strip()
            if seen or (rest and not REQ_NOTE_LINE.match(rest)):
                issues.append("ambiguous verbatim block")
            inside = seen = True
        elif inside:
            if not line.strip():
                gap = True
            elif re.match(r"^\s*(?:```|~~~|#|[A-Z][A-Z0-9_]{3,}\s*=)", line):
                inside = False
            elif gap:
                if REQ_PREFIX.match(line) or REQ_DROP.match(line) or REQ_SEPARATOR.fullmatch(line):
                    issues.append("discontinuous verbatim block")
                inside = False
            elif not line.lstrip().startswith("[解读]"):
                body.append((line, f"L{lno}"))
    digest = None
    if pointers:
        if len(pointers) != 1 or not pointers[0]:
            issues.append("malformed or multiple canonical pointers")
        else:
            name, sha = pointers[0].groups()
            if sha == verified_sha:
                digest = sha
            else:
                try:
                    f = resolve_path_token(name, path.parent)
                    if prior and f.parent != path.parent:
                        raise ValueError
                    raw = _req_bytes(f)
                    matched = hashlib.sha256(raw).hexdigest() == sha
                    if not matched:
                        old = _git_revision_by_sha(f, sha)
                        if old is not None:
                            raw, matched = old, True
                    if not matched:
                        issues.append("canonical sha256 mismatch: observed text is unverified, recover the pinned revision")
                    if not matched and prior:
                        issues.append("previous requirements unknown")
                    elif sha == unchanged and matched and not seen and raw.strip():
                        return set(), set(), sha
                    else:
                        rows = raw.decode("utf-8-sig").splitlines()
                        body.extend((l, f"{f.name}:L{n}") for n, l in enumerate(rows, 1)
                                    if l.strip() and not l.lstrip().startswith(("#", "[解读]")))
                        digest = sha if matched else None
                except (OSError, ValueError, RuntimeError):
                    issues.append("canonical source unavailable or outside safe comparison scope")
    words, drops = set(), set()
    where = {k: [] for k in REQ_FORMAT_KINDS}
    last = None
    for line, loc in body:
        if (c := REQ_CONT.match(line)) and last and last[0][1] is None and not REQ_LABELED_SEP.match(line):
            words.discard(last[0])
            words.add((last[0][0], ("", c[1])))
            where["missing requirement source"].remove(last[1])
            last = None
            continue
        last = None
        if m := REQ_DROP.fullmatch(line):
            drops.add(m.groups())
        elif REQ_SEPARATOR.fullmatch(line) or REQ_LABELED_SEP.match(line) or REQ_NOTE_LINE.match(line):
            continue
        elif item := _quote_record(line):
            words.add(item)
            if item[1] is None:
                where["missing requirement source"].append(loc)
                last = (item, loc)
        else:
            where["unparsed requirement or deletion record"].append(loc)
    if fmt is not None:
        for kind, locs in where.items():
            if locs:
                fmt.append(f"{kind} ({len(locs)}): {', '.join(locs[:8])}{' …' if len(locs) > 8 else ''}")
    if (seen or (digest and digest != verified_sha)) and not (words or drops):
        issues.append("empty requirement source")
    return words, drops, digest


def _git_revision_by_sha(f, sha, depth=30):
    try:
        log = subprocess.run(["git", "-C", str(f.parent), "log", f"-n{depth}", "--format=%H", "--", f.name],
                             capture_output=True, text=True, timeout=10)
        for commit in log.stdout.split():
            blob = subprocess.run(["git", "-C", str(f.parent), "show", f"{commit}:./{f.name}"],
                                  capture_output=True, timeout=10)
            if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == sha:
                return blob.stdout
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def _req_bytes(f):
    resolved = str(f.resolve())
    def policy_path(name):
        if sys.platform == "darwin" and name.startswith(("/private/tmp/", "/private/var/folders/")):
            return name[len("/private"):]
        return name
    if (f.suffix.lower() not in {".txt", ".md"} or f.is_symlink()
            or any(re.search(r"(?i)credential|token|secret|private|vault|\.git/|\.obsidian/|(?:^|/)\.env", policy_path(n))
                   for n in (str(f), resolved))
            or not f.is_file()):
        raise ValueError
    return f.read_bytes()


def requirements_carry_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    issues = []
    here = Path(path or "handoff.md")
    before = []
    refs = [l.split("=", 1)[1].strip() for l in lines
            if "PREDECESSOR_HANDOFF_ID" in l and re.match(r"^\s*PREDECESSOR_HANDOFF_ID\s*=", l)]
    if len(refs) > 1:
        issues.append("multiple predecessor declarations")
    wanted, retired = set(), set()
    decision = "SKIP: no comparable predecessor"
    if len(refs) == 1:
        names = _predecessor_names(refs[0])
        if not names and ".md" in refs[0]:
            issues.append("unresolved predecessor syntax")
        if len(names) > 1:
            issues.append("ambiguous predecessor path")
        elif names:
            try:
                pred = resolve_path_token(names[0], here.parent)
                if not pred.is_file():
                    decision = "SKIP: predecessor not on disk"
                elif here.exists() and pred.samefile(here):
                    issues.append("self predecessor")
                else:
                    before = _req_bytes(pred).decode("utf-8-sig").splitlines()
            except (OSError, ValueError, RuntimeError):
                issues.append("predecessor unreadable")
    unchanged = None
    if before and not any(REQ_BLOCK_RE.match(l) for l in before):
        old = [m[2] for l in before if (m := REQ_CANON_RE.fullmatch(l))]
        if len(old) == 1:
            unchanged = old[0]
    fmt: list[str] = []
    current, drops, sha = _requirements(lines, here, issues, unchanged=unchanged, fmt=fmt)
    if before:
        wanted, retired, old_sha = _requirements(before, pred, issues, prior=True, verified_sha=sha)
        decision = "compared immediate predecessor"
        if sha and sha == old_sha:
            decision += " (identical canonical digest, no semantic check, counts cover inline delta)"
        elif not old_sha and not wanted and not retired:
            decision = "SKIP: no predecessor requirements"
    unverified = any(x.startswith("canonical sha256 mismatch") for x in issues)
    removed = set() if unverified else {d[0] for d in drops}
    missing = {row for row in wanted - current if row[0] not in removed}
    kept = {q for q, _ in current}
    reanchored = {row for row in missing if row[0] in kept}
    missing -= reanchored
    if missing:
        reason = "absent from observed quotes (identity unresolved)" if unverified else "missing or changed"
        issues.append(f"{len(missing)} predecessor requirement(s) {reason}")
    if reanchored and not unverified:
        issues.append(f"{len(reanchored)} requirement(s) kept verbatim but source or note changed: keep interpretation off the record line")
    if retired - drops:
        issues.append("deletion history lost or altered")
    if any(q in removed for q, _ in current):
        issues.append("requirement both active and deleted: check latest decision")
    warnings = ["USER_REQUIREMENTS_VERBATIM / USER_REQUIREMENTS_CANONICAL: " + x for x in dict.fromkeys(issues)]
    hits = [{"carried": len(wanted & current), "of": len(wanted), "dropped_with_record": len(removed),
             "form": "canonical" if sha else "block", "format": fmt}]
    if unverified:
        hits[0].update(form="unverified", observed_exact=len(wanted & current), carried=0)
    return warnings, RuleRead("requirements-carry", ["exact quotes and deletion records, verified canonical source"],
                              hits, corpus, "WARN: check source and authority" if warnings else decision)


DNR_KEY = "DO_NOT_REOPEN_UNLESS_TRIGGERED"
DNR_DECLARE_KEYS = ("SUPERSEDED_OR_CORRECTED", "AUTHORITY_OR_STATE_CHANGED")
DNR_POINTER_RE = re.compile(r"前件全部|同前件|见前件|沿用前件|(?i:all\s+predecessor\s+items|predecessor'?s\s+(?:full\s+)?list)")
DNR_EMPTY_RE = re.compile(r"(?i)\s*(?:none|n/?a|无|—|-)?\s*[。.]?\s*")


def _field_text(lines, key):
    out, on = [], False
    for l in lines:
        m = re.match(r"^\s*([A-Z][A-Z0-9_]{3,})\s*=(.*)$", l)
        if m:
            on = m.group(1) == key
            if on:
                out.append(m.group(2))
            continue
        if l.lstrip().startswith(("#", "```", "~~~")):
            on = False
            continue
        if on:
            out.append(l)
    return "\n".join(out).strip() if out else None


def _dnr_core(s):
    prev = None
    while prev != s:
        prev, s = s, re.sub(r"[（(][^（）()]*[）)]", "", s)
    s = re.split(r"[（(]", s, 1)[0]
    return re.sub(r"[\s`*「」『』“”\"'·•]+", "", s).strip("-—;；。,，:：")


def _dnr_items(text):
    parts, buf, depth = [], [], 0
    for ch in text or "":
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
        if depth == 0 and ch in "·；;\n":
            parts.append("".join(buf)); buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    items = []
    for raw in parts:
        raw = re.sub(r"^\s*(?:[-*•]|\d+[.)、]|[①-⑳])\s*", "", raw).strip()
        if raw and not DNR_POINTER_RE.search(raw) and len(_dnr_core(raw)) >= 3:
            items.append(raw)
    return items


def do_not_reopen_carry_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    issues = []
    here = Path(path or "handoff.md")
    refs = [l.split("=", 1)[1].strip() for l in lines if re.match(r"^\s*PREDECESSOR_HANDOFF_ID\s*=", l)]
    decision, before = "SKIP: no comparable predecessor", None
    if len(refs) == 1:
        cands = _predecessor_names(refs[0])
        if len(cands) == 1:
            try:
                pred = resolve_path_token(cands[0], here.parent)
                if not pred.is_file():
                    decision = "SKIP: predecessor not on disk"
                elif not (here.exists() and pred.samefile(here)):
                    before = _req_bytes(pred).decode("utf-8-sig").splitlines()
            except (OSError, ValueError, RuntimeError):
                decision = "SKIP: predecessor unreadable"
    hits = [{"of": 0, "carried": 0, "by_pointer": 0, "declared": 0, "missing": []}]
    if before is not None:
        old = _field_text(before, DNR_KEY)
        wanted = _dnr_items(old) if old and not DNR_EMPTY_RE.fullmatch(old) else []
        if not wanted:
            decision = "SKIP: predecessor has no DO_NOT_REOPEN items"
        else:
            now = _field_text(lines, DNR_KEY) or ""
            now_core = _dnr_core(now)
            declared = _dnr_core("\n".join(_field_text(lines, k) or "" for k in DNR_DECLARE_KEYS))
            pointer = bool(DNR_POINTER_RE.search(now))
            h = hits[0]
            h["of"] = len(wanted)
            for it in wanted:
                c = _dnr_core(it)
                if c in now_core:
                    h["carried"] += 1
                elif c in declared or (len(c) >= 8 and c[:8] in declared):
                    h["declared"] += 1
                elif pointer:
                    h["by_pointer"] += 1
                else:
                    h["missing"].append(it[:60])
            decision = "compared immediate predecessor"
            if h["missing"]:
                shown = " · ".join(h["missing"][:5]) + (" …" if len(h["missing"]) > 5 else "")
                issues.append(f"{len(h['missing'])} predecessor item(s) neither carried nor retired: {shown} —— "
                              "keep each verbatim, write the pointer 前件全部 DO_NOT_REOPEN 项, or retire it under "
                              "SUPERSEDED_OR_CORRECTED with the reason")
    warnings = [DNR_KEY + ": " + x for x in issues]
    return warnings, RuleRead("do-not-reopen-carry", ["predecessor DO_NOT_REOPEN items carried, pointed to, or retired with a reason"],
                              hits, corpus, "WARN: settled routes dropped silently" if warnings else decision)


def evolution_kernel_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    rid = "evolution-kernel"
    searched = ["EVOLUTION_KERNEL section; K-items; anchor = on-disk mechanism path | recompute/refutation command"]
    start = next((i for i, l in enumerate(lines) if EK_HEAD_RE.match(l)), None)
    _d = _PA_DATE_RE.search(getattr(path, "name", "") or "")
    in_floor = bool(_d) and _d.group(1) >= EVOLUTION_KERNEL_FLOOR
    if start is None:
        if in_floor:
            warnings.append(
                "EVOLUTION_KERNEL absent — this handoff carries this window's derivative (METHOD_INCREMENT) "
                "but no integral: the integrated, anchored base that the next window builds on. Without it the "
                "chain is a series of snapshots and earlier load-bearing content drops out after two windows.")
            decision = "WARN emitted: absent at/after floor %s" % EVOLUTION_KERNEL_FLOOR
        else:
            decision = "SKIP: no EVOLUTION_KERNEL section (below floor %s or undated — not required)" % EVOLUTION_KERNEL_FLOOR
        return warnings, RuleRead(rule_id=rid, searched=searched, hits=[], corpus=corpus, decision=decision)
    end = len(lines)
    head = MD_HEADING_RE.match(lines[start])
    fenced: set[int] = set()
    if head:
        fenced = fenced_line_set(lines)
        level = len(head.group(1))
        for j in range(start + 1, len(lines)):
            h = MD_HEADING_RE.match(lines[j])
            if h and j not in fenced and len(h.group(1)) <= level:
                end = j
                break
    else:
        for j in range(start + 1, len(lines)):
            s = lines[j].strip()
            if MD_HEADING_RE.match(lines[j]) or s.startswith("```") or s.startswith("~~~") \
                    or re.match(r"^[A-Z][A-Z0-9_]*\s*=", lines[j]):
                end = j
                break
    ref_lines = {j for j in range(start, end)
                 if EK_RANGE_LINE_RE.match(lines[j]) and EK_RANGE_CARRY_RE.search(lines[j])}
    items: list[tuple[str, int, list[str]]] = []
    for j in range(start + 1, end):
        m = None if j in ref_lines else EK_ITEM_RE.match(lines[j])
        if m:
            items.append((m.group(1), j, [lines[j]]))
        elif items and j not in ref_lines:
            items[-1][2].append(lines[j])
    base_dir = Path(path).parent if path else Path.cwd()
    hits: list[dict] = []
    by_ref = 0
    ref_spans: list[str] = []
    written = {int(lbl[1:]) for lbl, _j, _b in items}
    for j in sorted(ref_lines):
        m = EK_RANGE_LINE_RE.match(lines[j])
        lo, hi = int(m.group(1)), int(m.group(2))
        if hi >= lo:
            by_ref += len(set(range(lo, hi + 1)) - written)
            ref_spans.append("K%d–K%d" % (lo, hi))
            hits.append(_hit(j, m.start(1) - 1, m.group(0).strip(), "by reference"))
    integral_on = (not _d) or _d.group(1) >= EK_INTEGRAL_FLOOR
    unanchored = 0
    pre_floor = {j for _l, j, _b in items if j in fenced} if not integral_on else set()
    for label, j, body in items:
        if _pa_has_recompute(body, base_dir) or _ek_pointer_ok("\n".join(body)):
            hits.append(_hit(j, 0, label, "anchored"))
        elif j in pre_floor:
            hits.append(_hit(j, 0, label, "no anchor · below integral floor, read only"))
        else:
            unanchored += 1
            hits.append(_hit(j, 0, label, "no anchor"))
            warnings.append(
                "EVOLUTION_KERNEL item %s carries no mechanical anchor (an on-disk mechanism path, a recompute "
                "command, or a refutation command). An unanchored item is inherited verbatim by every later "
                "generation — if it is wrong, it is wrong forever." % label)
    if len(items) - len(pre_floor) > EVOLUTION_KERNEL_MAX_ITEMS:
        warnings.append(
            "EVOLUTION_KERNEL has %d items > budget %d — integrate (merge same-logic items into one) or retire "
            "items whose mechanism has landed, before adding." % (len(items), EVOLUTION_KERNEL_MAX_ITEMS))
    if integral_on and by_ref:
        warnings.append(
            "EVOLUTION_KERNEL carries %d item(s) only by reference (%s) and writes %d here — the integral is not "
            "materialized: a receiver that reads only this handoff inherits %d of %d, and the budget (%d) cannot "
            "bind items that are not written. Integrate or retire down to the budget and write the survivors here; "
            "the history stays in the predecessors." % (by_ref, " · ".join(ref_spans), len(items), len(items),
                                                        len(items) + by_ref, EVOLUTION_KERNEL_MAX_ITEMS))
    elif integral_on and not items:
        warnings.append(
            "EVOLUTION_KERNEL section is present but no K-item was parsed — an empty integral is the same failure "
            "as an absent one, and a judge that parses nothing must say so instead of passing silently.")
    if not items and not by_ref:
        decision = "section present but no K-items parsed"
    else:
        decision = "%d/%d items anchored · budget %d/%d" % (len(items) - unanchored, len(items), len(items),
                                                           EVOLUTION_KERNEL_MAX_ITEMS)
        if by_ref:
            decision += " · %d carried only by reference (%s)" % (by_ref, " · ".join(ref_spans))
    if (by_ref or not items) and not integral_on:
        decision += " (below integral floor %s — read only, not warned)" % EK_INTEGRAL_FLOOR
    return warnings, RuleRead(rule_id=rid, searched=searched, hits=hits, corpus=corpus, decision=decision)


def _crossref_candidates(path, rel: str) -> list[str]:
    if path is None:
        return []
    out: list[str] = []
    d = Path(path).resolve().parent
    for a in [d, *d.parents]:
        if str(a) in ("/", str(Path.home().parent)):
            break
        c = a / rel
        if c.is_dir() and str(c) not in out:
            out.append(str(c))
    return out


def cross_ref_path_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    fenced = fenced_line_set(lines)
    hits: list[dict] = []
    for idx, line in enumerate(lines):
        if idx in fenced:
            continue
        for m in CROSSREF_DIR_RE.finditer(line):
            before = line[:m.start()]
            if CROSSREF_ROOTED_RE.search(before):
                continue
            cands = _crossref_candidates(path, m.group(1))
            ctx = ("unrooted-cross-ref → " + cands[0] + "/") if len(cands) == 1 else \
                  ("unrooted-cross-ref（%d 个候选根，需写方定）" % len(cands))
            hits.append(_hit(idx, m.start(), m.group(0), ctx))
    if hits:
        warnings.append(
            f"WARN emitted: {len(hits)} unrooted cross-file reference(s) —— "
            "相对写法在多候选仓根下会解析到不存在的目录。"
            "改为绝对路径或带显式仓根前缀；READ 块每条命中已给出可唯一解析时的替换路径（→ 后），一次改完再跑。"
        )
        decision = f"WARN emitted: {len(hits)} unrooted hit(s)"
    else:
        decision = "no WARN: every cross-file reference carries a root (searched, not seen — a read, not a pass)"
    return warnings, RuleRead(
        rule_id="cross-ref-absolute-path",
        searched=[CROSSREF_DIR_RE.pattern, "fenced blocks excluded (roots carried by shell vars)"],
        hits=hits, corpus=corpus, decision=decision,
    )


EXPECT_RE = re.compile(r"(期望|预期|应为|应得|应\s*rc|expect)[^\n]{0,60}?(\bOK\b|PASS|rc\s*=\s*0|HOLDS|CLEAN|全绿)", re.I)
COUNT_PAIR_PATTERN = r"(\d+)\s*/\s*(\d+)(?![\w/]|\.\d)"
ACTUAL_READING_RE = re.compile(
    r"(?:实跑(?:读数|输出)?|实际(?:读数|输出)|\b(?:actual|stdout)\b)[ \t]*[=:：]?[ \t]*"
    + COUNT_PAIR_PATTERN, re.I,
)


def verification_blocks(lines: list[str]):
    subs: list[list[int]] = []
    fence = ""
    executable = False
    for i, l in enumerate(lines):
        marker = re.match(r"^\s*(`{3,}|~{3,})(.*)$", l)
        if marker and not fence:
            fence = marker[1]
            executable = marker[2].strip().lower() in ("bash", "sh", "shell", "zsh")
            if executable:
                subs.append([])
            continue
        if marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = ""
            executable = False
            continue
        if executable:
            if l.startswith("# ") and not l.startswith("# VERIFY_SCOPE ") and subs[-1]:
                subs.append([])
            subs[-1].append(i)
    for sub in subs:
        text = "\n".join(lines[i] for i in sub)
        m = EXPECT_RE.search(text)
        if m:
            first = next(i for i in sub if EXPECT_RE.search(lines[i]))
            command = "\n".join(lines[i] for i in sub if not lines[i].lstrip().startswith("#")).strip()
            yield first, m.group(0), command, text


def count_pair_is_valid(pair: tuple[int, int]) -> bool:
    observed, total = pair
    return 0 <= observed <= total and total > 0


def reading_counts(pattern, text: str) -> list[tuple[int, int]]:
    counts = []
    for observed, total in pattern.findall(text):
        try:
            counts.append((int(observed), int(total)))
        except ValueError:
            counts.append((-1, 0))
    return counts


def reported_readings(block: str) -> list[tuple[int, int]]:
    comments = "\n".join(line for line in block.splitlines() if line.lstrip().startswith("#"))
    return reading_counts(ACTUAL_READING_RE, comments)


def expectation_reading_rule(lines: list[str], corpus: str) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    for first, claim, _command, text in verification_blocks(lines):
        reported = reported_readings(text)
        if not reported or not all(count_pair_is_valid(pair) for pair in reported):
            hits.append(_hit(first, 0, claim, "expectation-without-reading"))
    if hits:
        warnings.append(
            f"WARN emitted: {len(hits)} verification block(s) lack a valid actual n/N reading —— "
            "在同一子块标明实跑 n/N（0 ≤ n ≤ N，N > 0）。实际执行由 READOUT_VERIFY 复核。")
        decision = f"WARN emitted: {len(hits)} block(s)"
    else:
        decision = "no WARN: expected blocks have valid reported counts or none are present; execution NOT_CHECKED"
    return warnings, RuleRead(
        rule_id="expectation-reading",
        searched=[EXPECT_RE.pattern, ACTUAL_READING_RE.pattern, "Bash-style fences, split at lines starting '# '"],
        hits=hits, corpus=corpus, decision=decision,
    )


COLD_READ_FLOOR = "20261026"
COLD_READ_RE = re.compile(r"^\s*COLD_READ\s*=\s*(.*)$")
COLD_READ_AFTER_RE = re.compile(r"CRITICAL_AFTER\s*[=:]?\s*(\d+)")


def cold_read_rule(lines: list[str], corpus: str, path=None) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    _d = _PA_DATE_RE.search(getattr(path, "name", "") or "")
    in_scope = bool(_d) and _d.group(1) >= COLD_READ_FLOOR
    rec = None
    for idx, line in enumerate(lines):
        m = COLD_READ_RE.match(line)
        if m:
            rec = (idx, m.group(1))
            break
    if rec is None:
        hits.append({"line": 0, "col": 0, "match": "(absent)", "context": "no COLD_READ record"})
        decision = "COLD_READ record absent"
        if in_scope:
            warnings.append(
                "WARN emitted: no COLD_READ record —— 写件时未做冷读校验（SKILL.md 工作流第 12 步，题面 "
                "assets/cold-read-probe.md）；接收方读不到的承重缺口没有被当窗发现。"
            )
    else:
        idx, body = rec
        a = COLD_READ_AFTER_RE.search(body)
        if not a:
            hits.append(_hit(idx, 0, body.strip()[:80], "COLD_READ without CRITICAL_AFTER"))
            decision = "COLD_READ present but CRITICAL_AFTER unreadable"
            if in_scope:
                warnings.append("WARN emitted: COLD_READ record lacks CRITICAL_AFTER <n> —— 剩余承重缺口数不可读。")
        else:
            left = int(a.group(1))
            hits.append(_hit(idx, a.start(1), "CRITICAL_AFTER %d" % left, "critical remaining"))
            decision = "COLD_READ present · CRITICAL_AFTER=%d" % left
            if left > 0 and in_scope:
                warnings.append(
                    f"WARN emitted: {left} load-bearing item(s) a cold reader could not resolve remain "
                    "（COLD_READ CRITICAL_AFTER）—— 接收方开工前先看 REMAINING，必要时问用户。"
                )
    if not in_scope:
        decision += " (outside floor %s or undated — read only, not warned)" % COLD_READ_FLOOR
    return warnings, RuleRead(
        rule_id="cold-read",
        searched=[COLD_READ_RE.pattern, COLD_READ_AFTER_RE.pattern, "floor " + COLD_READ_FLOOR + " by filename date"],
        hits=hits, corpus=corpus, decision=decision,
    )


def method_recursion_rule(lines: list[str], corpus: str) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    text = "\n".join(lines)
    pred = RECURSION_PRED_RE.search(text)
    kinds: list[str] = []
    by_heading: dict[str, int] = {}
    span = _method_increment_span(lines)
    section_present = span is not None
    span_lines: "list[int] | None" = None
    closed_by: "str | None" = None
    if span is not None:
        _s, _e, _lvl, closed_by = span
        span_lines = [_s + 1, _e]
        heading = lines[_s].strip()[:40]
        for line in lines[_s:_e]:
            h = MD_HEADING_RE.match(line)
            if h and not CONCRETIZATION_SECTION_RE.search(line):
                heading = line.strip()[:40]
            m = METHOD_ENTRY_RE.match(line)
            if m:
                kinds.append({"新立": "新增", None: "未标注"}.get(m[1], m[1]))
                by_heading[heading] = by_heading.get(heading, 0) + 1
    counts = {k: kinds.count(k) for k in ("新增", "继承", "退役")}
    if "未标注" in kinds:
        counts["未标注"] = kinds.count("未标注")
    hits = [{"predecessor": pred.group(1) if pred else None, **counts, "entries": len(kinds),
             "span_lines": span_lines, "span_closed_by": closed_by,
             "entries_by_heading": by_heading or None}]
    if not pred or pred.group(1).upper() in RECURSION_VOID:
        return warnings, RuleRead(
            rule_id="method-recursion", searched=[RECURSION_PRED_RE.pattern, "[新增|新立|继承|退役] <ID>"],
            hits=hits, corpus=corpus,
            decision="SKIP: no identifiable predecessor — a first window is legitimately all-新增",
        )
    if not kinds:
        decision = ("SKIP: no METHOD_INCREMENT section in this handoff"
                    if not section_present else
                    "SKIP: METHOD_INCREMENT section present (lines %s, closed by %s) but zero "
                    "numbered method entries parsed **inside** it — entries may have fallen outside "
                    "the section boundary; check entry grammar and placement before reading this as 'no methods'"
                    % (span_lines, closed_by))
        return warnings, RuleRead(
            rule_id="method-recursion", searched=[RECURSION_PRED_RE.pattern, "[新增|新立|继承|退役] <ID>"],
            hits=hits, corpus=corpus, decision=decision,
        )
    linked = counts["继承"] + counts["退役"]
    ratio = linked / len(kinds)
    _ptr = RECURSION_INHERIT_PTR_RE.search(text)
    _ptr_val = _ptr.group(1).strip() if _ptr else ""
    if _ptr and not _ptr_val:
        for _l in text[_ptr.end():].splitlines():
            if not _l.strip():
                continue
            _t = _l.strip()
            if _t.startswith("```") or _t.startswith("~~~"):
                break
            if MD_HEADING_RE.match(_l) or re.match(r"^[A-Z_]{3,}\s*=", _l):
                break
            _ptr_val = _t
            break
    by_reference = bool(_ptr_val) and _ptr_val.upper() not in RECURSION_VOID
    hits[0]["inherited_by_reference"] = by_reference
    if linked == 0 and not by_reference:
        warnings.append(
            "no explicit method relation parsed: among %d numbered entries none "
            "carries 继承 or 退役, and no non-void UNCHANGED_CRITICAL_ANCHORS_CARRIED_BY_REFERENCE "
            "field was found, although this handoff declares predecessor %s. The contract asks for "
            "inheritance to be explicit and directional, so **please check by hand** whether this "
            "window did inherit and simply did not mark it. "
            "🔴 MEASURES: prefix distribution plus presence of one field. "
            "DOES NOT MEASURE: whether this window actually built on its predecessor, whether an "
            "inheritance is correct, or whether capability rose. Prefixes are a **proxy**, and a "
            "handoff that inherits in prose without the prefix or the field will land here as a "
            "false positive — real-corpus measurement confirms that case exists. "
            "This warning therefore does not say 'flat push' and does not say 'not a pyramid'; "
            "those are capability verdicts that prefix counting cannot support."
            % (len(kinds), pred.group(1))
        )
    return warnings, RuleRead(
        rule_id="method-recursion",
        searched=[RECURSION_PRED_RE.pattern, "[新增|新立|继承|退役] <ID> 前缀分布"],
        hits=hits, corpus=corpus,
        decision="recursion %d/%d = %.0f%% (继承 %d + 退役 %d of %d entries; counted over lines %s, "
                 "section closed by %s)%s"
                 % (linked, len(kinds), ratio * 100, counts["继承"], counts["退役"], len(kinds),
                    span_lines, closed_by,
                    "; inheritance carried by reference (UNCHANGED_CRITICAL_ANCHORS…)"
                    if by_reference else ""),
    )


def altitude_saturation_rule(
    lines: list[str], corpus: str, in_scope: bool
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    if not in_scope:
        return warnings, RuleRead(
            rule_id="altitude-saturation",
            searched=["L_CARRY / NEXT_FLOOR (skipped: not in altitude scope)"],
            hits=[], corpus=corpus, decision="SKIP: out of scope",
        )
    found: dict[str, list[str]] = {"L_CARRY": [], "NEXT_FLOOR": []}
    for key, val in ALTITUDE_VALUE_RE.findall("\n".join(lines)):
        found[key].append(val)
    vals = {k: (v[0] if v else None) for k, v in found.items()}
    ambiguous = sorted(k for k, v in found.items() if len(set(v)) > 1)
    hits = [{"L_CARRY": vals["L_CARRY"], "NEXT_FLOOR": vals["NEXT_FLOOR"],
             "ceiling": ALTITUDE_CEILING,
             "occurrences": {k: v for k, v in found.items() if v},
             "ambiguous_fields": ambiguous}]
    if ambiguous:
        warnings.append(
            "altitude field(s) %s appear with more than one distinct value in this handoff "
            "(%s). A quoted predecessor block and this window's own value are indistinguishable "
            "to a reader and to this rule; the saturation verdict below is computed from the "
            "first occurrence and may describe the wrong window. Label which block is current."
            % (", ".join(ambiguous),
               "; ".join("%s=%s" % (k, "/".join(found[k])) for k in ambiguous))
        )
    saturated = (vals["L_CARRY"] == ALTITUDE_CEILING
                 and vals["NEXT_FLOOR"] == ALTITUDE_CEILING)
    if saturated:
        warnings.append(
            "altitude axis saturated: L_CARRY=NEXT_FLOOR=%s is the top of the closed set, so "
            "the window-altitude progress test `L_CARRY(n+1) > L_CARRY(n)` is false for every future window "
            "regardless of what this line actually achieves. Reaching the top may itself be the "
            "achievement — saturation is not a defect. Report this window's progress on an axis "
            "that still discriminates (which problem class became solvable, which methods "
            "composed), or say plainly that the window held position. "
            "MEASURES: the two field values only. DOES NOT MEASURE: whether this handoff "
            "actually cites the saturated axis as progress evidence — that is the failure this "
            "text is about, and it is not mechanically decidable here; a reader must judge it."
            % ALTITUDE_CEILING
        )
        decision = "WARN emitted: axis saturated at %s (both fields)" % ALTITUDE_CEILING
    elif vals["L_CARRY"] is None:
        anchorlike = any(re.search(r"\bL_CARRY\b[\s`*]*[=:：]", ln) for ln in lines)
        decision = ("no warning: L_CARRY token present in text but not parsable by "
                    "ALTITUDE_VALUE_RE — this is 'unread', NOT 'absent'"
                    if anchorlike else
                    "no warning: no L_CARRY field anywhere (genuinely absent)")
    else:
        decision = "no warning: L_CARRY=%s NEXT_FLOOR=%s — axis still discriminates" % (
            vals["L_CARRY"], vals["NEXT_FLOOR"])
    return warnings, RuleRead(
        rule_id="altitude-saturation",
        searched=[ALTITUDE_VALUE_RE.pattern, "ceiling=" + ALTITUDE_CEILING,
                  "multi-occurrence ambiguity reported, not silently first-wins"],
        hits=hits, corpus=corpus, decision=decision,
    )


PROGRESS_AXIS_LANDING_FLOOR = "20260921"
PROGRESS_AXIS_RE = re.compile(r"(?m)^[ \t]*PROGRESS_AXIS[ \t]*=[ \t]*(\S.*)$")
_PA_DATE_RE = re.compile(r"(20\d{6})")
_PA_FIELD_RE = re.compile(r"^[ \t]*[A-Z][A-Z0-9_]{3,}[ \t]*=")
_PA_CMD_HEAD = ("python3", "python", "git", "bash", "sh", "shasum", "sha256sum",
                "grep", "rg", "find", "ls", "cat", "make", "pytest", "jq", "awk", "sed")


def _pa_block(lines: list[str], idx: int) -> list[str]:
    out = [lines[idx]]
    for ln in lines[idx + 1:]:
        if not ln.strip():
            break
        if _PA_FIELD_RE.match(ln):
            break
        out.append(ln)
    return out


def _pa_has_recompute(block: list[str], base_dir) -> bool:
    for ln in block:
        t = ln.strip().lstrip("`$ ").strip()
        if not t:
            continue
        toks = [x.strip("'\"`,;:()（）") for x in t.replace("：", " ").split()]
        if not any(x.rsplit("/", 1)[-1] in _PA_CMD_HEAD for x in toks if x):
            continue
        if any(tok.startswith("~/") or (tok.startswith("/") and len(tok) > 1)
               for tok in toks if tok):
            return True
        for tok in toks:
            if tok and "/" in tok and (base_dir / tok).exists():
                return True
    return False


def progress_axis_rule(
    lines: list[str], corpus: str, in_scope: bool, path
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    rid = "progress-axis"
    if not in_scope:
        return warnings, RuleRead(
            rule_id=rid, searched=["PROGRESS_AXIS (skipped: not in altitude scope)"],
            hits=[], corpus=corpus, decision="SKIP: out of scope")
    m = _PA_DATE_RE.search(getattr(path, "name", "") or "")
    if not m:
        return warnings, RuleRead(
            rid, ["filename date vs LANDING_FLOOR=" + PROGRESS_AXIS_LANDING_FLOOR],
            [{"filename_date": None}], corpus,
            "NOT_RUN(no-filename-date): the landing floor is keyed on the filename date, which this file lacks")
    if m.group(1) < PROGRESS_AXIS_LANDING_FLOOR:
        return warnings, RuleRead(
            rid, ["filename date vs LANDING_FLOOR=" + PROGRESS_AXIS_LANDING_FLOOR],
            [{"filename_date": m.group(1) if m else None}], corpus,
            "SKIP: below landing floor — 存量件不追溯（新义务的 MUST 落在主张强制力的一方）")
    found: dict[str, list[str]] = {"L_CARRY": [], "NEXT_FLOOR": []}
    for key, val in ALTITUDE_VALUE_RE.findall("\n".join(lines)):
        found[key].append(val)
    vals = {k: (v[0] if v else None) for k, v in found.items()}
    saturated = (vals["L_CARRY"] == ALTITUDE_CEILING
                 and vals["NEXT_FLOOR"] == ALTITUDE_CEILING)
    idxs = [i for i, ln in enumerate(lines) if PROGRESS_AXIS_RE.match(ln)]
    has_axis = bool(idxs)
    has_cmd = False
    base_dir = getattr(path, "parent", None)
    if has_axis and base_dir is not None:
        has_cmd = any(_pa_has_recompute(_pa_block(lines, i), base_dir) for i in idxs)
    hits = [{"saturated": saturated, "PROGRESS_AXIS_present": has_axis,
             "recompute_command_resolvable": has_cmd,
             "floor": PROGRESS_AXIS_LANDING_FLOOR}]
    if not saturated:
        decision = "no warning: axis not saturated — this rule only applies on saturation"
    elif not has_axis:
        warnings.append(
            "altitude axis is saturated and this handoff carries no PROGRESS_AXIS= section. "
            "The saturation rule's own prescription is 'report progress on an axis that still "
            "discriminates' — that prescription has no judge unless the replacement axis is "
            "written down. MEASURES: presence of a PROGRESS_AXIS= field and whether its block "
            "carries a resolvable recompute command. DOES NOT MEASURE: whether the replacement "
            "axis actually shows progress this window — not mechanically decidable.")
        decision = "WARN emitted: saturated without PROGRESS_AXIS"
    elif not has_cmd:
        warnings.append(
            "PROGRESS_AXIS= is present but its block carries no resolvable recompute command "
            "(first token in a known executable set AND an absolute or locally-resolvable path). "
            "An axis a reader cannot recompute is prose, not a measurement — the same failure the "
            "saturated altitude axis already has.")
        decision = "WARN emitted: PROGRESS_AXIS present but no resolvable recompute command"
    else:
        decision = "no warning: saturated, PROGRESS_AXIS present with a resolvable recompute command"
    return warnings, RuleRead(
        rid, [PROGRESS_AXIS_RE.pattern, "block = until blank line or next ALLCAPS= field",
              "recompute = known head token + absolute/locally-resolvable path",
              "LANDING_FLOOR=" + PROGRESS_AXIS_LANDING_FLOOR],
        hits, corpus, decision)


def readout_block_rule(lines: list[str], corpus: str, path) -> tuple[list[str], RuleRead]:
    rid = "readout-block"
    warnings: list[str] = []
    pasted = [ln.strip() for ln in lines if ln.strip().startswith("READOUT_SIZE ")]
    if not pasted or path is None:
        return warnings, RuleRead(rid, ["READOUT_SIZE line"], [], corpus, "SKIP: no pasted READOUT_SIZE line")
    m = re.search(r"text_sha=([0-9a-f]{12})", pasted[-1])
    try:
        import importlib.util as _ilu
        _rp = Path(__file__).resolve().parent / "handoff_readout.py"
        if not _rp.is_file() and os.environ.get("SESSION_HANDOFF_READOUT"):
            _rp = Path(os.environ["SESSION_HANDOFF_READOUT"])
        _sp = _ilu.spec_from_file_location("handoff_readout", _rp)
        _ro = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_ro)
        now = _ro.size(Path(path).resolve())
    except Exception as exc:
        return warnings, RuleRead(rid, ["readout.size"], [{"error": exc.__class__.__name__}], corpus,
                                  "NOT_RUN(readout unavailable: %s)" % exc.__class__.__name__)
    n = re.search(r"text_sha=([0-9a-f]{12})", now)
    same = bool(m and n and m.group(1) == n.group(1))
    hits = [{"pasted": m.group(1) if m else None, "recomputed": n.group(1) if n else None}]
    if not same:
        warnings.append(
            "pasted READOUT_SIZE text_sha=%s but recomputing on the current file gives %s — the handoff was edited "
            "after the readout ran (or pasted in a form the readout does not strip). Re-run the READOUT_RECOMPUTE "
            "command's handoff_readout.py on the final file and paste again." % (hits[0]["pasted"], hits[0]["recomputed"]))
    return warnings, RuleRead(rid, ["READOUT_SIZE text_sha vs handoff_readout.size(current file)"], hits, corpus,
                              "WARN emitted: pasted text_sha differs" if warnings else "no warning: text_sha matches")


def unlanded_directions_rule(
    lines: list[str], base_dir: Path, corpus: str, in_scope: bool
) -> tuple[list[str], RuleRead]:
    warnings: list[str] = []
    hits: list[dict] = []
    present = any(re.search(r"\bUNLANDED_DIRECTIONS\s*[=:]", ln) for ln in lines)
    hits.append({"field": "UNLANDED_DIRECTIONS", "present": present})
    if not present:
        if in_scope:
            warnings.append(
                "no UNLANDED_DIRECTIONS field; directions raised but never landed live only "
                "in session transcripts and silently die (motivating failure: a long multi-window workstream)"
            )
        decision = (
            "WARN emitted: field absent in an in-scope handoff"
            if in_scope
            else "no warning: field absent, out of scope (a read, not a pass)"
        )
    else:
        inline, block = _field_block(lines, "UNLANDED_DIRECTIONS")
        entries = [e for e in block if not FIELD_RECORD_LINE_RE.match(e)]
        _coalesced = _coalesce_unlanded_entries(block)
        entries = _coalesced if _coalesced else entries
        has_record = any(_HONEST_SCOPE_RECORD_RE.search(ln) for ln in lines)
        hits.append({"inline": inline or "ABSENT", "entries": len(entries),
                     "honest_record": has_record})
        if not has_record:
            warnings.append(
                "UNLANDED_DIRECTIONS carries no honest retrieval record (Checked / Not "
                "checked, method §2 convention); a bare NONE is a silent disclaimer and a "
                "filled list without one overclaims the sweep"
            )
        if not ((inline or "").upper() == "NONE" and len(entries) <= 1):
            for entry in entries:
                if FIELD_RECORD_LINE_RE.match(entry):
                    continue
                m = _UNLANDED_ANCHOR_RE.search(entry)
                if not m:
                    warnings.append(
                        "UNLANDED_DIRECTIONS entry lacks a resolvable original-voice anchor "
                        "(<source-file> @ <YYYY-MM-DD[THH:MM[:SS]]>)"
                    )
                    hits.append({"entry": entry[:80], "anchor": "MISSING"})
                    continue
                raw_path, ts = m.group("file"), m.group("ts")
                target = _resolve_anchor_target(raw_path, base_dir)
                if target is None:
                    warnings.append(
                        f"UNLANDED_DIRECTIONS anchor source file not resolvable from this "
                        f"handoff: {raw_path} @ {ts}"
                    )
                    hits.append({"entry": entry[:80], "anchor": f"SOURCE-MISSING:{raw_path}"})
                    continue
                hits.append(
                    {"entry": entry[:80], "anchor": f"source-ok:{raw_path}@{ts or 'date-only'}"}
                )
                try:
                    content = target.read_text(encoding="utf-8", errors="replace")
                except OSError:
                    content = ""
                for quote in _UNLANDED_QUOTE_RE.findall(entry):
                    escaped = json.dumps(quote, ensure_ascii=False)[1:-1]
                    if quote not in content and escaped not in content:
                        warnings.append(
                            f"UNLANDED_DIRECTIONS anchor quote not located in {target.name}: "
                            f"'{quote[:60]}' — verify or correct the anchor (best-effort check)"
                        )
                        hits.append(
                            {"entry": entry[:80], "anchor": f"QUOTE-MISSING:{quote[:40]}"}
                        )
        decision = (
            f"WARN emitted: {len(warnings)} unlanded finding(s)"
            if warnings
            else "no warning: entries anchored (or NONE with an honest record); absence "
                 "itself stays unverifiable"
        )
    read = RuleRead(
        rule_id="unlanded-directions",
        searched=[
            "UNLANDED_DIRECTIONS field block; anchor <source-file> @ <timestamp>",
            "quote-fragment containment in the anchor source file (best-effort)",
            "honest Checked/Not checked retrieval record (method §2 convention)",
        ],
        hits=hits,
        corpus=corpus,
        decision=decision,
    )
    return warnings, read


def _display_path(value: str) -> str:
    return "[redacted path]" if any(re.search(p, value) for p in SECRET_PATTERNS) else value


def lint(path: Path) -> dict[str, object]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    corpus = corpus_note(lines)
    errors: list[str] = []
    warnings: list[str] = []
    hints: list[str] = []
    err_by: list[str] = []
    warn_by: list[str] = []
    hint_by: list[str] = []

    def _take(out: list, by: list, msgs: list, rid: str) -> None:
        out.extend(msgs)
        by.extend([rid] * len(msgs))
    rule_reads: list[RuleRead] = []

    if not text.strip():
        _take(errors, err_by, ["handoff is empty"], "empty-document")
    rule_reads.append(
        RuleRead(
            rule_id="empty-document",
            searched=["non-whitespace content"],
            hits=[] if text.strip() else [{"line": 1, "col": 1, "match": "", "context": "empty"}],
            corpus=corpus,
            decision="ERROR emitted: document is empty" if not text.strip() else "no ERROR: content present",
        )
    )

    placeholder_errors, placeholder_read = placeholder_rule(lines, corpus)
    _take(errors, err_by, placeholder_errors, placeholder_read.rule_id)
    rule_reads.append(placeholder_read)

    secret_errors, secret_read = secret_rule(text, corpus)
    _take(errors, err_by, secret_errors, secret_read.rule_id)
    rule_reads.append(secret_read)

    scope_hits: list[dict] = []
    scope_present = False
    for pattern in UNSUPPORTED_SCOPE_CLAIMS:
        rx = re.compile(pattern, _KEYWORD_FLAGS)
        for line_no, line in enumerate(lines):
            m = rx.search(line)
            if m:
                scope_present = True
                scope_hits.append(_hit(line_no, m.start(), m.group(0)[:80], f"/{pattern}/"))
    if scope_present:
        _take(warnings, warn_by,
              ["possible unsupported exhaustive-history claim; state the actually accessible scope"],
              "unsupported-scope-claim")
    rule_reads.append(
        RuleRead(
            rule_id="unsupported-scope-claim",
            searched=[f"/{p}/i" for p in UNSUPPORTED_SCOPE_CLAIMS],
            hits=scope_hits,
            corpus=corpus,
            decision="WARN emitted" if scope_present else "no WARN: no hits found (searched, not seen)",
        )
    )

    dimension_presence: dict[str, bool] = {}
    for name, patterns in DIMENSION_HINTS.items():
        dim_warnings, dim_read = keyword_rule(
            f"dimension-{name}",
            [f"/{p}/i" for p in patterns],
            patterns,
            lines,
            corpus,
            warn_if_absent=True,
            warning=f"no obvious signal for dimension '{name}'; review manually if it matters for this task",
        )
        dimension_presence[name] = bool(dim_read.hits)
        rule_reads.append(dim_read)

    boundary_warnings, boundary_read = keyword_rule(
        "boundary-signal",
        ["允许/禁止/边界/allowed/not allowed/boundary keyword"],
        [r"允许", r"禁止", r"边界", r"allowed", r"not allowed", r"boundary"],
        lines,
        corpus,
        warn_if_absent=True,
        warning="no obvious task boundary signal",
    )
    _take(hints, hint_by, boundary_warnings, boundary_read.rule_id)
    rule_reads.append(boundary_read)

    materials_warnings, materials_read = keyword_rule(
        "required-materials",
        ["必传/必须读取/required files/required materials/upload keyword"],
        [r"必传", r"必须读取", r"required files", r"required materials", r"upload"],
        lines,
        corpus,
        warn_if_absent=True,
        warning="no obvious required-materials or upload guidance",
    )
    rule_reads.append(materials_read)

    opening_warnings, opening_read = keyword_rule(
        "receiver-opening",
        ["新 session 开场/copyable/opening prompt/接收端首屏/TO_NEW_SESSION/receiver mode/RECEIVER_MODE/接收方"],
        [
            r"新 session 开场", r"copyable", r"opening prompt", r"接收端首屏",
            r"TO_NEW_SESSION", r"receiver mode", r"RECEIVER_MODE", r"接收方",
        ],
        lines,
        corpus,
        warn_if_absent=True,
        warning="no obvious receiver opening or immediate brief",
    )
    _take(hints, hint_by, opening_warnings, opening_read.rule_id)
    rule_reads.append(opening_read)

    hold_patterns = [r"(?<![A-Za-z])HOLD(?![A-Za-z])", r"AWAIT_USER", r"NOT_AUTHORIZED", r"未授权", r"待命"]
    cleared_patterns = [
        r"cleared first action", r"start now", r"立即执行", r"无需再授权",
        r"EXECUTE_FIRST_ACTION", r"RECEIVER_MODE", r"receiver mode", r"FIRST_ACTION", r"首动作",
    ]
    freeze_warnings, freeze_read = keyword_rule(
        "receiver-freeze",
        ["HOLD signals"] + hold_patterns + ["cleared-action signals"] + cleared_patterns,
        hold_patterns,
        lines,
        corpus,
        warn_if_absent=False,
        warning="",
    )
    hold_present = bool(freeze_read.hits)
    cleared_warnings, cleared_read = keyword_rule(
        "receiver-cleared-action",
        ["cleared first action / receiver mode signals"],
        cleared_patterns,
        lines,
        corpus,
        warn_if_absent=False,
        warning="",
    )
    cleared_present = bool(cleared_read.hits)
    if hold_present and not cleared_present:
        freeze_warnings.append(
            "possible receiver-freeze: HOLD/await-authorization signal present without an explicit "
            "cleared first action or receiver mode; a not-yet-authorized next gate must not freeze the receiver"
        )
        freeze_read.decision = "WARN emitted: HOLD present, no cleared-action signal (searched, not seen)"
    elif hold_present:
        freeze_read.decision = f"no warning: HOLD present ({len(freeze_read.hits)} hit(s)) and cleared-action present ({len(cleared_read.hits)} hit(s))"
    else:
        freeze_read.decision = "no warning: no HOLD/await signal (searched, not seen)"
    _take(warnings, warn_by, freeze_warnings, freeze_read.rule_id)
    rule_reads.append(freeze_read)
    rule_reads.append(cleared_read)

    kernel_signals = [
        ("workstream", [r"WORKSTREAM_OR_PROJECT", r"workstream", r"项目\s*/\s*任务线", r"project / workstream"]),
        ("position", [r"CURRENT_POSITION", r"CURRENT_NODE", r"current node", r"当前节点"]),
        ("authoritative-state", [r"CURRENT_AUTHORITATIVE_STATE", r"\bSOT\b", r"authoritative state", r"当前权威"]),
        ("cleared-first-action", [r"CLEARED_FIRST_ACTION", r"cleared first action", r"第一允许动作", r"首动作"]),
        ("next-gate", [r"NEXT_GATE", r"next-gate", r"next gate", r"下一门槛"]),
    ]
    kernel_hits = 0
    kernel_hits_total = 0
    for _name, group in kernel_signals:
        _w, group_read = keyword_rule(
            "continuity-kernel", [f"/{p}/i" for p in group], group, lines, corpus,
            warn_if_absent=False, warning="",
        )
        kernel_hits += 1 if group_read.hits else 0
        kernel_hits_total += len(group_read.hits)
    if kernel_hits < len(kernel_signals):
        _take(hints, hint_by, [
            f"continuity-kernel signals incomplete ({kernel_hits}/{len(kernel_signals)}); an actionable "
            "handoff should surface workstream, current position, authoritative state/SOT, cleared first "
            "action, and next gate up front (field names may adapt)"
        ], "continuity-kernel")
    rule_reads.append(
        RuleRead(
            rule_id="continuity-kernel",
            searched=[f"{name}: {[f'/{p}/i' for p in group]}" for name, group in kernel_signals],
            hits=[{"signal_groups_hit": kernel_hits, "signal_groups_total": len(kernel_signals),
                    "keyword_hits_total": kernel_hits_total}],
            corpus=corpus,
            decision=(
                f"WARN emitted: {kernel_hits}/{len(kernel_signals)} signal groups found"
                if kernel_hits < len(kernel_signals)
                else f"no warning: all {len(kernel_signals)} signal groups found"
            ),
        )
    )

    receipt_warnings, receipt_read = keyword_rule(
        "receipt-delivery",
        [f"/{p}/i" for p in RECEIPT_DUTY_SIGNALS],
        RECEIPT_DUTY_SIGNALS,
        lines,
        corpus,
        warn_if_absent=True,
        warning=(
            "no receipt-delivery instruction; the receiving session reads only this handoff, so the "
            "opening must tell it to write a separate Receiver Outcome Receipt and where to put it"
        ),
    )
    _take(warnings, warn_by, receipt_warnings, receipt_read.rule_id)
    rule_reads.append(receipt_read)

    for key, allowed in ENUM_CLOSED_SETS.items():
        enum_warnings, enum_read = enum_rule(lines, key, allowed, corpus)
        _take(warnings, warn_by, enum_warnings, enum_read.rule_id)
        rule_reads.append(enum_read)

    altitude_in_scope, scope_read = altitude_scope_rule(lines, corpus)
    rule_reads.append(scope_read)
    altitude_warnings, altitude_read = altitude_fields_rule(
        lines, path.parent, corpus, altitude_in_scope
    )
    _take(warnings, warn_by, altitude_warnings, altitude_read.rule_id)
    rule_reads.append(altitude_read)
    index_warnings, index_read = landed_index_rule(lines, corpus, altitude_in_scope)
    _take(warnings, warn_by, index_warnings, index_read.rule_id)
    rule_reads.append(index_read)
    volatile_warnings, volatile_read = volatile_enumeration_rule(lines, corpus)
    _take(warnings, warn_by, volatile_warnings, volatile_read.rule_id)
    rule_reads.append(volatile_read)
    unlanded_warnings, unlanded_read = unlanded_directions_rule(
        lines, path.parent, corpus, altitude_in_scope
    )
    _take(warnings, warn_by, unlanded_warnings, unlanded_read.rule_id)
    rule_reads.append(unlanded_read)
    concretization_warnings, concretization_read = concretization_rate_rule(
        lines, corpus, altitude_in_scope, base_dir=path.parent
    )
    _take(warnings, warn_by, concretization_warnings, concretization_read.rule_id)
    rule_reads.append(concretization_read)
    state_warnings, state_read = state_anchor_rate_rule(lines, corpus)
    _take(warnings, warn_by, state_warnings, state_read.rule_id)
    rule_reads.append(state_read)

    saturation_warnings, saturation_read = altitude_saturation_rule(
        lines, corpus, altitude_in_scope
    )
    _take(warnings, warn_by, saturation_warnings, saturation_read.rule_id)
    rule_reads.append(saturation_read)

    progress_warnings, progress_read = progress_axis_rule(
        lines, corpus, altitude_in_scope, path
    )
    _take(warnings, warn_by, progress_warnings, progress_read.rule_id)
    rule_reads.append(progress_read)

    readout_warnings, readout_read = readout_block_rule(lines, corpus, path)
    _take(warnings, warn_by, readout_warnings, readout_read.rule_id)
    rule_reads.append(readout_read)

    recursion_warnings, recursion_read = method_recursion_rule(lines, corpus)
    _take(warnings, warn_by, recursion_warnings, recursion_read.rule_id)
    rule_reads.append(recursion_read)

    landing_warnings, landing_read = method_increment_landing_rule(lines, corpus, path)
    _take(warnings, warn_by, landing_warnings, landing_read.rule_id)
    rule_reads.append(landing_read)

    req_warnings, req_read = requirements_carry_rule(lines, corpus, path)
    _take(warnings, warn_by, req_warnings, req_read.rule_id)
    _take(hints, hint_by, ["USER_REQUIREMENTS_VERBATIM format: " + x
                           for x in (req_read.hits[0].get("format") or [] if req_read.hits else [])], req_read.rule_id)
    rule_reads.append(req_read)

    dnr_warnings, dnr_read = do_not_reopen_carry_rule(lines, corpus, path)
    _take(warnings, warn_by, dnr_warnings, dnr_read.rule_id)
    rule_reads.append(dnr_read)

    kernel_warnings, kernel_read = evolution_kernel_rule(lines, corpus, path)
    _take(warnings, warn_by, kernel_warnings, kernel_read.rule_id)
    rule_reads.append(kernel_read)

    crossref_warnings, crossref_read = cross_ref_path_rule(lines, corpus, path)
    _take(warnings, warn_by, crossref_warnings, crossref_read.rule_id)
    rule_reads.append(crossref_read)

    expect_warnings, expect_read = expectation_reading_rule(lines, corpus)
    _take(warnings, warn_by, expect_warnings, expect_read.rule_id)
    rule_reads.append(expect_read)

    coldread_warnings, coldread_read = cold_read_rule(lines, corpus, path)
    _take(warnings, warn_by, coldread_warnings, coldread_read.rule_id)
    rule_reads.append(coldread_read)

    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if secret_errors:
        errors = [msg if rid == "exposed-secret" else
                  "unresolved placeholder (details withheld)" if rid == "placeholder-action-vs-mention"
                  else "details withheld: " + rid for msg, rid in zip(errors, err_by)]
        warnings = ["details withheld: " + rid for rid in warn_by]
        hints = ["details withheld: " + rid for rid in hint_by]
        rule_reads = [r if r.rule_id == "exposed-secret" else
                      RuleRead(r.rule_id, [], [], corpus, "details withheld") for r in rule_reads]
    status = "FAIL" if errors else ("WARN" if warnings else "CLEAN")
    return {
        "status": status,
        "path": _display_path(str(path)),
        "sha256": digest,
        "bytes": len(text.encode("utf-8")),
        "dimension_hints": dimension_presence,
        "errors": errors,
        "warnings": warnings,
        "hints": hints,
        "rule_reads": [r.to_dict() for r in rule_reads],
        "attribution": {"errors": err_by, "warnings": warn_by, "hints": hint_by},
        "note": "Advisory lint only; semantic receiver readiness requires model/human review.",
    }


def _print_read(read: dict) -> None:
    hits = read["hits"]
    print(f"READ [{read['rule_id']}] corpus: {read['corpus']}")
    print(f"  searched: {'; '.join(read['searched'])}")
    print(f"  hits: {len(hits)}")
    for h in hits[:12]:
        if "line" in h:
            print(f"    L{h['line']}:{h['col']} {h['context']}: {h['match']}")
        else:
            print(f"    {h}")
    if len(hits) > 12:
        print(f"    … {len(hits) - 12} more (see --json)")
    print(f"  decision: {read['decision']}")


def corpus_scan(globs: list[str]) -> dict[str, object]:
    import collections
    seen: set[str] = set()
    files: list[Path] = []
    for g in globs:
        for raw in sorted(glob.glob(os.path.expanduser(g), recursive=True)):
            f = Path(raw)
            if not f.is_file():
                continue
            key = str(f.resolve())
            if key in seen:
                continue
            seen.add(key)
            files.append(f)
    tiers = {"errors": collections.Counter(), "warnings": collections.Counter(),
             "hints": collections.Counter()}
    status = collections.Counter()
    for f in files:
        try:
            r = lint(f)
        except Exception:
            status["UNREADABLE"] += 1
            continue
        status[str(r["status"])] += 1
        for tier in ("errors", "warnings", "hints"):
            msgs, by = r.get(tier, []), r.get("attribution", {}).get(tier, [])
            if len(msgs) != len(by):
                tiers[tier]["ATTRIBUTION_LENGTH_MISMATCH"] += len(msgs)
                continue
            for rid in by:
                tiers[tier][rid] += 1
    truth = 0
    for f in files:
        try:
            txt = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        d: dict[str, str] = {}
        for k, v in ALTITUDE_VALUE_RE.findall(txt):
            d.setdefault(k, v)
        if d.get("L_CARRY") == ALTITUDE_CEILING and d.get("NEXT_FLOOR") == ALTITUDE_CEILING:
            truth += 1
    hit = tiers["warnings"].get("altitude-saturation", 0)
    recall = {
        "rule": "altitude-saturation",
        "ground_truth_parse": ALTITUDE_VALUE_RE.pattern,
        "truly_saturated": truth,
        "reported": hit,
        "recall": "NOT_COMPUTABLE",
        "recall_withdrawn_because": "ground truth and rule share ALTITUDE_VALUE_RE; "
                                    "objects in the parser's blind spot vanish from the "
                                    "denominator, so the ratio cannot fall below 100% "
                                    "for a structural reason, not an empirical one",
        "same_parser_consistency": (f"{hit}/{truth}" if truth else "n/a"),
        "note": "召回只对存在**独立于被测规则**的真值面的规则可算。本规则不具备该面，"
                "故报 NOT_COMPUTABLE；same_parser_consistency 只是共同解析域内的自洽度，"
                "既不是召回率也不是覆盖率。要真召回须由外部提供预先标注的对象清单。",
    }
    return {
        "recall": recall,
        "recall_other_rules": "NOT_COMPUTABLE（无独立真值面）",
        "universe": [_display_path(g) for g in globs],
        "universe_note": "按 realpath 去重；符号链接可达的同一物理文件只计一次",
        "enumerator": "python glob.glob(recursive=True) + realpath 去重；"
                      "穿符号链接（与 find -P 行为不同）；不套 .gitignore（与会套 .gitignore 的 grep 包装不同）",
        "enumerator_blind_spots": "不含未被 glob 模式覆盖的路径；不含权限不可读目录；"
                                  "不含非 HANDOFF* 命名的交接件",
        "files": len(files),
        "status": dict(status),
        "by_tier": {k: dict(v.most_common()) for k, v in tiers.items()},
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("handoff", type=Path, nargs="?")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--brief", action="store_true",
                        help="Single file: preserve findings, summarize skipped checks, omit per-hit traces")
    parser.add_argument(
        "--corpus", action="append", metavar="GLOB",
        help="扫一批真语料并按 rule 报触发率（退役判据 T3 的观测面）。可重复。"
             "输出为退役**候选**，不是判决 —— 触发率 0 可能意味着该条款已被内化。",
    )
    args = parser.parse_args()

    if args.corpus:
        summary = corpus_scan(args.corpus)
        if args.json:
            print(json.dumps(summary, ensure_ascii=False, indent=2))
        else:
            print("CORPUS universe=%s files=%d status=%s"
                  % (summary["universe"], summary["files"], summary["status"]))
            rc = summary["recall"]
            print("RECALL %s = %s（⚠️ 真值面与被测规则**共用同一解析器**，故非独立召回；"
                  "该值只是共同解析域内的一致性读数。其余规则 %s）"
                  % (rc["rule"], rc["recall"], summary["recall_other_rules"]))
            print("ENUMERATOR %s" % summary["enumerator"])
            for tier in ("errors", "warnings", "hints"):
                rows = summary["by_tier"][tier]
                print("── %s ── (%d 条)" % (tier.upper(), sum(rows.values())))
                for k, v in rows.items():
                    print("  %5d  %s" % (v, k))
            print("ℹ️ 触发率 0 的规则**不会出现在上表**——缺席即 T3 退役候选，须对照规则全集读。")
            print("🔴 输出是退役**候选**，不是判决：触发率 0 可能意味着该条款已被内化"
                  "（零引用≠该退役）。退役须用户裁。")
        return 0

    if args.handoff is None:
        print("ERROR: 需要一个 handoff 路径，或用 --corpus <glob>", file=sys.stderr)
        return 2

    try:
        result = lint(args.handoff)
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        reason = "file not found" if isinstance(exc, FileNotFoundError) else type(exc).__name__
        print(json.dumps({"status": "FAIL", "errors": [reason], "path": _display_path(str(args.handoff))}))
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['status']}: {result['path']}")
        print(f"SHA256: {result['sha256']}")
        for error in result["errors"]:
            print(f"ERROR: {error}")
        for warning in result["warnings"]:
            print(f"WARN: {warning}")
        for hint in result.get("hints", []):
            print(f"HINT: {hint}")
        if args.brief:
            skipped = [r["rule_id"] for r in result["rule_reads"]
                       if r["decision"].startswith("SKIP") or "NOT_RUN" in r["decision"]]
            print("SKIP/NOT_RUN:", ", ".join(skipped) or "none", "(omit --brief for evidence)")
            for r in result["rule_reads"]:
                if r["rule_id"] == "requirements-carry":
                    print("requirements-carry:", r["decision"])
        else:
            for read in result["rule_reads"]:
                _print_read(read)
        print(result["note"])

    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
