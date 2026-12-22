"""Persistent IBKR option contract list (avo 3 Dec 2026 20:46: two years of expiries). Market data only.
For each name in names.csv (symbol, spot): every SMART expiry within MAX_DAYS, every strike (avo 3 Dec 21:39),
one reqContractDetails per (name, expiry), appended to contracts_all.csv; done_all.csv records finished (name, expiry) so a
rerun continues. Stops at the first timeout: the gateway's contract-detail service stalls after a few thousand
contracts (1-2 Dec) and only a gateway restart clears it; restart, then run again."""
import csv, datetime as dt, sys
from pathlib import Path
from ib_async import IB, Stock, Option

OUT = Path(__file__).resolve().parent
NAMES, CONTRACTS, DONE = OUT / "names.csv", OUT / "contracts_all.csv", OUT / "done_all.csv"  # every strike from 3 Dec 21:40 (avo); contracts.csv/done.csv are the +-30 % first pass
MAX_DAYS = None  # no filter at all (avo 3 Dec 22:19: "hic filtre yapmadan")
FIELDS = ["conId", "symbol", "expiry", "right", "strike", "tradingClass", "multiplier", "added"]


def log(msg):
    line = f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {msg}"
    print(line, flush=True)
    with open(OUT / "build.log", "a") as f:
        f.write(line + "\n")


def main():
    today = dt.date.today()
    last = "99991231" if MAX_DAYS is None else (today + dt.timedelta(days=MAX_DAYS)).strftime("%Y%m%d")
    done = {(r["symbol"], r["expiry"]) for r in csv.DictReader(open(DONE))} if DONE.exists() else set()
    names = [(r["symbol"], float(r["spot"])) for r in csv.DictReader(open(NAMES)) if r["spot"]]
    new_c, new_d = not CONTRACTS.exists(), not DONE.exists()
    ib = IB(); ib.RequestTimeout = 90
    ib.connect("127.0.0.1", 4001, clientId=90, readonly=True, timeout=30)
    added = 0
    with open(CONTRACTS, "a", newline="") as fc, open(DONE, "a", newline="") as fd:
        wc, wd = csv.writer(fc), csv.writer(fd)
        if new_c: wc.writerow(FIELDS)
        if new_d: wd.writerow(["symbol", "expiry", "kept", "at"])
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
                    cds = ib.reqContractDetails(Option(sym, e, 0, "", "SMART", currency="USD"))
                except Exception as err:  # timeout: the contract service stalled
                    log(f"{sym} {e}: failed ({err!r}); stopping, {added} contracts added"); return 3
                keep = [cd.contract for cd in cds]
                for o in keep:
                    wc.writerow([o.conId, o.symbol, o.lastTradeDateOrContractMonth, o.right, o.strike, o.tradingClass,
                                 o.multiplier, today.isoformat()])
                wd.writerow([sym, e, len(keep), dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")])
                fc.flush(); fd.flush(); added += len(keep)
            log(f"{sym}: {len(exps)} expiries, total added so far {added}")
    ib.disconnect()
    log(f"all names done, {added} contracts added")
    return 0


if __name__ == "__main__":
    sys.exit(main())
