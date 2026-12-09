# AGENTS.md

You are in **KitWorkflow**: the overseer of a slice-and-batch work process. It decides what is
queued, what is running, what has a verdict, and what may land. It does not compile, test, or
write code.

## Read these, in this order

1. [REQUIREMENTS.md](REQUIREMENTS.md) -- the authority. If it is silent, the answer is "not
   decided", not a default you invent.
2. [README.md](README.md) -- where this sits between Ninny (one run) and KitCI (one tree).

## State of the repository

Code has started: `kwf.py` is the ledger core (standard library only), with 43 tests, a KitCI gate in
`gate.toml`, and `docs/MUTATIONS.md` recording what the suite has been made to notice.

Most of `REQUIREMENTS.md` describes what does **not** exist yet -- no gate call, no batches, no run
records, no dashboard. Do not report a capability because a document describes it.

## Rules for work in this repository

- The gate engine is **KitCI** and lives in its own repository. Do not absorb gate stages, tiers,
  or `gate.toml` parsing into this project; call it.
- The coding agent harness is **Ninny** or an external agent CLI. Do not absorb code generation.
- Requirements are numbered (FR-n, NFR-n) and invariants are numbered (I-n). Cite them in commits
  and tests. A change that contradicts an invariant is a change to the requirements, made
  explicitly.
- Sections marked **derived** in REQUIREMENTS.md carry no authority until the owner confirms them.
- Canadian spelling, by the owner's ruling.
- Licence is Unlicense; every file is public domain.

## Working in the code

Python, standard library only, no install step. Run the gate with `kit-ci --tier fast` (ascii, tests,
stdlib) -- or `kit-ci` for everything. Tests live in `tests/` and must run in seconds. State is files
on disk; writes are temp-then-rename under a lock, and every write is read back.

Every verb must be non-interactive, machine-readable on request, and must exit with one of the
fixed codes the requirements name. An error names the guard that refused and the documented way
through.
