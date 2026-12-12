#!/usr/bin/env python3
"""Three made-up projects, none of them a game, all run by the same code.

The point: KitWorkflow must not know any project's words. What changes between these scenes is a
config file and two commands -- no branch of the executor, no flag, no code.

Scenarios per project: it lands; a red quick gate fails it without moving the remote; a failing
delegate fails it; an idle delegate fails it; a hanging delegate times out; a dirty tree is refused;
a missing remote fails the landing; and the heavy profile, declared in config, never runs at the
slice stage.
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

CHECK_JSON = '''import json

row = json.load(open("row-2026-12-09.json"))
schema = json.load(open("schema.json"))
missing = [name for name in schema["columns"] if name not in row]
if missing:
    print("missing columns: %s" % ", ".join(missing))
    raise SystemExit(1)
print("row is well formed")
'''

PROJECTS = {
    "recipebook": {
        "work": "draft",
        "integration": "published",
        "seed": {"recipes/index.txt": "flour\nsugar\n"},
        "agent": "mkdir -p recipes\nprintf 'flour, sugar, butter\\n' > recipes/cake.txt\n",
        "quick": "test -s recipes/cake.txt\ntest -f recipes/index.txt\n",
        "edit": "recipes/cake.txt",
    },
    "ledgerly": {
        "work": "staging",
        "integration": "prod",
        "seed": {
            "schema.json": '{"columns": ["day", "amount"]}\n',
            "check.py": CHECK_JSON,
        },
        "agent": 'printf \'{"day": "2026-12-09", "amount": 12}\\n\' > row-2026-12-09.json\n',
        "quick": "python3 check.py\n",
        "edit": "row-2026-12-09.json",
    },
    "policybook": {
        "work": "edits",
        "integration": "issued",
        "seed": {"doc.txt": "Section 1\nThe rules.\n"},
        "agent": "printf 'Section 2\\nMore rules.\\n' >> doc.txt\n",
        "quick": 'test "$(wc -w < doc.txt)" -ge 8\n! grep -q TODO doc.txt\n',
        "edit": "doc.txt",
    },
}

GATE_RED = "#!/bin/sh\necho 'GATE FAILED -- the quick profile refused this commit' >&2\nexit 1\n"
GATE_HEAVY = ("#!/bin/sh\n# the heavy profile: declared in config, never run at the slice stage\n"
              "touch HEAVY-RAN\nexit 0\n")
AGENT_FAIL = "#!/bin/sh\necho 'the stub agent gave up' >&2\nexit 7\n"
AGENT_HANG = "#!/bin/sh\necho 'thinking...'\nsleep 30\nexit 0\n"
AGENT_IDLE = "#!/bin/sh\nexit 0\n"


class Scene:
    def __init__(self, name):
        self.p = PROJECTS[name]
        self.name = name
        self.root = tempfile.mkdtemp(prefix="kwf-%s-" % name)
        self.work = os.path.join(self.root, "work")
        self.remote = os.path.join(self.root, "remote.git")
        self.plan = os.path.join(self.root, "plan")
        os.makedirs(os.path.join(self.plan, "briefs"))
        self.git("init", "--bare", "-q", self.remote)
        os.makedirs(self.work)
        self.git_work("init", "-q", "-b", self.p["work"])
        self.git_work("config", "user.name", "kwf test")
        self.git_work("config", "user.email", "kwf@example.invalid")
        for name, body in self.p["seed"].items():
            path = os.path.join(self.work, name)
            os.makedirs(os.path.dirname(path) or self.work, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(body)
        self.git_work("add", "-A")
        self.git_work("commit", "-q", "-m", "the first commit")
        self.git_work("remote", "add", "origin", self.remote)
        self.git_work("push", "-q", "-u", "origin", self.p["work"])
        self.stub("agent", "#!/bin/sh\n" + self.p["agent"])
        self.stub("gate-quick", "#!/bin/sh\n" + self.p["quick"])
        self.stub("gate-red", GATE_RED)
        self.stub("gate-heavy", GATE_HEAVY)
        self.write_config()

    def stub(self, name, body):
        path = os.path.join(self.root, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        os.chmod(path, 0o755)
        return path

    def write_config(self, agent="agent", gate="gate-quick", timeout=0, push=True):
        body = """[run]
repo = "%s"
branch = "%s"
delegate = "%s"
gate = "quick"
push = %s
timeout = %d

[gate.quick]
cmd = "%s"

[gate.heavy]
cmd = "%s"
""" % (self.work, self.p["work"], os.path.join(self.root, agent),
       "true" if push else "false", timeout, os.path.join(self.root, gate),
       os.path.join(self.root, "gate-heavy"))
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write(body)

    def git(self, *args):
        return subprocess.run(["git"] + list(args), capture_output=True, text=True)

    def git_work(self, *args):
        return subprocess.run(["git", "-C", self.work] + list(args), capture_output=True, text=True)

    def head(self):
        return self.git_work("rev-parse", "HEAD").stdout.strip()

    def remote_head(self):
        return self.git("--git-dir", self.remote, "rev-parse",
                        "refs/heads/%s" % self.p["work"]).stdout.strip()

    def kwf(self, *args):
        proc = subprocess.run([sys.executable, KWF, "--plan", self.plan] + list(args),
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def respond(self, letter="A"):
        rel = "briefs/%s.txt" % letter
        with open(os.path.join(self.plan, rel), "w", encoding="utf-8") as f:
            f.write("add one thing to %s\n" % self.name)
        code, out, err = self.kwf("add", letter, "--brief", rel, "--subject", "one change")
        assert code == 0, out + err

    def row(self, letter="A"):
        path = os.path.join(self.plan, "ledger.tsv")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        for line in lines[1:]:
            if not line:
                continue
            item = dict(zip(lines[0].split("\t"), line.split("\t")))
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
        found = []
        for root, _dirs, names in os.walk(path):
            found.extend(name for name in names if name.endswith(".slice"))
        return sorted(found)

    def close(self):
        if KEEP:
            print("\n%s scene kept at %s" % (self.name, self.root))
        else:
            shutil.rmtree(self.root, ignore_errors=True)


class EveryProject(unittest.TestCase):
    def setUp(self):
        self.sentinel = os.path.join(tempfile.mkdtemp(prefix="kwf-sentinel-"), "outside.txt")
        with open(self.sentinel, "w", encoding="utf-8") as f:
            f.write("not mine to change\n")
        self.scenes = []

    def tearDown(self):
        for scene in self.scenes:
            scene.close()
        shutil.rmtree(os.path.dirname(self.sentinel), ignore_errors=True)

    def scene(self, name):
        scene = Scene(name)
        self.scenes.append(scene)
        return scene

    def digest(self):
        with open(self.sentinel, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def test_each_project_lands_a_slice_on_its_own_branches(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.respond()
                code, out, err = s.kwf("run")
                self.assertEqual(code, 0, out + err)
                row = s.row()
                self.assertEqual(row["state"], "landed")
                self.assertEqual(row["commit"], s.head())
                self.assertEqual(s.remote_head(), s.head())
                self.assertEqual([e["event"] for e in s.events()],
                                 ["queue", "start", "run-ok"])
                self.assertFalse(os.path.exists(os.path.join(s.work, "HEAVY-RAN")),
                                 "the heavy profile must not run at the slice stage")

    def test_a_red_quick_gate_stops_every_project_before_the_remote(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.write_config(gate="gate-red")
                before = s.remote_head()
                s.respond()
                code, out, err = s.kwf("run")
                self.assertEqual(code, 1, out + err)
                self.assertEqual(s.row()["state"], "failed")
                self.assertEqual(s.remote_head(), before)
                self.assertEqual([e["event"] for e in s.events()],
                                 ["queue", "start", "run-fail"])

    def test_a_failing_delegate_fails_every_project(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.stub("agent-fail", AGENT_FAIL)
                s.write_config(agent="agent-fail")
                before = s.remote_head()
                s.respond()
                code, out, err = s.kwf("run")
                self.assertEqual(code, 1, out + err)
                self.assertIn("the delegate failed (exit 7)", err + out)
                self.assertEqual(s.remote_head(), before)
                self.assertEqual(s.head(), before, "nothing was committed")

    def test_an_idle_delegate_is_a_failure_not_a_landing(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.stub("agent-idle", AGENT_IDLE)
                s.write_config(agent="agent-idle")
                s.respond()
                code, out, err = s.kwf("run")
                self.assertEqual(code, 1, out + err)
                self.assertIn("changed nothing", err + out)

    def test_a_hanging_delegate_times_out(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.stub("agent-hang", AGENT_HANG)
                s.write_config(agent="agent-hang", timeout=1)
                s.respond()
                code, out, err = s.kwf("run")
                self.assertEqual(code, 1, out + err)
                self.assertIn("timed out after 1s", err + out)
                self.assertEqual(s.row()["state"], "failed")

    def test_a_dirty_tree_is_refused_for_every_project(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.respond()
                path = os.path.join(s.work, s.p["edit"])
                os.makedirs(os.path.dirname(path) or s.work, exist_ok=True)
                with open(path, "a", encoding="utf-8") as f:
                    f.write("uncommitted\n")
                code, _, err = s.kwf("run")
                self.assertEqual(code, 3)
                self.assertIn("tree is dirty", err)
                self.assertEqual([e["event"] for e in s.events()], ["queue"])

    def test_a_missing_remote_fails_the_landing_everywhere(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                s.respond()
                before = s.remote_head()
                s.git_work("remote", "set-url", "origin", os.path.join(s.root, "gone.git"))
                code, out, err = s.kwf("run")
                self.assertEqual(code, 1, out + err)
                self.assertIn("push was not confirmed", err + out)
                self.assertEqual(s.remote_head(), before)

    def test_no_project_needs_its_own_code(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                s = self.scene(name)
                with open(os.path.join(s.plan, "workflow.toml"), encoding="utf-8") as f:
                    config = f.read()
                self.assertIn('gate = "quick"', config)
                self.assertIn("[gate.heavy]", config)
                self.assertNotIn("protekt", config.lower())

    def test_no_scene_touches_anything_outside_itself(self):
        before = self.digest()
        for name in PROJECTS:
            s = self.scene(name)
            s.respond()
            s.kwf("run")
        self.assertEqual(self.digest(), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
