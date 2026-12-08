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

**Requirements stage. No code yet.** The contract is in [REQUIREMENTS.md](REQUIREMENTS.md), which
is the authority for what this will be. Anything not written there is not decided.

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
