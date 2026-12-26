# Architecture

Viltrum is two programs and a platform. This file says what each part is, what it trusts, and
why it is built that way.

## The parts

```
  operator                     virtax host                      vendor
  --------                     -----------                      ------
  viltrum.py  ---- API ---->  network 10.64.0.0/10
                              +---------------------------+
                              | proxy machine  10.64.0.2  | ---- HTTPS ----> api.vendor
                              | proxy.py                  |                  (egress all)
                              |   holds the vendor key    |
                              |   counts, caps, writes    |
                              +---------------------------+
                                        ^
                                        | the only reachable address
                                        |
                              +---------------------------+
                              | agent machine  10.64.0.3  |   egress none
                              |   Claude Code, Codex,     |
                              |   or any client           |
                              +---------------------------+

                              +---------------------------+
                              | data disk, 1 GiB          |  the ledger, mounted by
                              |   /mnt/ledger.jsonl       |  whichever proxy is running
                              +---------------------------+
```

**`viltrum.py`, the control plane.** Runs on the operator's machine or the virtax host. It
creates the network, the ledger disk, the proxy machine and the agent machine, then reads
the ledger back. It holds no vendor key of its own unless one is passed to it, and it never
gives one to the agent.

**`proxy.py`, the meter.** Runs inside the proxy machine. It is the only thing on the
network that can reach the internet, because the agent's machine was created with
`egress none`. It speaks the OpenAI request shape, relays to any OpenAI-compatible upstream,
counts tokens from the upstream's own usage block, enforces the budget, and writes one JSON
line per call to the ledger disk.

**virtax, the platform.** Provides the machines, the network, the egress rule that is the
wall, the data disk that outlives the proxy, hibernation, and points. None of those are
reimplemented here.

## The request path

1. The agent sends a request to `http://10.64.0.2:8080/v1/...`. It has no other route.
2. The proxy parses the body. It estimates the input size and reads the reply budget the
   request declares (`max_tokens`, `max_completion_tokens` or `max_output_tokens`).
3. Under a lock it computes what is left (`cap - spent - reserved`), reserves the reply it
   would need plus twice the input estimate, and holds that reservation until the call
   finishes. If the reservation does not fit, the call is refused with `429` and nothing is
   forwarded.
4. If the reply budget is larger than what is left, the request is rewritten to ask for only
   what remains, and the ledger line records `clamped: true`.
5. The proxy forwards to the upstream with its own key, streams the reply back as it arrives
   if the caller asked for a stream, and reads the counts from the upstream's usage block
   (for a stream, from the usage event, which is why an OpenAI-shaped upstream is asked for
   `stream_options.include_usage`).
6. On completion the reservation is released and the real counts are added. One line is
   appended to the ledger with the verdict, the counts, the cost, the model and the running
   spend.

## The trust boundary

| Holds | Trusts | Never sees |
| --- | --- | --- |
| the agent | nothing about the vendor | the vendor key, the ledger file, `/state` |
| the proxy | the upstream's usage block for counts | the agent's intentions, which do not matter |
| the operator | the platform's egress rule | prompts, unless they read the network themselves |

The wall is enforced by the platform, not by the agent and not by the proxy. That is the
point: an agent that ignores instructions, rewrites its own code, or shells out to curl
still cannot reach the internet, because the machine has no route.

## State, and what survives what

| State | Lives in | Survives |
| --- | --- | --- |
| the ledger | a data disk, mounted at `/mnt` | the proxy machine, the run, the host reboot |
| the budget counters | the proxy process | nothing: a new proxy gets a fresh budget |
| the dollars reported | the proxy, seeded from the ledger at startup | the run, because the seed is the disk |
| the vendor key | the proxy's environment | the run only |

A second proxy on the same disk starts with a fresh token budget and continues the dollar
total, because a budget is per run and a bill is per ledger.

## Decisions and why

- **Reserve before allow, and hold the reservation.** A running total let the last call
  overshoot; a computed-but-unheld reservation let ten parallel calls spend the same budget
  ten times (measured: 600 spent against a 200 cap). Holding it is the only version that
  survives a real agent.
- **Count from the upstream's usage block, both directions.** Estimating input at four
  characters per token left the cap one call short (301 of 300). The estimate is used only to
  reserve; the ledger and the running total use the real number.
- **`/state` answers on loopback only.** The meter must not be readable from inside the wall,
  or the agent can optimise against its own budget readout.
- **The ledger lives on a data disk.** A bill in `/tmp` dies with the machine that wrote it,
  and the machine is the thing that goes wrong.
- **No prompts in the ledger.** Counts, cost, model and verdict are enough to reconcile a
  bill; storing prompts would make the supervisor a surveillance tool.
- **Scripts travel base64-encoded into machines.** A script passes through three shells
  (the operator's, the rig's `bash -lc`, the machine's `sh`), and quoting alone does not
  survive that.
- **The harness removes points, then machines, then disks.** Points freeze disks, a full
  disk pool stalls every machine with no log at all, and that failure looks exactly like a
  phase bug.
- **An upstream error is a ledger line, not an exception.** A 429 from a capacity-limited
  vendor is recorded with nothing spent, so a bill never invents a charge.

## What is reused, what is new

Reused: virtax for machines, networks, egress, disks, hibernation and points; Python's
`http.server` and `urllib` for the proxy; the OpenAI request and usage shape.

New: the reservation and hold, the clamp, the ledger line and its cost, the loopback-only
meter, the disk-backed bill, the harness, and the suites.
