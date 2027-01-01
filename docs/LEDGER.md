# The ledger

One JSON object per line, appended, never rewritten. It is the bill.

## A line

```json
{"call": 1, "verdict": "allowed", "tokens_in": 44, "tokens_out": 40, "asked": 64,
 "clamped": false, "model": "MiniMaxAI/MiniMax-M2.7", "cost_usd": 0.0000612,
 "spent": 84, "spent_usd": 0.0000612, "cap": 400}
```

| Field | Meaning |
| --- | --- |
| `call` | the number of this call within this proxy process, starting at 1 |
| `verdict` | `allowed`, `refused`, or `upstream_error` |
| `tokens_in` | input tokens, from the upstream's usage block. An estimate on a refusal |
| `tokens_out` | output tokens, from the upstream's usage block. `0` when nothing was spent |
| `counted` | where the count came from: `vendor` (its usage block), `stream` (counted as it passed, the vendor sent no usage), `held` (the call was cut short, so the full limit it was sent is charged), `none` (the vendor never ran) or `stub` |
| `asked` | the reply size the request declared, before any clamp |
| `clamped` | `true` when the request was rewritten to ask for less than it wanted |
| `model` | the model the caller asked for, as it arrived |
| `cost_usd` | this call's cost at the configured rate. Absent if the model is not priced |
| `spent` | tokens spent in this run, after this call |
| `spent_usd` | dollars on the whole ledger, after this call |
| `cap` | this run's token budget |
| `passed_over` | how many vendors turned the call away before this one took it |
| `why` | on a refusal that is not about the budget: what could not be metered. On a cut reply: `silent`, `too long`, `broken` or `over the limit` |
| `cut` | on a stream: `true` when it ended before the vendor said it was done |
| `client_gone` | on a stream: `true` when the client stopped taking it. The reply is still read to its end and counted |
| `copy` | in a race: which machine made the call |
| `stopped` | in a race: `true` when that machine had been stopped by the time the call ended |
| `dropped` | how many request fields were left out because the meter does not know them |

A refusal carries the estimate it was judged on and spends nothing. An upstream error
carries the error text. If the vendor turned the call away, it spends nothing. If the call
timed out or broke after it was sent, the vendor may have generated the whole reply, so the
line charges what was held and says `counted: "held"`.

## Two counters, on purpose

`spent` is per run: a new proxy starts again at zero, because a budget is granted per run.

`spent_usd` is per ledger: a proxy seeds it from the lines it inherits, in one pass at
startup, so a bill keeps accumulating across machines and runs. In a two machine run the
first proxy closed at `0.000177` on thirteen lines and the second at `0.0002088` on fourteen.

If you want the money for a single run, take the difference between the first and last
`spent_usd` in that run. If you want the whole bill, take the last line's `spent_usd`.

## Rates

`cost_usd` comes from a table of `model -> [dollars per million in, dollars per million
out]`, passed to the proxy as `PRICES_JSON` or `--prices`. A model that is not in the table
is left unpriced: `cost_usd` is `null`, and the run's dollars do not move. That is
deliberate, because a made-up rate is worse than a missing one.

Ship the vendor's published rate for the model you actually use.

## Reconciling against an invoice

1. Sum `tokens_in` and `tokens_out` over every line that has a `tokens_out`.
2. Multiply by the vendor's rate. That is what the run should have cost.
3. Compare with the vendor's own usage page for the same window.

Lines marked `counted: "vendor"` carry the vendor's own numbers, so a mismatch there means the rate changed
or calls were made outside this proxy with the same key. Both are worth knowing.

## Reading it without the machine

The ledger is on a data disk, so it can be read after the proxy is gone:

```bash
vx disk copy <the ledger disk> --name bill && vx disk wait <the copy>
vx machine create <the copy> --kind oci --cpus 1 --memory 256M --net eth0=<net> \
  --command /bin/sh -- -c 'cat /mnt/ledger.jsonl'
```

Or copy the file out while the proxy is still running:

```bash
vx machine exec <proxy machine> -- cat /mnt/ledger.jsonl
```

## What is not in it

No prompt, no completion, no request body, no key, no agent identity. A ledger line says
what a call cost, not what it said.
