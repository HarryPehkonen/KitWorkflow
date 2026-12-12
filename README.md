# KitWorkflow

**The overseer of a slice-and-batch work process.** KitWorkflow knows what is queued, what is
running, what has a verdict, and what is allowed to land. It does not compile, test, or write
code -- it decides what may happen next, records what did happen, and refuses to let a step be
called done on anybody's say-so.

The chain is fixed, and each link has one job:

```
driver  ->  KitWorkflow  ->  KitCI  ->  Ninny
```

- **driver** -- an AI agent or the owner. Sets intent, and may override the choice of what runs next.
- **KitWorkflow** -- manages slices and batches, **decides what runs next**, and writes the record.
- **KitCI** -- executes slices, **one at a time**, and runs the gate. One line out.
- **Ninny** -- the tool that works on files: reads the tree, writes a brief, changes code.

The layers also differ by lifetime: Ninny answers for one *run*, KitCI for one *tree*, KitWorkflow
for one *batch*.

`gate.toml` says what **correct** means. `workflow.toml` says what **done** means.

## Status

**Slice one is written: the record core** -- `kwf.py`, standard library only, no install step. It
implements the ledger and the queue that PROTEKT already uses, with the same tab-separated schema
and the same `.slice` files, so it can sit beside a record that exists:

```
kwf.py status [--json]                  the ledger, the directories, and any disagreement
       next [--json]                    which slice is next, or nothing
       show ID [--json]                 one slice: state, note, brief, files
       add ID --brief FILE [--msg FILE] [--subject TEXT]
                                        queue a slice; refuses a missing brief or a reused id
       move ID --before ID | --after ID | --to N
                                        reorder QUEUED slices only; a started slice is refused
       run [ID]                         take the next slice end to end: claim, delegate, commit,
                                        gate, push, record. The harness commits; never the delegate
       land ID --commit HASH [--backfill] [--why TEXT]
                                        record a landing; a queued slice needs --backfill and a reason
       fail ID --reason TEXT [--log P]  record a failure; the .slice moves to failed/
       log [ID] [--json]                the event log: one JSON object per line, appended
       graph [--format mermaid|table|dot] [--diagram slice|batch|all]
                                        the two state machines, rendered from machine.toml
       graph --from-log [--slice ID] [--format mermaid|dot|table]
                                        what ACTUALLY happened: edges with counts, dwell per slot
```

Two graphs, two questions. Without `--from-log` you get the **design**: what is legal. With it you
get the **record**: how many times each edge was taken and how long each state held -- the picture
that shows work piling up on one edge, or a state nothing ever reaches.

`docs/STATE.md` carries the rendered diagrams; `machine.toml` is the source and marks every edge
**implemented** or **contract**, so the page shows what is built and what is only agreed. The table
also **decides legality**: an event it does not permit from a state is refused, with the table's own
reason and escape, rather than with a second opinion written in the code.

Every verb that changes something appends exactly one line to `events.jsonl` -- the event, the
slice, the state it came from and the state it reached, and why. The ledger says where a slice is;
the log says how it got there. Both are readable by a program and by a person.

Exit codes are fixed: `0` ok, `1` refused or failed, `2` usage or configuration, `3` a guard
stopped it. Every write is read back before it is believed.

`REQUIREMENTS.md` remains the authority for what this will be. `docs/MUTATIONS.md` records the
deliberate breaks the suite has been made to notice.

## Try it

```
S=$(mktemp -d); mkdir -p "$S/briefs"; printf 'do the thing\n' > "$S/briefs/A.txt"
./kwf.py --plan "$S" add A --brief briefs/A.txt --subject "the thing"
./kwf.py --plan "$S" next
./kwf.py --plan "$S" land A --commit deadbeef
./kwf.py --plan "$S" status
```

Nothing outside `$S` is touched. `status` reports any place where the ledger and the directories
disagree, and changes nothing.

Say what `kwf` may run in `workflow.toml`:

```toml
[run]
repo = "../repo"          # the working tree (required)
branch = "dev"            # where a landed commit is pushed
delegate = "stub-agent"   # the coding agent, run with KWF_SLICE/KWF_BRIEF/KWF_REPO set
gate = "quick"            # which gate profile this stage demands
push = true
timeout = 900             # seconds per command, 0 for none

[gate.quick]
cmd = "spellcheck && linkcheck"

[gate.heavy]
cmd = "render && a11y && publish-dry-run"
```

A gate is a named profile: the cheap one runs per slice, the heavy one belongs to the batch stage
(not yet built). The commands are the project's; the names are what the machine's edges refer to.

## Three projects, no code change

`tests/test_projects.py` runs the same executor against three made-up projects that share nothing
with PROTEKT -- a static recipe site (`draft` -> `published`), a small data pipeline (`staging` ->
`prod`, gated by a JSON check in the repo), and a policy document set (`edits` -> `issued`). Each
lands, and each fails the same seven ways: red gate, failing delegate, idle delegate, hanging
delegate, dirty tree, missing remote, and a heavy profile that must never run at the slice stage.

The only difference between those scenes is their `workflow.toml` and their commands.

## Walkthrough

`./tests/walkthrough.sh` builds a throwaway scene -- real git, a real bare remote, a stub agent and
a stub gate -- runs one slice end to end, and throws it away. `KWF_KEEP=1` keeps the scene and prints
where it is. The test asserts the landing landed, a refused gate did not move the remote, a dirty
tree was refused before anything was claimed, and nothing outside the scene changed.

## Why it is separate from KitCI

The gate engine's best property is that it holds nothing: one binary, a repo's policy file, stages
run, one verdict line, and exit `2` when nothing ran. Workflow needs the opposite -- leases, an
ordered queue, a process table, git history, a record that outlives the run. Folding the two
together gives the gate a memory, and then the gate becomes the arbiter of what is allowed to run.

So KitWorkflow **calls** KitCI rather than absorbing it, and what it asks of KitCI is an execution
verb -- one slice at a time -- and a machine-readable run record bound to a commit hash.

## Agent-first

KitWorkflow's only operator is an AI agent (Hermes Agent, or any equivalent). That is a
requirement, not a convenience: non-interactive verbs, machine-readable output, distinct exit
codes, a self-describing interface, and errors that name the guard that refused and the documented
way through it.

Python, standard library only -- like Ninny -- so that a bare clone runs it with no install step.

## Licence

Unlicense. See [LICENSE](LICENSE).
