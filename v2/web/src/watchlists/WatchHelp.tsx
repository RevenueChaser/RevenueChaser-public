/** The board's help, v1's own text (`module_watchlists/board.py` `HELP`) with v2's controls named where they differ. */
export function WatchHelp() {
  return (
    <details className="rc-wl-help" data-rc="wl-help">
      <summary>What am I looking at?</summary>
      <p>
        Your own watch lists, the way you keep them in TradingView: a named list with a description, ordered sections, and
        one row per symbol. The column tabs (Price, Financials, Performance, Risk, Technicals) change which numbers the same
        rows show.
      </p>
      <p>
        The numbers come from what this repository already stores. A US listing shows its last stored close, the change
        against the close before it, that session&apos;s volume, the average volume of the last 20 sessions and its market
        cap. A market series (VIX, the Treasury yields) shows its level and change only. A symbol we have no source for (a
        foreign listing, a future, an FX pair) keeps its place in the list and says so; issue #785 is the hunt for a source.
      </p>
      <p>
        <b>Performance</b>, <b>Risk</b> and <b>Technicals</b> are worked out here from the stored daily bars, by
        TradingView&apos;s published method: fifteen moving averages and eleven oscillators vote, and the rating is the mean
        of their votes (hover a rating to see it). <b>They will not match TradingView digit for digit</b>: the bars are ours
        and the session is ours, and a name whose history is too short for a window shows — rather than a number made up
        from a shorter one. Beta is against SPY, over the sessions the two actually share. These three tabs read five years
        of bars, so they are fetched the first time you open them, not on every load.
      </p>
      <p>
        <b>Financials</b> reads the SEC statements the fundamentals layer holds: revenue and EPS over the trailing twelve
        months where a 10-Q follows the fiscal year, the fiscal year otherwise (hover a number to see which). EPS is the
        diluted one the company files, after preferred dividends: the fiscal year&apos;s, plus this year&apos;s quarters,
        minus the same quarters of last year. Where that sum cannot be used, EPS is net income over
        the newest share count, before preferred dividends, and the hover says so: when a quarter&apos;s EPS is missing,
        when the share count has at least doubled or halved since (a listing; a split does not count),
        or when the sum shows a profit although the twelve months are a net loss. P/E is the last close over that EPS, and a loss shows —. Dividend is the cash paid per share over the last year, one-off specials
        left out, and Yield is that over the last close. Beta is the one-year one against SPY.
      </p>
      <p>
        Nothing is fetched here: a watch list is yours, not downloaded, and the numbers beside it are whatever the price and
        spine datasets last stored. <b>REFRESH</b> reads the lists and those datasets again.
      </p>
      <p>
        Drag a row by its handle to move it inside a section or into another one; drag a section heading by its handle to
        move the section. A sorted table is not your own order, so the handles leave: press the sorted header until the order
        is yours again. Shift with a press sorts by a second column. The search box adds a symbol to the section named beside
        it, <b>+ Section</b> adds a heading, and the ⋯ menu renames the list, edits its description, makes a new one or
        deletes it.
      </p>
    </details>
  );
}
