# Documentation

Read in this order.

| File | What it answers |
| --- | --- |
| [`../README.md`](../README.md) | what this is, what it guarantees, how to run it |
| [`../deploy.md`](../deploy.md) | bare server to a running supervisor, with the traps named |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | the parts, the request path, the trust boundary, every decision with its reason |
| [`THREAT_MODEL.md`](THREAT_MODEL.md) | who could break the promise, what stops them, what is left over |
| [`LEDGER.md`](LEDGER.md) | the line format, the two counters, how to reconcile against an invoice |
| [`RUNBOOK.md`](RUNBOOK.md) | what to do when something is wrong |
| [`../DESIGN.md`](../DESIGN.md) | the visual system and why it looks like this |

## Verifying the claims without a cluster

```bash
make check
```

Seven tests, about four seconds, no KVM, no vendor key, no network. They cover the budget:
the cap, the clamp, the parallel hold, the ledger shape, no prompt text stored, and a second
proxy continuing the bill. This is what CI runs on every push.

## Verifying the platform claims

```bash
make rig     # 9 checks: the harness testing itself
make test    # 22 checks: the wall, the meter, the cap, hibernation, the rewind
```

These need a virtax cluster, because they test what the platform does. `deploy.md` gets you
one.

## Where the evidence lives

- `docs/runs/` holds the raw output of the runs quoted in the README.
- Every number in the README comes from one of those files.
- Nothing in this repository is a mock: the ledger lines are copied from a run, and the
  page replays a recorded run rather than inventing one.
