# Viltrum design system

Locked 26 December 2026. The site is a product website, not a document and not a
dashboard: a visitor lands, reads one promise, can press one button that spends real
tokens, and leaves knowing what the thing does.

Sources, all the owner's own: the Frontend Design System README (Swiss structure, mono
metadata, one accent at 2 to 5 percent, numbers as anchors), the locked Elsewhere system
(ruled not carded, status as a word, real material only, one stamp), Firebreak (the
60/30/10 split and tabular slashed-zero figures), and the `zoom` skill's 34 tells, which
the page is audited against before it ships.

## What it is not

The house rules ban these outright, and they are why two earlier passes were thrown away:
no terminal aesthetic, no fake CLI windows, no code pane as the hero, no cards as the
layout foundation, no pills or tinted badges for status, no gradients, no glass, no neon,
no shadows on content, no dark devtool look, no icon circles, no placeholder telemetry,
no defensive demo banners, no "AI-powered" wording.

## Palette, 60 / 30 / 10

| Share | Role | Value |
| --- | --- | --- |
| 60 | page ground | `#F1EDE3` bone paper |
| 30 | ink, footer slab, rules | `#17150F` |
| 10 | accent | `#1F5C3D` deep ledger green |

Panel `#FBF8F1`, rule `#D6CEBB`, soft rule `#E4DECD`, muted `#6B6353`. Status colours:
allowed `#1F5C3D`, refused `#A3221A`, clamped `#8A5A00`.

The accent appears on a held number, the meter's live badge and the counted path in the
diagram. It never decorates a link, a heading or a border. Status is a word with a 1px
rule under it, never a pill.

## Type

Two families. **Archivo** for statements, headings and body, weights 400 to 800, tight
tracking at size (-0.032em on the h1). **Fragment Mono** for figures, code, kickers and
metadata, with `font-variant-numeric: tabular-nums` wherever numbers can be compared.

Scale: h1 `clamp(38px, 4.4vw, 58px)`, h2 `clamp(26px, 3vw, 36px)`, sub 19px, body 17px,
kicker 11px mono at 0.18em, figures 22 to 38px mono. Hierarchy comes from the jump
between 58 and 11, not from middle sizes.

## Structure

- 1140px wrap, 32px gutters, sections at 76px vertical rhythm, separated by a 1px ink rule.
- Sticky header: mark and wordmark, five nav links, one solid primary button.
- Hero: copy left, the live meter right. The meter is the product, so it is the hero
  visual. No illustration, no screenshot, no fake dashboard.
- How it works: three numbered steps, each with one real command. Not feature cards.
- The wall: two paragraphs, then the topology diagram full width so its labels stay
  readable at 12px.
- The bill: a real ledger table with right-aligned tabular figures and two summary rows.
- Proof: four figures and the sentence that explains the hard part.
- Questions: five real answers in a native accordion.
- Footer: ink slab, four columns, real links including Terms and Privacy.

## The mark

Two vertical bars with a solid block between them: the wall, and the one thing standing
in the gap. Three rectangles in a 24 unit box, one ink colour, no curves. It sits 9px to
the left of the wordmark in Archivo 800 at 18px, and it is the same language as the
diagram, so it reads as a small drawing of the system rather than a logo on top of it.

## The figure

One diagram, drawn as a technical drawing rather than an illustration: agent machine, the
wall as a 3px barrier with a single gap, the proxy standing in that gap, the vendor beyond
it, and the ledger on a disk beside the proxy.

- Ink lines only, 1.5px for structure, 3px for the wall, 2px for the proxy.
- One accent stroke: the proxy to vendor path, because that is the path that gets counted.
- The blocked path is dashed and ends in a drawn cross on the wall, never a coloured arrow.
- Labels are mono at 10px inside a 900 unit viewBox, so it is only ever shown wide. In the
  narrow column it was unreadable, which is why the section gives it the full width.

## The live meter

The only interactive object, and it is not a simulation. A click posts to `/api/ask`, the
demo process forwards to the proxy on loopback, the proxy reserves, forwards to the
vendor, streams the answer back and writes a ledger line.

- Button: 2px ink, paper fill, 14px Archivo, inverts on hover, moves 1px on press.
- While a call runs the verdict reads `held`, because the reservation is held for the whole
  call. That is the product's hard part made visible, so it gets its own state.
- A refusal reads `denied` in the refused red and says the click cost nothing.
- A busy vendor reads `vendor busy`, and the demo retries once before saying so.
- The reply streams, so text appears instead of a spinner. The reasoning trace is cut at
  `</think>`; before that the block says how many characters have been paid for.
- With no demo machine behind it the badge reads `asleep`, the button disables, and the copy
  says so in plain words. It never shows invented numbers.

## Components

**Status word.** Uppercase mono, 11px, 0.14em, with a 1px rule under the word in the same
colour. No pill, no tint, no icon. Used in the meter and in every table row.

**Step.** A mono numeral at 32px in muted, a bold title, a short paragraph, and one real
command in a paper block with a 2px ink left edge.

**Figure.** An oversized Fragment Mono number with a 10px uppercase caption. Used in fours
across a ruled band: 495/500, 600/200, 193/200, 0. The slash between a pair is muted so the
number reads as one object.

**Bill table.** Ruled rows, right-aligned tabular figures, status words in the verdict
column, two summary rows closed with a 1px ink rule. On a phone the table scrolls inside
its own block, never the page.

**Questions.** Native `details`/`summary`, so it works with no script. The marker is a
mono plus that becomes a minus.

**Footer.** The only dark surface: four columns, the wordmark in paper, and a base row with
the licence and the platform credit.

## Honesty rules

- Every number on the page comes from a recorded run, and the run logs are in the repo.
- No claim without its figure: if a sentence has an adjective, it has a number beside it.
- No em dashes, no "it's not X, it's Y" slogans, no defensive demo banners.
- Status is never colour alone.
- Light mode only, body 17px or more, every colour pair passes WCAG AA.
- Mobile at 360px with zero horizontal scroll; the nav becomes one scrollable row.
- Every outbound link is real. Terms and Privacy exist as pages, not `#`.

## Files

- `site/index.html` implements this system with no build step and no dependencies beyond
  two Google fonts and one small script.
- `site/terms.html` and `site/privacy.html` are real pages.
- `demo.py` serves the three pages and forwards the meter to the proxy.
- Tokens live in the `:root` block at the top of `site/index.html`, split 60/30/10 so a
  later change does not drift.
