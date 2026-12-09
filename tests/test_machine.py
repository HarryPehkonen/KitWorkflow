#!/usr/bin/env python3
"""Tests for machine.toml and the graph renderer.

The picture is only worth having if it cannot drift: these tests check that the table is internally
sound, that every invariant in REQUIREMENTS.md is claimed by an edge or a view, and that docs/STATE.md
carries exactly what the renderer produces.
"""

import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KWF = os.path.join(ROOT, "kwf.py")
STATE_DOC = os.path.join(ROOT, "docs", "STATE.md")
REQUIREMENTS = os.path.join(ROOT, "REQUIREMENTS.md")

sys.path.insert(0, ROOT)
import kwf  # noqa: E402  - the renderer is the thing under test

MACHINE = kwf.load_machine()


def machines():
    return MACHINE["machine"]


class Structure(unittest.TestCase):
    def test_every_machine_declares_an_initial_and_a_terminal(self):
        for name, spec in machines().items():
            self.assertIn(spec["initial"], spec["states"], name)
            for terminal in spec["terminal"]:
                self.assertIn(terminal, spec["states"], name)

    def test_every_transition_names_states_that_exist(self):
        for name, spec in machines().items():
            for item in spec["transition"]:
                self.assertIn(item["from"], spec["states"], "%s %s" % (name, item["id"]))
                self.assertIn(item["to"], spec["states"], "%s %s" % (name, item["id"]))

    def test_transition_ids_are_unique_and_carry_a_status(self):
        seen = set()
        for name, spec in machines().items():
            for item in spec["transition"]:
                self.assertNotIn(item["id"], seen, item["id"])
                seen.add(item["id"])
                self.assertIn(item["status"], ("implemented", "contract"), item["id"])

    def test_every_state_is_reachable_from_the_initial_state(self):
        for name, spec in machines().items():
            reached = {spec["initial"]}
            changed = True
            while changed:
                changed = False
                for item in spec["transition"]:
                    if item["from"] in reached and item["to"] not in reached:
                        reached.add(item["to"])
                        changed = True
            self.assertEqual(sorted(set(spec["states"]) - reached), [], name)

    def test_every_state_can_reach_a_terminal_state(self):
        for name, spec in machines().items():
            terminals = set(spec["terminal"])
            successors = {state: set() for state in spec["states"]}
            for item in spec["transition"]:
                successors[item["from"]].add(item["to"])
            good = set(terminals)
            changed = True
            while changed:
                changed = False
                for state, targets in successors.items():
                    if state in good:
                        continue
                    if targets & good:
                        good.add(state)
                        changed = True
            self.assertEqual(sorted(set(spec["states"]) - good), [], name)

    def test_a_forbidden_pair_is_never_also_a_transition(self):
        for name, spec in machines().items():
            allowed = {(item["from"], item["event"]) for item in spec["transition"]}
            for item in spec.get("forbidden", []):
                self.assertNotIn((item["from"], item["event"]), allowed,
                                 "%s %s %s" % (name, item["from"], item["event"]))

    def test_every_refusal_names_its_escape(self):
        for name, spec in machines().items():
            for item in spec.get("forbidden", []):
                self.assertTrue(item.get("why"), "%s %s" % (name, item["event"]))
                self.assertTrue(item.get("escape"), "%s %s has no escape" % (name, item["event"]))


class InvariantsAreWired(unittest.TestCase):
    def test_every_invariant_in_the_requirements_is_claimed_by_an_edge_or_a_view(self):
        with open(REQUIREMENTS, encoding="utf-8") as f:
            text = f.read()
        declared = sorted(set(re.findall(r"\*\*(I-\d+)\*\*", text)))
        self.assertTrue(declared, "no invariants found in REQUIREMENTS.md")
        claimed = set()
        for spec in machines().values():
            for item in spec["transition"]:
                claimed.update(item.get("guard_by", []))
            for item in spec.get("forbidden", []):
                claimed.update(item.get("guard_by", []))
        for note in MACHINE.get("views", {}).values():
            claimed.update(re.findall(r"I-\d+", note))
        missing = [name for name in declared if name not in claimed]
        self.assertEqual(missing, [], "these invariants have no mechanism in machine.toml")


class Rendering(unittest.TestCase):
    def test_the_graph_names_every_state_and_every_transition(self):
        for name, spec in machines().items():
            text = kwf.render_mermaid(MACHINE, name)
            for state in spec["states"]:
                self.assertIn(state, text, name)
            for item in spec["transition"]:
                self.assertIn("%s %s" % (item["id"], item["event"]), text, name)

    def test_the_render_is_deterministic(self):
        first = kwf.render_mermaid(MACHINE, "slice")
        second = kwf.render_mermaid(kwf.load_machine(), "slice")
        self.assertEqual(first, second)

    def test_the_table_view_carries_the_guard_text(self):
        text = kwf.render_table(MACHINE, "slice")
        self.assertIn("only a queued slice moves", text)
        self.assertIn("REFUSED", text)
        self.assertIn("escape", text)

    def test_docs_state_md_carries_exactly_the_current_render(self):
        with open(STATE_DOC, encoding="utf-8") as f:
            page = f.read()
        for name in ("slice", "batch"):
            block = "```mermaid\n%s\n```" % kwf.render_mermaid(MACHINE, name)
            pattern = re.compile(r"<!-- BEGIN GENERATED %s -->\n(.*?)\n<!-- END GENERATED %s -->"
                                 % (name, name), re.S)
            found = pattern.search(page)
            self.assertIsNotNone(found, "no generated block for '%s' in docs/STATE.md" % name)
            self.assertEqual(block, pattern.search(page).group(1),
                             "docs/STATE.md is stale for '%s': run scripts/render-state.sh" % name)


class CommandLine(unittest.TestCase):
    def run_kwf(self, *args):
        proc = subprocess.run([sys.executable, KWF] + list(args), capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def test_graph_prints_both_machines_by_default(self):
        code, out, _ = self.run_kwf("graph")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("stateDiagram-v2"), 2)

    def test_graph_can_select_one_machine(self):
        code, out, _ = self.run_kwf("graph", "--diagram", "batch")
        self.assertEqual(code, 0)
        self.assertEqual(out.count("stateDiagram-v2"), 1)
        self.assertIn("collecting", out)

    def test_graph_refuses_an_unknown_format(self):
        code, _, err = self.run_kwf("graph", "--format", "ascii-art")
        self.assertEqual(code, 2)
        self.assertIn("--format must be", err)

    def test_graph_refuses_an_unknown_diagram(self):
        code, _, err = self.run_kwf("graph", "--diagram", "everything")
        self.assertEqual(code, 2)
        self.assertIn("--diagram must be", err)


if __name__ == "__main__":
    unittest.main(verbosity=2)
