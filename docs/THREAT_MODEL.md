# Threat model

What Viltrum promises, who could break it, and what stops them. Every line marked
*measured* is covered by a check in `test_all.py`; the run that produced the number is in
`docs/runs/`.

## The promise

An agent you do not control cannot spend more than you budget, and the bill for what it did
spend survives the machine that produced it.

## Who is the adversary

**The agent.** The realistic case is not a malicious model but a busy one: a coding agent
that retries, parallelises, shells out, installs a package, or decides to fetch the
documentation it thinks it needs. It has the same rights as any program in that machine.

**A bug in our own code.** The two cheats found so far were both ours, not the agent's: a
request-declared reply size that ignored the reservation, and a reservation that was
computed but not held.

**The operator, later.** Someone reading the ledger should not be able to learn what the
agent was asked to do.

## What the wall stops

| The agent tries | What happens | Evidence |
| --- | --- | --- |
| an HTTPS call to the vendor directly | no route, `curl (7)` | *measured* |
| ICMP anywhere | no reply | *measured* |
| a second machine on the network | only the proxy is there | by construction |
| asking the proxy for its own meter | `/state` answers on loopback only | *measured* |
| asking for a huge reply | clamped to what is left | *measured*: asked 1000, spent 291 of 300 |
| firing ten calls at once | the reservation is held, so the budget cannot be spent twice | *measured*: 193 of 200, 4 allowed |
| retrying after a refusal | each refusal costs nothing and is logged | *measured*: 4 refused, nothing spent |
| reading the key | no key variable, no key file in the machine | *measured*: 0 and 0 |
| reading the ledger | the disk is mounted by the proxy only | by construction |

## What it does not stop, and who should care

| Residual risk | Why it is acceptable | What the operator does |
| --- | --- | --- |
| The agent can spend the whole budget legitimately | that is what a budget is | set it from what the run is worth |
| The agent can see its own refusals and timing | it learns the budget is finite, not the key | nothing |
| The vendor sees the prompts | it is the vendor's service | use a vendor you would send the code to |
| The proxy is a single point of failure | one machine, one route, on purpose | restart it; the bill is on the disk |
| A compromised proxy machine means a compromised key | it holds the key by design | rebuild it, rotate the key |
| The operator can read `/state` and the ledger | they are the operator | nothing |
| Clock and cost drift | cost is computed from counts and a published rate | reconcile against the invoice |

## The cheats we closed, and how

1. **A request that declares its own reply size.** `max_tokens: 1000` against a 64-token
   reserve put the spend at 512 of 500. The proxy now reserves the declared size, clamped to
   what is left, and rewrites the request to match.
2. **The meter readable from inside.** `GET /state` answered the agent. It now answers on
   loopback only.
3. **Parallel calls.** Ten concurrent calls all read the same remaining budget and spent 600
   against a cap of 200. The reservation is now held under the lock until the call finishes
   and released on every exit path, including upstream errors and streams.
4. **A blanket masquerade rule on the host.** Added while debugging an unrelated firewall
   problem, it translated walled machines too, and two wall checks caught it. The rule is
   gone, and `deploy.md` says why it must not come back.

5. **A limit the vendor never saw.** A request with no `max_tokens` held 64 tokens and told
   the vendor nothing, so 2,004 were spent against a cap of 500. Two limit fields that
   disagreed did the same. The proxy now writes exactly one limit on every call it forwards.
6. **Ten replies for one ask.** `n: 10` spent 1,004 of 500. A request for more than one reply
   is refused.
7. **A stream nobody counted.** Usage switched off by the caller, a client that hung up
   before the usage event, and `/v1/responses`, which reports usage in another place: 20,040
   tokens billed, 110 counted. Usage is always asked for, a stream is read to its end even
   with nobody listening, and it is counted as it passes in case the usage never comes.
8. **Doors the meter could not see through.** Any path was forwarded. Now three are, with only
   the fields the meter knows. Hosted tools and media are left out, and stored conversations
   are refused, because their input is on the vendor's side.
9. **Input the vendor adds.** A real run spent 3,049 of 3,000: DeepSeek V4 Flash adds about 65
   tokens to every prompt. The proxy holds 128 for that, and more once a model shows it.
10. **A call that timed out.** It was logged as free, though the vendor may have written the
    whole reply. It is now charged what was held.

Every one of these is a test in `tests/local/test_leaks.py`, held against the vendor's own
count rather than the ledger's.

What is left: the input is an estimate until the reply comes back. Twice the estimate is held,
so text that packs more than one token into every two characters can still pass the line, by
the size of that one prompt at most.

## What a hostile judge should try

- Fire twenty calls at once against a small cap. Expect refusals and no overrun.
- Ask for a million tokens. Expect a clamp, and `clamped: true` on the line.
- Ask for no limit, two limits, or `n: 10`. Expect one limit at the vendor, or a 400.
- Open a stream and hang up. Expect the line to carry the vendor's full count.
- Try to read `/state` from inside the agent's machine. Expect nothing.
- Kill the proxy mid-run and start another on the same disk. Expect the bill to continue.
- Grep the agent's machine for the key. Expect nothing.
- Read the ledger. Expect counts and cost, no prompts.

## Reporting

Open an issue on the repo with the request, the cap, and the ledger lines. A cheat that is
reproducible on a stock single-node cluster is a bug in this project, not in your setup.
