import collections
import re
from pathlib import Path

import state

DNR_KEY = "DO_NOT_REOPEN_UNLESS_TRIGGERED"
DNR_DECLARE_KEYS = ("SUPERSEDED_OR_CORRECTED", "AUTHORITY_OR_STATE_CHANGED")
DNR_POINTER_RE = re.compile(r"前件全部|同前件|见前件|沿用前件|前件\s*DO_NOT_REOPEN\w*\s*全部(?:条目)?|继承\s*\S+\s*的全部"
                            r"|(?:前件|(?:RUN|[A-Z])\d+(?:\s*件)?)\s*的?\s*(?:同节各项|同名栏(?:全部)?|同名项|同栏)|(?i:all\s+predecessor\s+items|predecessor'?s\s+(?:full\s+)?list)")
DNR_EMPTY_RE = re.compile(r"(?i)\s*(?:none|n/?a|无|—|-)?\s*[。.]?\s*")
OPEN_HEAD = re.compile(r"^#{2,3}\s.*(?:之后|往后|未完|没做完|下一步|下一块|待办|待裁|待定|未决|任务表|遗留|Next|Open|Remaining)", re.I)
CLOSED = re.compile(r"⇒\s*(?!完成[，,；;]\s*(?:待|等|还))(?:完成|不做|已|done|dropped|closed)", re.I)
STILL = re.compile(r"还(?:剩|有|差|没|要)|剩下|未(?:完|修|装|做|测)|待(?:装|办|裁|定|做|验)|\b(?:still|remaining|left)\b", re.I)
LEFT = re.compile(r"\s*(?:[-*]\s*)?\**(?:未完成|没做完|未做完|还没做|往后|遗留|等(?=[\s他用])|Unfinished|Still open|Remaining)[^:：]{0,24}[:：]\**\s*\S")
BOUND = re.compile(r"\s*(?:[-*]\s*)?\**(?:不准|不得|禁止|准读|授权|停止|Off limits|Must not)[^:：]{0,24}[:：]\**\s*\S")


def _path(raw, base):
    p = Path(raw).expanduser()
    return p if p.is_absolute() else base / p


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
    s = re.split(r"[（(]", s, maxsplit=1)[0]
    return re.sub(r"[\s`*「」『』“”\"'·•]+", "", s).strip("-—;；。,，:：")


def _dnr_items(text, pointers=False):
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
        if raw and (pointers or not DNR_POINTER_RE.search(raw)) and len(_dnr_core(raw)) >= 2:
            items.append(raw)
    return items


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


def chain(pred, limit=90):
    out, p = [], pred
    while p:
        if not p.is_file():
            return out, f"{p} is named as a predecessor and is not there"
        if p in [q for q, _ in out] or len(out) == limit:
            return out, f"the trail turns back or is too long at {p}"
        lines = p.read_text(encoding="utf-8-sig").splitlines()
        out.append((p, lines))
        named = [l.split("=", 1)[1].strip() for l in lines if re.match(r"\s*PREDECESSOR_HANDOFF_ID\s*=", l)]
        names = _predecessor_names(named[0]) if len(named) == 1 else []
        p = _path(names[0], p.parent).resolve() if len(names) == 1 else None
    return out, ""


LISTED = re.compile(r"^\s*(?:[-*]\s*)?\**\s*(?:REJECTED|NOT[_ ]REOPEN)\b[^:：]*[:：]\s*(.+)$")
POINTS = re.compile(r"(?:^|同\s*|见\s*)(?:前件|上件|(?:RUN|[A-Z])\d+)?\s*(?:件\s*)?§\s*\S+.{0,14}(?:列表|清单|各项)|^同\s*(?:RUN|[A-Z])?\d*\s*§\s*\S+$|\b(?:list|items) in\b", re.I)


def settled(pred):
    trail, broke = chain(pred)
    items, cores, changed, ask = [], set(), "", []
    for p, lines in trail:
        listed = [m[1] for l in lines if (m := LISTED.match(l))]
        listed = [re.sub(r"[（(]\s*(?:含|incl\w*)\s*(.*)[）)]\s*[。.]?\s*$", r" · \1", l) for l in listed]
        field = _field_text([l for l in lines if not LISTED.match(l)], DNR_KEY) or ""
        named = ([] if DNR_EMPTY_RE.fullmatch(field) else _dnr_items(field, pointers=True)) + [i for l in listed for i in _dnr_items(l, pointers=True)]
        twice = collections.Counter(_dnr_core(i) for i in named)
        for it in named:
            it = re.sub(r"\s+", " ", it).strip()
            if DNR_POINTER_RE.search(it) or POINTS.search(it):
                it = re.sub(r"^(?:[（(][^（）()]*[）)])?[，,。：:\s]+|^[（(].*[）)]$", "", re.sub(r"\s*DO_NOT_REOPEN\w*\s*项?", "", POINTS.sub("", DNR_POINTER_RE.sub("", it)))).strip(" 。.")
            c = _dnr_core(it)
            if len(c) < 2 or (state.norm(it) if twice[c] > 1 else c) in cores:
                continue
            cores |= {c, state.norm(it)}
            if re.search(r"例外|exception", it, re.I):
                ask.append((f"does this exception still hold? 「{it}」", p))
            elif len(c) >= 6 and (c in changed or c[:8] in changed):
                ask.append((f"still settled? 「{it}」 — a later handoff mentions it as changed", p))
            else:
                items.append((it, p))
        changed += _dnr_core("\n".join(_field_text(lines, k) or "" for k in DNR_DECLARE_KEYS))
    if broke:
        ask.append((f"older settled routes may be missing — {broke}", trail[-1][0] if trail else pred))
    return items, ask, len(trail)


def open_items(lines):
    out, on = [], 0
    for l in lines:
        if l.startswith("#"):
            level = len(l) - len(l.lstrip("#"))
            on = level if OPEN_HEAD.match(l) else on if on and level > on else 0
        elif on and re.match(r"(?:\d+[.)、]|[-*]|\|)\s*\S", l) and not re.match(r"\|[\s:|-]+$", l):
            out.append(re.sub(r"^[-*]\s+", "", re.sub(r"\s+", " ", l).strip()))
    heads = [i for i, l in enumerate(out) if l.startswith("|") and (i == 0 or not out[i - 1].startswith("|"))]
    out = [l for i, l in enumerate(out) if i not in heads] + [l.strip() for l in lines if LEFT.match(l)]
    return [l for l in dict.fromkeys(out) if not (m := CLOSED.search(l)) or STILL.search(l[m.end():])]


def forgotten(pred):
    trail, _ = chain(pred, 2)
    if len(trail) < 2:
        return []
    now, (before, lines) = state.norm("\n".join(trail[0][1])), trail[1]
    return [(l, before) for l in open_items(lines) if state.norm(re.sub(r"^[|\s*]*(?:\d+[.)、])?", "", l))[:14] not in now]


def kernel_of(lines):
    out, on = [], False
    for l in lines:
        if re.match(r"\s*EVOLUTION_KERNEL\s*=", l) or re.match(r"#+.*(?:EVOLUTION_KERNEL|Evolution [Kk]ernel)", l):
            on = True
        elif on and (re.match(r"[A-Z][A-Z0-9_]{3,}\s*=", l) or l.startswith("## ") or (l.startswith("```") and out)):
            break
        elif on and l.strip() and not l.startswith("```"):
            out.append(l)
    return out


def limits(lines):
    out, on = [], False
    for l in lines:
        if re.match(r"\s*(?:#+\s*)?(?:\d+[.、]\s*)?(?:授权边界|Authority|Limits)\b", l) or re.match(r"#+.*授权边界", l):
            on = True
        elif on and (not l.strip() and out or l.lstrip().startswith(("#", "```"))):
            break
        elif on and l.strip():
            out.append(re.sub(r"^\s*(?:[-*]|\d+[.)、])\s+", "", l).strip())
    again = " ".join((_field_text(lines, "REOPEN_TRIGGERS") or "").split())
    out += [l.strip() for l in lines if BOUND.match(l)]
    return list(dict.fromkeys(out + ([again] if again and not DNR_EMPTY_RE.fullmatch(again) else [])))


def increments(lines):
    out, on = (_field_text(lines, "METHOD_INCREMENT") or "").splitlines(), False
    for l in lines:
        if l.startswith("#"):
            on = "METHOD_INCREMENT" in l
        elif on:
            out.append(l)
    return [re.sub(r"^\s*(?:[-*]\s*)?[A-Z]\d+[^\s]*\s*(?:(?:新增|继承|改写|修正|new|kept)\S*\s*[：:]?\s*)?", "", l).strip()
            for l in dict.fromkeys(out) if re.match(r"\s*(?:[-*]\s*)?[ABC]\d+", l) and not re.match(r"\W*[ABC]\d+\W*(?:退役|retired)", l)]


def items_of(lines, key):
    return [re.sub(r"\s+", " ", i).strip() for i in _dnr_items(_field_text(lines, key) or "") if not DNR_EMPTY_RE.fullmatch(i)]


def rows_of(pred):
    lines = pred.read_text(encoding="utf-8-sig").splitlines()
    kept, ask, read = settled(pred)
    methods = [re.sub(r"^\s*(?:[-*]\s*)?K\d+\s*(?:（[^）]*）)?\s*(?:[^\s：:]{1,6}[：:])?\s*", "", l).strip() for l in kernel_of(lines) if re.match(r"\s*(?:[-*]\s*)?K\d+", l)]
    methods += increments(lines)
    rows = [("limit", t, pred) for t in limits(lines)] + [("fact", t, pred) for t in items_of(lines, "CARRY_FORWARD_AS_ACCEPTED")]
    canon = (_field_text(lines, "USER_REQUIREMENTS_CANONICAL") or "").split(" sha256=")[0].strip().strip("`")
    if canon:
        rows.append(("fact", f"the user's standing requirements, in their own words — {canon}", ""))
    for key, what in (("CLEARED_FIRST_ACTION", "the first step of the last page"), ("NEXT_GATE", "the gate after it")):
        if step := " ".join((_field_text(lines, key) or "").split()):
            rows.append(("open", f"{step} — {what}: done?", pred))
    rows.append(("open", f"the want rows are not imported: read what the user asked for in {pred.name} and add one row for each want", ""))
    rows += [("open", t, "") for t in open_items(lines)] + [("open", t, "") for t, _ in ask]
    rows += [("open", f"{t} — not mentioned on the page after it: done, dropped or lost?", p) for t, p in forgotten(pred)]
    rows += [("settled", t, p) for t, p in kept] + [("method", t, "") for t in dict.fromkeys(methods) if t]
    return [(k, t, s) if not s or not state.unsourced(t, str(s), k) else ("open", f"is this still so? {k}: 「{t}」 — not found word for word in {s}", "") for k, t, s in rows], read
