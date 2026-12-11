#!/usr/bin/env python3
"""Tests for kwf.py -- the ledger core.

Every test builds its own scratch plan. No test reads or writes a real record, and one test proves
that by hashing a file that lives outside the scratch tree before and after a full run.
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

HEADER = "letter\tsubject\tstate\tcommit\tgate\tnote\tupdated"


class Base(unittest.TestCase):
    def setUp(self):
        self.plan = tempfile.mkdtemp(prefix="kwf-plan-")
        self.outside = tempfile.mkdtemp(prefix="kwf-outside-")
        os.makedirs(os.path.join(self.plan, "briefs"))
        self.sentinel = os.path.join(self.outside, "untouched.txt")
        with open(self.sentinel, "w", encoding="utf-8") as f:
            f.write("not mine to change\n")

    def tearDown(self):
        shutil.rmtree(self.plan, ignore_errors=True)
        shutil.rmtree(self.outside, ignore_errors=True)

    # -- helpers ------------------------------------------------------
    def kwf(self, *args, plan=None):
        proc = subprocess.run([sys.executable, KWF, "--plan", plan or self.plan] + list(args),
                              capture_output=True, text=True)
        return proc.returncode, proc.stdout, proc.stderr

    def brief(self, name, text="do the thing\n"):
        rel = os.path.join("briefs", name)
        with open(os.path.join(self.plan, rel), "w", encoding="utf-8") as f:
            f.write(text)
        return rel

    def msg(self, name, text="feat(x): the thing\n"):
        rel = os.path.join("briefs", name)
        with open(os.path.join(self.plan, rel), "w", encoding="utf-8") as f:
            f.write(text)
        return rel

    def add(self, letter, subject="the thing"):
        return self.kwf("add", letter, "--brief", self.brief("%s.txt" % letter),
                        "--subject", subject)

    def ledger(self, plan=None):
        path = os.path.join(plan or self.plan, "ledger.tsv")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        return [dict(zip(lines[0].split("\t"), line.split("\t"))) for line in lines[1:] if line]

    def row(self, letter, plan=None):
        for item in self.ledger(plan):
            if item["letter"] == letter:
                return item
        return None

    def queue_names(self, plan=None):
        directory = os.path.join(plan or self.plan, "queue")
        if not os.path.isdir(directory):
            return []
        return sorted(n for n in os.listdir(directory) if n.endswith(".slice"))

    def digest(self, path):
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()


class StatusAndNext(Base):
    def test_status_on_an_empty_plan_is_green_and_says_zero(self):
        code, out, _ = self.kwf("status")
        self.assertEqual(code, 0)
        self.assertIn("queued   0", out)
        self.assertIn("done/: 0 slice file(s)", out)

    def test_next_with_nothing_queued_answers_nothing_not_an_error(self):
        code, out, _ = self.kwf("next")
        self.assertEqual(code, 0)
        self.assertIn("nothing queued", out)

    def test_next_names_the_first_slice_and_its_brief(self):
        self.add("A")
        code, out, _ = self.kwf("next")
        self.assertEqual(code, 0)
        self.assertIn("A", out)
        self.assertIn("briefs/A.txt", out)


class Add(Base):
    def test_add_writes_a_row_and_a_slice_file(self):
        code, out, _ = self.add("A")
        self.assertEqual(code, 0)
        self.assertIn("queued A", out)
        row = self.row("A")
        self.assertIsNotNone(row)
        self.assertEqual(row["state"], "queued")
        self.assertEqual(row["subject"], "the thing")
        self.assertEqual(self.queue_names(), ["010-A.slice"])

    def test_add_subject_defaults_to_the_commit_message_first_line(self):
        self.msg("B-msg.txt", "fix(sim): the reversing tank\n")
        code, _, _ = self.kwf("add", "B", "--brief", self.brief("B.txt"),
                              "--msg", "briefs/B-msg.txt")
        self.assertEqual(code, 0)
        self.assertEqual(self.row("B")["subject"], "fix(sim): the reversing tank")

    def test_add_refuses_a_missing_brief_and_writes_nothing(self):
        code, _, err = self.kwf("add", "A", "--brief", "briefs/nope.txt", "--subject", "x")
        self.assertEqual(code, 1)
        self.assertIn("no brief", err)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.queue_names(), [])

    def test_add_refuses_an_id_already_in_the_record(self):
        self.add("A")
        code, _, err = self.kwf("add", "A", "--brief", self.brief("A2.txt"), "--subject", "again")
        self.assertEqual(code, 1)
        self.assertIn("already in the record", err)
        self.assertEqual(len(self.ledger()), 1)

    def test_add_stops_without_a_subject_rather_than_recording_an_empty_one(self):
        code, _, err = self.kwf("add", "C", "--brief", self.brief("C.txt"))
        self.assertEqual(code, 3)
        self.assertIn("commit message", err)
        self.assertEqual(self.ledger(), [])
        self.assertEqual(self.queue_names(), [])

    def test_add_refuses_an_id_with_a_space(self):
        code, _, err = self.kwf("add", "a b", "--brief", self.brief("x.txt"), "--subject", "x")
        self.assertEqual(code, 2)
        self.assertIn("may contain only", err)


class Move(Base):
    def setUp(self):
        super().setUp()
        for letter in ("A", "B", "C"):
            self.add(letter)

    def test_move_before_reorders_the_queue_and_the_filenames(self):
        code, out, _ = self.kwf("move", "C", "--before", "A")
        self.assertEqual(code, 0)
        self.assertIn("C A B", out)
        self.assertEqual(self.queue_names(), ["010-C.slice", "020-A.slice", "030-B.slice"])

    def test_move_after_and_to_agree_when_they_describe_the_same_place(self):
        self.kwf("move", "A", "--after", "C")
        after = self.queue_names()
        self.kwf("move", "A", "--to", "3")
        self.assertEqual(self.queue_names(), after)

    def test_move_to_the_end_and_back(self):
        self.kwf("move", "A", "--to", "3")
        self.assertEqual(self.queue_names(), ["010-B.slice", "020-C.slice", "030-A.slice"])
        self.kwf("move", "A", "--to", "1")
        self.assertEqual(self.queue_names(), ["010-A.slice", "020-B.slice", "030-C.slice"])

    def test_move_refuses_a_started_slice_by_its_state(self):
        self.kwf("land", "A", "--commit", "deadbeef01", "--backfill")
        code, _, err = self.kwf("move", "A", "--before", "B")
        self.assertEqual(code, 1)
        self.assertIn("refused from 'landed'", err)
        self.assertIn("queue a new slice", err)
        self.assertEqual(self.row("A")["state"], "landed")

    def test_move_refuses_an_unknown_slice(self):
        code, _, err = self.kwf("move", "ZZ", "--to", "1")
        self.assertEqual(code, 1)
        self.assertIn("no ledger row", err)

    def test_move_refuses_a_position_outside_the_queue(self):
        code, _, err = self.kwf("move", "A", "--to", "9")
        self.assertEqual(code, 1)
        self.assertIn("outside 1..3", err)

    def test_move_refuses_an_unknown_neighbour(self):
        code, _, err = self.kwf("move", "A", "--before", "ZZ")
        self.assertEqual(code, 1)
        self.assertIn("not a queued slice", err)

    def test_move_needs_a_destination(self):
        code, _, err = self.kwf("move", "A")
        self.assertEqual(code, 2)
        self.assertIn("usage: move", err)

    def test_a_reorder_leaves_every_row_queued_and_every_file_present(self):
        self.kwf("move", "B", "--to", "1")
        self.assertEqual(sorted(self.queue_names()), ["010-B.slice", "020-A.slice", "030-C.slice"])
        states = sorted(row["state"] for row in self.ledger())
        self.assertEqual(states, ["queued", "queued", "queued"])


class LandAndFail(Base):
    def test_land_records_the_commit_and_moves_the_slice_file(self):
        self.add("A")
        code, out, _ = self.kwf("land", "A", "--commit", "deadbeefcafe", "--backfill")
        self.assertEqual(code, 0)
        self.assertIn("landed A deadbee", out)
        self.assertEqual(self.row("A")["state"], "landed")
        self.assertEqual(self.row("A")["commit"], "deadbeefcafe")
        self.assertEqual(self.queue_names(), [])
        self.assertEqual(sorted(os.listdir(os.path.join(self.plan, "done"))),
                         ["010-A.slice"])

    def test_landing_twice_replaces_the_row_and_does_not_append_one(self):
        self.add("A")
        self.kwf("land", "A", "--commit", "1111111", "--backfill")
        self.kwf("land", "A", "--commit", "2222222", "--backfill")
        rows = self.ledger()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["commit"], "2222222")

    def test_land_moves_a_landed_row_to_the_end_of_the_ledger(self):
        for letter in ("A", "B", "C"):
            self.add(letter)
        self.kwf("land", "A", "--commit", "aaaaaaa", "--backfill")
        order = [row["letter"] for row in self.ledger()]
        self.assertEqual(order, ["B", "C", "A"])

    def test_land_refuses_something_that_is_not_a_hash(self):
        self.add("A")
        code, _, err = self.kwf("land", "A", "--commit", "not-a-hash")
        self.assertEqual(code, 2)
        self.assertIn("not a commit hash", err)
        self.assertEqual(self.row("A")["state"], "queued")

    def test_fail_keeps_the_reason_the_log_and_the_file(self):
        self.add("A")
        code, _, _ = self.kwf("fail", "A", "--reason", "the wrapper died", "--log", "/tmp/w-A.log")
        self.assertEqual(code, 0)
        row = self.row("A")
        self.assertEqual(row["state"], "failed")
        self.assertIn("the wrapper died", row["note"])
        self.assertIn("/tmp/w-A.log", row["note"])
        self.assertEqual(sorted(os.listdir(os.path.join(self.plan, "failed"))),
                         ["010-A.slice"])

    def test_fail_needs_a_reason(self):
        self.add("A")
        code, _, err = self.kwf("fail", "A")
        self.assertEqual(code, 2)
        self.assertIn("usage: fail", err)

    def test_a_tab_in_a_reason_cannot_split_a_row(self):
        self.add("A")
        self.kwf("fail", "A", "--reason", "two\tfields")
        row = self.row("A")
        self.assertEqual(row["state"], "failed")
        self.assertNotIn("\t", row["note"])


class Disagreements(Base):
    def test_status_reports_a_row_that_says_failed_while_the_file_is_queued(self):
        self.add("A")
        self.kwf("fail", "A", "--reason", "it broke")
        shutil.copy(os.path.join(self.plan, "failed", "010-A.slice"),
                    os.path.join(self.plan, "queue", "010-A.slice"))
        code, out, _ = self.kwf("status")
        self.assertEqual(code, 0)
        self.assertIn("DISAGREE", out)
        self.assertIn("'failed'", out)

    def test_status_reports_a_queued_row_with_no_file(self):
        self.add("A")
        os.remove(os.path.join(self.plan, "queue", "010-A.slice"))
        code, out, _ = self.kwf("status")
        self.assertEqual(code, 0)
        self.assertIn("queued in the ledger but has no .slice file", out)

    def test_status_reports_a_file_the_ledger_has_never_heard_of(self):
        self.add("A")
        with open(os.path.join(self.plan, "queue", "040-Z.slice"), "w", encoding="utf-8") as f:
            f.write("letter=Z\nbrief=briefs/Z.txt\nmsg=briefs/Z-msg.txt\n")
        code, out, _ = self.kwf("status")
        self.assertEqual(code, 0)
        self.assertIn("has no row", out)


class BrokenInput(Base):
    def test_a_wrong_header_is_refused_and_the_file_is_not_rewritten(self):
        path = os.path.join(self.plan, "ledger.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write("letter\tsubject\tstate\nA\tthe thing\tqueued\n")
        before = self.digest(path)
        code, _, err = self.kwf("status")
        self.assertEqual(code, 2)
        self.assertIn("header", err)
        code, _, _ = self.kwf("land", "A", "--commit", "deadbeef", "--backfill")
        self.assertEqual(code, 2)
        self.assertEqual(self.digest(path), before)

    def test_a_row_with_the_wrong_number_of_fields_is_refused(self):
        path = os.path.join(self.plan, "ledger.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(HEADER + "\nA\tonly two\n")
        code, _, err = self.kwf("status")
        self.assertEqual(code, 2)
        self.assertIn("fields", err)

    def test_an_unknown_state_is_refused(self):
        path = os.path.join(self.plan, "ledger.tsv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(HEADER + "\nA\tthe thing\tmaybe\t\t\t\tnow\n")
        code, _, err = self.kwf("status")
        self.assertEqual(code, 2)
        self.assertIn("state", err)

    def test_a_slice_file_without_a_letter_is_not_run(self):
        self.add("A")
        with open(os.path.join(self.plan, "queue", "000-note.slice"), "w", encoding="utf-8") as f:
            f.write("brief=briefs/A.txt\n")
        code, _, err = self.kwf("next")
        self.assertEqual(code, 1)
        self.assertIn("no letter", err)

    def test_an_unknown_verb_is_a_usage_fault(self):
        code, _, err = self.kwf("frobnicate")
        self.assertEqual(code, 2)
        self.assertIn("unknown verb", err)

    def test_no_verb_is_a_usage_fault(self):
        code, _, _ = self.kwf()
        self.assertEqual(code, 2)


class Paths(Base):
    def test_every_path_can_be_overridden_and_a_ledger_can_live_elsewhere(self):
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write('[paths]\nledger = "state/record.tsv"\nqueue = "work/q"\n')
        code, _, err = self.add("A")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.plan, "state", "record.tsv")))
        self.assertTrue(os.path.isdir(os.path.join(self.plan, "work", "q")))
        with open(os.path.join(self.plan, "state", "record.tsv"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], HEADER)
        row = dict(zip(lines[0].split("\t"), lines[1].split("\t")))
        self.assertEqual((row["letter"], row["state"]), ("A", "queued"))

    def test_a_path_outside_the_plan_is_allowed(self):
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write('[paths]\nledger = "%s"\n' % os.path.join(self.outside, "ledger.tsv"))
        code, _, err = self.add("A")
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.outside, "ledger.tsv")))

    def test_an_unknown_path_key_is_refused(self):
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write('[paths]\nbriefses = "briefs"\n')
        code, _, err = self.kwf("status")
        self.assertEqual(code, 2)
        self.assertIn("unknown path", err)

    def test_a_regex_in_a_path_is_taken_literally(self):
        with open(os.path.join(self.plan, "workflow.toml"), "w", encoding="utf-8") as f:
            f.write('[paths]\nledger = "ledger[0-9].tsv"\n')
        self.add("A")
        self.assertTrue(os.path.exists(os.path.join(self.plan, "ledger[0-9].tsv")))


class MachineOutput(Base):
    def test_status_json_parses_and_carries_the_counts(self):
        self.add("A")
        code, out, _ = self.kwf("status", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["counts"]["queued"], 1)
        self.assertEqual(data["directories"]["queue"], 1)

    def test_next_json_is_null_when_nothing_is_queued(self):
        code, out, _ = self.kwf("next", "--json")
        self.assertEqual(code, 0)
        self.assertIsNone(json.loads(out)["letter"])

    def test_show_json_reports_the_row_the_files_and_the_brief(self):
        self.add("A")
        code, out, _ = self.kwf("show", "A", "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(data["row"]["state"], "queued")
        self.assertEqual(data["brief"], "do the thing")

    def test_show_refuses_an_unknown_slice(self):
        code, _, err = self.kwf("show", "ZZ")
        self.assertEqual(code, 1)
        self.assertIn("no slice or ledger row", err)


class NoCollateralDamage(Base):
    def test_a_full_flow_leaves_a_file_outside_the_plan_byte_identical(self):
        before = self.digest(self.sentinel)
        self.add("A")
        self.add("B")
        self.kwf("move", "B", "--before", "A")
        self.kwf("land", "A", "--commit", "abcdef1", "--backfill")
        self.kwf("fail", "B", "--reason", "the delegate did not start")
        self.kwf("status")
        self.kwf("next")
        self.assertEqual(self.digest(self.sentinel), before)


class TableGovernsBehaviour(Base):
    """The table is the authority, so the code must agree with it -- not merely the page."""

    def prepare(self, state):
        if state == "queued":
            self.add("A")
        elif state == "landed":
            self.add("A")
            self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        elif state == "failed":
            self.add("A")
            self.kwf("fail", "A", "--reason", "the delegate did not start")
        else:
            raise AssertionError("no way to build the state %r yet" % state)

    def event_args(self, event):
        return {
            "land": ["land", "A", "--commit", "abc1234", "--backfill"],
            "fail": ["fail", "A", "--reason", "again"],
            "move": ["move", "A", "--to", "1"],
        }[event]

    def test_every_reachable_state_and_event_pair_behaves_as_the_table_says(self):
        sys.path.insert(0, ROOT)
        import kwf
        checked = 0
        for state in ("queued", "landed", "failed"):
            for event in ("land", "fail", "move"):
                expected = 0 if kwf.allowed(state, event) else 1
                with self.subTest(state=state, event=event):
                    self.tearDown()
                    self.setUp()
                    self.prepare(state)
                    code, _, err = self.kwf(*self.event_args(event))
                    self.assertEqual(code, expected,
                                     "%s/%s: expected %d, got %d: %s"
                                     % (state, event, expected, code, err.strip()))
                    checked += 1
        self.assertEqual(checked, 9)

    def test_landing_a_failed_slice_is_a_contract_edge_and_is_refused(self):
        self.add("A")
        self.kwf("fail", "A", "--reason", "the wrapper died")
        code, _, err = self.kwf("land", "A", "--commit", "abc1234")
        self.assertEqual(code, 1)
        self.assertIn("not permitted from 'failed'", err)

    def test_failing_a_landed_slice_is_refused_with_the_table_why_and_escape(self):
        self.add("A")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        code, _, err = self.kwf("fail", "A", "--reason", "late")
        self.assertEqual(code, 1)
        self.assertIn("refused from 'landed'", err)
        self.assertIn("a later failure is a new slice", err)

    def test_re_landing_with_a_corrected_commit_is_noted_as_a_correction(self):
        self.add("A")
        self.kwf("land", "A", "--commit", "1111111", "--backfill")
        self.kwf("land", "A", "--commit", "2222222", "--backfill")
        self.assertIn("commit corrected from 1111111", self.row("A")["note"])


class Backfill(Base):
    def test_landing_a_queued_slice_without_the_flag_is_refused(self):
        self.add("A")
        code, _, err = self.kwf("land", "A", "--commit", "abc1234")
        self.assertEqual(code, 1)
        self.assertIn("BACKFILL", err)
        self.assertIn("--backfill", err)
        self.assertEqual(self.row("A")["state"], "queued")

    def test_backfill_records_why_it_was_done(self):
        self.add("A")
        code, _, _ = self.kwf("land", "A", "--commit", "abc1234", "--backfill",
                              "--why", "recorded from the remote after the fact")
        self.assertEqual(code, 0)
        self.assertIn("backfill: recorded from the remote after the fact", self.row("A")["note"])

    def test_backfill_without_a_reason_still_says_it_was_one(self):
        self.add("A")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        self.assertEqual(self.row("A")["note"], "backfill")


class EventLogIsJSONL(Base):
    def log_lines(self):
        path = os.path.join(self.plan, "events.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as f:
            return [line for line in f.read().splitlines() if line.strip()]

    def test_add_appends_one_json_object(self):
        self.add("A")
        lines = self.log_lines()
        self.assertEqual(len(lines), 1)
        entry = json.loads(lines[0])
        self.assertEqual(entry["event"], "queue")
        self.assertEqual(entry["letter"], "A")
        self.assertEqual(entry["to"], "queued")
        self.assertTrue(entry["ts"])

    def test_every_verb_appends_its_own_line_in_order(self):
        self.add("A")
        self.kwf("move", "A", "--to", "1")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        events = [json.loads(line)["event"] for line in self.log_lines()]
        self.assertEqual(events, ["queue", "move", "land"])

    def test_a_landing_line_carries_the_commit_and_a_move_line_carries_the_position(self):
        self.add("A")
        self.kwf("move", "A", "--to", "1")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        entries = [json.loads(line) for line in self.log_lines()]
        self.assertEqual(entries[1]["note"], "position 1")
        self.assertEqual(entries[2]["commit"], "abc1234")
        self.assertEqual(entries[2]["from"], "queued")
        self.assertEqual(entries[2]["to"], "landed")

    def test_a_failure_line_keeps_the_reason(self):
        self.add("A")
        self.kwf("fail", "A", "--reason", "the wrapper died", "--log", "/tmp/w-A.log")
        entry = json.loads(self.log_lines()[-1])
        self.assertEqual(entry["event"], "fail")
        self.assertIn("the wrapper died", entry["note"])

    def test_a_refused_verb_writes_nothing(self):
        self.add("A")
        before = self.log_lines()
        code, _, _ = self.kwf("land", "A", "--commit", "abc1234")
        self.assertEqual(code, 1)
        self.assertEqual(self.log_lines(), before)

    def test_log_prints_every_event_and_filters_by_slice(self):
        self.add("A")
        self.add("B")
        code, out, _ = self.kwf("log")
        self.assertEqual(code, 0)
        self.assertIn("queue", out)
        code, out, _ = self.kwf("log", "B")
        self.assertEqual(code, 0)
        self.assertIn("B", out)
        self.assertNotIn(" A ", out)

    def test_log_json_is_one_object_per_line(self):
        self.add("A")
        self.kwf("fail", "A", "--reason", "x")
        code, out, _ = self.kwf("log", "--json")
        self.assertEqual(code, 0)
        entries = [json.loads(line) for line in out.splitlines() if line.strip()]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["event"], "queue")

    def test_log_with_nothing_recorded_says_so(self):
        code, out, _ = self.kwf("log")
        self.assertEqual(code, 0)
        self.assertIn("no events yet", out)

    def test_a_malformed_line_is_refused_with_its_number(self):
        self.add("A")
        with open(os.path.join(self.plan, "events.jsonl"), "a", encoding="utf-8") as f:
            f.write("this is not json\n")
        code, _, err = self.kwf("log")
        self.assertEqual(code, 2)
        self.assertIn("line 2", err)
        self.assertIn("not JSON", err)

    def test_the_log_is_append_only(self):
        self.add("A")
        first = self.log_lines()[0]
        self.add("B")
        lines = self.log_lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0], first)


class AsRunGraph(Base):
    def write_events(self, rows):
        path = os.path.join(self.plan, "events.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for row in rows:
                f.write(json.dumps(row, sort_keys=True) + "\n")
        return path

    def test_an_empty_log_says_so_rather_than_drawing_nothing(self):
        code, out, _ = self.kwf("graph", "--from-log")
        self.assertEqual(code, 0)
        self.assertIn("no events yet", out)

    def test_mermaid_shows_every_edge_with_its_count(self):
        self.add("A")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        code, out, _ = self.kwf("graph", "--from-log")
        self.assertEqual(code, 0)
        self.assertIn("flowchart LR", out)
        self.assertIn('start -->|"queue x1"| queued', out)
        self.assertIn('queued -->|"land x1"| landed', out)

    def test_counts_aggregate_across_slices(self):
        self.add("A")
        self.add("B")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        self.kwf("land", "B", "--commit", "def5678", "--backfill")
        code, out, _ = self.kwf("graph", "--from-log")
        self.assertIn('queued -->|"land x2"| landed', out)
        self.assertIn('start -->|"queue x2"| queued', out)

    def test_dot_is_available_and_names_the_counts(self):
        self.add("A")
        code, out, _ = self.kwf("graph", "--from-log", "--format", "dot")
        self.assertEqual(code, 0)
        self.assertIn("digraph kwf {", out)
        self.assertIn('"start" -> "queued" [label="queue x1"];', out)

    def test_table_lists_edges_and_per_state_visits(self):
        self.add("A")
        code, out, _ = self.kwf("graph", "--from-log", "--format", "table")
        self.assertEqual(code, 0)
        self.assertIn("(start)", out)
        self.assertIn("queue", out)
        self.assertIn("state", out)
        self.assertIn("running", out)

    def test_slice_filter_draws_only_that_slices_path(self):
        self.add("A")
        self.add("B")
        self.kwf("land", "A", "--commit", "abc1234", "--backfill")
        self.kwf("land", "B", "--commit", "def5678", "--backfill")
        code, out, _ = self.kwf("graph", "--from-log", "--slice", "A")
        self.assertEqual(code, 0)
        self.assertIn('start -->|"queue x1"| queued', out)
        self.assertIn('queued -->|"land x1"| landed', out)

    def test_dwell_comes_from_the_timestamps(self):
        self.write_events([
            {"ts": "2026-12-01 10:00:00", "event": "queue", "letter": "A",
             "from": "", "to": "queued", "note": "first"},
            {"ts": "2026-12-01 12:00:00", "event": "land", "letter": "A",
             "from": "queued", "to": "landed", "commit": "abc1234"},
        ])
        code, out, _ = self.kwf("graph", "--from-log", "--format", "table")
        self.assertEqual(code, 0)
        self.assertIn("2.0h", out)
        self.assertIn("2026-12-01 12:00:00", out)

    def test_a_malformed_timestamp_is_refused_by_line(self):
        path = self.write_events([
            {"ts": "2026-12-01 10:00:00", "event": "queue", "letter": "A",
             "from": "", "to": "queued"},
        ])
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": "yesterday", "event": "land", "letter": "A"}) + "\n")
        code, _, err = self.kwf("graph", "--from-log")
        self.assertEqual(code, 2)
        self.assertIn("line 2", err)
        self.assertIn("YYYY-MM-DD", err)

    def test_dot_without_the_log_is_refused_with_a_reason(self):
        code, _, err = self.kwf("graph", "--format", "dot")
        self.assertEqual(code, 2)
        self.assertIn("dot is for --from-log", err)

    def test_drawing_the_log_takes_no_lock_and_creates_nothing(self):
        self.add("A")
        lock = os.path.join(self.plan, ".kwf.lock")
        if os.path.exists(lock):
            os.remove(lock)
        before = sorted(os.listdir(self.plan))
        self.kwf("graph", "--from-log")
        self.assertEqual(sorted(os.listdir(self.plan)), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
