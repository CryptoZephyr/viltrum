# Viltrum video script

[Watch it](https://youtu.be/WGHTsjJU11A), 1:58. Written for someone who has never heard of Viltrum.
Drawn scenes, recorded runs and sped-up waiting are all labelled on screen. The voice is generated
(Kokoro `am_michael` at 1.10), with captions burned in, 1920x1080 at 30 fps.

The races ran on one small project we prepared. No race was run for the video: both come from the
logs in [runs/races](runs/races/README.md).

## 1. The problem (0:00 to 0:10)

- **Show:** Drawn example: one agent asking the AI again and again, and the count of paid questions climbing overnight.
- **Say:** "AI agents cost money. Every time one asks the AI something, you pay. Leave it running on its own, and it can keep spending while you sleep."

## 2. Why it's hard (0:10 to 0:26)

- **Show:** Drawn example: 10,000 tokens left, four agents each taking 4,000, and a bar running 6,000 past the limit.
- **Say:** "Now run four at once. You have ten thousand tokens left. Tokens are how AI use is counted. Each agent checks, sees enough, and spends four thousand. That's sixteen thousand. You're over, and every one of them checked."

## 3. Viltrum (0:26 to 0:39)

- **Show:** Drawn: four agents, then Viltrum, then the AI. Three requests are set aside and the fourth is told no.
- **Say:** "Viltrum fixes that. It puts your agents on an allowance. Every request has to go through it. It sets the tokens aside first, and if there aren't enough left, it says no."

## 4. Live (0:39 to 0:51)

- **Show:** The live site, real presses, until the page really declines at 2,282 of 2,500. Waiting is sped up and labelled.
- **Say:** "Here it is, live. I press the button, a real AI answers, and the meter goes up. I keep pressing, and when the allowance runs out, it says no."

## 5. The test (0:51 to 1:08)

- **Show:** Drawn: one agent reading a project with 2 of 3 tests failing, then four copies, then the internet cut off.
- **Say:** "Then we gave it a harder test. Claude Code reads a small project with a bug in it. virtax copies that running machine four times, and each copy tries a different fix. virtax also cuts them off from the internet, so Viltrum is their only way out."

## 6. The race (1:08 to 1:26)

- **Show:** Race 6 replayed from `docs/runs/races/race-6.txt` at 12 times speed, then 2.5, then normal. The speed is on screen.
- **Say:** "This is a recording of a real race, sped up. Four copies, one shared allowance. Copy four says it fixed the bug. We run the tests again ourselves, and they pass. Copy four wins, and the others are stopped."

## 7. The proof (1:26 to 1:38)

- **Show:** Race 4, numbers from `docs/runs/races/race-4.txt`: 40 refusals, counting repeat tries, and 130,000 of 130,000.
- **Say:** "In another race, we made the allowance tight. Viltrum said no forty times. They reached the limit exactly, and never went over. One copy still fixed the bug."

## 8. Results (1:38 to 1:49)

- **Show:** All seven races from their logs: the most used or set aside against each limit, and race 3 marked not clean.
- **Say:** "We ran seven races, and none went over the limit. Six were clean. In the other, one copy was stopped before it had changed anything. Every log is public."

## 9. Close (1:49 to 1:58)

- **Show:** The name, the promise, the address and the repo.
- **Say:** "Viltrum. Put your agent on an allowance. It's open source, and built on virtax."
