# RevenueChaser v2 — design contract (web and the Android app)

    contract_version: 22

**What this is.** One versioned description of the v2 design, written **once for both surfaces**: the web app in
`v2/web/` and the Android app of run plan step 18. It is a file, not a picture. A token, a scale, a state or a
component is defined **here**, and both surfaces implement what is written here.

**Why it exists.** avo, 21 Nov 2026 16:51 Amsterdam: *"Ilk basta yapacagimiz islerden biri tasarima karar vermek
olmali"* + *"Hem web hemde apk icin"*. On the card at 16:56 he chose option **A, "Tek tasarim sozlesmesi, once"**:
one shared contract, settled before step 8, and both surfaces implement it. Before that decision the Android app
was to inherit its design from whatever the finished web screens happened to settle on, and the approved mock
covered desktop widths only — so the two surfaces would have been designed twice, at different times, by
different threads.

**What it replaces.** Nothing that was approved. The 20-screen mock (`v2/mock/index.html`, step 2, approved by avo
21 Nov 2026 10:06) is this contract's **input**: it is not re-drawn, and no new web screenshot-approval round is
asked for. What avo approves here is the contract, not another picture — which is what keeps run-plan decision 3
("one approval only") workable: a later v2 screen that follows this file merges on green CI.

## 0. How to read it, and precedence

1. avo's newest words win over this file.
2. claude-coordinator `vault-memory/rules/rules.md` and `rules/ui-design.md` win over this file where they speak.
3. This file wins over the visual spec (`docs/v2/fincept/v2-visual-spec.md`), the mock and any plan file, for
   anything it states. The spec stays the source of the *intent* behind a shape; this file is the source of the
   shape itself.
4. `ref/design-system/tokens.css` in claude-coordinator wins over this file for a **token value**. This file
   quotes it; it never decides it.

**Amending it.** A v2 screen that needs a token, a scale, a state or a component this file does not define
**amends this file in the same PR**, and bumps `contract_version` when it changes something already built. A new
*colour* is not amendable here: it is a new token in `ref/design-system/tokens.css` first (DESIGN.md §1, "Names,
not hex"), then quoted here.

**Amendments so far.** `contract_version 2` (21 Nov 2026, step 8 / #1316): §5.1 gained a second, **named**
touch-target exception, and §9's `column-sort` row and §11's stacked-cell rule now say the same thing as it.
Nothing else changed: no token, state or component was added or removed, and §9 still holds the same 39 rows.
`contract_version 3` (6 Dec 2026, the Dashboard prototype / #1792): the status bar (§6, §9 `status-bar`) may
carry the screen's own **cost** after its three items — requests, the door's latency, worker time, JS heap — each
marked amber over its budget (plan rule R10, #1790). No other row changed.
`contract_version 4` (9 Dec 2026, the v2 board redesign): §5.2 brought in line with the rules that win over this
file (§0 item 2): Android buttons and other controls are 28 dp (rows stay 36 dp), and the screenshots avo is shown
are light only, taken with Roborazzi. No token, state or component changed.
`contract_version 5` (10 Dec 2026, Fundamentals v2, avo's card D6 = A): §7's footer line takes the date and the
age in days for a board whose data is daily (`as of 9 Dec · 1 day ago`), because such data has no truthful HH:MM and
`built_at` is never freshness (`core/v2_envelope.py`). Intraday data keeps HH:MM. No token, state or component changed.
`contract_version 6` (10 Dec 2026, Fundamentals v2, avo's card D8 = A, "more compact, like Fincept"): §5.1 gained a
third named exception: a screen's toolbar strip and filter strip draw their controls at 28 px (ui-design.md "Phone
controls are 28 px high, everywhere"), at least 6 px apart. Rows and column headers keep 44 px.
`contract_version 7` (13 Dec 2026, the shared toolbar / #2187, avo "1A", "4B", "6A", "tam bir universal design"):
§7's density switch became a three-step slider in COMPACT's toolbar slot, Wide / Normal / Tight = body rows 44 / 36 /
28 px and row type 14 / 12.5 / 11 px (tokens `--row`, `--fs-row`, `data-density` on `<html>`, per browser), Normal
the default on every screen; column headers keep 44 px (§5.1 row (3)). §6's toolbar presses keep one meaning on every
screen, and one that cannot work yet stays in its place, greyed, with its reason as its title. LAYOUTS / SAVE / RESET
are the screen's saved views, kept on the server. No colour, state or component row changed.
`contract_version 8` (20 Dec 2026, the VIX board): §10 gained a bar mode shared by both surfaces — `mark: 'bars'`
draws bars on one axis, a mirrored chart sends its second series negative and labels the axis in absolute values,
and reference markers are vertical rules with a label. The chart-block row in §9 keeps its statuses; its note
gains that the bar mode is shared. No token, state or component row changed.
`contract_version 9` (22 Dec 2026, v1's Fundamentals carried over whole): on the web the symbol tile wears the
**number** of lists the name is on, as v1's button did, in place of the corner mark (§9.1); `watchlist-sheet` has v1's
two captions, a count per list and the reason of a refused press; `filter-bar` shows each filter that is on as a chip
that takes it off, `Reset all`, and the switch `Same filters on every board`. The phone keeps its corner mark. On the web a
missing value shows "—" in its place (§11; v1 printed "N/A"), where the screener left the cell empty; the phone's
screener still leaves it empty. A long column header takes two lines instead of ending in "…". Fundamentals' footer
line ends with v1's disclaimer. No token or state changed.
`contract_version 10` (23 Dec 2026, v1's Watch lists carried over whole): §11 names the one table whose first press can
run A to Z and whose third press unsorts, a list avo orders by hand. No token, state or component row changed.
`contract_version 11` (22 Dec 2026, the live lane / #1684, #1765): §9 gained `candle-chart`, and §10 its two rules: the
live candle chart reads the live lane, and a candle's colour is its direction. No token or state changed.
`contract_version 12` (23 Dec 2026, avo: "35% kadar olsun, yazilari sigdir"): §5.1's rail is 84 px from 1440 px, was a
240 px sidebar, and lists the boards in v1's groups, opened and closed by a click. No token or state changed.
`contract_version 13` (23 Dec 2026, v1's SEC 13F carried over whole): §10 names a second chart that is not drawn from an
envelope, one 13F filer's holdings over time. No token, state or component row changed.
`contract_version 14` (24 Dec 2026, v1's Implied Probability carried over whole): §10 names a third chart that is not
drawn from an envelope, one name's fitted option chain, and gained ranges around a line, points beside a fitted line and
a legend of names alone. No token, state or component row changed. `contract_version 15` (24 Dec 2026, v1's Welcome carried over): §10 gained an axis whose steps double, for one price over decades, and §11 lets a name in a list of Welcome stand whole. No token, state or component row changed.
`contract_version 16` (25 Dec 2026, the ticker page, #1238 step 10; avo's choice A, full page): §6's ticker page replaces
the view and is one scroll of cards, where it was to split the view 60/40; §10 names its closes. `tile` gained the tones `pos` and `neg`. No token or state changed.
`contract_version 17` (25 Dec 2026, #1684): §9's `candle-chart` takes bar sizes and indicators, and §10 says how an
indicator is drawn. No token or state changed.
`contract_version 18` (25 Dec 2026, avo's word on the phone's bottom bar): §5.2's grouped destinations became one low bar
that holds every board and scrolls sideways; §6 and §9 say the same. No token, state or component row changed.
`contract_version 19` (25 Dec 2026, avo's word on the same bar): §5.2's bar is 56 dp and holds the main menus alone, each
opening its boards; §6 and §9 say the same. No token, state or component row changed.
`contract_version 20` (25 Dec 2026, avo: "Yeni gruplar, telefon ve web"): the main menus are his own six, the same on the
web's rail (§5.1) and the phone's bar (§5.2; without Chart Setups, on purpose), in the place of v1's; §5.2 also says how a menu closes. No token, state or
component row changed.
`contract_version 21` (28 Dec 2026, #1684): §9's `candle-chart` takes 60 minutes a candle too. No token or state changed.
`contract_version 22` (2 Jan 2027, avo: "renkler birbiriyle çok aynı", "Renkleri de değiştir"): §2.2 takes stronger values for
most colours and gains fifteen tokens: `--on-accent`, the nine `--shell` ones of the navy frame, `--heat-pos`, `--heat-neg`
and `--tint-1 … --tint-3` of the monograms.
A chosen segment, the chosen board of the web's rail and the chosen menu of the phone's bar are the accent's solid ground
with `--on-accent` on it; a chosen row of a list keeps the quiet `--nav-on` or `--accent-soft`; card heads and table heads stand on
`--card-2`, a table on `--card`. No component row changed.

## 1. Where every value in this file comes from

| Source | What it gives |
|---|---|
| claude-coordinator `ref/design-system/tokens.css`, `tokens.json`, `DESIGN.md` | every token value, the scales, the contrast rule, the shell breakpoints |
| claude-coordinator `vault-memory/rules/ui-design.md` | the fixed target screens, cell grid, "same order, same place", currency symbols, board language, less-text density |
| claude-coordinator `vault-memory/rules/android-apps.md` | the phone app's compact sizes, parity rule, emulator-first order |
| `docs/v2/fincept/v2-visual-spec.md` §2–§8 | the frame, the panel's four parts, the freshness line, the state table, the formatting rules |
| `v2/mock/index.html` + its README | the approved shape of all 20 screens |
| `v2/README.md` (stack ADR) | React 19 + Vite, plain CSS, uPlot, no CDN, licences |
| `v2/web/src/theme/tokens.css` | the copy of the token file the web build reads; §2's table is compared against it in CI |

## 2. Tokens

**The token file is the one source.** Components on both surfaces use **token names**, never a hex value. The web
reads `v2/web/src/theme/tokens.css` (a byte-faithful copy of the design system's file, ADR decision 5). The
Android app reads `ref/design-system/tokens.json` through a generated `RcTokens` object — it **never retypes a
hex value**, for the same reason the web does not.

Dark is the default on every device and is stored as the *absence* of the `rc-theme` key; `light` and `auto` are
stored (`v2/web/src/theme/theme.ts`). Android follows the same three values and the same default.

### 2.1 Scale tokens

| Token | Value |
|---|---|
| `--font-sans` | Inter,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif |
| `--fs-xs` | 11px |
| `--fs-sm` | 12.5px |
| `--fs-base` | 14px |
| `--fs-md` | 16px |
| `--fs-lg` | 20px |
| `--fs-xl` | 26px |
| `--sp-1` | 4px |
| `--sp-2` | 8px |
| `--sp-3` | 12px |
| `--sp-4` | 16px |
| `--sp-5` | 24px |
| `--sp-6` | 32px |
| `--sp-7` | 48px |
| `--r-sm` | 6px |
| `--r-md` | 10px |
| `--r-lg` | 14px |
| `--r-pill` | 999px |
| `--elev-1` | 0 1px 2px var(--shadow) |
| `--elev-2` | 0 12px 32px var(--shadow) |
| `--touch` | 44px |
| `--row` | 36px |
| `--fs-row` | var(--fs-sm) |

### 2.2 Colour tokens — "Gece" dark, "Mürekkep" light

67 tokens, both schemes. CI compares this table against `v2/web/src/theme/tokens.css`
(`v2/tests/test_design_contract.py`), so the file and the contract cannot drift apart.

| Token | Dark | Light |
|---|---|---|
| `--bg` | `#0A0F16` | `#EAE8E2` |
| `--fg` | `#DCE3EC` | `#24221E` |
| `--bright` | `#FFFFFF` | `#100F0D` |
| `--card` | `#1A2533` | `#FFFFFF` |
| `--card-2` | `#233145` | `#DBE3EE` |
| `--border` | `rgba(200,215,235,.17)` | `rgba(40,36,30,.17)` |
| `--sidebar` | `#111A26` | `#E0DDD5` |
| `--pos` | `#45D795` | `#04623A` |
| `--neg` | `#FF8F84` | `#AD1B11` |
| `--amber` | `#FFBE4D` | `#7F4600` |
| `--sky` | `#74B7FF` | `#0F55B5` |
| `--muted` | `#A9B6C7` | `#55514A` |
| `--accent` | `#74B7FF` | `#0F55B5` |
| `--accent-soft` | `rgba(98,174,255,.17)` | `rgba(15,85,181,.12)` |
| `--pos-soft` | `rgba(69,215,149,.15)` | `rgba(4,122,68,.13)` |
| `--neg-soft` | `rgba(255,131,119,.14)` | `rgba(200,35,22,.10)` |
| `--amber-soft` | `rgba(255,190,77,.15)` | `rgba(190,110,0,.16)` |
| `--focus` | `#74B7FF` | `#0F55B5` |
| `--input-bg` | `#1A2533` | `#FFFFFF` |
| `--input-border` | `#657A96` | `#918B7D` |
| `--hover` | `#2B3C53` | `#E2DED4` |
| `--topbar` | `rgba(10,15,22,.85)` | `rgba(234,232,226,.85)` |
| `--nav-fg` | `#C6D0DC` | `#3F3C36` |
| `--nav-on` | `#30425A` | `#D3CEC2` |
| `--hover-faint` | `rgba(255,255,255,.04)` | `rgba(40,36,30,.04)` |
| `--frame-bg` | `#0A0F16` | `#EAE8E2` |
| `--overlay` | `rgba(10,15,22,.72)` | `rgba(234,232,226,.75)` |
| `--scroll-thumb` | `#46566C` | `#B5AF9F` |
| `--scroll-thumb-hover` | `#5A6C85` | `#9A9384` |
| `--scroll-track` | `#111A26` | `#E0DDD5` |
| `--primary-bg` | `#E6EBF1` | `#2E2C28` |
| `--primary-fg` | `#0A0F16` | `#FAF9F6` |
| `--oi-bg` | `rgba(26,37,51,.6)` | `rgba(255,255,255,.7)` |
| `--scrim` | `rgba(0,0,0,.5)` | `rgba(30,28,24,.32)` |
| `--shadow` | `rgba(0,0,0,.35)` | `rgba(30,28,24,.16)` |
| `--badge-blue` | `#74B7FF` | `#0F55B5` |
| `--badge-gray` | `#AEBACA` | `#55514A` |
| `--hover-soft` | `rgba(255,255,255,.05)` | `rgba(40,36,30,.06)` |
| `--hover-day` | `rgba(255,255,255,.08)` | `rgba(40,36,30,.09)` |
| `--gex-pos-bg` | `rgba(69,215,149,.20)` | `rgba(4,122,68,.16)` |
| `--gex-pos-fg` | `#D0F7E3` | `#04492B` |
| `--gex-neg-bg` | `rgba(255,131,119,.20)` | `rgba(200,35,22,.13)` |
| `--gex-neg-fg` | `#FFDAD5` | `#7E140C` |
| `--data-1` | `#62A9F4` | `#1A5BB6` |
| `--data-2` | `#F08A4B` | `#A84815` |
| `--c1` | `#0C87CC` | `#0C87CC` |
| `--c2` | `#C77C09` | `#C77C09` |
| `--c3` | `#0A9E6E` | `#0A9E6E` |
| `--c4` | `#8B5CF6` | `#8B5CF6` |
| `--c5` | `#E8445F` | `#E8445F` |
| `--c6` | `#2F9E8F` | `#2F9E8F` |
| `--grid` | `rgba(200,215,235,.10)` | `rgba(40,36,30,.08)` |
| `--on-accent` | `#06182C` | `#FFFFFF` |
| `--shell` | `#0F1D30` | `#14273F` |
| `--shell-2` | `#182A42` | `#1F3858` |
| `--shell-fg` | `#E6EDF6` | `#E6EDF6` |
| `--shell-muted` | `#A9B8CB` | `#A9B8CB` |
| `--shell-line` | `rgba(200,215,235,.15)` | `rgba(255,255,255,.14)` |
| `--shell-pos` | `#45D795` | `#45D795` |
| `--shell-neg` | `#FF8F84` | `#FF8F84` |
| `--shell-amber` | `#FFBE4D` | `#FFBE4D` |
| `--shell-on` | `#74B7FF` | `#1F6FD6` |
| `--heat-pos` | `#1E8A5B` | `#2F8A60` |
| `--heat-neg` | `#C04A42` | `#CF5A4F` |
| `--tint-1` | `#B9A0FF` | `#6437BE` |
| `--tint-2` | `#45CFE0` | `#0A6675` |
| `--tint-3` | `#F290D0` | `#96296F` |

### 2.3 Two notes on colour that a reader will otherwise trip over

- **The surfaces stand apart on purpose (`contract_version 22`).** Page against card is 1.2:1 or more in both schemes and
  card against `--card-2` 1.15:1 or more; at 1.1:1, the values before, every layer read as one. The frame (`--shell*`) is
  navy in both schemes. `--heat-pos` and `--heat-neg` are the full colour of a heatmap tile, which carries text on it;
  `--pos` and `--neg` are text colours. Every pair is measured by `v2/tests/test_design_contract.py`.
  The old dashboard (`core/reporting_common.py` `THEME_TOKENS`) keeps its own values of 12 Nov 2026.
- **The categorical series ramp `--c1 … --c6` is in `tokens.css` (19 Dec 2026).** `DESIGN.md` §4 decides it —
  `#0C87CC #C77C09 #0A9E6E #8B5CF6 #E8445F #2F9E8F`, in that order, validated for lightness band, chroma floor,
  colour-blind separation of adjacent pairs and 3:1 against both surfaces (since version 22: against `--card`; the
  light page is darker, and a chart stands on a card) — and both
  `ref/design-system/tokens.css` and `v2/web/src/theme/tokens.css` now define it after `--data-2`, identically
  in dark and light. A one- or two-series chart uses `--data-1` / `--data-2`; a categorical chart of three to
  six series uses `--c1 … --c6` in order (§10). The order is part of the decision — a reorder needs
  re-validation.

## 3. Type and numbers

- **Inter**, self-hosted (SIL OFL-1.1), never a font host. The web's `@font-face` arrives with step 8 and
  `tokens.test.ts` fails a font rule pointing at a file that is not there. Android ships the same family.
- **Icons of one row sit on one line and in one size.** A font glyph (★, ◈, ☰) carries its own metrics and
  shifts against its neighbour, which is visible the moment two sit side by side (avo, 21 Nov 2026 16:15:
  *"simgeler ayni hizada olsun"*). Every icon is therefore an **SVG in a fixed box** — 12 px inside the watch-list
  control, 16 px in the bottom bar and the app bar — centred in that box, so a change of row height never moves it.
- **Every number is `font-variant-numeric: tabular-nums`** (Android: the equivalent `fontFeatureSettings("tnum")`).
- **Body text is `--fs-base` (14 px).** The scale is the only source of a text size; a component never names a px.
- **Value and change in one cell:** the value on line 1, its Δ% under it, small and coloured. There is **no**
  separate Δ%-column group. (avo, 12 Nov 2026: *"daha az yer kaplar ve okumasi kolay olur"*.) This is the rule for
  a **per-period** figure, such as a quarter's shares and its change against the quarter before.
- **A price change is shown over two horizons, `1D` and `1W`** (avo, 21 Nov 2026 16:20). `1D` is the previous
  close against the last price; `1W` is five trading days. Both definitions are written in the panel footer, not
  left to the reader, and a single unlabelled "change" column is not allowed on a price row.
- **The two horizons sit under the price, in the price's own cell**, not in two columns of their own (avo,
  21 Nov 2026 16:28: *"1D ve 1W current pricein altinda olmali, eskisi gibi"*). They are **not labelled on the
  row**: the header carries the names once, on two lines — `Price` above `1D | 1W` — and in the row the two
  values are separated by a thin muted `|` (avo, 21 Nov 2026 16:37-16:38: *"1D 1W yazmana gerek yok"*,
  *"% degerlerini | ile ayirsan yeterli"*). **That separator is the cell's centre line, and it stands exactly
  there** (avo, 21 Nov 2026 16:42: *"orta cizgisini tam orasina koy, biraz logic"*): the column is sized to the
  widest price, the `|` sits at its midpoint, `1D` is right-aligned against it and `1W` left-aligned, so the
  divider runs straight down the price's own middle and both percentages line up down every row — §11's cell
  rule holds inside a cell as well as between cells.
- **A currency is its symbol, not its code:** `$`, `€`, `£`, `¥`, `₺`. Said **once** — in the column header or
  before the figure (`$1.2B`) — never after every value. A code only where two currencies share one symbol in the
  same view (`US$` / `C$`).
- **Formatting rules both surfaces implement** (spec §8): a price stays in the instrument's own currency; a total
  converts to the portfolio's base currency and shows the rate **and its as-of** wherever a conversion happened;
  a mixed-currency column prints the code on every cell; every rate has a staleness age; a price keeps the
  precision its market quotes. One Settings page owns these, with a live preview — a format rule is only
  judgeable against a real string.
- **English, every string** a screen, banner, badge, empty state, alert or help line shows, including times
  ("2 min ago"). Turkish is only what Claude writes **to avo**. (avo, 19 Nov 2026 13:21: *"Turkce hic sey
  olmamali, hersey ingilizce"*.)

## 4. Shape

- **Radius:** `--r-sm` (6) for controls, `--r-md` (10) for cards, panels and tables, `--r-lg` (14) for dialogs,
  `--r-pill` for chips.
- **Elevation, three levels and no fourth:** border only; card (`--elev-1`); dialog or popover (`--elev-2`).
- **Spacing is the 4 px scale**, `--sp-1 … --sp-7`. A gap, padding or inset that is not on the scale is a defect.

## 5. The two surfaces: sizes, shells, touch

The surfaces are **not** two renderings of one layout. Each has its own shape, stated here so neither invents one.

### 5.1 Web — desktop only

| | |
|---|---|
| Target widths | **1187 px** (laptop; 64 px rail, board gets ~1123 px) and **1884 px** (extra screen; 84 px rail, board gets ~1800 px). avo's real `window.innerWidth`, measured 12 Nov 2026. |
| Shell | a rail of 64 px below 1440 px and 84 px from there (avo 23 Dec 2026): each board is its icon with its name under it, a long name on two lines. The boards stand in avo's six groups of 25 Dec 2026, no longer v1's: **Home** (Welcome, Watch lists, Portfolio, Alerts) · **Market** (News, SPX Gamma, VIX, Sector Rotation, Credit Report) · **Screeners** (Fundamentals, Swing Potential, Asymmetric Growth, Lifecycle, Chart Setups, LEAPS) · **Company** (Financials, Earnings Radar, Implied Probability, SEC 13F) · **Links** (Value Chain, Relatedness, Co-movement) · **System** (Backtest, Settings); a group's name opens and closes it, the browser remembers the closed ones, and arriving at a board opens its group. |
| Screenshots | 1187 and 1884 from CI's `screenshots-v2-web` artifact; what avo is shown is **light only** (avo, 23 Nov 2026 13:48 and 7 Dec 2026 09:27: "Tek tema yeterli"; claude-coordinator `rules/ui-design.md`). CI may still shoot both themes. |
| Touch target | 44 px (`--touch`) for every control. **Two exceptions, both named:** (1) avo's — the symbol tile is drawn small (§9.1), and its hit area, not its drawing, carries the target, at least the row's height; the separate 36 px bookmark button of the old dashboard does not exist in v2 (§9.1). (2) **the secondary sort targets inside one header cell** — where a cell stacks two figures under a value, §11 makes each figure its own sort target, so one column's header holds three. Three stacked 44 px targets would be a 132 px header row above 44 px data rows, so the header cell carries 44 px for the column's own target and the two secondary targets are `--sp-4` tall inside it (web `.rc-th-sub`). Added by step 8 (#1316), which is where the two rules first met. (3) **avo's compact strips** (card D8 = A, 10 Dec 2026): the controls of a screen's toolbar (`.rc-toolbar`) and of its filter strip (`.rc-filter-bar`, with the tabs drawn on it) are 28 px, at least 6 px apart; rows and column headers keep 44 px (contract_version 6). (4) a group's name in the rail (`.rc-sidebar-header`) is 28 px, so that six of them leave the rail's height to the boards (contract_version 12). Body rows follow the density slider (§7, contract_version 7). A job's badge under a board's name in the rail is one text line high, because the job lane's Cancel is the 44 px press for the same thing. |
| No sideways scroll | a board fits its pane at 1187 px: fewer columns, value and change stacked, detail behind a row click. |

**v2 web is not given a phone layout.** avo decided on 21 Nov 2026 00:41 that the phone view **is** the native
Android app (and 14 Nov 23:48: the website's phone layout is not designed further). So no v2 web screen is drawn,
screenshot or approved at 412 or 720 px, and the mock is desktop-only by the same decision. Where a v2 web page
is nevertheless opened on a phone it must stay **readable** — single column, nothing clipped, no horizontal page
scroll — but that is a floor, not a design round.

### 5.2 Android — the phone

| | |
|---|---|
| Device | realme GT2 Pro: **411 × 806 dp** is the viewport avo actually reads (the Claude app's first screen); screen 412 × 919; DPR 3.5. The emulator matches it with `adb shell wm density 420`. |
| Shape | **single column, full-width cards.** A table never scrolls sideways: it becomes stacked row cards. Charts scale to their container. |
| Compact sizes, avo's exception to 44 px (21 Nov 2026 12:11, Energy canvas: *"44px den de asagi dusebilirsin"*) | rows **36 dp**; buttons, selects, date fields, segmented controls and icon taps **28 dp**, at least 6 dp apart (avo, 23 Nov 2026 09:47 "telefon 28px olsun, universal bir tasarim"; 26 Nov 2026 01:35); top bar **48 dp**, cards **12 dp** inside and **8 dp** apart. |
| Explanations | behind a click: a screen's explanatory sentences live in one closed "About these figures" fold at the bottom. **Warnings stay in view** (missing prices, stale reads, sample data). |
| Grouping | rows that belong together are **one card with a thin line between them**, not separate boxes with gaps. Headers are more prominent than body rows. |
| Figures | as tiles, two per row; a line under a figure is **data**, never a description. |
| Navigation | one bottom bar, **56 dp** high, twice the 28 dp it had for a day (avo, 25 Dec 2026 16:53: "Rc icin apk nin alt menusu height iki katina ciksin"), that holds the **main menus alone** (avo, 16:54: "Sadece ana menüler, ana menulere basinca ara menuler seklinde"): **Home · Market · Screeners · Company · Links · System**, the web rail's groups (§5.1), without Chart Setups, which the phone does not have on purpose. A tap on a main menu opens its boards in a menu **upward**, over the page; a tap on a board opens it, and a main menu opens no board by itself. While one is open, a tap on another main menu opens that one at once; a tap on the same one, any touch on the page or Back closes it. The order is the web menu's; Live, which that menu does not list, stands after Portfolio. The main menu that holds the shown board is marked, and so is the board in its menu. The six fit side by side at his 411 dp; on a narrower screen or with a large system font the row scrolls sideways. The page ends above the bar, and the bar stands above Android's own gesture strip. A swipe over the content still moves between Welcome, Watch lists, the last screener and the last other board; back from a board goes to Welcome; back from Welcome closes the app. |
| Charts | **native** (run plan decision 5), drawn from the same door payloads and schemas as the web. §10 is what they share. |
| Screenshots | Roborazzi, at his width, **light only**, shown to avo inline in the thread — **before** any APK, and an APK only on avo's word (claude-coordinator `rules/rules.md` section 5, avo 8 Dec 2026 01:34). |

## 6. The frame

Eight rows in the reference terminal; v2 keeps seven and drops one (spec §2). Both surfaces carry the same
**content**, in the shape their shell allows.

| Part | Web | Android |
|---|---|---|
| App bar | our mark · the command box · the data-freshness dot · the clock (Amsterdam) · the account | 48 dp top bar: mark · search icon opening the command sheet · freshness dot · overflow |
| Board tab row | the same shape as the reference: one filled block per board, 12 visible and the rest behind an overflow | the bottom bar: the main menus, each opening its boards (§5.2) |
| Document tab row | **kept, for sub-screens only.** Clicking a board replaces the view, and so does opening a ticker page (`?view=ticker&ticker=`, avo 25 Dec 2026): one scroll of cards with its own toolbar and status line; Back returns to the board, on the row the page was opened from | the navigation back stack carries it |
| Screen toolbar | every board carries it, same button order: name · state · item count · scope · LAYOUTS · COMPACT · REFRESH · ADD · SAVE · RESET. ADD is a menu of the Dashboard's panels or Fundamentals' columns (one list for its tabs), each ticked while it is on (#2198); on Watch lists it goes to the add box, elsewhere it is greyed | one row of the same actions in the same order, the tail behind an overflow menu |
| Ticker tape | **off.** Our data is hourly; a moving tape would lie | not present |
| Work area | a draggable panel grid with saved layouts, plus one fixed rail per board (freshness, running jobs, today's alerts, next earnings, market hours) | the panels stacked in one column; the rail's five items become the first card |
| Status bar | rows, the build or job that produced them, and the as-of; then, where a screen measures it, its cost (requests, door latency, worker time, JS heap), amber over budget | the same line under the content, 36 dp |
| Ask-Claude bubble | a floating round button, bottom right, on every screen | a FAB, bottom right |

## 7. The panel

**Four parts, always, on both surfaces** (spec §3). This is what makes a screen read as one system.

1. **Header strip** — a 3 px coloured tick · the title in small capitals · the scope after a dot
   (`MARKET INDICES · UNITED STATES`) · spacer · a **count badge** · an add button · a panel menu.
2. **Optional segmented control** under the header (`1D / 1W / 1M / YTD`, `GAINERS / LOSERS / MOST ACTIVE`).
   Exclusive, and **never a dropdown at five or fewer choices**.
3. **Body** — a dense table, a tile strip, a chart, a map, a gauge or a treemap.
4. **Footer line**, small and dim, in this exact order:

       source · as of <HH:MM Amsterdam> · <age> · <delay or build id>

   for example `WRDS · as of 23:36 · 44m ago · build 1f2c9ab`.
   Daily data writes the date and the age in days instead: `SEC filings · as of 9 Dec · 1 day ago · build ab12cd34`
   (contract_version 5).

Every panel also carries **a one-sentence description and an honest scope** (spec §6), shown in the widget
catalogue and in the panel menu. A board showing a subset says so in a sentence above the table: *"From the 120
symbols in your panels — not the whole market."*

**Density:** one three-step slider, Wide / Normal / Tight, in the screen toolbar's COMPACT slot, the same on every
board and kept per browser (contract_version 7, #2187); body rows 44 / 36 / 28 px, Normal by default. On Android
there is no density switch — the phone is Compact.

## 8. States — they are the design, not an afterthought

Spec §7, with each surface's component named. A screen is not done until every row below that can happen on it
is implemented.

| Situation | What is shown | Web | Android |
|---|---|---|---|
| A table is loading | skeleton bars **in the real column layout**, a strip naming what is running, a progress line, repeated in the status bar | `SkeletonRows` | `RcSkeletonRows` |
| Part of a graph is loading | the missing sections as grey `Loading…` cards; never an empty space | `SkeletonRows` | `RcSkeletonRows` |
| Nothing configured | a card saying what the thing is and what the next step is, **with that step as a button** | `NextStepCard` | `RcNextStepCard` |
| A class has no data | a sentence: *"Customers and suppliers are not available for this name."* Never a blank panel | `Notice` | `RcNotice` |
| Sample data on screen | a banner that admits it and says what it is waiting for | `Banner` | `RcBanner` |
| Stale or partial data | marked **where the number is** — a dotted amber rule under the cell, a `*` in its header, a chip naming what is missing — not only in a note elsewhere | `Banner` + the cell's own mark | `RcBanner` + the cell's own mark |
| An upstream is down | a plain sentence with its probe result (2 s timeout), never a 500 and never a spinner that never ends | `Notice` | `RcNotice` |
| Gated by cost or a long job | the panel shows its description, the price per call and a `LOAD` button; **it never fetches on its own** | `EstimateGate` | `RcEstimateDialog` |
| An edit is unsaved | a modal naming what is unsaved, offering `Discard` / `Cancel` | `UnsavedDialog` | `RcUnsavedDialog` |
| A write is refused | the refusal in words, with the reason (login missing, Guarded route), never a silent no-op | `Notice` | `RcNotice` |

## 9. The component list — and every one's Android counterpart

This is the list **step 8 builds** on the web, and the list **step 18 implements** on Android. `v2/parity.json`
is seeded from it: every row below is a row there, and a row with no Android counterpart is a **contract gap**,
visible before the APK is written rather than after. Where a phone cannot carry a desktop behaviour, the
counterpart names **what it becomes** — that is a stated difference, not a gap.

| id | Web component | Android counterpart | Notes |
|---|---|---|---|
| `shell` | `Shell` | `RcScaffold` | rail/sidebar on the web; `TopAppBar` + `NavigationBar` + drawer on the phone (§6) |
| `app-bar` | `AppBar` | `RcTopBar` | 48 dp on the phone |
| `command-box` | `CommandBox` | `RcCommandSheet` | one entry point: a ticker **or** a board name |
| `board-tabs` | `BoardTabs` | `RcBoardDestinations` | one bottom bar on the phone, the main menus in it (§5.2) |
| `nav-group-sheet` | `BoardMenu` | `RcNavGroupSheet` | the boards of a main menu, opened **upward** from the phone's bar (§5.2); the web's overflow menu is its counterpart |
| `document-tabs` | `DocumentTabs` | `RcOpenPagesSheet` | on the phone the back stack carries it |
| `screen-toolbar` | `ScreenToolbar` | `RcScreenToolbar` | same action order, tail in an overflow menu |
| `status-bar` | `StatusLine` | `RcStatusLine` | rows · build/job · as-of · the screen's cost where it is measured (§6); on the web the job lane (`JobLane`) stands under it: the running job with its Cancel, the universe's count, the board's data date and its last timed run (SH4, SH8) |
| `detail-rail` | `DetailRail` | `RcDetailSheet` | a row opens it; `ModalBottomSheet` on the phone |
| `panel` | `Panel` | `RcPanel` | the four parts of §7 |
| `panel-footer` | `PanelFooter` | `RcPanelFooter` | the §7 footer line, exactly |
| `segmented` | `SegmentedControl` | `RcSegmented` | exclusive; never a dropdown at ≤ 5 choices |
| `table` | `DataTable` | `RcRowList` | stacked row cards on the phone; never a sideways scroll |
| `row-card` | `RowCard` | `RcRowCard` | the phone's unit of a table row; 36 dp rows |
| `column-sort` | `SortableHeader` | `RcSortableHeader` | a tappable column header that sorts the table and shows the direction (§11); the column's own target is **44 px** tall even where the label is one line, and a secondary target inside the same cell is `--sp-4` (§5.1's second exception) |
| `tile` | `Tile` | `RcTile` | caps label · big value · delta chip · comparison line · optional sparkline |
| `sparkline` | `Sparkline` | `RcSparkline` | native Canvas on the phone |
| `range-bar` | `RangeBar` | `RcRangeBar` | in-row graphic |
| `heat-cell` | `HeatCell` | `RcHeatCell` | the colour rule is printed on the screen, not left to a legend |
| `chart-block` | `ChartBlock` | `RcChartBlock` | uPlot on the web, native on the phone; §10 is shared; bar mode (mark, mirrored, stacked, markers) shared |
| `candle-chart` | `CandleChart` | `RcCandleChart` | candles of 1, 5, 15 or 60 minutes over their volume, with the indicators the door calculated, in stacked panes on one time axis (§10); lightweight-charts on the web, native on the phone |
| `legend` | `Legend` | `RcLegend` | names every series; §10 |
| `filter-bar` | `FilterBar` | `RcFilterSheet` | a context strip says in words whether a filter is on, and each one that is has its own × |
| `chip` | `Chip` | `RcChip` | pill radius; each chip its own fixed column in a row |
| `badge` | `Badge` | `RcBadge` | count badge, state badge |
| `judgement-card` | `JudgementCard` | `RcJudgementCard` | coloured top rule · caps title · **one big verdict word** · three metric lines · a rationale naming the yardstick. No score without its rule |
| `symbol-tile` | `SymbolTile` | `RcSymbolTile` | the company's own mark or a generated monogram, square for a share and a pill for an ETF; **it is the watch-list control** and carries the on-a-list mark (§9.1) |
| `watchlist-sheet` | `WatchListMenu` | `RcWatchListSheet` | the lists the tile opens, with ticks, counts and a `+ New list` row |
| `skeleton` | `SkeletonRows` | `RcSkeletonRows` | §8 |
| `next-step-card` | `NextStepCard` | `RcNextStepCard` | §8 |
| `notice` | `Notice` | `RcNotice` | §8: no data, upstream down, refused |
| `banner` | `Banner` | `RcBanner` | §8: sample, stale, partial |
| `estimate-gate` | `EstimateGate` | `RcEstimateDialog` | nothing that spends starts without it |
| `unsaved-dialog` | `UnsavedDialog` | `RcUnsavedDialog` | §8 |
| `dialog` | `Dialog` | `RcDialog` | `--r-lg`, `--elev-2`; `ModalBottomSheet` on the phone |
| `widget-catalogue` | `WidgetCatalogue` | `RcWidgetCatalogSheet` | search · category chips · two-column cards, each with a sentence and an honest scope |
| `theme-switch` | `ThemeSwitch` | `RcThemeSetting` | dark / light / auto, the `rc-theme` contract of §2 |
| `ask-bubble` | `AskBubble` | `RcAskFab` | bottom right on every screen |
| `format-preview` | `FormatPreview` | `RcFormatPreview` | the live preview of §3's formatting rules |
| `settings-rail` | `SettingsRail` | `RcSettingsList` | search box above two groups: Shell and Data |
| `network-graph` | `NetworkGraph` | `RcNetworkGraph` | a graph at fixed positions in v1's Sankey look, never a force layout (Value Chain, #1769); the web packs the drawn subset and reads only a stored column, never a stored row; native Canvas on the phone runs the same pack (decision 5) |

### 9.1 The symbol tile

Every row that names an instrument carries a **symbol tile** before the ticker, after the watch-list box (avo,
21 Nov 2026 16:19). It is square for a share and a pill for an ETF, so the two read apart at a glance, and its
size follows the row height.

**The company's own mark where we have it, a generated monogram where we do not** (avo, 21 Nov 2026 16:28:
*"sirketin kendi simgesini kullanacaksin burada, daha kucuk olsun"*). The tile is **26 px on every row height**
(avo, 21 Nov 2026 16:52: *"26 px olsun"*), not a fraction of the row: a mark smaller than that stopped being
readable in the mock, and one size keeps the ticker column aligned whatever the row height is. The two cases are
one component with one fallback, never two layouts.

- **The mark is served by us, never hot-linked and never taken from another product's icon set.** TradingView's
  and Unusual Whales' sets are their assets: no file, sprite or URL of theirs is copied into this repository or
  fetched by a screen. A mark enters the cache only through the job below, and the door serves it from our own
  store (`/api/v1/marks`), so a screen makes no outbound request. **Portfolio draws monograms only** (#1818): a mark is
  asked for by its ticker, and the door's log and the browser's cache may not name a holding.
- **The source is Finnhub's company profile** (`finnhub/logo`, #1858; avo, 23 Dec 2026: *"Yine de Finnhub"*, after its
  terms were read: `docs/v2/logo-licence.md`). It replaces the two services measured on 21 Nov 2026; FMP is not used
  anywhere. An ETF wears its issuer's logo, from Logo.dev.
- **A wordmark is not a tile.** Three of those 17 (ISRG, CDNS, SPY) are served as a horizontal wordmark — 96 × 19 px
  after trimming — which is unreadable in a 26 px square. **A mark whose trimmed aspect ratio is wider than 2.2 : 1 is
  rejected by the cache job and a square one is asked of `nvstly/icons`, then of Logo.dev, as it is where Finnhub has
  none** (avo, 23 Dec 2026), whatever is drawn on it. A long word of `nvstly/icons` is the mark until Logo.dev has a
  square one (avo, 23 Dec 2026, *"Hepsini ayarla"*); a row with none of these falls back to its monogram.
- **The monogram is the fallback and it must look finished.** The letters come from the ticker and the tint is a
  deterministic hash over `--data-1`, `--tint-1 … --tint-3` and `--badge-gray`, never the colour of a gain, a loss or a
  warning, so every instrument — an ETF, an index, a name no logo set
  covers — gets one, offline, with no request.
- **Square for a share, a pill for an ETF**, in both cases.
- **The tile is also the watch-list control** (avo, 21 Nov 2026 16:38: *"ticker simgesine basinca watchlist e
  ekleme secenegi olacak sekilde yap, diger watchlist ekleme kutusunu kaldir"*). **The separate watch-list box is
  removed**, which supersedes the 18 Nov 2026 rule of a 36 px bookmark button split in two halves — for v2 only;
  the old dashboard is not touched. A name already on a list wears, on the web, the number of lists beside its
  tile and, on the phone, a small mark on its corner, so the state is readable without opening anything. Tapping the tile opens `watchlist-sheet`: the lists avo owns, each
  with a tick where the name is already on it, the options watch list among them, and a `+ New list` row. Its hit
  area is at least the row's height even though the tile is drawn smaller.

## 10. The chart contract — shared inputs, per-surface renderer

Decision 5 put **native charts on the phone**, so the renderer differs by surface (uPlot on the web,
`RcChartBlock` on Android). Everything below is **shared**, and a chart that breaks one of these is wrong on
both surfaces.

- **Input.** A chart is drawn from the board's envelope — `{schema_version, board, run_id, data_asof, built_at,
  private, renderer, layout, data}` — and from nothing else. No surface fetches its own series. Exception: the live
  candle chart is drawn from `GET /api/v1/bars/{sym}`, the live lane, and carries the live mark and its as-of. Second
  exception: one 13F filer's holdings over time are read from the dashboard's store when the filer is picked
  (`/api/sec_13f/v2/filers/{cik}`), because no envelope can hold every filer. Third exception: the charts of one name's option chain are fitted when the name is opened (`/api/oipd/v2`), as v1 does; no job fits every name. Fourth exception: Sector Rotation reads its map, heatmap, holdings and trail when they are opened (`/api/rotation/v2`), from the snapshots the nightly run stores. Fifth exception: the models of one company are computed when it is opened (`/api/financials/v2`), as v1's Fetch does; no job computes every name. Sixth exception: a stored day of SPX Gamma is read when it is opened (`/api/spxgamma/v2`), from the snapshot v1's page is drawn from; its maps are the board's own drawings (`v2/web/src/spxgamma/Charts.tsx`). Seventh exception: Earnings Radar's drawer charts are read from the page v1's last run wrote (`/api/earnings/v2`). Eighth exception: Portfolio is read from its board file when it is opened (`/api/portfolio/v2`), for its owner's login only, so that no envelope file holds his positions. Ninth exception: the ticker page's daily closes are read from the prices store when it is opened (`/api/company/v2`), because no board's envelope has every company's. Tenth exception: the "Fed & CPI" view of Implied Probability reads the stored market odds when it is opened (`/api/oipd/odds`, #1819), for its owner's login only; they stay on the server, so no envelope and no copy on the phone holds them. Eleventh exception: the closes around one company's past reports are read from the prices store when it is opened on Earnings Radar (`/api/earnings/v2/around`, C47), because no board's file has them.
- **One y-axis per chart. No dual axes.** A price line behind value bars makes two unrelated scales look
  comparable; use **two stacked panels on one x-axis** instead. One price over decades takes an axis whose steps double, and its method line says so.
- **The legend names every series**, in words, with its own number where the series has one. A chart whose legend
  is a colour key with no names is incomplete.
- **The as-of is on the chart**, not only in the panel footer: a vertical as-of rule where the x-axis is time,
  and the `data_asof` in the method line otherwise.
- **A method line under the chart**, in a full sentence, naming the rule that produced the line. Every panel that
  carries a chart **ends in a plain sentence stating its own numbers**, so the chart and the text cannot be read
  two different ways.
- **Series colour: a fixed order, never a cycle.** One or two series use `--data-1` then `--data-2`. A
  categorical chart of three to six series uses `--c1 … --c6` in that order (in `tokens.css` since
  19 Dec 2026, §2.3); past six it folds to "Other" or becomes small multiples below.
- **A seventh category is "Other", never a generated hue.** When every category matters, use **small multiples**:
  one panel per category on one shared scale, each labelled with its own number.
- **A partial series is drawn as partial** (dashed, or stopped at the last complete point with its own note),
  never as a finished line.
- **Grid lines use `--grid`.** A chart scales to its container on both surfaces.
- A line chart with a fixed axis offers a **`Fixed | Fit`** choice (avo, Energy canvas, 21 Nov 2026).
- **Candles.** Up is `--pos`, down is `--neg`: the colour is the direction, not a series. Volume stands in its own
  pane under the price, and the minute still running is `--muted`.
- **Indicators on candles.** The door calculates them (`core/chart_indicators.py`); a surface holds no formula. At most
  four lie over the candles and two stand in panes of their own under the volume, 72 px each on top of the chart's
  height. Each takes the next of `--c1 … --c6` in the order it was added, also when there are one or two, so a line
  keeps its colour when another comes; its second lines are dashed in the same colour, a histogram is `--pos` and
  `--neg`. The part before `from`, and the running candle's point, are `--muted`. The legend gives each its last
  numbers, and the method line its rule.
- **Bars.** `mark: 'bars'` draws each series as bars on one axis; a mirrored chart (`mirrored: true`) sends the second series negative (puts below the line) and labels the axis in absolute values; a stacked one (`stacked: true`) puts each series on the one before it, the first at the base, and writes the `tops` it is given over the bars; reference markers (`markers`) are vertical rules with their label. Android: the chart block (§9; `F13Chart` in the app) draws the same input as bars, stacked or mirrored, too. **Ranges and points.** `bands` fills up to two ranges around the first series in that series' colour, the widest faintest, each named in the legend with its two ends; a series with `mark: 'points'` is measured values, drawn without a line, `mark: 'levels'` short level lines under them (a consensus beside what was reported), `mark: 'up'` and `'down'` triangles with the tip on the value (days of a buy and of a sale on a price line; the series' name ends with its triangle; `F13Panel.wedges` in the app), and `joined` lets the line fitted to them pass over the x values they bring; `legend: 'names'` leaves out a last value that says nothing (the far end of a distribution).

## 11. Tables, cells and order

These are the rules a dense board breaks first. They hold on both surfaces.

- **A table never scrolls sideways; it splits by meaning.** In this order: (1) write each axis once — a period is
  one column, value on line 1 and Δ% under it; (2) stack the blocks as separate tables, each with its own heading
  and sort, the lower one a focused top N; (3) give the remaining columns to the wider screen, a column set per
  breakpoint. Measured: the 13F board wanted 2,060 px for 24 columns against a 1,187 px laptop, and rule (1)
  alone took it to 12.
- **The first screen carries data.** A title, status chips and the table head may use it; rows start on it.
- **A box is a grid of cells.** Every cell of one column has the width of the widest element in that column; a row
  never sizes its own cells (one grid on the parent with `subgrid` rows, or fixed tracks — never a flex row per
  item). Alignment follows the cell's place: leftmost left, middle centred, rightmost right — and this holds for
  **every box that has text in it**, not only a grid's cells. A missing value's cell shows "—" in its
  place; the others do not move (contract_version 9; before it, the cell was empty).
- **Same order, same place.** Sibling boxes and lists show the same items in the same order at the same
  coordinates: the same rows in the same sequence and height in every box of a row of boxes, the same columns in
  every table of one kind, a box's action pinned to its bottom. A row with no value **stays in its place and
  shows "—"**; it is never dropped so the rows below move up. A value never wraps in one box and not in its
  neighbour: shorten the format instead.
- **Cells never overlap the next column.** A long value is written `figure · detail` — the figure on line 1 (at
  most 15 characters per part; a name in one of Welcome's lists stands whole while its table has the width), the detail on a small muted second line that wraps. Short columns (time, result,
  counts) never wrap and are sized to their widest value plus padding.
- **Row actions before the label.** The watch-list control stands **left of the ticker**, as the rule has always said — in v2 it *is* the symbol tile (§9.1), not a box beside it.
- **Every column a reader would rank by is sortable** (avo, 21 Nov 2026 16:52: *"ayrica stunlari siralama
  ozelligi de istiyorum"*). The header cell is the control: the first tap sorts descending, the second reverses,
  and **only the active column carries a caret**, pointing the way the values run. The sorted column and its
  direction are part of the board's URL, so a sorted view can be sent to someone and comes back the same. Two
  rules follow from §11's own grid: a row whose value in the sorted column is missing **sinks to the bottom
  whichever way the column points**, never to the top as a zero would; and sorting reorders rows only, so every
  cell keeps its column, width and alignment. Where a cell stacks two figures — the price with `1D` and `1W`
  under it — **each figure is its own sort target in the header**, because the cell is one column but three
  questions. Those secondary targets are the one place a web control is under 44 px, for the reason §5.1 gives.
- **A list avo orders by hand keeps his order** (Watch lists on the web, as v1 did it). A row or a section moves by its
  own grip. The first press on Symbol runs A to Z, on a figure from the largest; the third press gives the hand order
  back; Shift with a press sorts by a second column, each of the two wearing its rank. A sorted view is not his order,
  so the grips leave it, and it is not kept in the address.
- **One table, one period.** A table that sorts rows from different report periods together answers "who bought
  most" wrongly by construction. Pin the period, or do not show the row.
- **Problems first.** A status strip answers "do I need to act now?". Only problem cards show; everything fine
  folds into one "all good" line. Groups with problems come first and open; fresh groups are collapsed, their
  header carrying the missing count.
- **Less prose, more density** — one line per item with a status dot and one value; help, sources and logs behind
  a click — **but not sparse**: gauges, charts with legend tables, donuts and tables, not rows of identical text.

## 12. Honesty rules that are part of the design

- Every panel footer states `source · as of · age · delay/build`. Every board's status bar states rows, the
  producing build or job, and the as-of. Every derived judgement states its rule.
- A composite score appears **only when every input is in**.
- A screen that shows sample or stale data **says so in a banner** rather than looking live.
- **Private data** (the portfolio: account id, balances, positions) has its own board file, is shown on the
  tailnet only, and never reaches a log, a PR body, an issue, a fixture, a mock or the AI chat.
- Mocks and screenshots of a screen that shows data are rendered against **real rows** on homesrv, read-only,
  never invented values — except where there is no data behind the screen yet, which the PR states. The approved
  v2 mock is the stated exception: it is a picture and says on its own Portfolio screen that its figures are
  invented. Portfolio is the other one (#1818): its pictures are always drawn from an invented report, and no session
  opens or photographs the live screen.

## 13. What CI checks about this contract

`v2/tests/test_design_contract.py`, in the unit tier:

1. Every colour and scale token in §2's tables has **exactly** the value `v2/web/src/theme/tokens.css` gives it,
   and the file holds no token the contract omits. The contract cannot drift from the token file.
2. Every component row of §9 is a row of `v2/parity.json`, and every `parity.json` row is a §9 component.
3. Every row has a non-empty Android counterpart — **no web-only component**.
4. `contract_version` is the same in both files.

Already in CI and unchanged by this file: `v2/web/src/theme/tokens.test.ts` (every `var(--name)` names a token
the file defines — the silent failure of `var(--panel, #12161e)`), `ref/design-system/check_contrast.py` (every
text colour reaches AA on bg, card and card-2 in both schemes), and the `web` tier's Playwright screenshots at
1187 and 1884 px in light and dark.

## 14. Open dependencies, and what this contract does not decide

- **`--c1 … --c6` is in `ref/design-system/tokens.css` and `v2/web/src/theme/tokens.css`** (19 Dec 2026). The
  values and their order are decided (§2.3), and categorical charts of three to six series use the ramp in
  order (§10); no categorical chart is blocked on tokens.
- **Issue #1247** (the old dashboard's light `--pos`) is closed since 4 Dec 2026 (§2.3); v2 needed nothing.
- **Not decided here:** which boards exist and in what order the board tab row shows them (that follows the board
  list v2 ends with, spec §11.3); the saved-layout behaviour beyond its buttons (not exercised in the walk, spec
  §11.2); the Portfolio table's filled shape (inferred, spec §11.1); and anything about the door, the envelope or
  a provider. A component's *data* comes from its board's schema in `v2/schemas/`, not from here.
