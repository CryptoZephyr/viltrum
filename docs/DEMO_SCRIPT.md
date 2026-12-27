# Viltrum demo video script

Approved script, about 2:20. Voice: Kokoro `am_michael` at 1.10, 0.7 s between scenes, burned-in
caption per scene, 1920x1080 at 30 fps. Nothing in this cut is a mockup: the page scenes are stills
taken during one real session against the real vendor, and the wall scene says on screen that it is
a recorded run.

## 1. Story

- **Show:** The meter mid-spend, 900 of 2500.
- **Say:** "We gave a coding agent a cap of two hundred tokens and fired ten calls at once. It spent six hundred. Every call read the same running total and took it."

## 2. Why that happens

- **Show:** The claim card: ten parallel calls, before and after.
- **Say:** "That is how most gateways do it. They check what is left, then forward. Two calls that arrive together both see the same number. A cap that checks is not a cap."

## 3. What Viltrum is

- **Show:** The live page hero, meter at zero.
- **Say:** "Viltrum puts the agent on an allowance. A hard token cap the proxy holds for the whole call, and a bill written to a disk that outlives the machine."

## 4. The line, live

- **Show:** The real page. Three real clicks, meter climbing, then the refusal at 2425 of 2500.
- **Say:** "Each click is a real call through the same proxy the agent uses. The meter reserves before it forwards, counts what came back, and writes one line. Keep going, and at the line it declines, and nothing is spent."

## 5. The wall

- **Show:** The cluster log, labelled "Recorded run, virtax 0.1.21".
- **Say:** "The wall is not ours. The machine is created with egress none, so virtax refuses the connection, not a firewall script we maintain. This is a recorded run: the open internet fails from inside, and the same call through the proxy answers."

## 6. The bill

- **Show:** One ledger line, then the bill read back from it.
- **Say:** "Every call is one JSON line on the data disk. Restart the proxy and the bill continues from where it stopped, because the money is on the disk, not in the process."

## 7. The proof

- **Show:** Three measured rows, held about six seconds: 193 of 200 at ten calls, 285 of 400 at a
  hundred, 495 of 500 serial. Source under them: `tests/local/test_proxy.py`, `test_burst.py`.
- **Say:** "The cap holds when calls arrive together. Ten parallel calls against two hundred spend a hundred and ninety three. A hundred against four hundred spend two hundred and eighty five. The reservation is held under a lock for the whole call."

## 8. Outside evidence

- **Show:** The issue, closed, with the release tag on screen: virtax issue 2369, fixed in 0.1.23.
- **Say:** "The silent cut-off we found on a host with a drop policy was closed upstream and fixed in their next release. Three reports, all closed, one shipped."

## 9. Close

- **Show:** Wordmark, tagline, URL, Apache-2.0.
- **Say:** "Put your agent on an allowance. Open source, Apache two point oh, running at viltrum dot fast wave dot boxd dot sh."

## Honesty rules

- Every number on screen comes from the claim table in `README.md`. Check each one before rendering.
- The wall is a recorded run and says so on screen. It is never implied to be live in this cut.
- The dollar rates are the proxy's configured rates, not the vendor's published ones. Do not claim
  a price on screen.
- The demo runs a 2500 token budget on purpose, so a visitor can reach the line in a few clicks.
- No claim about users, revenue or adoption. There are none.

## Numbers in this cut

| Shown | Value | Source |
| --- | --- | --- |
| spend against cap, ten calls | 193 of 200, 4 allowed, 6 refused | `tests/local/test_proxy.py` |
| spend against cap, a hundred calls | 285 of 400, 5 allowed, 95 refused | `tests/local/test_burst.py` |
| spend against cap, serial | 495 of 500, 8 allowed, 4 refused | `test_all.py` |
| the live run in scene 4 | 2425 of 2500, 8 allowed, 2 refused | recorded 27 Dec 2026 |
| local suite | 31 checks | `make check` |
| upstream | issue 2369 closed, fixed in 0.1.23 | `boxd-sh/virtax` |
