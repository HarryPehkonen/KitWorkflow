#!/usr/bin/env python3
"""One slice, end to end, in a throwaway scene: real git, stub agent, stub gate.

The point of this test is the wiring, not the code under it: a claim is made, the harness commits
(never the delegate), the gate sees that exact commit, and a refused gate leaves the remote alone.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KWF = os.path.join(ROOT, "kwf.py")
KEEP = os.environ.get("KWF_KEEP") == "1"

AGENT = """#!/bin/sh
# A stub delegate: it changes one file and says nothing. It must NOT commit.
printf 'work by the stub\n' >> work.txt
echo "stub agent: wrote work.txt"
"""

GATE = """#!/bin/sh
# A stub gate. It refuses to answer unless it is looking at the commit it was told about,
# which is how this test proves the harness gated the hash it then landed.
if [ -z "$KWF_COMMIT" ]; then echo "no KWF_COMMIT" >&2; exit 9; fi
if [ "$KWF_COMMIT" != "$(git rev-parse HEAD)" ]; then
    echo "gated $KWF_COMMIT but HEAD is $(git rev-parse HEAD)" >&2
    exit 9
fi
echo "GATE PASSED (stub)"
exit 0
"""

GATE_RED = """#!/bin/sh
echo "GATE FAILED -- 3 assertions, 1 failed (tests)" >&2
exit 1
"""


class Scene:
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="kwf-walk-")
        self.work = os.path.join(self.root, "work")
        self.remote = os.path.join(self.root, "remote.git")
        self.plan = os.path.join(self.root, "plan")
        os.makedirs(os.path.join(self.plan, "briefs"))
        self.git("init", "--bare", "-q", self.remote)
        os.makedirs(self.work)
        self.git_work("init", "-q", "-b", "dev")
        self.git_work("config", "user.name", "kwf test")
        self.git_work("config", "user.email", "kwf@example.invalid")
        with open(os.path.join(self.work, "readme.txt"), "w", encoding="utf-8") as f:
            f.write("the tree\n")
        self.git_work("add", "-A")
        self.git_work("commit", "-q", "-m", "the first commit")
        self.git_work("remote", "add", "origin", self.remote)
        self.git_work("push", "-q", "-u", "origin", "dev")
        self.stub("stub-agent", AGENT)
        self.stub("stub-gate", GATE)
        self.stub("stub-gate-red", GATE_RED)
        self.write_config("stub-gate")

    def stub(self, name, body):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(path, 0o755)
        return path

    def write_config(self, gate, push=True):
        body = ('[run]\n'
                'repo = "%s"\n'
                'branch = "dev"\n'
                'delegate = "%s"\n'
                'gate = "%s"\n'
                'push = %s\n' % (self.work, os.path.join(self.root, "stub-agent"),
                                  os.path.join(self.root, gate), "true" if push else "false"))
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write(body)

    def git(self, *args):
        return subprocess.run(["git"] + list(args), capture_output=True, text=True)

    def git_work(self, *args):
        return subprocess.run(["git", "-C", self.work] + list(args), capture_output=True, text=True)

    def head(self):
        return self.git_work("rev-parse", "HEAD").stdout.strip()

    def remote_head(self):
        out = self.git("--git-dir", self.remote, "rev-parse", "refs/heads/dev").stdout.strip()
        return out

    def brief(self, letter, text="the thing\n"):
        rel = "briefs/%s.txt" % letter
        with open(os.path.join(self.plan, rel), "w", encoding="utf-8") as f:
            f.write(text)
        return rel

    def kwf(self, *args):
        proc = subprocess.run([sys.executable, KWF, "--plan", self.plan] + list(args),
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def rows(self):
        path = os.path.join(self.plan, "ledger.tsv")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        return [dict(zip(lines[0].split("\t"), line.split("\t"))) for line in lines[1:] if line]

    def row(self, letter):
        for item in self.rows():
            if item["letter"] == letter:
                return item
        return None

    def events(self):
        path = os.path.join(self.plan, "events.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [json.loads(line) for line in f.read().splitlines() if line.strip()]

    def files(self, directory):
        path = os.path.join(self.plan, directory)
        if not os.path.isdir(path):
            return []
        found = []
        for root, _dirs, names in os.walk(path):
            found.extend(name for name in names if name.endswith(".slice"))
        return sorted(found)

    def close(self):
        if KEEP:
            print("\nkwf-walk scene kept at %s" % self.root)
        else:
            shutil.rmtree(self.root, ignore_errors=True)


class Walkthrough(unittest.TestCase):
    def setUp(self):
        self.scene = Scene()
        self.sentinel = os.path.join(tempfile.mkdtemp(prefix="kwf-sentinel-"), "outside.txt")
        with open(self.sentinel, "w", encoding="utf-8") as f:
            f.write("not mine to change\n")

    def tearDown(self):
        self.scene.close()
        shutil.rmtree(os.path.dirname(self.sentinel), ignore_errors=True)

    def digest(self):
        with open(self.sentinel, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def test_a_slice_runs_end_to_end_and_lands_on_the_remote(self):
        s = self.scene
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        code, out, err = s.kwf("run", "A")
        self.assertEqual(code, 0, out + err)
        self.assertIn("LANDED A", out)

        row = s.row("A")
        self.assertEqual(row["state"], "landed")
        self.assertEqual(row["commit"], s.head())
        self.assertEqual(s.remote_head(), s.head(), "origin/dev must hold the gated commit")
        self.assertEqual(s.files("queue"), [])
        self.assertEqual(len(s.files("done")), 1)
        self.assertEqual([e["event"] for e in s.events()], ["queue", "start", "run-ok"])

    def test_the_gate_is_given_the_commit_that_lands(self):
        s = self.scene
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        code, _, err = s.kwf("run", "A")
        self.assertEqual(code, 0, err)
        gate = [e for e in s.events() if e["event"] == "run-ok"][0]
        self.assertEqual(gate["commit"], s.head())
        self.assertTrue(os.path.exists(gate["exec"] + ".out"), "the gate's transcript is kept")

    def test_a_red_gate_fails_the_slice_and_leaves_the_remote_alone(self):
        s = self.scene
        s.write_config("stub-gate-red")
        before = s.remote_head()
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        code, out, err = s.kwf("run", "A")
        self.assertEqual(code, 1, out + err)
        self.assertIn("the gate refused", err + out)
        self.assertEqual(s.row("A")["state"], "failed")
        self.assertEqual(s.remote_head(), before, "a failed gate must not move origin/dev")
        self.assertEqual(len(s.files("failed")), 1)
        self.assertEqual([e["event"] for e in s.events()], ["queue", "start", "run-fail"])
        self.assertNotEqual(s.head(), before, "the commit exists locally, just not on the remote")

    def test_a_dirty_tree_is_refused_before_anything_is_claimed(self):
        s = self.scene
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        with open(os.path.join(s.work, "readme.txt"), "a", encoding="utf-8") as f:
            f.write("uncommitted\n")
        code, _, err = s.kwf("run", "A")
        self.assertEqual(code, 3)
        self.assertIn("tree is dirty", err)
        self.assertEqual(s.row("A")["state"], "queued")
        self.assertEqual([e["event"] for e in s.events()], ["queue"])
        self.assertEqual(len(s.files("queue")), 1)

    def test_nothing_queued_is_not_an_error(self):
        code, out, _ = self.scene.kwf("run")
        self.assertEqual(code, 0)
        self.assertIn("nothing queued", out)

    def test_a_delegate_that_changes_nothing_is_a_failure(self):
        s = self.scene
        s.stub("stub-agent-idle", "#!/bin/sh\nexit 0\n")
        s.write_config("stub-gate")
        with open(os.path.join(s.plan, "workflow.toml"), encoding="utf-8") as f:
            body = f.read().replace(os.path.join(s.root, "stub-agent"),
                                    os.path.join(s.root, "stub-agent-idle"))
        with open(os.path.join(s.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write(body)
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        code, out, err = s.kwf("run", "A")
        self.assertEqual(code, 1, out + err)
        self.assertIn("changed nothing", err + out)
        self.assertEqual(s.row("A")["state"], "failed")

    def test_the_walkthrough_touches_nothing_outside_the_scene(self):
        before = self.digest()
        s = self.scene
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        s.kwf("run", "A")
        self.assertEqual(self.digest(), before)

    def test_a_push_that_does_not_reach_the_remote_is_a_failure(self):
        s = self.scene
        s.kwf("add", "A", "--brief", s.brief("A"), "--subject", "the slice")
        base = s.remote_head()
        s.git_work("remote", "set-url", "origin", os.path.join(s.root, "gone.git"))
        code, out, err = s.kwf("run", "A")
        self.assertEqual(code, 1, out + err)
        self.assertIn("push was not confirmed", err + out)
        self.assertEqual(s.row("A")["state"], "failed")
        self.assertEqual(s.files("queue") + s.files("done"), [])
        self.assertEqual(len(s.files("failed")), 1)
        self.assertEqual(s.remote_head(), base, "the real remote never moved")


if __name__ == "__main__":
    unittest.main(verbosity=2)
