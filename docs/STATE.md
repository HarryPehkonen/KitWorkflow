# The state machines

Two machines, one table. `machine.toml` is the source: `kwf.py graph` renders it, and the
blocks below are that render, verbatim -- a test compares them, so this page cannot drift
from the table the engine reads.

Each edge carries its number, its event, and whether it is **implemented** in `kwf.py` today
or a **contract** from `REQUIREMENTS.md` that is not built yet. That is the gap, in place.

Regenerate: `./kwf.py graph > /tmp/g` and paste, or run `scripts/render-state.sh`.

## Slice

<!-- BEGIN GENERATED slice -->
```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> queued : S1 queue [implemented]
    queued --> queued : S2 move [implemented]
    queued --> running : S3 start [implemented]
    running --> landed : S4 run-ok [implemented]
    running --> failed : S5 run-fail [implemented]
    running --> queued : S6 defer [contract]
    failed --> queued : S7 retry [contract]
    failed --> failed : S8 park [contract]
    failed --> landed : S9 repair-ok [contract]
    queued --> landed : S10 land [implemented]
    queued --> failed : S11 fail [implemented]
    landed --> landed : S12 land [implemented]
    failed --> failed : S13 fail [implemented]
    note right of failed : refused move: the queue is for work that has not run
    note right of landed : refused fail: a landed slice is history; a later failure is a new slice; move: the order of the queue is not a property of work that has run; start: a landed slice is on dev; changing it is a new slice, not a re-run
```
<!-- END GENERATED slice -->

## Batch

<!-- BEGIN GENERATED batch -->
```mermaid
stateDiagram-v2
    [*] --> collecting
    collecting --> collecting : B1 arm [contract]
    collecting --> gating : B2 close [contract]
    gating --> gated : B3 gate-green [contract]
    gating --> gate-red : B4 gate-red [contract]
    gate-red --> gating : B5 repair [contract]
    gated --> landed : B6 land [contract]
    gated --> gated : B7 land-unverified [contract]
    note right of collecting : refused land: a batch lands only after its gate; there is no verdict for any hash yet
    note right of gating : refused land: the gate has not answered for this hash
    note right of landed : refused gate-red: a landed batch is closed; a later failure is a new batch
```
<!-- END GENERATED batch -->

## What the picture does not show

- **Attributes.** `attempts`, `parked` and `defer_reason` are recorded facts on a slice, not
  states. A retry is `failed -> queued` with `attempts` incremented; parked is `failed` with a
  flag, because the ledger's own vocabulary has four states and no more.
- **Refusals** are the note lines: the transitions that must be refused, each with the escape
  that makes them recoverable rather than a dead end.
- **The batch machine is contract only.** No batch rows exist yet; `machine.toml` says so on
  every edge.
- **Who decides.** `collecting -> gating` is the driver's act or an armed condition firing. The
  tool never closes a batch on its own initiative.
