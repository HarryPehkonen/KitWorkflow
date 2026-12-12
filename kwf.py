#!/usr/bin/env python3
"""kwf -- the KitWorkflow record core (slice one).

One tab-separated ledger and one .slice file per queued slice, adopted unchanged from PROTEKT's
tools/pipeline.sh so this tool can sit beside a record that already exists.

The ledger is the record. Directories hold slice files and are checked against it; a disagreement is
reported, never repaired silently.

Verbs:
  status [--json]                      counts, directories, failed rows, disagreements
  next [--json]                        the slice that would run next, or nothing
  show ID [--json]                     one slice: its row, its files, its brief's first line
  add ID --brief PATH [--msg PATH] [--subject TEXT]
                                       queue a slice; refuses a missing brief or a used id
  move ID (--before ID | --after ID | --to N)
                                       reorder QUEUED slices only
  land ID --commit HASH [--subject TEXT]
                                       record a landing; the .slice moves to done/
  fail ID --reason TEXT [--log PATH]   record a failure; the .slice moves to failed/

Global: --plan DIR (default: $KWF_PLAN, else the current directory), --json on the read verbs.

Exit codes: 0 ok | 1 refused or failed | 2 usage or configuration | 3 a guard stopped it.

Every write is verified by reading it back; a write that cannot be read back the way it was
intended exits 1 and says so.
"""

import fcntl
import json
import subprocess
from datetime import datetime
import os
import re
import sys
import time

HEADER = ("letter", "subject", "state", "commit", "gate", "note", "updated")
STATES = ("queued", "landed", "failed", "gate")
STARTED = ("landed", "failed", "running", "claimed")
ID_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
DEFAULT_PATHS = {
    "ledger": "ledger.tsv",
    "briefs": "briefs",
    "queue": "queue",
    "claimed": "claimed",
    "done": "done",
    "failed": "failed",
    "events": "events.jsonl",
    "runs": "runs",
}
HASH_RE = re.compile(r"^[0-9a-f]{7,40}$")


class Refused(Exception):
    """The request is understood and declined. Exit 1."""


class Usage(Exception):
    """The request or the configuration is wrong. Exit 2."""


class Guard(Exception):
    """A guard stopped the request before anything was changed. Exit 3."""


# ---------------------------------------------------------------- plumbing

def clean(text):
    """A ledger field holds no tab and no newline, so one row stays one row."""
    return str(text).replace("\t", " ").replace("\r", " ").replace("\n", " ").strip()


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def say(msg=""):
    print(msg)


def load_paths(plan):
    paths = dict(DEFAULT_PATHS)
    config = os.path.join(plan, "workflow.toml")
    if os.path.exists(config):
        try:
            import tomllib
            with open(config, "rb") as f:
                data = tomllib.load(f)
        except Exception as exc:  # noqa: BLE001 - any parse fault is a configuration fault
            raise Usage("workflow.toml cannot be read: %s (%s)" % (config, exc))
        for key in data:
            if key not in ("paths", "run", "gate"):
                raise Usage("workflow.toml: unknown table [%s]" % key)
        given = data.get("paths", {})
        if not isinstance(given, dict):
            raise Usage("workflow.toml: [paths] must be a table")
        for key, value in given.items():
            if key not in DEFAULT_PATHS:
                raise Usage("workflow.toml: unknown path '%s'" % key)
            if not isinstance(value, str) or not value:
                raise Usage("workflow.toml: path '%s' must be a non-empty string" % key)
            paths[key] = value
    for key, value in list(paths.items()):
        paths[key] = value if os.path.isabs(value) else os.path.join(plan, value)
    return paths


class Store:
    """The ledger and the slice directories, under one lock and one atomic-write rule."""

    def __init__(self, plan, touch=True):
        self.plan = plan
        self.paths = load_paths(plan)
        self.ledger = self.paths["ledger"]
        self.touch = touch
        self._lock = None

    # --- lock -----------------------------------------------------------
    def __enter__(self):
        if not self.touch:
            return self
        os.makedirs(self.plan, exist_ok=True)
        self._lock = open(os.path.join(self.plan, ".kwf.lock"), "a")
        fcntl.flock(self._lock, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        if self._lock is not None:
            try:
                fcntl.flock(self._lock, fcntl.LOCK_UN)
            finally:
                self._lock.close()
        return False

    # --- ledger ---------------------------------------------------------
    def rows(self):
        if not os.path.exists(self.ledger):
            return []
        with open(self.ledger, encoding="utf-8") as f:
            lines = f.read().splitlines()
        if not lines:
            return []
        if tuple(lines[0].split("\t")) != HEADER:
            raise Usage("ledger header is not '%s'" % "<tab>".join(HEADER))
        rows = []
        for number, line in enumerate(lines[1:], start=2):
            if not line.strip():
                continue
            fields = line.split("\t")
            if len(fields) != len(HEADER):
                raise Usage("ledger line %d has %d fields, want %d"
                            % (number, len(fields), len(HEADER)))
            row = dict(zip(HEADER, fields))
            if row["state"] not in STATES:
                raise Usage("ledger line %d: state '%s' is not one of %s"
                            % (number, row["state"], "|".join(STATES)))
            rows.append(row)
        return rows

    def write(self, rows):
        os.makedirs(os.path.dirname(self.ledger) or ".", exist_ok=True)
        body = ["\t".join(HEADER)] + ["\t".join(row[k] for k in HEADER) for row in rows]
        text = "\n".join(body) + "\n"
        tmp = self.ledger + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.ledger)
        if self.problem() != "":
            raise Refused("the ledger was written and does not read back as written: %s"
                          % self.problem())

    def problem(self):
        """Empty when the ledger on disk is well formed, otherwise the fault."""
        try:
            self.rows()
        except Usage as exc:
            return str(exc)
        return ""

    def find(self, letter):
        for row in self.rows():
            if row["letter"] == letter:
                return row
        return None

    def upsert(self, letter, **fields):
        rows = self.rows()
        state = fields.get("state")
        if state is not None and state not in STATES:
            raise Usage("state '%s' is not one of %s" % (state, "|".join(STATES)))
        found = None
        for row in rows:
            if row["letter"] == letter:
                found = row
                break
        was_landed = found is not None and found["state"] == "landed"
        if found is None:
            found = {k: "" for k in HEADER}
            found["letter"] = letter
            rows.append(found)
        for key, value in fields.items():
            if key == "letter":
                raise Usage("the letter of a row never changes")
            if value is None:
                continue
            if value == "" and key in ("subject", "commit", "gate"):
                continue  # an empty subject/commit/gate keeps what the row already has
            found[key] = clean(value)
        found["updated"] = now()
        if state == "landed" and not was_landed:
            rows.remove(found)
            rows.append(found)
        self.write(rows)
        back = self.find(letter)
        if back is None or back["state"] != (state if state is not None else back["state"]):
            raise Refused("the row for %s did not read back as written" % letter)
        return back

    # --- event log ------------------------------------------------------
    def record(self, event, letter, before="", after="", note="", **extra):
        """One event, one line, appended. The log is evidence; the ledger is state."""
        path = self.paths["events"]
        entry = {"ts": now(), "event": event, "letter": letter, "from": before, "to": after}
        if note:
            entry["note"] = clean(note)
        entry.update({k: v for k, v in extra.items() if v not in ("", None)})
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

    # --- slice files ----------------------------------------------------
    def queue_files(self):
        directory = self.paths["queue"]
        if not os.path.isdir(directory):
            return []
        return sorted(os.path.join(directory, n) for n in os.listdir(directory)
                      if n.endswith(".slice"))

    def slices(self, letter):
        found = []
        for directory in (self.paths["queue"], self.paths["done"], self.paths["failed"]):
            if os.path.isdir(directory):
                for name in sorted(os.listdir(directory)):
                    if not name.endswith(".slice"):
                        continue
                    path = os.path.join(directory, name)
                    if slice_letter(path) == letter:
                        found.append(path)
        claimed = self.paths["claimed"]
        if os.path.isdir(claimed):
            for owner in sorted(os.listdir(claimed)):
                inner = os.path.join(claimed, owner)
                if not os.path.isdir(inner):
                    continue
                for name in sorted(os.listdir(inner)):
                    if not name.endswith(".slice"):
                        continue
                    path = os.path.join(inner, name)
                    if slice_letter(path) == letter:
                        found.append(path)
        return found

    def move_slices(self, letter, destination):
        target = self.paths[destination]
        os.makedirs(target, exist_ok=True)
        moved = 0
        for path in self.slices(letter):
            if os.path.basename(os.path.dirname(path)) == destination:
                continue
            os.replace(path, os.path.join(target, os.path.basename(path)))
            moved += 1
        return moved


def slice_fields(path):
    """letter/brief/msg lines of a .slice file; empty strings when absent."""
    fields = {"letter": "", "brief": "", "msg": ""}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f.read().splitlines():
                key, sep, value = line.partition("=")
                if sep and key in fields:
                    fields[key] = value.strip()
    except OSError:
        pass
    return fields


def slice_letter(path):
    return slice_fields(path)["letter"]


def brief_of(row, files):
    """The brief for a slice: from its .slice file, which is where the record keeps it."""
    for path in files:
        brief = slice_fields(path)["brief"]
        if brief:
            return brief
    return ""


def first_line(path, plan):
    candidate = path if os.path.isabs(path) else os.path.join(os.path.dirname(os.path.dirname(path)),
                                                              path)
    for option in (path, os.path.join(plan, path), candidate):
        if option and os.path.isfile(option):
            try:
                with open(option, encoding="utf-8", errors="replace") as f:
                    return clean(f.readline())
            except OSError:
                return ""
    return ""


# ---------------------------------------------------------------- verbs

def cmd_status(store, opts):
    rows = store.rows()
    counts = {state: 0 for state in STATES}
    for row in rows:
        counts[row["state"]] += 1
    dirs = {}
    for key in ("queue", "claimed", "done", "failed"):
        directory = store.paths[key]
        n = 0
        if os.path.isdir(directory):
            for root, _dirs, names in os.walk(directory):
                n += sum(1 for name in names if name.endswith(".slice"))
        dirs[key] = n
    failed = [{"letter": r["letter"], "subject": r["subject"], "note": r["note"]}
              for r in rows if r["state"] == "failed"]
    disagree = []
    queued_letters = {r["letter"] for r in rows if r["state"] == "queued"}
    for letter in sorted(queued_letters):
        if not store.slices(letter):
            disagree.append("%s is queued in the ledger but has no .slice file" % letter)
    for path in store.queue_files():
        letter = slice_letter(path)
        row = store.find(letter)
        if letter and row is None:
            disagree.append("%s is in queue/ but the ledger has no row" % path)
        elif letter and row["state"] != "queued":
            disagree.append("%s is in queue/ but the ledger says '%s'" % (path, row["state"]))
    for key, state in (("done", "landed"), ("failed", "failed")):
        directory = store.paths[key]
        if not os.path.isdir(directory):
            continue
        for name in sorted(os.listdir(directory)):
            if not name.endswith(".slice"):
                continue
            path = os.path.join(directory, name)
            letter = slice_letter(path)
            row = store.find(letter)
            if letter and row is not None and row["state"] != state:
                disagree.append("%s is in %s/ but the ledger says '%s'"
                                % (path, key, row["state"]))
    latest = [r["letter"] for r in rows if r["state"] == "landed"]
    data = {
        "plan": store.plan,
        "ledger": store.ledger,
        "counts": counts,
        "directories": dirs,
        "failed": failed,
        "disagreements": disagree,
        "last_landed": latest[-1] if latest else None,
    }
    if opts["json"]:
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0
    say("ledger: %s (%d row%s)" % (data["ledger"], len(rows), "" if len(rows) == 1 else "s"))
    for state in STATES:
        say("  %-8s %d" % (state, counts[state]))
    for key in ("queue", "claimed", "done", "failed"):
        say("%s/: %d slice file(s)" % (key, dirs[key]))
    if failed:
        say("FAILED:")
        for item in failed:
            say("    %s  %s -- %s" % (item["letter"], item["subject"], item["note"]))
    for line in disagree:
        say("DISAGREE: %s" % line)
    return 0


def cmd_next(store, opts):
    files = store.queue_files()
    while files:
        path = files[0]
        fields = slice_fields(path)
        letter = fields["letter"]
        if not letter:
            raise Refused("%s has no letter= line, so it is not a slice" % path)
        row = store.find(letter) or {k: "" for k in HEADER}
        if row.get("state") and row["state"] != "queued":
            raise Refused("%s is the first file in queue/ but the ledger says '%s' for %s"
                          % (path, row["state"], letter))
        brief = fields["brief"]
        data = {"letter": letter, "slice": path, "brief": brief,
                "subject": row.get("subject") or first_line(brief, store.plan),
                "state": row.get("state") or ""}
        if opts["json"]:
            print(json.dumps(data, indent=2, sort_keys=True))
        else:
            say("%s  %s" % (letter, data["subject"]))
            say("    brief: %s" % brief)
            say("    slice: %s" % path)
        return 0
    if opts["json"]:
        print(json.dumps({"letter": None, "slice": None}, indent=2, sort_keys=True))
    else:
        say("nothing queued")
    return 0


def cmd_show(store, opts, letter):
    row = store.find(letter)
    files = store.slices(letter)
    if row is None and not files:
        raise Refused("no slice or ledger row for '%s'" % letter)
    data = {"letter": letter,
            "row": row,
            "files": files,
            "brief": first_line(brief_of(row, files), store.plan)}
    if opts["json"]:
        print(json.dumps(data, indent=2, sort_keys=True))
        return 0
    if row is None:
        say("%s: no ledger row" % letter)
    else:
        say("%s  %s" % (letter, row["state"]))
        for key in HEADER:
            if row[k]:
                say("    %-8s %s" % (key, row[k]))
    for path in files:
        fields = slice_fields(path)
        say("    file     %s (brief: %s)" % (path, fields["brief"]))
    return 0


def cmd_add(store, opts):
    letter = opts["args"][0] if opts["args"] else ""
    if not letter or not opts["brief"]:
        raise Usage("usage: add ID --brief PATH [--msg PATH] [--subject TEXT]")
    if set(letter) - ID_CHARS:
        raise Usage("add: id '%s' may contain only letters, digits, '.' '_' and '-'" % letter)
    brief = opts["brief"] if os.path.isabs(opts["brief"]) else os.path.join(store.plan, opts["brief"])
    if not os.path.isfile(brief):
        raise Refused("add: REFUSED -- there is no brief at %s" % brief)
    if store.find(letter) is not None or store.slices(letter):
        raise Refused("add: REFUSED -- '%s' is already in the record or on disk" % letter)
    msg = opts["msg"] or ("briefs/%s-msg.txt" % letter)
    subject = opts["subject"] or first_line(msg, store.plan)
    if not subject:
        raise Guard("add: the commit message at %s does not exist yet, so there is no subject to "
                    "record; write it first, or pass --subject" % msg)
    os.makedirs(store.paths["queue"], exist_ok=True)
    number = (len(store.queue_files()) + 1) * 10
    target = os.path.join(store.paths["queue"], "%03d-%s.slice" % (number, letter))
    body = "letter=%s\nbrief=%s\nmsg=%s\n" % (letter, opts["brief"], msg)
    tmp = target + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(body)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, target)
    back = slice_fields(target)
    if back["letter"] != letter or back["brief"] != opts["brief"]:
        raise Refused("add: the slice file did not read back as written: %s" % target)
    store.upsert(letter, subject=subject, state="queued", note="")
    store.record("queue", letter, "", "queued", subject, brief=opts["brief"])
    say("queued %s -> %s" % (letter, os.path.relpath(target, store.plan)))
    return 0


def cmd_move(store, opts):
    letter = opts["args"][0] if opts["args"] else ""
    if not letter:
        raise Usage("usage: move ID (--before ID | --after ID | --to N)")
    row = store.find(letter)
    if row is None:
        raise Refused("move: no ledger row for '%s'" % letter)
    require_legal(letter, row["state"], "move")
    files = store.queue_files()
    order = [slice_letter(path) for path in files]
    if letter not in order:
        raise Refused("move: '%s' is queued in the ledger but has no .slice file (DISAGREE)"
                      % letter)
    order.remove(letter)
    if opts["before"]:
        if opts["before"] not in order:
            raise Refused("move: --before '%s' is not a queued slice" % opts["before"])
        order.insert(order.index(opts["before"]), letter)
    elif opts["after"]:
        if opts["after"] not in order:
            raise Refused("move: --after '%s' is not a queued slice" % opts["after"])
        order.insert(order.index(opts["after"]) + 1, letter)
    elif opts["to"] is not None:
        position = opts["to"]
        if position < 1 or position > len(order) + 1:
            raise Refused("move: --to %d is outside 1..%d" % (position, len(order) + 1))
        order.insert(position - 1, letter)
    else:
        raise Usage("usage: move ID (--before ID | --after ID | --to N)")
    # Two phases: every file to a unique temporary name, then every temporary name to its final
    # name. No intermediate state has two files competing for one name.
    by_letter = {slice_letter(path): path for path in files}
    staged = []
    for index, name in enumerate(order):
        source = by_letter[name]
        temporary = os.path.join(store.paths["queue"], ".stage-%03d-%s" % (index, name))
        os.replace(source, temporary)
        staged.append((temporary, os.path.join(store.paths["queue"],
                                               "%03d-%s.slice" % ((index + 1) * 10, name))))
    for temporary, final in staged:
        os.replace(temporary, final)
    back = [slice_letter(path) for path in store.queue_files()]
    if back != order:
        raise Refused("move: the queue did not read back in the requested order: %s" % back)
    store.record("move", letter, "queued", "queued",
                 "position %d" % (order.index(letter) + 1))
    say("queue order: %s" % " ".join(order))
    for path in store.queue_files():
        if slice_letter(path) == letter:
            store.upsert(letter, state="queued", note="moved to position %d"
                         % (order.index(letter) + 1))
    return 0


def cmd_land(store, opts):
    letter = opts["args"][0] if opts["args"] else ""
    commit = opts["commit"] or ""
    if not letter or not commit:
        raise Usage("usage: land ID --commit HASH [--subject TEXT]")
    if not HASH_RE.match(commit):
        raise Usage("land: '%s' is not a commit hash (7 to 40 lower-case hex characters)" % commit)
    row = store.find(letter)
    if row is None:
        raise Refused("land: no ledger row for '%s' -- a slice is queued before it can land"
                      % letter)
    require_legal(letter, row["state"], "land")
    if row["state"] == "queued" and not opts["backfill"]:
        raise Refused("land: '%s' is queued and nothing has run it. Recording a commit without a "
                      "run is a BACKFILL: pass --backfill, and say why with --why" % letter)
    subject = opts["subject"] or row.get("subject", "")
    if row["state"] != "landed":
        note = ""
    elif row["commit"] == commit:
        note = "re-recorded"
    else:
        note = "commit corrected from %s" % (row["commit"] or "<none>")
    if opts["backfill"]:
        marker = ("backfill: %s" % opts["why"]) if opts["why"] else "backfill"
        note = marker if not note else "%s; %s" % (note, marker)
    before = row["state"]
    store.upsert(letter, subject=subject, state="landed", commit=commit, note=note)
    moved = store.move_slices(letter, "done")
    store.record("land", letter, before, "landed", note, commit=commit)
    back = store.find(letter)
    if back["state"] != "landed" or back["commit"] != commit:
        raise Refused("land: the row did not read back as landed at %s" % commit)
    say("landed %s %s (%d slice file(s) -> done/)" % (letter, commit[:7], moved))
    return 0


def cmd_fail(store, opts):
    letter = opts["args"][0] if opts["args"] else ""
    reason = opts["reason"] or ""
    if not letter or not reason:
        raise Usage("usage: fail ID --reason TEXT [--log PATH]")
    row = store.find(letter)
    if row is None:
        raise Refused("fail: no ledger row for '%s' -- queue it first" % letter)
    require_legal(letter, row["state"], "fail")
    note = reason if not opts["log"] else "%s [log: %s]" % (reason, opts["log"])
    store.upsert(letter, state="failed", note=note)
    moved = store.move_slices(letter, "failed")
    store.record("fail", letter, row["state"], "failed", note)
    back = store.find(letter)
    if back["state"] != "failed" or back["note"] != clean(note):
        raise Refused("fail: the row did not read back as failed")
    say("FAILED %s: %s (%d slice file(s) -> failed/)" % (letter, reason, moved))
    return 0


def read_events(store):
    """Every event record, validated. A malformed line is refused, never skipped."""
    path = store.paths["events"]
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    entries = []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            raise Usage("%s line %d is not JSON: %s" % (path, number, line[:80]))
        if not isinstance(entry, dict) or "event" not in entry or "letter" not in entry:
            raise Usage("%s line %d is not an event record" % (path, number))
        try:
            datetime.strptime(entry["ts"], "%Y-%m-%d %H:%M:%S")
        except (KeyError, TypeError, ValueError):
            raise Usage("%s line %d: ts %r is not 'YYYY-MM-DD HH:MM:SS'"
                        % (path, number, entry.get("ts")))
        entries.append(entry)
    return entries


def load_run_config(plan):
    """[run] in workflow.toml: the repo to work in, the branch to push, and the two commands."""
    cfg = {"repo": "", "branch": "dev", "delegate": "", "gate": "", "push": True,
           "timeout": 0, "profiles": {}}
    config = os.path.join(plan, "workflow.toml")
    if os.path.exists(config):
        try:
            import tomllib
            with open(config, "rb") as f:
                data = tomllib.load(f)
        except Exception as exc:  # noqa: BLE001
            raise Usage("workflow.toml cannot be read: %s" % exc)
        given = data.get("run", {})
        if not isinstance(given, dict):
            raise Usage("workflow.toml: [run] must be a table")
        for key, value in given.items():
            if key not in cfg:
                raise Usage("workflow.toml [run]: unknown key '%s'" % key)
            cfg[key] = value
        for name, table in data.get("gate", {}).items():
            if not isinstance(table, dict) or not isinstance(table.get("cmd"), str):
                raise Usage("workflow.toml [gate.%s] needs cmd = \"...\"" % name)
            cfg["profiles"][name] = table["cmd"]
    for key in ("repo", "delegate", "gate"):
        if not cfg[key]:
            raise Usage("workflow.toml [run] needs '%s'" % key)
        if not isinstance(cfg[key], str):
            raise Usage("workflow.toml [run]: '%s' must be a string" % key)
    if not isinstance(cfg["push"], bool):
        raise Usage("workflow.toml [run]: 'push' must be true or false")
    if not isinstance(cfg["timeout"], int) or cfg["timeout"] < 0:
        raise Usage("workflow.toml [run]: 'timeout' must be whole seconds, 0 for none")
    if cfg["gate"] not in cfg["profiles"]:
        raise Usage("workflow.toml [run]: no [gate.%s] profile" % cfg["gate"])
    cfg["repo"] = cfg["repo"] if os.path.isabs(cfg["repo"]) else os.path.join(plan, cfg["repo"])
    cfg["repo"] = os.path.abspath(cfg["repo"])
    if not os.path.isdir(os.path.join(cfg["repo"], ".git")):
        raise Usage("[run] repo %s is not a git working tree" % cfg["repo"])
    return cfg



def run_shell(cmd, cwd, env, timeout=0):
    """Run a command; on a timeout, report it as exit 124 with the reason attached."""
    try:
        proc = subprocess.run(cmd, shell=True, cwd=cwd, env=env, capture_output=True, text=True,
                              timeout=(timeout or None))
        return proc, ""
    except subprocess.TimeoutExpired as exc:
        def text(value):
            if isinstance(value, bytes):
                return value.decode("utf-8", "replace")
            return value or ""
        reason = "timed out after %ds" % timeout
        return subprocess.CompletedProcess(cmd, 124, text(exc.stdout),
                                           text(exc.stderr) + "\n" + reason), reason


def git(repo, *args):
    proc = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def transcript(store, letter, attempt, kind, proc):
    """The tape: what the command said, kept verbatim, referenced by path from the event."""
    directory = store.paths["runs"]
    os.makedirs(directory, exist_ok=True)
    base = os.path.join(directory, "%s-a%d-%s" % (letter, attempt, kind))
    with open(base + ".out", "w", encoding="utf-8") as f:
        f.write(proc.stdout)
    with open(base + ".err", "w", encoding="utf-8") as f:
        f.write(proc.stderr)
    return base


def pick_next(store):
    files = store.queue_files()
    for path in files:
        letter = slice_letter(path)
        if letter and (store.find(letter) or {}).get("state", "queued") == "queued":
            return letter
    return ""


def cmd_run(store, opts):
    """One slice, end to end: claim, delegate, commit, gate, push, record.

    The delegate never commits; the harness does. The gate runs on the commit, and its verdict is
    accepted only while HEAD is still that commit.
    """
    cfg = load_run_config(store.plan)
    letter = opts["args"][0] if opts["args"] else pick_next(store)
    if not letter:
        say("nothing queued")
        return 0
    row = store.find(letter)
    if row is None:
        raise Refused("run: no ledger row for '%s'" % letter)
    require_legal(letter, row["state"], "start")

    claimed = store.paths["claimed"]
    for root, _dirs, names in os.walk(claimed):
        if any(name.endswith(".slice") for name in names):
            raise Guard("a slice is already claimed under %s; one at a time" % root)
    code, dirty, _ = git(cfg["repo"], "status", "--porcelain")
    if code != 0:
        raise Usage("run: %s is not a usable git tree" % cfg["repo"])
    if dirty:
        raise Guard("the tree is dirty; commit or stash first, then run:\n%s" % dirty)

    def failed(reason, tape, commit=""):
        require_legal(letter, "running", "run-fail")
        store.upsert(letter, state="failed", note=reason)
        store.move_slices(letter, "failed")
        store.record("run-fail", letter, "running", "failed", reason, exec=tape, commit=commit)
        say("FAILED %s: %s%s" % (letter, reason, (" [%s]" % tape) if tape else ""))
        return 1

    claim = os.path.join(claimed, "kwf-%d" % os.getpid())
    os.makedirs(claim, exist_ok=True)
    brief = ""
    for path in store.slices(letter):
        brief = slice_fields(path)["brief"]
        os.replace(path, os.path.join(claim, os.path.basename(path)))
    store.record("start", letter, "queued", "running")
    base = git(cfg["repo"], "rev-parse", "HEAD")[1]
    say("%s: claimed, base %s" % (letter, base[:7]))

    env = dict(os.environ, KWF_SLICE=letter, KWF_REPO=cfg["repo"], KWF_ATTEMPT="1",
               KWF_BRIEF=brief if os.path.isabs(brief) else os.path.join(store.plan, brief))
    attempt = 1
    proc, timed = run_shell(cfg["delegate"], cfg["repo"], env, cfg["timeout"])
    tape = transcript(store, letter, attempt, "delegate", proc)
    if timed:
        return failed("the delegate " + timed, tape)
    if proc.returncode != 0:
        return failed("the delegate failed (exit %d)" % proc.returncode, tape)

    if not git(cfg["repo"], "status", "--porcelain")[1]:
        return failed("the delegate exited 0 but changed nothing; there is nothing to land", tape)

    subject = (store.find(letter) or {}).get("subject") or letter
    git(cfg["repo"], "add", "-A")
    code, _, err = git(cfg["repo"], "commit", "-q", "--no-verify", "-m",
                       "%s (%s)" % (subject, letter))
    if code != 0:
        return failed("the harness could not commit: %s" % err, tape)
    head = git(cfg["repo"], "rev-parse", "HEAD")[1]
    say("%s: committed %s" % (letter, head[:7]))

    env["KWF_COMMIT"] = head
    gate, timed = run_shell(cfg["profiles"][cfg["gate"]], cfg["repo"], env, cfg["timeout"])
    gtape = transcript(store, letter, attempt, "gate", gate)
    if timed:
        return failed("the gate " + timed, gtape, head)
    if gate.returncode != 0:
        return failed("the gate refused this commit (exit %d)" % gate.returncode, gtape, head)
    now = git(cfg["repo"], "rev-parse", "HEAD")[1]
    if now != head:
        return failed("the tree moved during the gate (gated %s, HEAD is now %s); "
                      "the verdict is void" % (head[:7], now[:7]), gtape, head)

    if cfg["push"]:
        git(cfg["repo"], "push", "-q", "--no-verify", "origin",
            "HEAD:refs/heads/%s" % cfg["branch"])
        remote = git(cfg["repo"], "ls-remote", "origin", "refs/heads/%s" % cfg["branch"])[1]
        remote = remote.split()[0] if remote else ""
        if remote != head:
            return failed("the push was not confirmed: local %s, origin/%s %s"
                          % (head[:7], cfg["branch"], remote[:7] or "unreadable"), gtape, head)

    store.upsert(letter, state="landed", commit=head)
    store.move_slices(letter, "done")
    require_legal(letter, "running", "run-ok")
    store.record("run-ok", letter, "running", "landed", "fast tier green",
                 commit=head, exec=gtape)
    say("LANDED %s %s" % (letter, head[:7]))
    return 0


def cmd_log(store, opts):
    """The event log: one JSON object per line, appended. Evidence, never state."""
    entries = read_events(store)
    if not entries:
        if not opts["json"]:
            say("no events yet")
        return 0
    wanted = opts["args"][0] if opts["args"] else None
    if wanted:
        entries = [entry for entry in entries if entry["letter"] == wanted]
    if opts["json"]:
        for entry in entries:
            sys.stdout.write(json.dumps(entry, sort_keys=True) + "\n")
        return 0
    if not entries:
        say("no events" + (" for %s" % wanted if wanted else ""))
        return 0
    for entry in entries:
        move = "%s -> %s" % (entry.get("from") or "-", entry.get("to") or "-")
        note = entry.get("note") or ""
        commit = entry.get("commit")
        say("%s  %-6s %-7s %-14s%s%s"
            % (entry["ts"], entry["letter"], entry["event"], move,
               ("  " + commit[:7]) if commit else "", ("  " + note) if note else ""))
    return 0


# ---------------------------------------------------------------- machine

MACHINE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "machine.toml")


def load_machine(path=None):
    import tomllib
    path = path or MACHINE_FILE
    if not os.path.exists(path):
        raise Usage("no machine table at %s" % path)
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except Exception as exc:  # noqa: BLE001 - a parse fault is a configuration fault
        raise Usage("machine table cannot be read: %s (%s)" % (path, exc))


_MACHINE = None


def machine():
    global _MACHINE
    if _MACHINE is None:
        _MACHINE = load_machine()
    return _MACHINE


def transitions(which="slice"):
    return machine()["machine"][which]["transition"]


def allowed(state, event, which="slice"):
    """Implemented rows that permit this event from this state. The table is the authority."""
    return [row for row in transitions(which)
            if row["event"] == event and row["from"] == state and row["status"] == "implemented"]


def events_from(state, which="slice"):
    return sorted({row["event"] for row in transitions(which)
                   if row["from"] == state and row["status"] == "implemented"})


def refusal_for(state, event, which="slice"):
    """The table's own explanation for a refused pair, when it has one."""
    for row in machine()["machine"][which].get("forbidden", []):
        if row["from"] == state and row["event"] == event:
            return row
    return None


def require_legal(letter, state, event, which="slice"):
    if allowed(state, event, which):
        return
    refused = refusal_for(state, event, which)
    if refused:
        raise Refused("%s: '%s' is refused from '%s' -- %s. What to do: %s"
                      % (event, letter, state, refusal_text(refused), refused["escape"]))
    listing = events_from(state, which)
    raise Refused("%s: '%s' is not permitted from '%s' by the transition table; from that state: %s"
                  % (event, letter, state, ", ".join(listing) if listing else "nothing"))


def refusal_text(row):
    return row["why"]


def numbered(transitions_list):
    """Transitions in their own numbered order, so the render is deterministic."""
    def key(item):
        digits = "".join(c for c in item["id"] if c.isdigit())
        return (item["id"][:1], int(digits or 0))
    return sorted(transitions_list, key=key)

def render_mermaid(machine, which):
    out = []
    out.append("stateDiagram-v2")
    spec = machine["machine"][which]
    out.append("    [*] --> %s" % spec["initial"])
    notes = {}
    for item in numbered(spec.get("transition", [])):
        out.append("    %s --> %s : %s %s [%s]"
                   % (item["from"], item["to"], item["id"], item["event"], item["status"]))
    for item in spec.get("forbidden", []):
        notes.setdefault(item["from"], set()).add("%s: %s" % (item["event"], item["why"]))
    for state in sorted(notes):
        text = "; ".join(sorted(notes[state]))
        out.append("    note right of %s : refused %s" % (state, text))
    return "\n".join(out)


def render_table(machine, which):
    spec = machine["machine"][which]
    out = ["%s  initial=%s  terminal=%s"
           % (which.upper(), spec["initial"], ",".join(spec["terminal"])), ""]
    header = "  %-10s %-14s %-10s %-12s %-46s %s" % ("from", "event", "to", "status", "guard",
                                                      "invariants")
    out.append(header)
    out.append("  " + "-" * (len(header) - 2))
    for item in numbered(spec.get("transition", [])):
        out.append("  %-10s %-14s %-10s %-12s %-46s %s"
                   % (item["from"], item["event"], item["to"], item["status"],
                      item["guard"][:46], ",".join(item.get("guard_by", []))))
    refusals = spec.get("forbidden", [])
    if refusals:
        out.append("")
        out.append("  REFUSED")
        for item in refusals:
            out.append("  %-10s %-14s %s" % (item["from"], item["event"], item["why"]))
            out.append("  %-10s %-14s -> %s" % ("", "escape", item["escape"]))
    return "\n".join(out)


def span(seconds):
    if seconds < 60:
        return "%ds" % round(seconds)
    if seconds < 3600:
        return "%dm" % round(seconds / 60)
    if seconds < 86400:
        return "%.1fh" % (seconds / 3600.0)
    return "%.1fd" % (seconds / 86400.0)


def as_run_data(entries):
    """Observed traversals: how many times each edge was taken, and how long each state held."""
    states = list(machine()["machine"]["slice"]["states"])
    visits = {state: 0 for state in states}
    dwell = {state: [] for state in states}
    edges = {}
    per_slice = {}
    for entry in entries:
        per_slice.setdefault(entry["letter"], []).append(entry)
    for events in per_slice.values():
        events.sort(key=lambda item: e_sort_key(item))
        for index, entry in enumerate(events):
            before = entry.get("from") or ""
            after = entry.get("to") or ""
            if after in visits and after != before:
                visits[after] += 1
            if after:
                label = edges.setdefault((before, after), {})
                label[entry["event"]] = label.get(entry["event"], 0) + 1
            if index + 1 < len(events) and after in dwell:
                first = datetime.strptime(entry["ts"], "%Y-%m-%d %H:%M:%S")
                second = datetime.strptime(events[index + 1]["ts"], "%Y-%m-%d %H:%M:%S")
                dwell[after].append(max(0.0, (second - first).total_seconds()))
    return {"visits": visits, "dwell": dwell, "edges": edges, "slices": len(per_slice),
            "events": len(entries),
            "first": min(e_sort_key(item) for item in entries),
            "last": max(e_sort_key(item) for item in entries)}


def e_sort_key(entry):
    return entry["ts"]


def state_note(state, data):
    mean = ""
    if data["dwell"][state]:
        total = sum(data["dwell"][state])
        mean = "mean " + span(total / len(data["dwell"][state]))
    bits = ["%d visit%s" % (data["visits"][state], "" if data["visits"][state] == 1 else "s")]
    if mean:
        bits.append(mean)
    return bits


def edge_label(events):
    return ", ".join("%s x%d" % (name, count) for name, count in sorted(events.items()))


def render_as_run_mermaid(data):
    out = ["flowchart LR"]
    if any(before == "" for before, _after in data["edges"]):
        out.append('    start(["request"])')
    for state in data["visits"]:
        out.append('    %s["%s<br/>%s"]' % (state, state, "<br/>".join(state_note(state, data))))
    for (before, after), events in sorted(data["edges"].items()):
        out.append('    %s -->|"%s"| %s' % (before or "start", edge_label(events), after))
    out.append("%% events: %d, slices: %d, %s to %s"
               % (data["events"], data["slices"], data["first"], data["last"]))
    return "\n".join(out)


def render_as_run_dot(data):
    out = ["digraph kwf {", "  rankdir=LR;", "  node [shape=box, style=rounded];"]
    if any(before == "" for before, _after in data["edges"]):
        out.append('  "start" [shape=point, label=""];')
    for state in data["visits"]:
        out.append('  "%s" [label="%s\\n%s"];'
                   % (state, state, "\\n".join(state_note(state, data))))
    for (before, after), events in sorted(data["edges"].items()):
        out.append('  "%s" -> "%s" [label="%s"];' % (before or "start", after, edge_label(events)))
    out.append("  // events: %d, slices: %d, %s to %s"
               % (data["events"], data["slices"], data["first"], data["last"]))
    out.append("}")
    return "\n".join(out)


def render_as_run_table(data):
    out = ["  %-10s %-10s %-8s %s" % ("from", "to", "event", "count"), "  " + "-" * 56]
    for (before, after), events in sorted(data["edges"].items()):
        for name, count in sorted(events.items()):
            out.append("  %-10s %-10s %-8s %d" % (before or "(start)", after, name, count))
    out.append("")
    out.append("  %-10s %-10s %s" % ("state", "visits", "mean dwell"))
    out.append("  " + "-" * 56)
    for state in data["visits"]:
        mean = "-"
        if data["dwell"][state]:
            mean = span(sum(data["dwell"][state]) / len(data["dwell"][state]))
        out.append("  %-10s %-10d %s" % (state, data["visits"][state], mean))
    out.append("")
    out.append("  events: %d, slices: %d, %s to %s"
               % (data["events"], data["slices"], data["first"], data["last"]))
    return "\n".join(out)


def cmd_graph(store, opts):
    fmt = opts["format"] or "mermaid"
    if fmt not in ("mermaid", "table", "dot"):
        raise Usage("graph: --format must be mermaid, table or dot")
    if opts["from_log"]:
        if store is None:
            raise Usage("graph --from-log needs a plan directory (--plan DIR)")
        entries = read_events(store)
        if opts["slice"]:
            entries = [entry for entry in entries if entry["letter"] == opts["slice"]]
        if not entries:
            say("no events to draw" if opts["slice"] else "no events yet")
            return 0
        data = as_run_data(entries)
        render = {"dot": render_as_run_dot, "table": render_as_run_table}.get(
            fmt, render_as_run_mermaid)
        print(render(data))
        return 0
    if fmt == "dot":
        raise Usage("graph: dot is for --from-log; the design graph is mermaid or table")
    table = load_machine()
    which = opts["diagram"] or "all"
    if which not in ("slice", "batch", "all"):
        raise Usage("graph: --diagram must be slice, batch or all")
    names = ["slice", "batch"] if which == "all" else [which]
    blocks = [(render_table if fmt == "table" else render_mermaid)(table, name) for name in names]
    print("\n\n".join(blocks))
    return 0


# ---------------------------------------------------------------- entry

def parse(argv):
    opts = {"json": False, "plan": os.environ.get("KWF_PLAN") or os.getcwd(),
            "args": [], "brief": None, "msg": None, "subject": None, "commit": None,
            "reason": None, "log": None, "before": None, "after": None, "to": None,
            "format": None, "diagram": None, "backfill": False, "why": None,
            "from_log": False, "slice": None}
    rest = []
    index = 0
    while index < len(argv):
        item = argv[index]
        if item == "--json":
            opts["json"] = True
        elif item == "--backfill":
            opts["backfill"] = True
        elif item == "--from-log":
            opts["from_log"] = True
        elif item == "--plan":
            index += 1
            if index >= len(argv):
                raise Usage("--plan needs a directory")
            opts["plan"] = argv[index]
        elif item in ("--brief", "--msg", "--subject", "--commit", "--reason", "--log",
                      "--before", "--after", "--to", "--format", "--diagram", "--why", "--slice"):
            index += 1
            if index >= len(argv):
                raise Usage("%s needs a value" % item)
            key = item[2:]
            opts[key] = argv[index] if key != "to" else to_int(argv[index])
        elif item in ("-h", "--help"):
            raise Usage("")
        elif item.startswith("--"):
            raise Usage("unknown option '%s'" % item)
        else:
            rest.append(item)
        index += 1
    if not rest:
        raise Usage("")
    opts["verb"] = rest[0]
    opts["args"] = rest[1:]
    return opts


def to_int(text):
    try:
        return int(text, 10)
    except ValueError:
        raise Usage("--to needs a position number, not '%s'" % text)


def main(argv):
    try:
        opts = parse(argv)
        plan = os.path.abspath(opts["plan"])
        # graph only reads: the design graph reads machine.toml, and --from-log reads events.
        # Neither may create a directory or take the writer's lock.
        with Store(plan, touch=(opts["verb"] != "graph")) as store:
            store.problem()
            verb = opts["verb"]
            if verb == "status":
                return cmd_status(store, opts)
            if verb == "next":
                return cmd_next(store, opts)
            if verb == "show":
                if not opts["args"]:
                    raise Usage("usage: show ID")
                return cmd_show(store, opts, opts["args"][0])
            if verb == "add":
                return cmd_add(store, opts)
            if verb == "move":
                return cmd_move(store, opts)
            if verb == "land":
                return cmd_land(store, opts)
            if verb == "fail":
                return cmd_fail(store, opts)
            if verb == "run":
                return cmd_run(store, opts)
            if verb == "log":
                return cmd_log(store, opts)
            if verb == "graph":
                return cmd_graph(store, opts)
            raise Usage("unknown verb '%s'" % verb)
    except Usage as exc:
        if str(exc):
            sys.stderr.write("kwf: %s\n" % exc)
        script = os.path.basename(sys.argv[0])
        sys.stderr.write(
            "usage: %s status|next|show|add|move|run|land|fail|log|graph [options] [--plan DIR] [--json]\n" % script)
        return 2
    except Guard as exc:
        sys.stderr.write("kwf: STOPPED: %s\n" % exc)
        return 3
    except Refused as exc:
        sys.stderr.write("kwf: %s\n" % exc)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
