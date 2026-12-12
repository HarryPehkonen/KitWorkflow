# Mutations -- what the suite has been made to notice

A passing suite is not evidence that a test can fail. Each row below is a deliberate break of one
rule, the tests expected to go red before the break was made, and the tests that actually did.

Method, for every row: a byte copy of `kwf.py` was taken **after** the change under test (the good
version), the mutation was applied to the working file, the suite was run, the file was restored from
that copy, and the two digests were compared. Restoring from a copy taken *before* the change would
silently undo the fix, which is why the copy is taken after.

| # | Mutation | Expected red | Actual red |
|---|----------|--------------|------------|
| M1 | `move` accepts a slice whose state is `landed` (the state guard replaced by `if False`) | `test_move_refuses_a_started_slice_by_its_state` | same, 1 failure, exit 1 |
| M2 | `add` accepts an id already in the record (duplicate check replaced by `if False`) | `test_add_refuses_an_id_already_in_the_record` | same, 1 failure, exit 1 |
| M3 | `status` stops reporting a queued row with no `.slice` file | `test_status_reports_a_queued_row_with_no_file` | same, 1 failure, exit 1 |

Three mutations, three catches, no collateral red; the suite passed again after each restore.

## M4 to M6: the state machine table

| # | Mutation | Result |
|---|----------|--------|
| M4 | a transition added whose `to` state does not exist | **10 red**: the table, the renderer, the reachability checks and the page comparison all refuse it |
| M5 | `I-5` removed from the only edge that guards it | 1 red: `test_every_invariant_in_the_requirements_is_claimed_by_an_edge_or_a_view` -- an invariant with no mechanism is caught |
| M6 | `docs/STATE.md` hand-edited (`S1 queue [implemented]` -> `[done]`) | 1 red: `test_docs_state_md_carries_exactly_the_current_render` -- the page cannot drift from the table |
| M7 | `land` stops asking the table (`require_legal` removed from the verb) | 3 red: the nine-pair behaviour check and the contract-edge refusal |
| M8 | an implemented row (`queued --fail--> failed`) demoted to `contract` | 9 red: every fail-path test, the behaviour check, and the page -- the code and the table cannot disagree quietly |
| M9 | the `--backfill` guard removed from `land` | 2 red: the refusal test, and the test that a refused verb writes no log line |
| M10 | the event record dropped from `fail`/`land` | 2 red: the failure line's reason, and the JSONL read-back |
| M11 | `--slice` filter ignored by `graph --from-log` | 1 red: the filter test |
| M12 | dwell no longer measured from the timestamps | 1 red: the dwell test |
| M12b | `move` and `status` kept their I-4 guard but the transitions file lost the row | (covered by the invariant sweep) |
| M13 | the executor accepts a slice whose code never changed | 1 red: `test_every_state_can_reach_a_terminal_state` is unaffected; the executor test fails |
| M14 | the push result is assumed instead of read back | 1 red: the landing is recorded although the remote never moved |
| M15 | a timeout reported as a plain delegate failure | 3 red: the timeout scenario in each project |
| M16 | the gate profile name run as if it were the command | 6 red: every landing scenario, because no gate could answer |

M4's breadth is the point worth keeping: a table that is the source of both the picture and (later)
the transitions fails loudly in every direction, rather than rendering a diagram nobody checks.


## Negative controls for the gate itself

A gate that has never failed proves nothing about the gate. Run in a copy of the tree, never in the
repository:

| Control | Result |
|---------|--------|
| one test appended that asserts `1 == 2` | `GATE FAILED -- 2 passed, 1 failed (tests), 0 skipped`, exit 1 |
| the test file removed so discovery finds nothing | `scripts/run-tests.sh` exits **2** and says `NOTHING RAN` |

The second is the one worth keeping: `python3 -m unittest` on an empty tree prints `Ran 0 tests` and
exits 0, which is the same green as a passing suite. The script refuses that green.

## What is not covered yet

- The lock and the atomic write have no concurrency test: two writers at once are reasoned about,
  not demonstrated.
- No test kills the process mid-write to prove the ledger is never left half-written.
- The `next` verb assumes one workspace. Nothing yet exercises two clones sharing one record.
