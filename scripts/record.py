#!/usr/bin/env python3
"""Look into a session record without reading all of it. A record runs to megabytes; what the user said in it is a few thousand words.

  record.py said   RECORD [--after TIME]     every time the user typed something, whole, with line and time
  record.py around RECORD LINE|TIME [-n 6]   what was said and done around that point
  record.py find   RECORD WORDS              where either side said it

TIME is ISO, as printed (YYYY-MM-DDTHH:MM). What looks like a credential is blanked. Reads the record of Claude Code; another host's
record is refused, never reported as empty."""
import argparse
import glob
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lint_handoff

NOISE = re.compile(r"\s*(?:<(?:task-notification|agent-message|command-|local-command|bash-|user-memory)|/[a-z][\w:-]*(?:\s|$)|\[Request interrupted|Caveat:|Your [a-z]+\.ai usage limit)")
ACK = re.compile(r"(?i)(?:ok|okay|go|yes|好的?|可以|继续|同意|授权|确认|嗯|是的?|\d)[。.!！~ ]*")
STRIP = re.compile(r"<(system-reminder)\b[^>]*>.*?</\1[^>]*>", re.S)
PRIVATE = re.compile(r"(?i)credential|(?<![a-z])(?:tokens?|secrets?)(?![a-z])|(?:^|/)\.env(?:$|[./])|\.pem$|\.key$|id_rsa|id_ed25519")
GRANT = re.compile(r"(?i)(?:yes|可以|同意|授权|确认|是的?)[。.!！~ ]*")
PASTED = re.compile(r"<pasted_content\b[^>]*>(.*?)</pasted_content[^>]*>", re.S)
COMMAND = (re.compile(r"(?:<command-message>.*?</command-message>\s*)?<command-name>(/\S+)</command-name>.*?<command-args>(.*?)</command-args>", re.S), re.compile(r"(/[a-z][\w:-]*)\s+(.+)", re.S))
SETTINGS = {"/" + n for n in "add-dir clear config effort fast login mcp model output-style permissions plugin rename resume theme".split()}
SCRATCH = re.compile(r"^(?:/private)?/(?:tmp|var/folders)/")


def find_record():
    if os.environ.get("HANDOFF_SESSION_RECORD"):
        return os.environ["HANDOFF_SESSION_RECORD"]
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    homes = [os.environ.get("CLAUDE_CONFIG_DIR", ""), *glob.glob(str(Path.home() / ".claude*"))]
    found = {os.path.realpath(p): p for h in homes if h and sid for p in glob.glob(os.path.join(h, "projects", "*", sid + ".jsonl"))}
    return next(iter(found.values())) if len(found) == 1 else None


def entries(record):
    known = False
    with open(record, encoding="utf-8", errors="replace") as fh:
        for n, raw in enumerate(fh, 1):
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if isinstance(d, dict):
                known = known or d.get("type") in ("user", "assistant", "attachment", "system", "summary", "queue-operation")
                yield n, d
    if not known and os.path.getsize(record):
        raise ValueError(f"{record} is not a record this tool can read; nothing can be said about what the user typed")


def command(text):
    m = COMMAND[0].match(text) or COMMAND[1].match(text)
    return (m[1], m[2].strip()) if m else ("", "")


def quote(text):
    return text if len(text) <= 400 else text[:390] + " … (whole in SESSION_RECORD)"


def read_session(record, whole=False):
    said, wrote, helpers, asked, before, left = [], [], [], "", None, {"acknowledgements": 0, "commands": 0, "private file names": 0}
    for _, d in entries(record):
        if d.get("isSidechain") or d.get("isMeta") or d.get("isCompactSummary"):
            continue
        msg, text = (d.get("message") or {}).get("content"), None
        if isinstance(msg, list):
            msg = [b for b in msg if isinstance(b, dict)]
        if d.get("type") == "assistant":
            before = None
            for b in msg if isinstance(msg, list) else []:
                if b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task"):
                    helpers.append(str((b.get("input") or {}).get("prompt", "")))
                if b.get("type") == "text" and b.get("text", "").strip():
                    asked = " ".join(b["text"].split())
                p = str((b.get("input") or {}).get("file_path", "")) if b.get("name") in ("Write", "Edit", "NotebookEdit") else ""
                if p.startswith("/") and p not in wrote and not SCRATCH.match(p):
                    if PRIVATE.search(p):
                        left["private file names"] += 1
                    else:
                        wrote.append(p)
            continue
        if d.get("type") == "user" and (d.get("origin") or {"kind": "human"}).get("kind") == "human":
            if isinstance(msg, str):
                text = msg
            elif isinstance(msg, list) and not any(b.get("type") == "tool_result" for b in msg):
                text = "\n".join(b.get("text", "") for b in msg)
        elif d.get("type") == "attachment" and (d.get("attachment") or {}).get("type") == "queued_command":
            a = d["attachment"]
            if (a.get("origin") or {"kind": "human"}).get("kind") == "human":
                text = a.get("prompt") if isinstance(a.get("prompt"), str) else "\n".join(b.get("text", "") for b in a.get("prompt") or [] if isinstance(b, dict))
        full = STRIP.sub(" ", re.sub(r"\[Image #\d+\]", "[image]", text or "")).strip()
        text = " ".join(PASTED.sub(lambda m: f" [pasted, {len(m[1])} characters: {' '.join(m[1].split())[:60]} …] ", full).split())
        name, words = command(text)
        if words and name not in SETTINGS:
            text, full = name + " " + words, name + " " + command(full)[1]
        elif not text or NOISE.match(text):
            left["commands"] += bool(name)
            continue
        text, full = lint_handoff.redact(text), lint_handoff.redact(full)
        note = ""
        if ACK.fullmatch(text):
            q = re.findall(r"[^。？?！!]*[？?]", asked[-600:])
            last = q[-1] if q else (re.findall(r"[^。.!！\n]+[。.!！]?", asked[-300:]) or [""])[-1] if GRANT.fullmatch(text) else ""
            if not last.strip():
                left["acknowledgements"] += 1
                continue
            note = " (answering: " + last.strip()[-90:] + ")"
        if " ".join(full.split()) + note != before:
            said.append((str(d.get("timestamp", ""))[:19], (full if whole else text) + note))
        before = " ".join(full.split()) + note
    return said, wrote, {k: v for k, v in left.items() if v}, helpers


def told(d, limit=1500):
    msg = (d.get("message") or {}).get("content") or (d.get("attachment") or {}).get("prompt") or ""
    parts = [msg] if isinstance(msg, str) else []
    for b in msg if isinstance(msg, list) else []:
        if not isinstance(b, dict):
            continue
        if b.get("type") == "text":
            parts.append(b.get("text", ""))
        elif b.get("type") == "tool_use":
            given = b.get("input") or {}
            parts.append(f"[{b.get('name')}] " + str(given.get("command") or given.get("file_path") or given.get("prompt") or given)[:300])
        elif b.get("type") == "tool_result":
            c = b.get("content")
            c = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
            parts.append(("[failed] " if b.get("is_error") else "[result] ") + c[:400])
    text = "\n".join(p for p in parts if p and p.strip())
    return lint_handoff.redact(text[:limit] + (f" … ({len(text)} characters)" if len(text) > limit else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["said", "around", "find"])
    ap.add_argument("record")
    ap.add_argument("what", nargs="?", default="")
    ap.add_argument("--after", default="")
    ap.add_argument("-n", type=int, default=6)
    a = ap.parse_args()
    try:
        if a.mode == "said":
            for at, text in read_session(a.record, whole=True)[0]:
                if at > a.after:
                    print(f"── {at}\n{text}\n")
            return 0
        if not a.what:
            ap.error(f"{a.mode} needs a line, a time or words")
        rows = [(n, d, told(d)) for n, d in entries(a.record) if d.get("type") in ("user", "assistant", "attachment") and not d.get("isSidechain")]
        rows = [x for x in rows if x[2]]
        if a.mode == "find":
            hits = [(n, d, t, t.casefold().index(a.what.casefold())) for n, d, t in rows if a.what.casefold() in t.casefold()]
            for n, d, t, i in hits[:30]:
                print(f"{n} {str(d.get('timestamp', ''))[:19]} {d['type']}: …{' '.join(t[max(0, i - 80):i + 160].split())}…")
            print(f"{len(hits)} place(s)" + (", the first 30 shown" if len(hits) > 30 else ""))
            return 0 if hits else 1
        at = next((k for k, (n, d, _) in enumerate(rows) if (n >= int(a.what) if a.what.isdigit() else str(d.get("timestamp", "")) >= a.what)), None)
        if at is None:
            raise ValueError(f"nothing at or after {a.what}")
        for n, d, t in rows[max(0, at - a.n):at + a.n + 1]:
            print(f"── {n} {str(d.get('timestamp', ''))[:19]} {d['type']}\n{t}\n")
    except (OSError, ValueError) as exc:
        print("ERROR", exc)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
