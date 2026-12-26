# Viltrum design system

Locked 26 December 2026. Derived from the owner's own systems, not from a template: the
Frontend Design System README (Swiss structure, editorial art direction, mono metadata,
one accent at 2 to 5 percent), the locked Elsewhere system (ruled not carded, status is a
word, leader lines, one stamp, real material only), and Firebreak (60/30/10 palette, 2px
ink borders, one hard offset shadow, tabular slashed-zero figures).

The page is a lab notebook that produces a receipt. Viltrum's artifact is a bill, so the
site looks like the bill: ruled entries, dated margin, measured figures, one stamp where
the story turns.

## What it is not

The house rules ban these outright, and they are the reasons a first pass at this page was
thrown away: no terminal aesthetic, no fake CLI windows, no code panes as the hero, no
cards as the layout foundation, no pills or tinted badges for status, no gradients, no
glass, no neon, no shadows on content, no dark-mode devtool look, no icon circles, no
numbered step icons, no placeholder copy, no "AI-powered" wording.

## Palette, 60 / 30 / 10

| Share | Role | Value |
| --- | --- | --- |
| 60 | page ground | `#EFEBE0` bone paper |
| 30 | ink, slabs, rules | `#16150F` |
| 10 | accent | `#1F5C3D` deep ledger green |

Support tones: rule `#CFC7B4`, soft rule `#E0DACB`, muted `#6B6353`.

The accent is used for three things only: a number that was held, the stamp, and the gauge
fill. It never decorates a link, a heading or a border.

Status colours are words first and colour second, never a filled shape:

- allowed `#1F5C3D`
- refused `#A3221A`
- clamped `#8A5A00`

Each status is uppercase mono, 11px, letter-spaced 0.16em, with a 1px rule under the word
in the same colour. No pill, no tint, no icon.

## Type

Two families, no third.

- **Archivo** for statements, headings and body. Display weights 700 and 800, tight
  tracking at size (-0.035em at hero), line-height 0.93 on the statement.
- **Fragment Mono** for figures, metadata, commands and margin labels. Slashed zero,
  tabular numerals everywhere a number can be compared.

Scale: statement `clamp(44px, 7.4vw, 104px)` uppercase; definition `clamp(19px, 2.1vw, 26px)`
in muted, max 30ch; section heading `clamp(24px, 2.6vw, 32px)`; body 17px; mono metadata
10 to 13px with 0.14 to 0.18em tracking.

Hierarchy comes from the jump between 104px and 10px, never from many middle sizes.

## Layout

- 1180px content, 56px gutters, 156px notebook margin on desktop, 22px gutters on phone.
- Asymmetry by structure, not by ratio: the statement owns the full width, the run facts
  sit in a five-column receipt strip beneath it.
- Sections are entries: a right-aligned margin holds `ENTRY 01`, the date stacked under
  it, and one factual note. A 1px ink rule separates margin from body.
- Structure is drawn with rules. Hairlines between rows, a 1px ink rule between entries,
  a 1px ink border on the gauge, a 2px ink border on the stamp.
- Macro spacing: 96px above the hero content, 40px entry padding, 56px before the receipt
  strip. Micro spacing: 4, 8, 12, 16 inside groups.

## Mark

Two vertical bars with a solid block between them: the wall, and the one thing
standing in the gap. Drawn as three rectangles in a 24 unit box, single ink colour,
no curves and no container. It sits 9px to the left of the wordmark in Archivo 800
at 20px, and appears at 22px in the masthead and the footer. The same three shapes
are the topology diagram's language, so the mark reads as a small drawing of the
system rather than a logo dropped on top of it.

## The figure

One diagram on the page, and it is a technical drawing rather than an illustration:
agent machine, the wall as a 3px barrier with a single gap, the proxy standing in
that gap, the vendor beyond it, and the ledger on a disk beside the proxy.

- Ink lines only, 1.5px for structure, 3px for the wall, 2px for the proxy.
- One accent stroke: the proxy to vendor path, because that is the path that gets
  counted. Everything else is ink or muted.
- The blocked path is dashed and ends in a drawn cross on the wall, never a coloured
  arrow.
- Every label is mono, 10px, with the box titles in Archivo 700 at 12px.
- Below 900px the drawing is replaced by a five-row ruled list of the same facts.
  A diagram shrunk to a phone is decoration; a list is information.

## The live element

The hero carries one live object: a press key, a sentence saying what a click
does, and four figures that move. It is not a simulation. The click posts to the
proxy on the demo machine, the proxy reserves, forwards, counts and writes a
ledger line, and the page renders what came back.

- The button is 2px ink, paper fill, mono 13px, lowercase. It inverts on hover and
  moves down 1px on press. No shadow: the stamp is the only shadowed object.
- While a call is in flight the verdict reads `held` in ochre, because the
  reservation is held for the whole call. That is the product's hard part made
  visible, so it gets a state of its own.
- A refusal reads `denied` in the refused red with the rule under it, and the
  sentence under the button says the click cost nothing.
- The reply streams, so the visitor watches text arrive instead of a spinner. The
  reasoning trace is stripped at `</think>`; before that the block says how many
  characters have been paid for so far.
- With no demo machine behind it the element disables itself and says why. It never
  shows invented numbers.

## Components

**Step row.** Five columns: step number, the exact command, expected, observed, result.
The result is a status word. On a phone, expected and observed drop away and the command
wraps; the result never does.

**Stamp.** The only tactile object on the page, and the only element with a shadow:
2px ink border, `4px 4px 0` ink offset, Archivo 700 uppercase at 0.2em, with a mono
caption under it. One per page, where the story turns. Here: `DENIED AT THE NETWORK`.

**Figure.** An oversized Fragment Mono number with a 10px uppercase caption under it. Used
in fours across a ruled band: 495/500, 193/200, 291, 4. The slash between a pair is muted
so the number reads as one object.

**Gauge.** 10px track, 1px ink border, accent fill, tick marks every ten percent drawn
over the fill in paper at 55 percent. It reads as a measured quantity, not a progress bar.

**Bill.** A receipt table: ruled rows, right-aligned figures, status words in the verdict
column, and two summary rows closed with a 1px ink rule. On a phone it keeps verdict, cost
and spend, and drops the token columns rather than scrolling sideways.

**Proof list.** Two columns of leader-style rows, fact on the left, measured value on the
right, dotted rules between. No badges.

**Footer.** A full-bleed ink slab with the wordmark in paper, the licence and the
replay note. This is the only dark surface on the page.

## Honesty rules

- Every number on the page comes from a recorded run. If the cluster is asleep the page
  replays that run and says so in the footer.
- No claim without its figure: if a sentence has an adjective, it has a number beside it.
- No em dashes anywhere in copy.
- Status is never colour alone.
- Light mode only. Body text 17px or more. Every colour pair passes WCAG AA.
- The page ships no JavaScript. Tables scroll inside their own block, never the page.
- Mobile-first at 360px with zero horizontal scroll.

## Files

- `site/index.html` implements this system with no build step and no dependencies beyond
  two Google fonts.
- Tokens live in the `:root` block at the top of the file, commented with the 60/30/10
  split so a later change does not drift.
