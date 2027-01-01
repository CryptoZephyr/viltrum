# Every race that was run

All on a live virtax 0.1.21 cluster on 2027-01-01, with `race.py`, Claude Code 2.1.358 and two
models from one vendor. Each has its whole log and its ledger here. Tokens are the vendor's own
counts.

| Race | Cap | Checks | Winner | Reading | Spent | Most spent and held |
| --- | --- | --- | --- | --- | --- | --- |
| [1](race-1.txt) | 600,000 | 7 of 7 | copy 3 | 23,006 | 113,858 | 189,787 |
| [2](race-2.txt) | 600,000 | 7 of 7 | copy 1 | 25,578 | 200,386 | 251,680 |
| [3](race-3.txt) | 600,000 | 6 of 7, not clean | copy 4 | 22,266 | 132,749 | 204,777 |
| [4](race-4.txt) | 130,000 | 7 of 7 | copy 3 | 21,704 | 114,352 | 130,000 |
| [5](race-5.txt) | 600,000 | 7 of 7 | copy 3 | 23,121 | 113,299 | 181,891 |
| [6](race-6.txt) | 600,000 | 7 of 7 | copy 4 | 25,548 | 109,432 | 185,293 |
| [7](race-7.txt) | 600,000 | 7 of 7 | copy 1 | 32,176 | 147,895 | 207,213 |

- **Race 3** failed because a copy was stopped two seconds before its first answer, so it had
  changed nothing. From race 5 on, a copy with no edit yet may finish its first one. No race has
  needed that yet: in 5, 6 and 7 every copy had an edit in when the winner was found. It is covered
  by local tests only.
- **Race 4** is the one that pressed on the cap. It reached 130,000 exactly and refused 40 calls.
- **A stopped copy's running call** was charged at the vendor's count in races 3, 5, 6 and 7. In
  the others nothing was running at the vendor when the copies were stopped.
- **An attempt** means the copy changed `proxy.py`. Some were stopped before their repair was done.
- **Nothing here compares a race with four separate runs**, so these numbers say nothing about
  being faster or cheaper.
