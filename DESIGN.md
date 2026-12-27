# Viltrum design system · Statement

Version 2, 26 December 2026. Three artifacts, and the website imports two of them:

| File | What it is |
| --- | --- |
| `site/ds/tokens.css` | every value the interface can use, in one `:root` block |
| `site/ds/components.css` | fourteen components, built only from those tokens |
| `site/ds/index.html` | the living guide, rendering the tokens and every component |

`site/index.html` links both files and carries only page layout of its own, so the
website and the guide cannot drift.

## The style, and why it is this one

**Statement.** The reference is a printed bank statement and the machine-readable line
under a cheque. It is not a design trend and it is not a template: it is the document
this product produces, which is a list of calls with counts, prices, verdicts and a
total.

Four vernaculars were read before choosing. The rejected three are recorded because a
system is also a decision about what not to be:

- **Manifest** (carbonless multi-part waybills, NCR 1953): dense code columns and copies
  tinted canary, pink and blue. Distinctive, but the tints fight the verdict colours, and
  a waybill reads colder than the product.
- **Drafting sheet** (ISO 7200 title blocks): dimension lines, hatching, revision tables.
  Right for the topology diagram, too severe for a consumer page.
- **Transit numbering** (JR East station codes): excellent wayfinding, but it wants a map
  and this product has none.
- **Statement**, chosen: field boxes, a folio, a double closing rule, card-network
  verdicts, a machine line at the foot.

Sources read: MICR and the E-13B font (ANSI 1963, the 0.013 inch character grid),
carbonless copy paper (NCR, 1953), ISO 7200 title blocks, JR East station numbering. The
machine line at the foot of the site is a typographic reference to E-13B, not a claim to
print it.

## Colour, 60 / 30 / 10 by area

| Share | Role | Value | Where |
| --- | --- | --- | --- |
| 60 | champagne | `#F7E5C7` | page ground, fields, tables |
| 30 | emerald ink | `#064E3B` | type, every rule, the ink meter, two ink bands, the footer slab |
| 10 | signal red | `#C81B2B` | declined, the live badge, the stamp, one accent band |

Support: panel `#FCF1DE`, filled panel `#EFDAB4`, body `#0F5B47`, label `#5F5E45`,
hairline `#D9C49C`, soft hairline `#E6D5B6`. The pure reference red is `#F5223E` and
it only appears where no text sits on it.

The palette is taken from the reference set: champagne and emerald ink are two of the
pairs, and signal red is the accent. Nothing here was invented by taste.

Verdicts sit outside the split, because a verdict is never decoration:

| Word | Colour | Means |
| --- | --- | --- |
| `authorised` | emerald ink fill, champagne text | the call was allowed and paid for |
| `partial` | soft apricot `#FCD3A2` fill, `#3A2A10` text | the reply was clamped to what was left |
| `held` | soft apricot fill | a reservation is held while the call runs |
| `declined` | signal red fill, `#FFF3F0` text | refused before forwarding, nothing spent |
| `limit reached` | signal red fill | the budget is gone |

A verdict is a filled block, not coloured text. That is what lets the accent carry its
own word at 5.3:1 instead of failing at 3.73:1, and it reads as a stamp rather than a
label. Approval uses the ink itself, so the product needs no fourth colour.

## The split is measured, not asserted

`site/ds/audit_colour.py` rasterises the page, assigns every pixel to the nearest of the
three roles and prints the share of area each one covers. Run it after any change:

```
python3 site/ds/audit_colour.py page.png --paper "#F7E5C7" --ink "#064E3B" --accent "#C81B2B"
```

The first pass of this page measured **97.8 / 2.1 / 0.1**. A page of type is almost all
paper, so a split by area was a claim with nothing behind it. The fix was mass, not
tolerance: the meter became a dark block, the wall and proof sections became ink bands,
and the limit became an accent band carrying the four figures. It now measures:

| Run | ground | ink | accent | verdict |
| --- | --- | --- | --- | --- |
| v2, type only | 97.8 | 2.1 | 0.1 | failed |
| v3, with mass | 56.8 | 32.8 | 10.3 | within 6 points of target |

Rules that keep it honest:

- The accent is a fill, never a text colour, and it may appear once per band.
- Ink needs ballast: one dark meter, two ink bands and the footer slab carry the third.
- Ground stays above half the page or the page stops reading as a document.

## Type

Two families. **Source Serif 4** for statements, headings and body. **Fragment Mono** for
figures, field labels, tables, code and kickers, always with `tabular-nums`.

| Role | Size | Notes |
| --- | --- | --- |
| h1 | `clamp(34px, 4vw, 52px)` | weight 700, tracking -0.018em |
| h2 | `clamp(24px, 2.8vw, 33px)` | weight 700, tracking -0.012em |
| h3 | 19px | weight 700 |
| sub | 19px | ink-2, max 44ch |
| lead | 17.5px | ink-2, max 62ch |
| body | 17px | ink-2 |
| field label | 10.5px mono | 0.14em, uppercase, muted |
| figure | `clamp(26px, 3vw, 38px)` mono | tabular |
| table | 13px mono | tabular |
| folio | 10.5px mono | 0.22em, uppercase |

Hierarchy comes from the serif at 52px against a mono label at 10.5px. There are no
middle sizes and no third family.

## Structure

- 1120px wrap, 32px gutters, sections at 76px, separated by a 1px ink rule.
- A sticky header with the mark, five mono nav links and one solid button.
- A folio strip under the header on every page: document, account, page number.
- The hero puts copy left and the live meter right, because the meter is the product.
- The wall section gives the topology diagram the full width: at 421px its 10px labels
  were unreadable.
- The statement table closes with a double rule under the totals.
- A machine line at the very foot of the page closes the document.

## Components

1. **field** — a mono label above a ruled box. The basic unit: every value on the site
   sits in one.
2. **folio** — the document strip: name, account, page.
3. **table** — ruled rows, right-aligned tabular figures, currency named once in the head,
   `tr.total` closing with `3px double`.
4. **verdict word** — uppercase mono with a 1px rule under the word, in the verdict colour.
5. **meter** — four fields, a full-width button, an output line, a foot note.
6. **step** — a mono `Step 01` label, a serif title, a paragraph, one real command.
7. **figure band** — four oversized mono figures with 10px captions.
8. **panel** — 1px rule on stock, and `.panel.ink` at 2px for the meter shell.
9. **button** — 2px ink, inverts on hover, 1px press, no shadow, no radius.
10. **accordion** — native `details`, mono plus and minus markers.
11. **stamp** — the one tilted object, 2px stamp red, used once where the story turns.
12. **code** — mono block with a 2px ink left edge.
13. **footer** — the only ink slab: four columns and a base row.
14. **machine line** — the E-13B reference at the foot, with the document's numbers.

## Rules of the system

- Hairlines and ink rules draw structure. Nothing on content casts a shadow.
- No radius anywhere. No transition: hover is instant, and the only movement is a 1px
  press.
- Colour means a verdict, or it is the accent doing one of its three jobs.
- Numbers are tabular and right aligned in every column that can be compared.
- Copy is a claim plus its number. No adjective without a figure behind it.
- No em dashes, no "it's not X, it's Y" slogans, no defensive demo banners, no placeholder
  telemetry.
- Light only, body 17px or more, every pair passes AA.
- Mobile at 360px with zero horizontal scroll; the nav becomes one scrollable row.
- Every outbound link is real. Terms and Privacy exist as pages.


## Logo

**The tally.** Four strokes counted, and a fifth crossing them: spend is a tally, and the
cap is the stroke that closes the group. Chosen from three concepts (the cut, the gate,
the tally) and locked on 27 December 2026. The cut was the cleaner silhouette but lost
the ledger half of the product; the gate collapsed into a cursor at 16 px.

Geometry, on a 64 by 64 grid, one filled path, five subpaths, clockwise so nonzero fill
unions them:

| Part | Coordinates |
| --- | --- |
| four strokes | x 11 to 16, 23 to 28, 35 to 40, 47 to 52; y 8 to 56 |
| the crossing bar | a 6-unit bar from (5.3, 48.7) to (57.3, 22.7), drawn as the quadrilateral (5.3 48.7) (2.7 43.3) (54.7 17.3) (57.3 22.7) |

The exact file, which is the only definition that counts:

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="64" height="64">
  <path fill="#064E3B" d="M11 8H16V56H11Z M23 8H28V56H23Z M35 8H40V56H35Z M47 8H52V56H47Z M5.3 48.7 2.7 43.3 54.7 17.3 57.3 22.7Z"/>
</svg>
```

SHA-256 of `brand/export/viltrum.svg`:
`3d4b351ca6f216856669e06b2395fb6270eb1ed109178e8edcd74fdc8f61a8b1`

Verified: `check_mark.py --strict` passes with no blocking problems; the two-path working
version and the locked single path differ by 0.001 percent of area at 1024 px (7 pixels),
so the conversion did not move the shape. Coverage is 29 percent of the box at 256 px.

Colour: the mark is `#064E3B`, the emerald ink, in every context. Inverted it is
`#F7E5C7`, the champagne. It is never the accent red, because the mark is not a verdict.

Usage:

- The mark alone, without the wordmark, for the favicon, the app icon and the 1920 by
  1080 frame. It is square and it sits on its own grid.
- The lockup is the mark at 22 px followed by 9 px of space and the wordmark, which stays
  live text in Source Serif 4 at weight 700, 20 px, tracking -0.015em. The wordmark is
  never outlined, traced or redrawn.
- Minimum size 16 px. Below that, use the 16 px PNG rather than the SVG.
- Clear space on all sides is a quarter of the mark's height.
- Retired: the abstract three-bar placeholder used before this lock, in `site/index.html`
  and the guide. It is replaced everywhere.

Files, in `brand/export/`: `viltrum.svg` (ink), `viltrum-paper.svg` (inverted), `viltrum.png`
(1024 transparent), `viltrum-paper.png`, `viltrum-16.png`, `viltrum-32.png`, `viltrum-48.png`,
`viltrum-180.png`, `viltrum-512.png`, `viltrum-frame-1920x1080.png`.

## What changed in v3, and why

1. **Palette A applied:** champagne `#F7E5C7`, emerald ink `#064E3B`, signal red
   `#C81B2B`. Chosen from the reference reels, not invented.
2. **The 60/30/10 became a measurement.** A first audit showed the page at 97.8 / 2.1 /
   0.1, which is what a page of type always is. Composition changed until it measured
   56.8 / 32.8 / 10.3.
3. **Verdicts became filled blocks.** Coloured text at 10.5px failed AA on the bright
   red; a fill with its own ink colour passes at 5.3:1 and reads as a stamp.
4. **One ink meter, two ink bands, one accent band.** The split needs mass to exist.

## What changed from v1, and why

v1 was bone paper, Archivo, green, and a mono label on everything. That is a known
editorial kit rather than a system for this product. Each change below has its reason,
and the guide page carries the same list.

1. **A named, sourced style.** Statement, with three rejected vernaculars recorded.
2. **Serif for text, mono for figures.** Archivo read as a startup page.
3. **Accent moved from green to bank ink blue.** Green was doing two jobs: decoration and
   the authorised verdict.
4. **Card-network verdicts.** `authorised`, `declined`, `held`, `partial`. "Clamped" was
   jargon.
5. **Every value sits in a field.** This is the change that makes the page read as a
   document rather than a landing page.
6. **Totals close with a double rule**, not a heavier single line.
7. **A folio and a machine line**, so the page announces and closes itself.
8. **Tokens and components split into two files** imported by both the site and the
   guide. Before, the styles lived inside one HTML file and could not be reused.
9. **The diagram keeps the full width**, because its labels were unreadable at 421px.
