# Viltrum

**Put your agent on an allowance.** A hard token cap it cannot reach around, and a bill it cannot avoid. Open source, Apache-2.0, all of it.

[![Watch the Viltrum video, 1:58: four agents each check a 10,000 token limit, and together spend 16,000](docs/img/video.png)](https://youtu.be/WGHTsjJU11A)

**[Watch it, 1:58](https://youtu.be/WGHTsjJU11A)**, the problem and a real race in plain words.

**Race four copies of one live agent, and hold them all to one hard cap.** Claude Code reads a
project once, in a machine with no internet. virtax captures that machine while it runs, and four
copies carry on from that moment, each told to fix the same bug a different way. The reading and
every copy spend from a single budget, and a call that doesn't fit in it is refused. The first copy
to pass the tests wins, and the others are stopped.

This is race 4, the one with the tight cap:

| Race 4 | Tokens | What happened |
| --- | ---: | --- |
| the reading | 21,704 | read once, then captured while it ran |
| copy 1 | 16,026 | stopped |
| copy 2 | 32,515 | stopped |
| copy 3 | 18,355 | passed the tests and won |
| copy 4 | 25,752 | stopped |
| **spent** | **114,352** | 40 calls refused, retries included |
| **most ever spent plus held** | **130,000** | the cap was 130,000 |

It has been run 7 times, on one small project prepared for it. Six races were clean, the last three
in a row among them, and the cap was never passed in any of the seven.
[Every log is here, the failed one too](docs/runs/races/README.md), and
[this is how a race works](#race-several-tries-under-one-cap).

[Open the live page](https://viltrum.fast-wave.boxd.sh) · [Read the docs](https://viltrum.fast-wave.boxd.sh/docs.html) · [Architecture](docs/ARCHITECTURE.md) · [Deploy guide](deploy.md)

## What one agent gets

An agent gets a repo, a job and an API key. It reads files, runs commands and calls a
model, and three things can go wrong without anything inside the agent noticing: it can
reach whatever the machine can reach, it can spend without a ceiling, and the key sits
next to the code it is spending on. Viltrum closes all three. The bill is how you check
that it did.

The agent runs in a machine of its own with `egress none`. A proxy on the same network is
its only route out, it holds the vendor key, it reserves before it allows, and it refuses
a call that would cross the budget instead of forwarding it. Every call lands as one JSON
line on a ledger kept on a disk that outlives the machine.

**Do this, see that, in about a minute:**

1. Open [viltrum.fast-wave.boxd.sh](https://viltrum.fast-wave.boxd.sh) and press **Spend one call**. The meter reserves, forwards to the vendor, counts the reply and writes a ledger line. Keep pressing: at the limit it declines and nothing is spent.
2. Clone the repo and run `make check`. 106 checks on the cap, the clamp, ten and a hundred parallel calls, the bill and the demo's throttle, with no cluster, no key and no network.
3. Run `make bill LEDGER=docs/runs/ledger-example.jsonl`. That is a real ledger from a recorded run, read back as a bill.

The wall itself needs a machine to demonstrate, so it is written down rather than clickable:

```console
$ curl -sS -m 5 https://api.openai.com/v1/models      # inside the agent's machine
curl: (7) Failed to connect to api.openai.com port 443
$ ping -c1 -W2 1.1.1.1
1 packets transmitted, 0 packets received
```

The same call through the one route the agent was given:

```console
$ curl -sS -m 20 http://10.64.0.2:8080/v1/chat/completions \
    -H 'content-type: application/json' \
    -d '{"model":"MiniMaxAI/MiniMax-M2.7","max_tokens":64,
         "messages":[{"role":"user","content":"say hi"}]}'
{"choices":[{"message":{"content":"hi"}}],
 "usage":{"prompt_tokens":44,"completion_tokens":40,"total_tokens":84}}
```

## The problem

A coding agent is given three things it should not be trusted with at once: a machine with
a network, a budget with no ceiling, and a key that can spend it.

- **Reach.** The agent can reach anything the machine can reach. A prompt injection, a bad
  tool call, or a dependency with a postinstall script all get the same network the agent has.
- **Spend.** There is no number until the invoice. A retry loop, a tool that pastes a whole
  repo into context, or ten parallel calls that each read the same running total can spend
  a month's budget in an afternoon.
- **The key.** It sits in an environment variable next to the code being generated, so a
  leaked key and a bad instruction are the same failure.

Gateways that only do the middle one are common, and most of them check a running total
before each call. That is the bug: ten calls that arrive together all read the same total
and the budget is drawn ten times over. Viltrum was built around that specific failure.

## What Viltrum does

Viltrum is a supervisor and a metering proxy for coding agents, in two Python files and no
dependencies outside the standard library.

- `viltrum.py` drives [virtax](https://github.com/boxd-sh/virtax) over its API: one network
  per run, a data disk for the ledger, a proxy machine, and an agent machine started with
  `egress none`.
- `proxy.py` runs in the proxy machine. It speaks the OpenAI chat shape and the Anthropic
  messages shape, holds the key, counts tokens from the vendor's own usage block in both
  directions, and writes one line per call.

It is not a fork of virtax, it has no token, and there is no hosted service: the wall, the
bill and the sleep are platform primitives that this design leans on deliberately.

Everything in this repository is Apache-2.0, including the supervisor, the proxy, the
adapter and the site. That is worth saying plainly because virtax itself is three licences:
its edge, meaning the SDK, the CLI, the API and the protocol, is Apache-2.0, and its core,
the virtual machine monitor and the control plane, is source-available under PolyForm
Noncommercial with a small-company exception. Nothing here depends on the noncommercial
part being open, and nothing here re-licenses it.

## How it works

1. The control plane creates a network, a ledger disk, a proxy machine and an agent machine.
2. The agent machine is started with `egress none`. The proxy is the only reachable address
   on its network, and the wall is the platform's rule, not a firewall this project maintains.
3. The vendor key lives in the proxy's environment. The agent holds a placeholder, and the
   proxy substitutes the real key upstream.
4. On each call the proxy **reserves** the reply the request declares, clamped to what is
   left, and holds that reservation under a lock until the call finishes.
5. A request that cannot be served inside the budget is **declined** before it is forwarded,
   and costs nothing. A request that asks for more than remains is **clamped** and the ledger
   says so.
6. The call is written to the ledger on the data disk: counts, cost, model, verdict, running
   totals. No prompt and no completion is stored.

## What the cap guarantees

- **One route out.** The agent's machine has `egress none`, enforced by the platform. Code the
  agent writes for itself is subject to the same rule.
- **The key is not in the agent.** Zero key variables and zero files matching a key pattern in
  the agent's machine; verified, not asserted.
- **The cap holds under load.** The reservation is held for the whole call, so ten simultaneous
  calls cannot spend the same budget ten times. Ten parallel calls against 200 tokens spent 60
  and refused 9, because each ask held room for the longest reply it could get. Before the fix
  they spent 600 and refused none.
- **An oversized reply is cut, not allowed.** Asking for 1000 tokens with 300 left spent 163 and
  was recorded with `clamped: true`.
- **A decline is free.** The call is refused before it is forwarded and nothing is spent.
- **The meter is not readable from inside.** `/state` answers on loopback only, so the agent
  cannot read its own remaining budget and plan around it.
- **The bill outlives the machine.** The ledger is on a data disk, not the machine's own
  filesystem. A second proxy on the same disk seeds its dollar total from the lines already
  there and continues the same bill.
- **A run can sleep and resume.** An idle machine hibernates with its process intact; a rewind
  point carries the log and the counter with it.

## Architecture

Two machines on one network, and the gap between them is the product.

```mermaid
flowchart LR
    CP["viltrum.py<br/>control plane"] -->|"virtax API"| NET["network"]
    NET --> PROXY["proxy machine<br/>egress all<br/>holds the key"]
    NET --> AGENT["agent machine<br/>egress none"]
    AGENT -->|"the only route"| PROXY
    PROXY -->|"counted"| VENDOR["vendor API"]
    PROXY -->|"one line per call"| LEDGER["ledger disk<br/>outlives the machine"]
```

The control plane talks to virtax over its API and nothing else. Scripts travel into the
machines base64-encoded so quoting survives the SSH layer. The proxy is a
`ThreadingHTTPServer` with a backlog of 128 and daemon threads, because the thing under test
is what happens when calls arrive at once.

`docs/ARCHITECTURE.md` has the request path and every decision with its reason.

## Claims, and where each one is checked

Every number below comes from a run in this repository, and each row names the file that
produced it. `make check` reproduces the local ones in about 90 seconds with no cluster and
no key.

| Claim | Result | Proof | Real or simulated |
| --- | --- | --- | --- |
| The wall holds both ways | egress all reaches HTTP and ICMP, egress none reaches neither | `test_all.py`, [cluster run](docs/runs/cluster-22-checks.txt) | real cluster, virtax 0.1.21 |
| Claude Code runs inside the wall and stops at the line | no way out, no key; it read the project, ran the failing tests and fixed them in 5 paid calls, then its next call was declined at 8,952 of 12,000 and it stopped | `live_claude.py`, [run log](docs/runs/claude-code-walled.txt), [ledger](docs/runs/claude-code-walled.jsonl) | real cluster, real Claude Code 2.1.358, real vendor (DeepSeek V4 Flash on Dahl) |
| A defect this repo found was fixed upstream | [2369](https://github.com/boxd-sh/virtax/issues/2369) closed, fixed in virtax 0.1.23 | the issue thread, [release 0.1.23](https://github.com/boxd-sh/virtax/releases/tag/v0.1.23) | upstream, not ours |
| The meter sees every call | 12 of 12 calls in the ledger | `test_all.py`, [cluster run](docs/runs/cluster-22-checks.txt) | real cluster, simulated upstream |
| The cap holds | 367 of 500 spent, 6 allowed, 6 refused | `test_all.py`, [cluster run](docs/runs/cluster-22-checks.txt) | real cluster, simulated upstream |
| An oversized ask is clamped | asked 1000 with 300 left, spent 163, `clamped: true` | `test_all.py`, [cluster run](docs/runs/cluster-22-checks.txt) | real cluster, simulated upstream |
| Parallel calls cannot overrun the cap | 10 calls against 200 tokens: 60 spent, 1 allowed, 9 refused | `test_all.py`, [cluster run](docs/runs/cluster-22-checks.txt) | real cluster, simulated upstream |
| The key is not in the agent | 0 key variables, 0 files matching a key pattern | `test_all.py` | real cluster |
| The meter is hidden | the agent's `GET /state` is refused | `test_all.py` | real cluster |
| Hibernate and wake keep the run | counter 11 before, 23 after | `test_all.py` | real cluster |
| The ledger agrees with the vendor | 44 in, 40 out, the vendor's own usage block | `live.py`, [the line](docs/LEDGER.md) | real vendor |
| Streaming is metered | every chunk relayed, ended in `data: [DONE]`, count from the usage event | `tests/local/test_stream.py` | simulated upstream |
| A point resumes rather than restarts | 25 lines, one first line, counter 13 to 25 | `test_all.py` | real cluster |
| The bill survives the proxy | first proxy 0.000177 USD, second 0.0002088 USD on one disk | `live_persist.py`, [the account](docs/LEDGER.md), [a later run](docs/runs/bill-survives.txt) | real cluster |
| The Anthropic shape works | text and a tool call against the real vendor, `reserved: 0` after | `tests/local/test_anthropic.py` | real vendor |
| Four copies race under one cap | 7 races, 6 clean, one not. Spent plus held never passed the cap, and met it exactly in the tight one | [all seven, with logs](docs/runs/races/README.md) | real cluster, real vendor |
| The local suite passes | 106 checks in about 90 seconds | [run log](docs/runs/local-checks.txt) | no cluster needed |
| A hundred calls at once | 100 calls against 400 tokens: 2 allowed, 98 refused, 98 spent | `tests/local/test_burst.py`, [run log](docs/runs/local-checks.txt) | simulated upstream |

![The live page in the Statement system, with the meter spending a real call](docs/img/hero.png)

## Repository layout

| Path | What it is |
| --- | --- |
| `viltrum.py` | the control plane: network, disks, machines, ledger reader |
| `proxy.py` | the meter, the cap and the ledger, running inside the proxy machine |
| `anthropic_adapter.py` | messages to chat translation, tool calls and streams both ways |
| `bill.py` | reads a ledger and prints the bill, exits non-zero when it does not reconcile |
| `harness.py` | the test rig: one primitive for a machine run, with cleanup |
| `test_all.py` | the platform guarantees, one check each, needs a cluster |
| `selftest.py` | the rig testing itself, needs a cluster ([9 of 9](docs/runs/harness-9-checks.txt)) |
| `live_claude.py` | Claude Code inside the wall with a small cap, needs a cluster and a vendor key |
| `race.py` | one read, four copies, one cap: [the race](#race-several-tries-under-one-cap), needs a cluster and a vendor key |
| `race_proxy.py` | the proxy for a race: who is calling, each copy's instruction, who is stopped |
| `race/` | the prepared project, the four instructions, and what runs inside the agent's machine |
| `cluster-run.sh` | every check that needs a cluster, in one go. It clears the cluster first |
| `tests/local/` | 106 checks that need no cluster and no key |
| `demo.py` | serves the site and forwards `/api/ask` to the proxy |
| `site/` | the page, the docs, the terms and privacy pages, the design tokens |
| `docs/` | architecture, threat model, ledger, runbook, recorded runs |

## Run it locally

Two ways in. The proxy alone needs no cluster and no virtax.

```console
$ UPSTREAM=https://your-vendor/v1 API_KEY=sk-... CAP_TOKENS=500 \
    LEDGER_PATH=./runs/ledger.jsonl python3 proxy.py
$ ANTHROPIC_BASE_URL=http://127.0.0.1:8080 ANTHROPIC_AUTH_TOKEN=x claude
```

The public demo runs the proxy under `demo-supervise.sh`, which restarts it on the hour so the
token budget refills and restarts it within a second if the process dies. The demo server
throttles a visitor to fifteen calls per ten minutes, because the endpoint spends real tokens:

```console
$ ./demo-supervise.sh      # the proxy, 2500 tokens an hour, small so you can reach the line
$ python3 demo.py          # the page on :8000, fifteen calls per visitor
```

The whole supervisor needs a Linux host with KVM and virtax installed, which `deploy.md`
takes you through:

```console
$ export VIRTAX_API=<host> VIRTAX_API_KEY=$(cat .virtax-state/api-key)
$ python3 viltrum.py --cap 500 --upstream https://inference.dahl.global \
    --model MiniMaxAI/MiniMax-M2.7 --api-key-file ./upstream.env
```

`viltrum.py` creates the network, the ledger disk and the proxy machine, then starts the agent
machine with `egress none`. When the run ends the ledger disk stays, with the bill on it.

## Tests

| Command | What it covers | Needs |
| --- | --- | --- |
| `make check` | 106 checks: the cap, the clamp, ten and a hundred parallel calls against one budget, slow and broken replies, the ledger shape, no prompt text stored, a second proxy continuing the bill, the rules of the race, the bill command, the Anthropic adapter, the demo's throttle | nothing |
| `python3 selftest.py` | 9 checks on the rig itself | a cluster |
| `python3 test_all.py` | 22 checks on the platform guarantees | a cluster |
| `make bill LEDGER=...` | reconciles a ledger and exits non-zero when the numbers disagree | a ledger file |

CI runs `make check` on every push to `main`.

## Guides

### Point Claude Code at the proxy

```console
$ ANTHROPIC_BASE_URL=http://<proxy-ip>:8080 ANTHROPIC_AUTH_TOKEN=not-a-real-key claude
```

Claude Code posts to `/v1/messages`; the adapter translates the request and the reply,
including tool calls and streams. The token you pass is a placeholder.

This was run for real inside the wall. The last lines of [the log](docs/runs/claude-code-walled.txt):

```console
CLAUDE uses Edit: /work/slug.py
CLAUDE says: API Error: Request rejected (429) · Viltrum: this run's budget is spent, so the call was not sent.
TESTS after the run: OK
```

It was given two jobs and a cap too small for both. It finished the first, then met the line.
It stopped with 3,048 tokens unspent because its next call could have cost more than that. The
vendor was full for the first four tries, which cost nothing.

### Point an OpenAI-shaped client at it

```console
$ OPENAI_BASE_URL=http://<proxy-ip>:8080/v1 OPENAI_API_KEY=not-a-real-key python3 your_client.py
```

### Read the bill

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
rates   from the proxy's PRICES_JSON when the line was written, not the vendor's published rate
```

It exits non-zero when the numbers disagree, when a call went over the cap, or when a line
cannot be parsed, so it works as a check in a script as well as a receipt.

### Rewind a run

A point is a machine's memory and disks at one instant, and a machine made from one carries
on from there. A machine's log is part of what a point captures, so a machine started from a
point begins with the lines its source had already written; the lines after those are the ones
that tell. A restarted command shows a second first line, a resumed one does not.

```bash
P=$(vx machine capture "$M" --name mid-run --json | jq -r .id)
vx point wait "$P"
PD=$(vx point get "$P" --json | jq -r '.disks[0].id')
CD=$(vx disk copy "$PD" --name rewound --json | jq -r .id)   # a point's disks are frozen: copy one
vx disk wait "$CD"
vx machine create "$CD" --point "$P" --net eth0="$NET" --egress eth0=none --name rewound
```

Say `--egress eth0=none` again, even though the source had it. On virtax 0.1.21 a machine made
from a point without it gets the whole internet, whatever its source had.

### Race several tries under one cap

```console
$ python3 race.py --cap 600000 --out runs
```

Claude Code reads a small project with a real bug, once. virtax captures its machine while it
runs, and four copies carry on from that instant, each told a different way to repair the bug.
Every copy is made with `--egress eth0=none`, and the reading and all four spend from one cap.
The first copy whose repair passes the tests wins. The tests are run again from the host with
untouched test files, three times, so a lucky pass doesn't count. Then the others are stopped. A
copy that hasn't changed anything yet gets to finish its first edit, and is stopped then.

A stopped copy's open call can't be taken back from the vendor, which goes on writing and
billing. The proxy reads it to its end, charges what the vendor counted, and only then gives back
the rest of the hold. If the vendor never gives a count, the whole hold stays charged.

The command ends with seven checks and exits non-zero unless all of them hold. It makes its own
network, machines, disks and points, and removes only those.

### Deploy it

`deploy.md` goes from a bare server to a running supervisor, including the two firewall rules
that egress needs on a host whose `FORWARD` policy is `DROP`. That step is required, not a
footnote: virtax 0.1.21 and 0.1.22 cut those machines off without saying anything, and 0.1.23
warns in the worker log but leaves the fix to you. The guide ends with a check that proves
egress works before anyone runs a match.

## Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `CAP_TOKENS` | `500` | token budget for this proxy process; a new process starts a new budget |
| `UPSTREAM` | none | vendor base URL, no trailing slash |
| `API_KEY` | none | the vendor key, held only here |
| `LEDGER_PATH` | `/tmp/ledger` | where the ledger is appended; put it on a disk that outlives the machine |
| `PRICES_JSON` | `{}` | model to `[dollars per million in, dollars per million out]` |
| `MODEL_MAP` | `{}` | maps a requested model name to the vendor's model |
| `RESERVE` | `4096` | the reply a call may have when it names no limit; it is held and sent to the vendor |
| `FALLBACKS` | `[]` | other vendors to try when the first is full or down, a JSON list of `{"url", "model", "key_env", "timeout", "options"}` |
| `FIRST_TIMEOUT` | `UPSTREAM_TIMEOUT` | seconds the first vendor may stay silent before the next is tried |
| `HOST_ADDR` | `0.0.0.0` | address to listen on; use `127.0.0.1` on a machine with a public address |
| `INPUT_OVERHEAD` | `128` | input tokens held for what the vendor adds to a prompt |
| `CHAT_LIMIT_FIELD` | `max_tokens` | the output limit this vendor obeys; `max_completion_tokens` for api.openai.com |
| `UPSTREAM_TIMEOUT` | `180` | seconds a vendor may go without writing anything before the call is abandoned; a reply still being written is left alone |
| `REPLY_TIMEOUT` | 5 x `UPSTREAM_TIMEOUT` | seconds one whole reply may take, for a vendor that drips for ever |
| `CLIENT_TIMEOUT` | `20` | seconds a client may leave its reply unread before the proxy stops writing to it and only counts |
| `PING_EVERY` | `10` | seconds between signs of life to a Messages client while the model thinks |
| `FULL_WAIT` | `0` | seconds to wait when a vendor says it is full, before the next route is tried |
| `VENDOR_OPTIONS` | `{}` | fields added to every call, for a switch only this vendor has; no limit can be raised with it |
| `PORT` | `8080` | listen port |

A model with no rate is left unpriced on purpose: `cost_usd` is `null` and the dollars do not
move. A made-up rate is worse than a missing one.

## Limits

- **Prices ship as example rates.** The mechanism is real and the bill reconciles; the rate for
  your vendor is yours to set.
- **No install script.** `deploy.md` is the install script.
- **No web UI for the ledger.** The ledger is a file, and `bill.py` reads it.
- **The vendor in the demo is one endpoint.** The Anthropic shape is exercised against the real
  vendor for text and for a tool call; a second vendor is not.
- **The name is a codename.** Viltrum is from a comic and nothing is published under it as a
  package or a domain. If it ever ships, the rename is a find and replace.

## Built on virtax

The wall, the bill and the sleep are platform features, and the design leans on them hard
enough that swapping the platform out would break the promise rather than change a vendor.

| What Viltrum needs | What virtax provides |
| --- | --- |
| a machine with no route to the internet | `egress none`, a platform rule |
| a bill that outlives the machine | a data disk the proxy mounts and every later machine can read |
| an idle agent that stops costing a worker | hibernate and wake, with the process intact |
| a run that resumes rather than restarts | points, carrying memory, disks and the log |

Three defects found while building this are filed upstream with reproductions:
[2189](https://github.com/boxd-sh/virtax/issues/2189) points and logs,
[2200](https://github.com/boxd-sh/virtax/issues/2200) the single-node install, and
[2369](https://github.com/boxd-sh/virtax/issues/2369) egress dropped under a `DROP` forward
policy. 2369 was fixed in virtax 0.1.23, which now logs when the host's rules drop what
machines send out; this repository runs on 0.1.21, so `deploy.md` carries the two rules that
make egress work there. `deploy.md` carries the workaround for the other two.

## What is new

Written during the hackathon, on top of virtax rather than inside it:

- **A race under one cap.** `race.py` captures a live Claude Code after it has read the project,
  starts four copies from that moment with `egress none`, and holds the reading and all four to one
  budget. A stopped copy's open call is read to its end and charged at the vendor's count before
  the rest of its hold goes back. Seven races, six clean,
  [all seven logged](docs/runs/races/README.md).
- **The cap reserves instead of checking.** A gateway that reads a running total before each
  call lets simultaneous calls spend the same budget again. This one holds the reservation
  under a lock for the whole call, which is what makes ten parallel calls land on 60 of 200
  instead of 600.
- **One proxy, two shapes.** `anthropic_adapter.py` translates messages to chat and back,
  including tool calls and streams, so Claude Code points at the same meter an OpenAI client
  does.
- **Two counters on one bill.** The token cap is per run and the dollars are per ledger, so a
  second proxy on the same disk keeps the money and gets a fresh budget. `bill.py` reconciles
  the result and exits non-zero when it does not add up.
- **A wall that is the platform's rule.** The agent is started with `egress none`, so the
  refusal comes from virtax, not from anything this repository maintains.
- **Three defects found in virtax and filed with reproductions:** 2189, 2200, 2369.
  The third was closed by the maintainer and fixed in 0.1.23, which now logs when the host's
  own rules drop what machines send out.

## Built for

The virtax holiday hackathon, December 2026. Everything in this repository was written inside
that window. Apache-2.0, see `LICENSE`.

The deeper documents are [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md),
[`docs/THREAT_MODEL.md`](docs/THREAT_MODEL.md), [`docs/LEDGER.md`](docs/LEDGER.md) and
[`docs/RUNBOOK.md`](docs/RUNBOOK.md). The visual system behind the page is
[`DESIGN.md`](DESIGN.md).
