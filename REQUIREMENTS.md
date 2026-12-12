# KitWorkflow -- requirements

Status: **draft, requirements only, no implementation.**
Origin: Harri Pehkonen's messages of 2026-12-07, plus derived requirements marked as such.
This document is the authority. Where it is silent, the answer is "not decided", not a default
invented by an implementer.

## 0. The model, in ten lines

The whole design, before any detail below. If a requirement below cannot be traced to one of these
lines, it is either an elaboration or it does not belong.

1. A **request** is accepted by the owner and enters a **queue**, in order.
2. The queue yields **one slice at a time**. A slice is a brief plus the work that satisfies it.
3. A slice **runs**: a delegate changes the tree, the **harness commits** it, a gate checks that commit.
4. A **gate** is a named set of checks with a weight: cheap gates per slice, expensive ones per batch.
5. A **verdict** is (gate, result, class) attached to a commit hash. No verdict for this hash, no landing.
6. A **batch** is the slices closed together; closing it starts the heavy gate on the batch's tip.
7. **Landing** is: push that proven hash to the integration line, read it back, compare.
8. Everything that happened is appended to the **event log**; the **ledger** holds only where each
   slice is now.
9. **Configuration** names the paths, the branches, the gate commands and which model does which
   task. No project's words are in the code.
10. One file, a handful of verbs, one record, one log.

PROTEKT is a configuration of this. So is any other project, including one with no compiler at all.

## 1. Purpose

A work process exists in which a codebase is improved through **rounds**, each round carried by a
**batch**, each batch made of **slices**. Slices and batches are verified by a gate. That process
is currently overseen by hand: a runbook, a directory of briefs, a queue of small files, a
hand-maintained JSON list, and a dashboard page. KitWorkflow is that overseer as a program.

KitWorkflow **does not** compile code, run gate stages, write briefs, or judge whether a diff is
good. It owns *process*: what exists, what is next, what is in flight, what evidence supports each
claim, and what is therefore permitted.

The chain it sits in is **driver -> KitWorkflow -> KitCI -> Ninny**: the driver sets intent and may
override, KitWorkflow decides what runs next, KitCI executes one slice at a time and runs the gate,
and Ninny is the tool that touches files.

## 2. Vocabulary (normative)

- **slice** -- one unit of work: one brief, one delegate run, one commit. Identified by a stable id
  (a letter or short tag), never by a position in a list.
- **batch** -- an ordered set of slices carried by one plan, one gate run and one push.
- **brief** -- the written instruction for one slice, a file outside the code repository.
- **gate** -- the full verification tier, run by **KitCI** against an exact commit.
- **work branch** -- `dev`. Slices are committed here and a batch accumulates here. Any number of
  slices may sit on `dev` ahead of the integration branch; that is normal, not drift.
- **integration branch** -- `main`. It receives only gated commits, and only ever by
  fast-forward. The two branches exist to lower the number of expensive sanitizer runs, not to
  isolate releases or to allow parallel work.
- **staging** -- not a branch in this model. It is a transport ref, used only when the gate runs on
  a different clone; a landing never goes through it.
- **landing** -- the act of pushing a gated commit to `main`, confirmed by comparing the pushed
  hash against the remote's.
- **round** -- one round of feedback from the owner; usually one batch.
- **open / closed batch** -- a batch is **open** until its gate **starts**, and **closed** the
  moment it does. Slices may be added freely while open. Anything landing after the gate starts is
  the *next* batch.
- **task** -- a kind of work a model performs: brief-writing, implementation, review, diagnosis,
  repair, documentation.

## 3. Scope

### In scope

- The slice and batch state machine, and the record of what happened.
- Choosing the next slice, with a driver override.
- Asking KitCI to execute a slice, and asking it to gate a commit.
- The ordered queue of coming-up slices, including reordering.
- Binding each AI task to a model, and recording which model actually ran.
- Invoking the gate (KitCI), collecting its verdict, and binding that verdict to a commit.
- Deciding whether a batch may land, and recording the landing.
- A read-only view of the whole process: done, coming up, in flight, blocked, active branch.

### Out of scope

- Running stages, defining tiers, or parsing gate policy -- that is KitCI.
- Writing code, or driving a coding agent -- that is Ninny or an agent CLI.
- Judging the quality of a diff.
- Hosted CI, a web application, user accounts, multi-user access.
- Replacing git. The commit is the unit of code truth; KitWorkflow records, it does not rewrite.

## 4. Functional requirements

### FR-1 Slice and brief registry

1. KitWorkflow maintains the set of slices, each with: stable id, one-line subject, the brief file,
   its state, its commit, its gate verdict, and the model that was assigned and the model that ran.
2. Briefs for coming-up work and briefs for completed work are held in separate directories
   outside the code repository, following the existing convention.
3. A slice is never identified by its position in a list, and no operation may depend on reading a
   list by index. Reordering or inserting must be unable to shift another slice's identity.
4. **Every directory is its own setting** -- briefs, queue, claimed, done, failed. Each may be an
   absolute path or relative to the repository root, and each may lie inside or outside the tree.
   The defaults match the existing layout, so a project that keeps it gets an almost empty config.
5. When a directory lies **inside** the working tree, writing to it is a write during a gate that
   may require a quiet tree. The tool must either have that directory ignored by the clean-tree
   check or refuse to write while a gate runs -- and it must say which arrangement is in force.

### FR-2 Batch membership and lifecycle

1. A batch is an ordered set of slices with a stated plan and a stated reason for the order.
2. A batch is **open** until its gate starts and **closed** the moment it does. The tool must
   report membership and the batch tip commit, and must be able to answer "is the current batch
   open or closed" without ambiguity.
3. A slice that arrives mid-batch joins the **next** batch. Folding it into the current batch is an
   explicit act (a named command), never a silent edit, and the record must say it happened.
4. When a round becomes several landings, the landing boundaries are recorded and reported, so a
   reader can tell which push carries which slices.
5. **A batch may carry a close condition the driver supplied** -- a time, a set of slices, or "when
   the queue is empty". Arming the condition is the driver's act; honouring it is the tool's, and
   the moment it fired is recorded with the batch. With no condition armed, only the driver closes a
   batch. This is how "the long gate at the end of the day, so `main` has the day's code" is
   expressed without a scheduler the tool invented.

### FR-3 Reordering coming-up slices

1. Slices whose state is *queued / not yet started* may be **reordered**.
2. Reordering is by stable slice id, to a stated position or relative to another slice
   (`move <id> --before <id>`, `move <id> --to <n>`, `move <id> --after <id>`).
3. **A started slice cannot be reordered.** The tool refuses, naming the slice's current state and
   the way to proceed instead.
4. The queue write is **atomic** (single write, temp file plus rename) so that a reader or a runner
   never observes a partial order.
5. Every reorder is recorded as an event with the new order and the reason supplied by the
   operator, so a later session can explain an order it did not choose.
6. Reordering must never cause a slice to be **skipped** or **run twice**. A slice already claimed,
   running, or landed cannot be returned to the coming-up list by a reorder.

### FR-4 Model assignment per task

1. A model is bound to a **task kind**, not to the tool as a whole. Brief-writing may name a
   different model from implementation, review, or diagnosis.
2. A single slice may override the task default, and the record keeps both the resolved model and
   the reason for the override.
3. Model names are configuration data, not constants in the code. The configured set is validated
   when loaded, and an unknown model is refused before any work is dispatched.
4. The record always states which model **actually ran**, distinguishing it from the model that was
   requested. A request is not evidence of a run.
5. Escalation is a recorded decision: a retried slice may be assigned a stronger model, and the
   record must show the attempt number and what evidence justified the escalation.
6. Cost shape is part of the record: a task bound to a flat-rate model and a task bound to a
   token-metered model are not interchangeable, and the record must state which it was.
7. A binding names three things: the backend (the harness or provider), the model, and the billing
   mode (flat rate or metered). The same model reached through two backends is two bindings.
8. **Role policy is enforceable.** Configuration may restrict a backend to one task kind -- the
   owner's ruling is that Anthropic models write briefs and nothing else. A configuration that
   violates the rule is refused at load, and a dispatch naming a forbidden pairing is refused before
   it starts. The policy is data, so changing it is a visible edit, not a code change.
9. **A brief is passed as a file, never paraphrased.** Dispatch takes the brief's path. No
   component rewrites, condenses or re-summarises a brief on its way to a delegate, so a weaker
   model in the orchestrator cannot degrade the instruction it is carrying.
10. **The judgement the process depends on is enforced by the tool, not by the model.** A cheap
    conversational model is safe only where the invariants hold the judgement: verdicts bound to a
    hash, state read back from the record, and a brief checked mechanically before it is used. Any
    capability bought with a stronger model is named in the record as such.
11. A brief is checked mechanically before dispatch: a must-list of required strings, ASCII-only
    bytes, the sentinel as the final line, and a size comparison against a known-good neighbour. The
    check is a refusal, not a warning.
12. **The tier is set by a declaration and a table, never by taste.** Every slice carries a
    difficulty tag from a closed vocabulary, given when the slice is created -- `design` (a choice
    among options that constrain each other), `diagnose` (the cause is not yet known), `mechanical`
    (tests, docs, wiring, look changes) -- and `workflow.toml` maps tag to binding. A model is never
    asked whether its own task is hard: it has no cost model and will answer yes.
13. The tag may be corrected while the brief is being written, when the tree shows the slice is
    harder than declared. A correction is recorded as an amendment with its evidence, not applied
    silently.
14. **A metered backend carries a stated budget as a threshold, not a stop.** Reaching it records the
    spend and raises an alert, and the work runs to completion -- a slice is never left half-done and
    a batch is never abandoned because a number was reached. The overage is put to the driver at the
    next turn boundary, before any further dispatch. Nothing stops unannounced, and nothing
    continues silently.
15. **KitWorkflow holds no coding harness.** It resolves a binding and calls KitCI, which runs the
    slice through Ninny; the adapter's identity and version are recorded. Its own model use is
    limited to its process duties (FR-10.6), and the tool writes the record -- a model's output is
    recorded as a proposal, never written into the record directly.
16. The brief-writing task has a fixed capability contract: read the repository, search it, and
    write one file to a given path. Any adapter claiming that task kind must be able to do all
    three, and the run record must show which of them it actually used.
17. **Brief-writing runs as a recorded Ninny run** (owner's ruling). The brief task's adapter is
    Ninny, so authoring a brief leaves a run record, a transcript, and evidence of which repository
    reads it actually performed. Another adapter may replace it only by producing an equivalent
    record -- observability is the requirement, not Ninny itself.

### FR-5 Gate invocation and verdict binding

1. KitWorkflow invokes KitCI with an explicit tier and an explicit commit, and stores the verdict.
2. **Every verdict is bound to an exact commit hash, a tier, and a timestamp.** A verdict for
   another commit is never evidence for this one. Fading artefacts -- a log file at a reused path,
   a summary line without a hash -- must not be usable as a verdict.
3. A slice may not be marked done without a verdict record for its commit.
4. A batch may not land without a green verdict record for the batch's **tip** hash.
5. KitWorkflow never rebases and never amends a commit after its gate ran. A gate is a statement
   about one hash.
6. KitWorkflow requires the corresponding KitCI capability: a machine-readable run record carrying
   the commit, the tier, per-stage results, durations and machine load. Reading verdicts out of
   human-readable logs is prohibited by design.
7. **A re-run on an unchanged commit is refused unless the previous verdict's class justifies it.**
   Same commit, same tree, and a verdict classed `ours`: fix the cause first. A verdict classed
   `instrument` or `environment` may be re-run, because re-running a measurement is not the same as
   re-running a failure. This is the mechanical form of "never re-run an unchanged tree and hope".

### FR-6 Failure handling and the blocked state

1. A slice can fail and a batch can fail. A failure blocks progress until it is fixed; the tool
   must make "blocked, and on what" a first-class answer.
2. Two vocabularies are kept apart, or a green light is read as a success it never was. The **gate**
   returns a verdict of its own -- green, red, or *nothing ran* (KitCI's exit 2). A **run** returns
   one of four outcomes, and the two are never interchanged:

   - **FAIL** -- the work is wrong. Fix the work.
   - **DEFER** -- a guard correctly refused to start (a delegate is already alive, a tree is dirty).
     This is not a failure and must not stop a healthy batch.
   - **TIMEOUT** -- a partial run; the harness may nevertheless have committed. The tree must be
     examined before the run is called lost.
   - **GATE FAIL** -- a landing was refused; the fix is a new commit on the unpushed chain, then a
     full re-run of the gate.

3. Every guard has its escape hatch recorded beside it, in the tool's own documentation: the one
   legitimate case that looks identical to the failure mode, and the exact command that gets
   through. A guard that cannot recognise the legitimate case deadlocks the pipeline it protects.
4. A repair is verified **where it was found** (the failing stage alone) before the whole gate is
   re-run. "Loop until the gate passes" means fix and re-run, never re-run an unchanged tree.

### FR-7 Status and the dashboard

1. One command answers: what is done, what is coming up, in what order, what is in flight, what is
   blocked and why, where `dev`'s tip is, how far `main` is behind it, which of those commits carry a
   verdict, and whether the current batch is open or closed.
2. The dashboard is a **projection** of the record, never a second source of truth. Nothing may be
   marked done in the dashboard that the record does not say is done.
3. Existing external views (a notes page, a static HTML page) are derived outputs. They are
   regenerated, not edited.
4. Status output is available in a machine-readable form with stable field names, and in a form a
   human reads.

### FR-8 Landing and the landing record

1. Landing is one push **of the gated commit**, named by hash: `git push origin <gated-hash>:main`.
   The push never names a branch, because `dev` may have moved since the gate froze its tip, and a
   ref-named push would carry the ungated commits with it.
2. `main` only ever fast-forwards. If the forward is not fast, the gate is re-run against the new
   base; a merge commit is never created to make a landing fit.
3. The landing record states: the gated hash, `main`'s previous tip, `main`'s new tip as read back
   from the remote, the batch, the tier, the verdict, and the time. A landing is announced only
   when the read-back equals the pushed hash.
4. The sanitizers belong to the landing tier. That deferral is deliberate: running them per slice is
   the cost the branch split exists to avoid. Its known price is attribution -- a defect they catch
   at the landing has the whole batch beneath it -- and the repair is a new commit on `dev`, the
   failing stage re-run alone, then the full gate again.
5. **A branch is a place, named either literally or from a template** -- `work = "dev"`, or
   `work = "feature/{slug}"` for a project that names a branch after its feature. There are no
   patterns: a literal, or a template with `{id}` and `{slug}`. The name is resolved once, when the
   slice is created, and frozen into the record, so a later change of convention never
   re-interprets an old slice or moves a branch that already exists.
6. Two shapes are supported, and they are not the same workflow:
   - **shared work branch** (PROTEKT): slices accumulate on `dev`, one gate, one landing;
   - **per-slice branch** (feature-named projects): each slice lands separately, so a batch's
     landing is as many merges as it has slices, and the batch-wide verdict covers one branch at a
     time. Version one supports the first; the fields that describe the second are already in the
     record, so adding it is not a redesign.
7. **The convention is stated twice, on purpose, in two languages.** The project's `AGENTS.md` says
   it in prose -- the form a human or an agent reads -- and `workflow.toml` carries the same rule in
   the machine form. The tool never parses the prose; it prints its own resolved policy, so a
   mismatch between the two is visible rather than silent.
8. **The branch shape is chosen by the driver's agent**, not assumed by the tool. The agent reads the
   project's convention and writes the shape into the config; the tool validates it and prints it.
   Config the tool cannot honour is refused, never approximated. A batch's gate can then be aimed at
   a time, so that "the long gate in the evening, latest code in `main` each day" is a decision the
   driver made rather than a schedule the tool invented.

### FR-9 Recovering from a dead run

1. A claim held by a dead runner expires by lease and returns to the queue, and a human or agent can
   release a claim by hand.
2. Unpushed commits left by a dead runner are treated as work to **finish** (gate, then push), not
   as work to wait for.
3. Liveness is decided from artefacts -- a growing log, a moving HEAD -- never from a process-name
   pattern, which matches its own command line.

### FR-10 The execution chain, and who chooses

1. The chain is fixed: **driver -> KitWorkflow -> KitCI -> Ninny.**
   - The **driver** is an AI agent or the owner. It sets intent and may override.
   - **KitWorkflow** manages slices and batches, decides what runs next, and writes the record.
   - **KitCI** executes slices, one at a time, and runs the gate.
   - **Ninny** is the tool that works on files: reading the tree, writing a brief, changing code.
2. KitWorkflow does not edit files and does not run a delegate itself. It asks KitCI to execute a
   slice, and KitCI runs Ninny for it.
3. **KitCI executes one slice at a time.** That serialisation is the one-writer guarantee; a second
   execution request is refused, not queued inside KitCI.
4. **KitWorkflow chooses the next slice.** The choice is recorded with its inputs -- queue position,
   slice state, difficulty tag, blocking conditions, the last verdicts -- so that a later reader can
   see why this slice ran next and not another.
5. **The driver may override the choice.** An override is a named verb, is recorded with its reason,
   and outranks the scheduler until that slice finishes or is cancelled. The scheduler resumes after
   it, and the record shows both the override and the resumed choice.
6. **KitWorkflow may use a model API for its own process** -- tagging a slice, drafting the reason
   for an order, summarising status -- under the same binding rules as any other task (FR-4): named
   backend, named model, stated budget. Such a use may propose and explain; it may not write to the
   record, and it may not change a landing decision.
7. KitCI carries two kinds of pipeline, and never confuses them: **slicing**, which writes the
   working tree and may commit, and **gating**, which reads a commit and requires the tree to be
   quiet. A gate run refuses a stage that dirties the tree.
8. **KitWorkflow gates; it does not judge.** Every decision it makes is a predicate over recorded
   facts -- a verdict exists for this hash, the tree is clean, the budget threshold was reached, the queue is
   non-empty. A predicate is repeatable and can be shown to a reader. Quality is never decided by
   the tool: a diff's goodness is the gate's or the driver's, and an opinion from a model is
   recorded as a proposal (FR-10.6), never as a decision.

### FR-11 Compatibility with the process that already exists

PROTEKT's process is not hypothetical: it has a populated ledger, a dev runner, and two test suites.
KitWorkflow is compatible with it, not a replacement that renames everything. What was measured on
2026-12-08 and what follows from it:

1. **The ledger is adopted as the record, schema and all**: tab separated, one row per slice --
   `letter subject state commit gate note updated` -- with state in `queued`, `landed`, `failed`,
   `gate`. A landed row moves to the end; a duplicate row is dropped rather than kept; a field can
   never contain a tab or a newline; one writer holds a lock; every write is a temporary file and a
   rename.
2. **Order carries meaning.** Landed rows sit in landing order, and a batch's gate row sits after the
   slices it proves. That is what makes "in main" and "in dev, not yet gated" computable rather than
   remembered.
3. **A `.slice` file stays the queue unit**: `NNN-LETTER.slice`, holding `letter=`, `brief=`, `msg=`.
   The prefix orders the queue and reordering renames it; the id lives inside the file and is never
   inferred from the filename or from a position.
4. **The four attributions stay distinct**, because the runner already implements them and its tests
   pin them: the delegate's own exit line, the wrapper's exit status, a timeout, and a DEFER. A
   wrapper that failed after a delegate finished successfully is not a delegate failure.
5. **Every write is verified by reading it back.** A slice is pushed only when `ls-remote` returns
   exactly the commit that was pushed; a generated dashboard is written, read back, and compared byte
   for byte, and a mismatch is a failure rather than a warning.
6. **The dashboard is generated and states what a tick means.** A landed slice is on `dev`; a gate
   row means the batch reached `main`. Two levels, so a merged feature cannot be read as a proven
   one.
7. **No directory may be a second record.** The existing layout keeps slices in `queue/`,
   `claimed/`, `queue-held/`, `done/` and `failed/`, and `claimed/` and `queue-held/` have no state
   in the ledger -- which is why its status verb already prints `DISAGREE` lines. Every directory
   either corresponds to a state or is derived from the record.
8. **Verdict granularity is corrected against reality.** A slice is proven by its fast-tier run; a
   batch is proven by the long gate. So a slice needs a fast-tier verdict bound to its commit, and a
   batch needs the long-gate verdict bound to its tip. The stricter reading -- a long gate per slice
   -- would reject every slice already on `dev` today.
9. **A second description of the process drifts.** The runbook describes a worker, a staging branch
   and a runner on another box, while the current runner pushes `dev` directly and gates in-house;
   the document predates the script by nine days and nobody noticed. KitWorkflow must print its own
   effective configuration, so a stale description can be caught by comparing rather than by
   remembering.

### FR-12 A gate verdict carries a classification, not a boolean

1. A verdict records a class from a closed vocabulary: **ours** (the code), **instrument** (a
   sanitiser, a checker, a build configuration), **environment** (machine, checkout, toolchain), and
   **unknown**.
2. The class is a claim with its evidence attached: "tests failed under tsan with no race reported"
   is a class and a sentence, not a flag.
3. A mixed or unreadable cause is recorded as **ours**. The default must blame the code, because the
   other direction is how a real defect gets dismissed as the instrument's fault.
4. The record answers two different questions, and they must be separable: has this project ever
   failed because of its own code, and has it ever failed at all. A green run over a suite that
   skipped its slow tests is a third fact again, and it belongs in the note.
5. A class is never inferred from a pass/fail column. "Gate failed" with no class is a record that
   teaches nothing to the person reading it a week later.

### FR-13 The transition table decides legality

1. **The table is the workflow, and the code walks it.** `machine.toml` decides whether an event is
   legal from a state; the code supplies the effect through a handler named after the event. A new
   transition is a row plus a handler, never another `if`.
2. The code carries no second opinion. Every pair the code accepts exists in the table as an
   **implemented** row, and every implemented row is reachable through the code -- a test walks both
   directions, because a page that matches the table proves nothing about the program.
3. An event that is legal in the table but not built is refused as clearly as a forbidden one, and
   says plainly that it is a contract edge and not yet real.
4. A refusal names the state, the table's own reason, and the escape.
5. Deleting a row removes the capability. That is the property no amount of documentation has.
6. **A guard is a list of named predicates, never an expression.** The table names which predicates
   gate an edge (`armed_condition`, `nothing_running`, `main_behind`, `gate_not_failed_on_head`);
   the code implements each name; configuration supplies only the numbers a predicate needs
   (`main-older-than: 6h`, `unproven-slices: 4`) and whether the condition is armed. No regex, no
   scripting, no expression language: the set of ways an edge can fire has to be enumerable, or no
   test can say which condition fired.

### FR-14 "Is anything due" is a question, not a scheduler

1. KitWorkflow decides nothing on a timer. The timer belongs to whatever host runs the driver; the
   rule -- given the record, is anything due, and why -- belongs here. This is the same split as
   FR-2.5: honouring an armed condition is the tool's job, inventing a schedule is not.
2. There is one read verb, `due`, answering either one line of reason or "nothing due", with a JSON
   mode. Every agent system can run a command and read stdout, which is the whole adapter strategy:
   an adapter for one particular host would work with one host.
3. **`due` is not a new decision mechanism.** Under FR-13 the predicates are the guards on an edge,
   so `due` reports the first legal edge whose guard is satisfied -- for PROTEKT, the guard on B2
   (`collecting --close--> gating`) -- and names the predicates that made it true. It adds no rule of
   its own.
4. **"Nothing due" must be provable**, not merely the absence of a match: a test constructs a record
   where each predicate is individually false and requires that answer, and a sabotage test makes it
   true again. A verb that can always say "nothing" and never be caught is worse than no verb.
5. The facts the predicates need must exist in the record before the verb does: what a batch is and
   whether it closed, a verdict bound to a commit, when the integration branch last moved, and the
   verdict's class. Until those are recorded, `due` cannot be honest, and it is not built.

## 5. Non-functional requirements

### NFR-1 Agent-first interface

KitWorkflow's operator is an AI agent. Therefore:

1. **Non-interactive only.** No prompts, no TTY reads, no pagers, no editors. Every input is a
   command-line argument or a configuration file.
2. **Machine-readable output** for every read verb: one JSON document, newline-terminated, stable
   field names, no decoration mixed into stdout.
3. **Distinct exit codes** with fixed meanings: `0` success, `1` operation refused or failed, `2`
   usage or configuration invalid, `3` nothing was done because a guard stopped it. A guard stop is
   never reported as a success.
4. **Self-describing.** A capabilities verb lists every verb, its arguments, its exit codes, the
   states it accepts and the states it produces -- so an agent can discover the interface without
   reading the source. `--help` is generated from that same description and cannot drift from it.
5. **Errors name the guard and the way through**: which rule refused, what state the object is in,
   and the documented command that resolves it.
6. **Idempotent verbs** where the operation permits it, so a retried command is safe.
7. **Read-back over trust.** Any claim the tool makes must be checkable by a separate read verb
   against the record or against git.
8. **Discoverable at the repository root**: an `AGENTS.md` pointing to this document and to the
   agent-oriented usage guide, so an arriving agent finds the contract in one hop.
9. **Learnable**: a short, example-led `docs/FOR-AGENTS.md` -- install, arm, run one slice, read a
   verdict -- written as a procedure an agent can follow without prior knowledge of the tool.

### NFR-2 Implementation shape

1. Python, standard library only, no install step: a bare clone runs it, as Ninny does.
2. The tool's own tests live inside the repository and run under that repository's gate.
3. State is files on disk. An atomic claim is a `rename(2)`; a stalled claim is a file that a human
   can see and move back. A database is not used until there is a measured reason (several
   machines, several workers, or a history worth querying).
4. One writer at a time is enforced by the claim, not by convention.
5. History and records must not be stored inside a working tree that any gate cleans.

### NFR-3 Portability and generality

1. KitWorkflow is repository-agnostic. A project supplies its own `workflow.toml`, beside its
   `gate.toml`, naming its directories, its task-to-model map and its batch rules.
2. PROTEKT is the first consumer, not a special case. No PROTEKT path, name or branch may be
   hard-coded in the tool.
3. Nothing in the tool may assume a particular coding agent, a particular harness, or a particular
   vendor's model names.
4. **Configuration holds closed vocabulary, literals and templates -- never patterns.** A rule that
   would need a regular expression is the wrong shape: either the tool should support the concept
   directly (a field, an enum, a `{slug}` template), or the agent should apply the convention and
   hand the tool a literal. A pattern in config is a rule with two possible readings and no error
   when it silently stops matching.

### NFR-4 Tests, failure cases, and sabotage

The tool decides whether work may land, so a test that merely exercises the happy path proves
nothing about it. Every rule below applies to every verb and every guard.

1. **Three tests per verb, at minimum**: the success path, the refusal path, and the repeat (running
   it twice must not corrupt the record or double-count).
2. **Every guard gets two tests**: one that it refuses the case it was built for, and one that its
   documented escape actually gets through. A guard whose escape has never been run is a guard that
   will deadlock the pipeline.
3. **Failure cases are named scenarios, not afterthoughts.** At minimum: a dirty tree; a live
   delegate; a delegate that timed out; a wrapper that failed after the delegate finished; a push the
   remote did not accept; an unreadable or malformed ledger; a missing brief; a landing recorded
   twice; a dashboard that reads back differently from what was written.
4. **Tests never touch the real record.** Each test builds a scratch plan, a fake remote, a fake
   delegate and a stub dashboard target, and one test asserts the real record's hash is unchanged
   after the whole suite has run.
5. The suite counts assertions, exits non-zero on any failure, and runs as a stage of this
   repository's own gate. It must run in seconds, so that it runs on every slice rather than being
   saved for a landing.
6. **Sabotage is a required step, per invariant.** For each invariant, mutate the tool in a way that
   should break it -- drop the remote-hash comparison; accept a verdict recorded against a different
   hash; allow a started slice to be reordered; skip the brief's byte check -- declare the expected
   red set BEFORE mutating, run the suite, and record which tests went red.
7. Restore from a byte copy taken **after** the change under test, compare the hash before and after,
   and make the tool re-read the file it runs so that no cached copy hides the mutation.
8. **A test that stays green under sabotage is not evidence.** It is either fixed or deleted, and the
   mutation, its expected red set and its actual red set are recorded in a mutation list kept beside
   the tests, so the next reader can see which rules have been tried in earnest.
9. **A wall-clock assertion is not a correctness test.** Keep the assertion that proves the answer --
   a checksum, an equality, a count -- and print the elapsed time as information for a human. Two
   correct builds of the same source disagree on time by a factor, so a time threshold in a gate is a
   liability that fails for reasons that have nothing to do with the code.

### NFR-5 An agent can work with it quickly and easily

This is the quality bar, and it is measured rather than asserted.

1. **A cold agent completes the standard loop unaided** -- read status, queue a slice, run it, read
   the verdict, land it -- using only this repository's own documents and `--help`, with no prior
   knowledge of the project it is driving and without asking a question.
2. **Measured and recorded**: the wall-clock time and the number of commands go in
   `docs/COLD-START.md`, and the rehearsal is re-run whenever the interface changes. KitCI's own
   `docs/FOR-AGENTS.md` experiment -- a cold agent, no docs, one minute -- is the precedent to copy.
3. **One obvious path.** Few verbs, one way to do each thing. A new verb must either replace an old
   one or name what it removes.
4. **Every command says what it did and what is next.** Every error names the guard, the object's
   state, and the exact command that resolves it.
5. **`next` is a verb.** One command answers "what should I do now". It may answer "nothing"; it may
   not be wrong.
6. **A scratch example ships** -- a runnable example repository with a fake remote, so an agent can
   practise the whole loop without touching a real record.
7. The help text never requires the driving project's vocabulary to be understood.

## 6. Invariants

These are stated separately because a violation of any one makes the rest worthless.

- **I-1** No slice is recorded landed without a fast-tier verdict bound to its commit.
- **I-2** No batch lands without a green verdict bound to its tip hash.
- **I-3** A verdict is never applied to a hash other than the one it names.
- **I-4** A slice id never resolves ambiguously. Order is carried by sortable queue names, never by a
  line's position in a list read by number.
- **I-5** A started slice cannot be reordered or silently returned to the queue.
- **I-6** The dashboard is derived. It has no independent state.
- **I-7** A guard stop is reported as a stop, never as a success and never as a failure of the work.
- **I-8** Every guard has a documented escape.
- **I-9** `main` only ever receives a gated commit, and only by fast-forward. The push names the
  hash, never the branch.

## 7. Open questions

Each is recorded with the answer currently assumed, so silence is a decision rather than a hole.

- **Q-1 (answered)** Who dispatches, and who chooses. Answered 2026-12-07 (owner), and it overturns
  the earlier "execute but never decide" proposal: the chain is **driver -> KitWorkflow -> KitCI ->
  Ninny**. KitWorkflow **picks what runs next**; KitCI executes one slice at a time; the driver may
  override at any point (FR-10). Its autonomy is bounded by the record and by the override, not by
  abstaining from the choice.
- **Q-2 (answered)** Storage. Answered 2026-12-07 (owner): adopt the existing directory layout, with
  every directory independently overridable and allowed either inside or outside the repository
  (FR-1.4, FR-1.5).
- **Q-3 (defaulted)** Reordering is within the coming-up list. Moving a slice between batches is a
  separate promote/demote verb. *Assumed:* yes.
- **Q-4 (defaulted)** Model assignment granularity is task kind plus an optional per-slice
  override. *Assumed:* yes.
- **Q-5 (defaulted)** The dashboard's first target remains the existing notes page, with a static
  HTML page as the second view. *Assumed:* yes.
- **Q-6 (partly answered)** Task kinds. Brief-writing and implementation are the two the owner has
  named. The full set proposed is: brief writing, delegation, implementation, review, brief
  verification, and repair. Anything beyond those needs a reason before it is added.
- **Q-7 (answered in part)** Which model writes briefs. Answered 2026-12-07 (owner): the strong
  binding is used where the *plan* is the hard part, not on every brief. **Who decides is still
  derived, not ruled**: the proposal is the slice's declared difficulty tag against a table
  (FR-4.12), which is listed with the other derived items below.
- **Q-8 (defaulted)** The difficulty vocabulary. *Assumed:* `design`, `diagnose`, `mechanical`, as
  in FR-4.12. Adding a tag is a requirements change, so the set stays small.
- **Q-9 (answered)** What a metered budget does when it is reached. Answered 2026-12-07 (owner): it
  does **not** stop the work. The run finishes, the spend is recorded, and the driver is alerted at
  the next turn boundary before anything else is dispatched (FR-4.14). Stopping on spend is not an
  acceptable outcome.
- **Q-10 (answered)** Branch model. Answered 2026-12-07 (owner): slices are committed on **`dev`**,
  the sanitizers run once at the end of the batch, and the gated commit is fast-forwarded into
  **`main`**. The separation exists only to lower the number of TSan runs; it is not for release
  isolation or parallel work. "Staging" is a transport ref for a remote runner, not a branch in the
  model.
- **Q-11 (answered)** Shape of "coming up". Answered 2026-12-07 (owner): ONE standing backlog, from
  which a batch is opened explicitly. The driver decides when a batch closes -- "the long gate
  towards the end of the day, so we end up with the latest code in `main` each day" is a close
  condition the driver arms, not a schedule the tool invents (FR-2.5).
- **Q-12 (answered)** Expanding KitCI. Answered 2026-12-07 (owner): KitCI is language-agnostic and
  may be expanded, but every new feature must be generic. Two are needed -- a machine-readable run
  record keyed by stage name, so a verdict is never read out of prose, and a generic pipeline
  runner, so slicing and gating are configurations rather than code paths (FR-5.6, FR-10.7).
- **Q-13 (defaulted)** Slice ids are global, monotonic and immutable once created, and never reused
  (`G54`, `G55`). *Assumed:* yes.
- **Q-14 (defaulted)** Retry policy: two attempts, the second escalating one tier, then the slice is
  PARKED awaiting the owner. No unbounded retry. *Assumed:* yes.
- **Q-15 (defaulted)** Brief verification and delegate-output review are mechanical checks first;
  an optional model review is recorded as its own task with its own binding.
- **Q-16 (defaulted)** Batch planning -- choosing the order, writing the plan file -- is a task kind
  of its own, bound like brief-writing. *Assumed:* yes, `planning`.
- **Q-17 (defaulted)** One instance oversees one repository. Multi-repo oversight is out of scope.
- **Q-18 (defaulted)** A landing needs no human word: the gate is the authority, and the owner is
  told afterwards with the two hashes. *Assumed:* yes.
- **Q-19 (defaulted)** A slice may be SPLIT into two, with both ids recorded and the original
  marked superseded; merging two slices is out of scope for version one.
- **Q-20 (defaulted)** Version one supports the shared-work-branch shape only. The per-slice,
  feature-named shape is described in the record from the start (FR-8.5, FR-8.6) but its landing --
  one merge per slice -- is added after PROTEKT has run a batch. *Assumed:* yes.

**No blocking questions remain.** Q-3 to Q-8 and Q-13 to Q-20 are defaulted, and will be revised when
the first slices are run rather than held up beforehand.

## 8. What exists today

`kwf.py` implements the record core: FR-1 and FR-3, the recording half of FR-6, the exit-code scheme
of NFR-1.3, and the test rules of NFR-4. `machine.toml` states both machines as data, `kwf.py graph`
renders it, and **the table now decides legality** for `land`, `fail` and `move`: an event the table
does not permit is refused with the table's own reason and escape (FR-13). The transitions marked
**contract** are exactly the part that is not built -- nothing yet moves a slice from `queued` to
`running`, no batch exists in the record, and `land` from `failed` is refused as a contract edge. It
calls no gate (FR-5), reads no run records, and has no dashboard projection (FR-7).
Everything else in this document is still a contract rather than code, and the tests and
`docs/MUTATIONS.md` are the evidence for the part that is code.

An outside review -- issue #1, 2026-12-09, written by an agent that had just spent a day running the
PROTEKT workflow this repo formalises -- supplied four things now in this document. The central one
is the decision that the table is the workflow and the code walks it (FR-13); then the verdict
classification (FR-12); then the rule that a wall-clock assertion is not a correctness test (NFR-4.9);
and the observation that a page matching the table proves nothing about the program, which is why
FR-13.2 requires a test that walks both directions. The review asked that nothing be adopted without
the owner's word: all four are recorded here as adopted by the assistant, and any of them can be
overruled without disturbing the rest.

## 9. Provenance

Requirements that come from the owner's own words, given on 2026-12-07: the batch and slice
vocabulary; the gate at batch completion; failure blocking progress; reordering slices that have not
started; per-task model selection; agent operability; and the model roles -- **Anthropic models write
the briefs and nothing else**, while the orchestrating conversation runs on a cheap model and the
coding harness runs on whatever backend the slice names. The "briefs only" ruling is a cost decision
and a leverage decision at once: a brief is small to write and expensive to get wrong.

The owner also fixed three things about the model roles: "Anthropic" means the model, reached through
an API, and **not necessarily Claude Code**; the reading of the codebase that a good brief requires
may be supplied by whatever tool can do it; and, of those tools, he chose **Ninny** to run
brief-writing, because the record and transcript are what make the run inspectable (FR-4.17). The
stated goal is capability and flexibility together, not one at the cost of the other.

The architecture is the owner's, given on 2026-12-07 and recorded in FR-10: **driver -> KitWorkflow
-> KitCI -> Ninny**, with KitWorkflow choosing what runs next, KitCI executing one slice at a time,
and the driver free to override. That ruling replaces an earlier proposal of the assistant's that
KitWorkflow should execute but never decide.

Four more rulings of the same date: a budget is a **threshold and an alert, never a stop**
(FR-4.14); a batch closes on a **condition the driver arms** (FR-2.5); the **branch shape is written
by the driver's agent**, so "gate in the evening, latest code in `main` daily" is a decision rather
than a default (FR-8.8); and **an agent must be able to work with it quickly and easily**, which
NFR-5 turns into a measured cold-start rehearsal rather than a hope. The owner also retired
PROTEKT's `THE-RUNBOOK.md`, on the ground that a script can be self-documenting and a second
description only drifts.

The following are **derived** proposals of the assistant and carry no authority until the owner
confirms them: the four-way failure taxonomy (FR-6), verdict binding by hash (FR-5), the atomic
claim and lease (FR-9), the exit-code scheme (NFR-1.3), the capabilities verb (NFR-1.4), the
`workflow.toml` split (NFR-3.1), the mechanical brief check (FR-4.11), the difficulty tag and its
table (FR-4.12), the threshold budget (FR-4.14), the two pipeline kinds inside KitCI (FR-10.7), the
rule that a model may propose but not write the record (FR-10.6), and every open question's assumed
answer.


