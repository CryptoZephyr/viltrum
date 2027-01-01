# Notes

A small proxy that sits between an AI agent and its model vendor. It holds budget before a
call, passes the call on, counts what the vendor billed and writes one ledger line per call.

- `proxy.py` is all of it. `relay()` passes a streamed reply through, `do_POST()` does the rest.
- `sh check.sh` runs the tests, in a few seconds.
- A call the vendor was paid for always gets its ledger line, and its hold always goes back,
  even when the client hangs up or crashes half way. That line has `"client_gone": true`.
