# Viltrum

An open-source supervisor for AI coding agents you don't control.

You give an agent a repo and a job. It reads files, runs commands, and calls a
model. Three things go wrong and none of them are visible from inside the agent:
it can reach anything the machine can reach, the spend is a number you learn
later, and the API key sits next to the code it is spending on.

Viltrum puts the agent in a machine of its own, cuts that machine off from the
network, and gives it exactly one way out: a proxy that holds the key, counts
every token, and stops at the budget you set. Every call lands as one line on a
ledger kept on a disk that outlives the machine, so the bill survives whatever
happened to the agent.

It is built on [virtax](https://github.com/boxd-sh/virtax) by boxd for the machines,
networks, egress rules, disks, hibernation and rewind points. The supervisor
itself is two Python files.

## Built on virtax

The wall, the bill and the sleep are not features of this project. They are
features of the platform, and the design leans on them so hard that swapping the
platform out would break the promise rather than change a vendor.

| What Viltrum needs | What virtax provides |
| --- | --- |
| a machine with no route to the internet | `egress none`, a platform rule, not a firewall this project maintains |
| a bill that outlives the machine | a data disk, mounted by the proxy, surviving every machine that writes to it |
| an idle agent that stops costing a worker | hibernate and wake, with the process intact |
| a run that resumes rather than restarts | points, carrying memory, disks and the log |

Three defects found in virtax while building this are filed upstream with
reproductions: [2189](https://github.com/boxd-sh/virtax/issues/2189) points and
logs, [2200](https://github.com/boxd-sh/virtax/issues/2200) the single node
install, [2369](https://github.com/boxd-sh/virtax/issues/2369) egress dropped
under a DROP forward policy. `deploy.md` carries the workaround for each.

Working name: Viltrum. It is a codename taken from a comic; nothing is published
under it as a package or a domain. Apache-2.0.

## The wall, in one example

Inside the agent's machine:

```console
$ curl -sS -m 5 https://api.openai.com/v1/models
curl: (7) Failed to connect to api.openai.com port 443
$ ping -c1 -W2 1.1.1.1
1 packets transmitted, 0 packets received
```

The same kind of call, through the one route the agent was given:

```console
$ curl -sS -m 20 http://10.64.0.2:8080/v1/chat/completions \
    -H 'content-type: application/json' \
    -d '{"model":"MiniMaxAI/MiniMax-M2.7","max_tokens":64,
         "messages":[{"role":"user","content":"say hi"}]}'
{"choices":[{"message":{"content":"hi"}}],
 "usage":{"prompt_tokens":44,"completion_tokens":40,"total_tokens":84}}
```

And the ledger line that call left behind, on a disk of its own:

```json
{"call":1,"verdict":"allowed","tokens_in":44,"tokens_out":40,"asked":64,
 "clamped":false,"model":"MiniMaxAI/MiniMax-M2.7","cost_usd":0.0000612,
 "spent":84,"spent_usd":0.0000612,"cap":400}
```

## What it guarantees

- **One route out.** The agent's machine has `egress none`. The proxy is the only
  reachable thing on its network, and the wall is enforced by the platform, not
  by the agent's good behaviour.
- **The key is not in the agent.** The proxy holds it. The agent's machine has no
  key variable and no file with one.
- **The cap is real.** Before a call is allowed, the proxy reserves the reply the
  call asks for, clamped to what is left of the budget, and holds that
  reservation until the call finishes, so ten calls at once cannot spend the same
  budget ten times. A request asking for a
  thousand tokens against a nearly spent budget gets what remains, not the
  overrun. When nothing is left, the call is refused, not forwarded.
- **The meter is not readable from inside.** `/state` answers on loopback only.
- **The bill outlives the machine.** The ledger is one JSON line per call on a
  data disk, not on the machine's own filesystem. A second proxy on the same disk
  continues the same bill.
- **No prompts are stored.** Each line records counts, cost, model and verdict,
  not the request and not the reply.
- **A run can sleep and resume.** An idle machine hibernates with its process
  intact; a rewind point carries the log and the counter with it.

## Measured

From `test_all.py`, `selftest.py` and the live runs in this repo, on a
single-node virtax cluster (Ubuntu 24.04, kernel 6.18, 16 vCPU):

| Claim | Result |
| --- | --- |
| The wall holds both ways | egress all reaches HTTP and ICMP, egress none reaches neither |
| The meter sees every call | 12 of 12 calls in the ledger |
| The cap holds | 495 of 500 tokens spent, 4 calls refused |
| An oversized ask is clamped | asked 1000 with 300 left, spent 291, `clamped: true` |
| The key is not in the agent | 0 key variables, 0 files matching a key pattern |
| The meter is hidden | the agent's `GET /state` is refused |
| Hibernate and wake keep the run | counter 5 before, 17 after |
| The ledger agrees with the vendor | 44 in, 40 out, the vendor's own usage block |
| Streaming is metered | 63 chunks relayed, ended in `data: [DONE]`, count from the usage event |
| A point resumes rather than restarts | 21 lines, one first line, counter 8 to 21 |
| The bill survives the proxy | first proxy 0.000177 USD, second proxy 0.0002088 USD on the same disk |
| Parallel calls cannot overrun the cap | 10 calls at once against 200 tokens: 193 spent, 4 allowed, 6 refused |

## Try it live

**[viltrum.fast-wave.boxd.sh](https://viltrum.fast-wave.boxd.sh)** has a live meter in the hero. A click posts to the
proxy on that machine, which reserves, forwards to the vendor, counts what came
back and writes a ledger line. While the call runs the verdict reads `held`,
because the reservation is held for the whole call. Keep clicking until the budget
is gone and you get the same `429` the agent gets, at no cost.

`demo.py` is the whole demo: it serves `site/index.html`, `site/terms.html` and
`site/privacy.html`, and forwards `/api/ask` to the proxy on `127.0.0.1:8080`, so the
vendor key never reaches the browser.

```bash
python3 proxy.py &        # the meter, with UPSTREAM, API_KEY and CAP_TOKENS set
python3 demo.py           # the page on :8000, asking 600 tokens a click
```

A restart of the proxy grants a fresh token budget and the bill carries on, which
is the same rule the product follows.

## Check the promise yourself, in four seconds

No cluster, no KVM, no key, no network:

```console
$ make check
```

Thirteen tests on the part that holds the budget: the cap, the clamp, ten
parallel calls against one budget, the ledger shape, no prompt text stored, a
second proxy continuing the bill, and the bill command itself. CI runs the same
command on every push. The platform claims above need a cluster; `deploy.md`
gets you one, and `make test` runs them.

## Check the bill yourself

A ledger is a file, so the bill can be read with no cluster and no key:

```console
$ make bill LEDGER=docs/runs/ledger-example.jsonl

ledger  docs/runs/ledger-example.jsonl
lines   8  allowed 3  refused 5  upstream_error 0

model                            calls      in     out      cost usd
--------------------------------------------------------------------
MiniMaxAI/MiniMax-M2.7               3      51     131     0.0001725
--------------------------------------------------------------------
total                                3      51     131     0.0001725

cap     182 of 200  held
clamped 1 call(s) were cut to what was left
bill    consistent  (sum of calls 0.0001725, last line 0.0001725)
```

It exits non zero when the numbers disagree, when a call went over the cap, or
when a line cannot be parsed, so it works as a check in a script as well as a
receipt.

## Design system

The site is built on a documented system, not on a stylesheet inside a page:

| File | What it is |
| --- | --- |
| `site/ds/tokens.css` | every colour, type size, space step and rule the interface can use |
| `site/ds/components.css` | fourteen components built only from those tokens |
| `site/ds/index.html` | the living guide, rendering the tokens and every component |

The style is **Statement**: the reference is a printed bank statement and the
machine-readable line under a cheque. Bone stock, serif text, mono figures,
pre-printed field boxes, a folio strip, a double rule under totals, and
card-network verdicts (authorised, partial, held, declined). Colour is a 60/30/10
split by area: paper, ink, and one bank ink blue used for approval, the live badge
and nothing else.

`DESIGN.md` records the sources, the three vernaculars that were read and
rejected, and every change from the first draft with its reason.

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the parts, the request path, the trust boundary, and every decision with its reason.
- [`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md): who could break the promise, what stops them, what is left over, and the cheats closed so far.
- [`docs/LEDGER.md`](docs/LEDGER.md): the line format, the two counters, and how to reconcile against an invoice.
- [`docs/RUNBOOK.md`](docs/RUNBOOK.md): what to do when something is wrong.
- [`DESIGN.md`](DESIGN.md): the visual system behind the page.

## Run it

On a Linux host with KVM and virtax installed (see `deploy.md`):

```console
$ export VIRTAX_API=<host> VIRTAX_API_KEY=$(cat .virtax-state/api-key)
$ python3 viltrum.py --cap 500 --upstream https://inference.dahl.global \
    --model MiniMaxAI/MiniMax-M2.7 --api-key-file ./upstream.env
```

`viltrum.py` creates the network, the ledger disk and the proxy machine, then
starts the agent machine with `egress none`. The agent's base URL is the proxy's
address. When the run ends the ledger disk stays, with the bill on it.

The tests:

```console
$ python3 selftest.py     # the rig itself: 9 checks, about 3 minutes
$ python3 test_all.py     # the guarantees: 22 checks, about 10 minutes
```

Both need a reachable virtax cluster and nothing else. They create machines,
disks and networks, and remove them afterwards.

## How it works

```
        control plane (viltrum.py)
                  |
      +-----------+------------+
      |                        |
  proxy machine            agent machine
  10.64.0.2                10.64.0.3
  egress: all              egress: none
  holds the key                 |
  counts, caps                  |
      |                         |
      +----- the only route ----+
                  |
              the vendor
```

The control plane talks to virtax over its API: one network per run, a data disk
for the ledger, a proxy machine, an agent machine with egress none. Scripts
travel into the machines base64-encoded so quoting survives the SSH layer.

The proxy is a `ThreadingHTTPServer` that speaks the OpenAI shape and relays to
any OpenAI-compatible upstream, streaming included. It counts tokens from the
upstream's own usage block in both directions, reserves before allowing, writes
one line per call, and answers `/state` on loopback only.

## Rewind

A point is a machine's memory and disks at one instant, and a machine made from
one carries on from there. A machine's log is part of what a point captures, so a
machine started from a point begins with the lines its source had already
written; the lines after those are the ones that tell. A restarted command shows
a second first line, a resumed one does not.

```bash
P=$(vx machine capture "$M" --name mid-run --json | jq -r .id)
vx point wait "$P"
PD=$(vx point get "$P" --json | jq -r '.disks[0].id')
CD=$(vx disk copy "$PD" --name rewound --json | jq -r .id)   # a point's disks are frozen: copy one
vx disk wait "$CD"
vx machine create "$CD" --point "$P" --net eth0="$NET" --name rewound
```

## What it does not do yet

- Prices ship as a small table of example rates. A real bill needs the vendor's
  published rate for the model you use.
- No CI yet, and no install script: `deploy.md` is the install script.
- No web UI. The ledger is a file.

Anthropic's messages shape is served by `anthropic_adapter.py`, which translates
both ways, including tool calls and streams. It is exercised against the real
vendor for text and for a tool call, and the Anthropic path is covered by the
local suite.

## Built for

The virtax holiday hackathon, December 2026. Everything in this repository was
written inside that window. Issues found in virtax while building it are filed
upstream with reproductions: 2189 (points and logs), 2200 (single-node install),
2369 (egress dropped under a DROP forward policy).

## Layout

| File | What it is |
| --- | --- |
| `viltrum.py` | the control plane: network, disks, machines, ledger reader |
| `proxy.py` | the meter, the cap and the ledger, running inside the proxy machine |
| `harness.py` | the test rig: one primitive for a machine run, with cleanup |
| `test_all.py` | the guarantees, one check each |
| `selftest.py` | the rig testing itself |
| `live.py`, `live_stream.py`, `live_persist.py` | runs against a real vendor |

## Licence

Apache-2.0. See `LICENSE`.
