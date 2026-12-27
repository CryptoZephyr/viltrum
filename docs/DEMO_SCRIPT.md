# Viltrum demo video script

Approved script, 2:08. Voice: Kokoro `am_michael` at 1.10, 0.7 s between scenes, one burned-in
caption per scene, 1920x1080 at 30 fps. Nothing here is a mockup: the page scenes are stills taken
during one real session against the real vendor, with a drawn cursor on the real clicks, and the
wall scene says on screen that it is a recorded run.

## Spine

- **Problem.** A cap that checks a running total, then forwards. Ten calls that arrive together
  read the same total and the budget is drawn ten times over.
- **Solution.** A proxy that holds the reservation for the whole call, in a machine with no other
  route out, writing one ledger line per call to a disk that outlives the proxy.
- **Proof.** The live page refusing at 2425 of 2500, the cluster log, the bill, and three measured
  runs under load.
- **Setup stops.** Three: the claim, the meter, the line. No account, no install.
- **Close.** The tagline, the URL, the licence, and the platform named once more.

## 1. The failure (0:00 to 0:09)

- **Show:** The meter mid-spend, 900 of 2500, slow zoom to the drawn figure.
- **Say:** "Say you hand a coding agent a key and a job. We gave one a cap of two hundred tokens
  and fired ten calls at once. It spent six hundred."

## 2. Why (0:09 to 0:20)

- **Show:** Card: before the fix 600 of 200, after 193 of 200.
- **Say:** "That is how most gateways work. They check what is left, then forward. Two calls that
  arrive together both see the same number. A cap that checks is not a cap."

## 3. The product (0:20 to 0:30)

- **Show:** The live page hero, meter at zero, zoom to the meter.
- **Say:** "Viltrum puts the agent on an allowance. A hard token cap the proxy holds for the whole
  call, and a bill written to a disk that outlives the machine."

## 4. virtax, in its own words (0:30 to 0:49)

- **Show:** Card of the four primitives, each with what it does here, and the tooling line.
- **Say:** "It runs on virtax, which supplies the parts that make this hold. Egress none, so the
  machine has no route out. A data disk, so the bill outlives it. Hibernate and wake, so a run
  costs nothing while it waits. And points, so a resumed run carries on. We drove it all through
  the vx command line."

## 5. The line, live (0:49 to 1:03)

- **Show:** The real page. Three real clicks with a drawn cursor and a click ring, zoomed to the
  button and the meter, then pulled back to the full page for the refusal at 2425 of 2500. Tag on
  screen: "seven more clicks, then the line".
- **Say:** "Each click is a real call through the same proxy the agent uses. The meter reserves
  before it forwards, counts what came back, and writes one line. Keep going, and at the line it
  declines, and nothing is spent."

## 6. The wall (1:03 to 1:20)

- **Show:** The cluster log, title bar "make test-all · virtax 0.1.21 · recorded run", slow zoom on
  the two wall lines.
- **Say:** "The wall is not ours. The machine is created with egress none, so virtax refuses the
  connection, not a firewall script we maintain. This is a recorded run: the open internet fails
  from inside, and the same call through the proxy answers."

## 7. The bill (1:20 to 1:31)

- **Show:** One ledger line, the bill read back from it, and the two-proxy total.
- **Say:** "Every call is one JSON line on the data disk. Restart the proxy and the bill continues
  from where it stopped, because the money is on the disk, not in the process."

## 8. The proof (1:31 to 1:46)

- **Show:** Three measured rows held whole, with the test files named under them. No zoom: the
  proof is read in one piece.
- **Say:** "The cap holds when calls arrive together. Ten parallel calls against two hundred spend
  a hundred and ninety three. A hundred against four hundred spend two hundred and eighty five.
  The reservation is held for the whole call."

## 9. Upstream (1:46 to 1:56)

- **Show:** Issue 2369, closed, fixed in 0.1.23, what changed.
- **Say:** "The silent cut off we found on a host with a drop policy was closed upstream and fixed
  in their next release. Three reports, all closed, one shipped."

## 10. Close (1:56 to 2:08)

- **Show:** Wordmark, tagline, URL, licence, "on virtax". Held after the last line.
- **Say:** "Put your agent on an allowance. Open source, Apache two point oh, on virtax, at
  viltrum dot fast wave dot boxd dot sh."

## Honesty rules

- Every number on screen comes from the claim table in `README.md`. Check each one before rendering.
- The wall is a recorded run and says so on screen. It is never implied to be live in this cut.
- The clicks are real clicks; the cursor is drawn where the real pointer was, and no click is
  implied that did not happen.
- The demo runs a 2500 token budget on purpose, so a visitor can reach the line in a few clicks.
- The dollar rates are the proxy's configured rates, not the vendor's published ones.
- No claim about users, revenue or adoption. There are none.

## Numbers in this cut

| Shown | Value | Source |
| --- | --- | --- |
| before the fix, ten calls | 600 spent of 200, 0 refused | `tests/local/test_proxy.py` history |
| after the fix, ten calls | 193 spent of 200, 4 allowed, 6 refused | `tests/local/test_proxy.py` |
| a hundred calls | 285 spent of 400, 5 allowed, 95 refused | `tests/local/test_burst.py` |
| serial | 495 spent of 500, 8 allowed, 4 refused | `test_all.py` |
| the live run in scene 5 | 2425 of 2500, 8 allowed, 2 refused | recorded 27 Dec 2026 |
| local suite | 31 checks | `make check` |
| upstream | issue 2369 closed, fixed in 0.1.23 | `boxd-sh/virtax` |
