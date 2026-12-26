"""Persistent IBKR option contract list (avo 3 Dec 2026 20:46: two years of expiries). Market data only.
For each name in names.csv (symbol, spot): every SMART expiry within MAX_DAYS, every strike (avo 3 Dec 21:39),
one reqContractDetails per (name, expiry), appended to contracts_all.csv; done_all.csv records finished (name, expiry) so a
rerun continues. Stops at the first timeout: the gateway's contract-detail service stalls after a few thousand
contracts (1-2 Dec) and only a gateway restart clears it; restart, then run again.
An expiry has few strikes when it opens and IBKR adds more as the price moves, so after the new expiries the run reads
the near ones again, the longest unread first, and adds the contracts the list does not hold. Nothing is removed. A
failure there ends the run as done (0): the loop around this script restarts the gateway on 3, which would cut the live
prices.
An index (INDEXES) is read for its nearest INDEX_EXPIRIES expiries only: the live option flow needs four, and the whole
SPX chain alone is 30,520 contracts (8 Dec). A failure there costs that index a night, nothing else.
The nightly run uses the copy in the data folder, beside the three csv files it reads and writes."""
import csv, datetime as dt, sys
from pathlib import Path
from ib_async import IB, Index, Stock, Option

OUT = Path(__file__).resolve().parent
NAMES, CONTRACTS, DONE = OUT / "names.csv", OUT / "contracts_all.csv", OUT / "done_all.csv"  # every strike from 3 Dec 21:40 (avo); contracts.csv/done.csv are the +-30 % first pass
MAX_DAYS = None  # no filter at all (avo 3 Dec 22:19: "hic filtre yapmadan")
REREAD_DAYS = 28
INDEXES = {"SPX": "CBOE", "NDX": "NASDAQ", "RUT": "RUSSELL", "VIX": "CBOE"}  # core/providers/ibkr_tws.py INDEXES; this file runs alone
INDEX_EXPIRIES = 6    # two to spare for nights that fail; four took 8,478 contracts (26 Dec)
REREAD_CONTRACTS = 15_000  # a night, the new expiries counted in; the gateway hung after 34 to 37 thousand (3-4 Dec), and 28 days hold about 66,500
FIELDS = ["conId", "symbol", "expiry", "right", "strike", "tradingClass", "multiplier", "added"]


def log(msg):
    line = f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    with open(OUT / "build.log", "a") as f:
        f.write(line + "\n")


def reread_queue(done_rows, today):
    """The (symbol, expiry) pairs of the next REREAD_DAYS days, the longest unread first."""
    first, last = (d.strftime("%Y%m%d") for d in (today, today + dt.timedelta(days=REREAD_DAYS)))
    read_at = {(r["symbol"], r["expiry"]): r["at"] for r in done_rows if first <= r["expiry"] <= last}
    return sorted(read_at, key=lambda pair: (read_at[pair], pair))


def main():
    today = dt.date.today()
    last = "99991231" if MAX_DAYS is None else (today + dt.timedelta(days=MAX_DAYS)).strftime("%Y%m%d")
    done_rows = list(csv.DictReader(open(DONE))) if DONE.exists() else []
    done = {(r["symbol"], r["expiry"]) for r in done_rows}
    held = {int(r["conId"]) for r in csv.DictReader(open(CONTRACTS))} if CONTRACTS.exists() else set()
    names = [(r["symbol"], float(r["spot"])) for r in csv.DictReader(open(NAMES)) if r["spot"]]
    new_c, new_d = not CONTRACTS.exists(), not DONE.exists()
    ib = IB(); ib.RequestTimeout = 90
    # not ib.connect: that also asks for the account's positions and executions, readonly or not (ib_async 2.1.0)
    ib.wrapper.clientId = 90
    ib.run(ib.client.connectAsync("127.0.0.1", 4001, 90, 30))
    added = seen = 0
    with open(CONTRACTS, "a", newline="") as fc, open(DONE, "a", newline="") as fd:
        wc, wd = csv.writer(fc), csv.writer(fd)
        if new_c: wc.writerow(FIELDS)
        if new_d: wd.writerow(["symbol", "expiry", "kept", "at"])

        def read(sym, e):
            """One request; appends the contracts the list does not hold and returns (read, added)."""
            got = [cd.contract for cd in ib.reqContractDetails(Option(sym, e, 0, "", "SMART", currency="USD"))]
            new = [o for o in got if o.conId not in held]
            for o in new:
                wc.writerow([o.conId, o.symbol, o.lastTradeDateOrContractMonth, o.right, o.strike, o.tradingClass,
                             o.multiplier, today.isoformat()])
            held.update(o.conId for o in new)
            wd.writerow([sym, e, len(got), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")])
            fc.flush(); fd.flush()
            return len(got), len(new)

        for sym, spot in names:
            try:
                stk = Stock(sym, "SMART", "USD"); ib.qualifyContracts(stk)
                if not stk.conId:  # index, delisted or a symbol IBKR spells otherwise: skip, do not stop the list
                    log(f"{sym}: not a qualified US stock, skipped"); continue
                chs = [x for x in ib.reqSecDefOptParams(sym, "", "STK", stk.conId) if x.exchange == "SMART"]
            except Exception as e:
                log(f"{sym}: secdef failed ({e!r}); stopping, {added} contracts added"); return 3
            exps = sorted({e for x in chs for e in x.expirations if today.strftime("%Y%m%d") <= e <= last})
            for e in exps:
                if (sym, e) in done:
                    continue
                try:
                    got, new = read(sym, e)
                    seen, added = seen + got, added + new
                except Exception as err:  # timeout: the contract service stalled
                    log(f"{sym} {e}: failed ({err!r}); stopping, {added} contracts added"); return 3
            log(f"{sym}: {len(exps)} expiries, total added so far {added}")
        for sym, exchange in INDEXES.items():
            try:
                idx = Index(sym, exchange, "USD"); ib.qualifyContracts(idx)
                chs = [x for x in ib.reqSecDefOptParams(sym, "", "IND", idx.conId) if x.exchange == "SMART"]
                exps = sorted({e for x in chs for e in x.expirations if e >= today.strftime("%Y%m%d")})[:INDEX_EXPIRIES]
                for e in exps:
                    if (sym, e) not in done:
                        got, new = read(sym, e)
                        seen, added = seen + got, added + new
                log(f"{sym}: the nearest {len(exps)} expiries, total added so far {added}")
            except Exception as err:
                log(f"{sym}: failed ({err!r}); its other expiries wait for the next night")
        queue, reads, late, failed = reread_queue(done_rows, today), 0, 0, 0
        for sym, e in queue:
            if seen >= REREAD_CONTRACTS or failed == 2:     # one pair that always fails must not hold up the others
                break
            try:
                got, new = read(sym, e)
            except Exception as err:
                log(f"re-read {sym} {e}: failed ({err!r})"); failed += 1; continue
            reads, seen, late = reads + 1, seen + got, late + new
        if queue:
            log(f"re-read {reads} of {len(queue)} near expiries, {late} new; {seen} contracts read tonight")
        added += late
    ib.disconnect()
    log(f"all names done, {added} contracts added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
