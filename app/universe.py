"""Resolve one NSE midcap F&O stock universe plus every supported index derivative."""
import logging
import time as _time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable, Optional

from . import symbols as S
from .common import SymbolInfo
from .config import IST, OPTION_MIN_DAYS
from .upstox import expiry_to_date, stream_master

log = logging.getLogger("universe")


@dataclass
class OptionRec:
    expiry: datetime
    strike: float
    otype: str
    key: str
    tsym: str
    lot: int


@dataclass
class Universe:
    normal: list = field(default_factory=list)
    options: dict = field(default_factory=dict)
    dropped: dict = field(default_factory=dict)
    built_on: str = ""
    configured_symbols: list = field(default_factory=list)
    ready: bool = True
    validation_errors: list = field(default_factory=list)


def _pick_future(futs: list, today: datetime, roll_days: int = 2):
    live = sorted((f for f in futs if f[0].date() >= today.date()), key=lambda x: x[0])
    if not live:
        return None
    return next((f for f in live if (f[0].date() - today.date()).days >= roll_days), live[-1])


def resolve_nse(rows: Iterable[dict], today: datetime, stock_candidates: list,
                stock_reserve: list, extra_candidates: list = None, extra_reserve: list = None,
                index_allowlist: list = None, require_options: bool = False) -> Universe:
    """Resolve selected equity F&O underlyings and dynamically discover index derivatives.

    Index futures are identified by Upstox's documented underlying_type=INDEX. Equity
    underlyings are validated against cash EQ, FUT, CE and PE records. require_options
    is enabled by production so every stock signal can map to both option directions.
    """
    extra_candidates = extra_candidates or []
    extra_reserve = extra_reserve or []
    explicit_indices = set(index_allowlist or [])
    want = set(stock_candidates) | set(stock_reserve) | set(extra_candidates) | set(extra_reserve)
    eq: dict = {}
    fut_by_und: dict = {}
    index_futs: dict = {}
    index_spot_keys: dict = {}
    opts: dict = {}
    horizon = today + timedelta(days=45)

    # Prefer the cash-index feed for index strategy candles. The F&O future
    # remains the source of contract metadata (expiry/lot) and option discovery
    # remains tied to the same underlying. In particular, Upstox lists Nifty
    # FPI 150 as an NSE_INDEX instrument even when its NSE_FO future candle
    # endpoint returns an empty snapshot.
    index_spot_names = {
        "NIFTY": ("NIFTY 50",),
        "BANKNIFTY": ("NIFTY BANK", "NIFTY BANK INDEX"),
        "FINNIFTY": ("NIFTY FINANCIAL SERVICES", "NIFTY FIN SERVICE"),
        "MIDCPNIFTY": ("NIFTY MIDCAP SELECT", "NIFTY MIDCAP SELECT INDEX"),
        "NIFTYNXT50": ("NIFTY NEXT 50",),
        "NIFTYFPI": ("NIFTY FPI 150", "NIFTY INDIA FPI 150"),
    }
    def _normal_name(value):
        return "".join(ch for ch in str(value or "").upper() if ch.isalnum())

    wanted_index_names = {
        _normal_name(alias): symbol
        for symbol, aliases in index_spot_names.items()
        for alias in aliases
    }

    for row in rows:
        seg = row.get("segment")
        if seg == "NSE_INDEX":
            key = row.get("instrument_key")
            if key and str(key).startswith("NSE_INDEX|"):
                for label in (row.get("name"), row.get("trading_symbol"),
                              row.get("short_name")):
                    symbol = wanted_index_names.get(_normal_name(label))
                    if symbol and symbol in explicit_indices:
                        index_spot_keys[symbol] = key
            continue
        if seg == "NSE_EQ":
            sym = row.get("trading_symbol")
            if sym in want and row.get("instrument_type") == "EQ":
                eq[sym] = row
            continue
        if seg != "NSE_FO":
            continue
        und = row.get("underlying_symbol")
        exp = expiry_to_date(row.get("expiry"))
        if not und or exp is None or exp.date() < today.date():
            continue
        typ = row.get("instrument_type")
        underlying_type = str(row.get("underlying_type") or "").upper()
        if typ == "FUT":
            item = (exp, row.get("instrument_key"), int(row.get("lot_size") or 0),
                    row.get("trading_symbol", ""), float(row.get("tick_size") or 0.05))
            is_index = underlying_type == "INDEX" or und in explicit_indices
            if is_index and (not explicit_indices or und in explicit_indices):
                index_futs.setdefault(und, []).append(item)
            elif und in want:
                fut_by_und.setdefault(und, []).append(item)
        elif typ in ("CE", "PE") and exp <= horizon:
            is_index = underlying_type == "INDEX" or und in explicit_indices
            if und in want or (is_index and (not explicit_indices or und in explicit_indices)):
                opts.setdefault(und, []).append(OptionRec(
                    exp, float(row.get("strike_price") or 0), typ,
                    row.get("instrument_key", ""), row.get("trading_symbol", ""),
                    int(row.get("lot_size") or 0)))

    uni = Universe(built_on=today.strftime("%Y-%m-%d"), options=opts)
    dropped_stocks = []
    dropped_indices = sorted(explicit_indices - set(index_futs))

    def has_both_sides(name: str) -> bool:
        eligible = [o for o in opts.get(name, [])
                    if (o.expiry.date() - today.date()).days >= OPTION_MIN_DAYS]
        ce_expiries = {o.expiry for o in eligible if o.otype == "CE"}
        pe_expiries = {o.expiry for o in eligible if o.otype == "PE"}
        return bool(ce_expiries & pe_expiries)

    # Every index derivative discovered in the master, not a hard-coded five-index list.
    for name, futs in sorted(index_futs.items()):
        if require_options and not has_both_sides(name):
            dropped_indices.append(name)
            continue
        future = _pick_future(futs, today)
        if future:
            candle_key = index_spot_keys.get(name) or future[1]
            candle_source = "NSE_INDEX" if name in index_spot_keys else "NSE_FO_FUTURE_FALLBACK"
            log.info(
                "index future resolved: symbol=%s future_key=%s candle_key=%s "
                "candle_source=%s trading_symbol=%s expiry=%s lot_size=%s "
                "tick_size=%s segment=NSE_FO instrument_type=FUT",
                name, future[1], candle_key, candle_source, future[3],
                future[0].date(), future[2], future[4],
            )
            uni.normal.append(SymbolInfo(
                name, candle_key, "normal", lot=future[2], tick=0.05,
                is_index=True, expiry=future[0].strftime("%d%b%y").upper(),
                underlying=name))
        else:
            dropped_indices.append(name)

    seen = set()
    for name in list(stock_candidates) + list(stock_reserve) + list(extra_candidates) + list(extra_reserve):
        if name in seen:
            continue
        seen.add(name)
        if len([x for x in uni.normal if not x.is_index]) >= len(stock_candidates):
            break
        cash = eq.get(name)
        futs = fut_by_und.get(name)
        if not cash or not futs or (require_options and not has_both_sides(name)):
            dropped_stocks.append(name)
            continue
        future = _pick_future(futs, today)
        if not future:
            dropped_stocks.append(name)
            continue
        uni.normal.append(SymbolInfo(name, cash["instrument_key"], "normal",
                                     lot=future[2], tick=0.05, underlying=name))

    uni.dropped = {
        "normal": dropped_stocks,
        "indices": dropped_indices,
    }
    return uni




def option_moneyness_candidates(uni: Universe, underlying: str, spot: float,
                                side: str, today: datetime) -> dict:
    """Return same-expiry ATM, one-ITM and one-OTM contracts for research.

    For CALLs, ITM strikes are below spot and OTM strikes are above spot.
    For PUTs, ITM strikes are above spot and OTM strikes are below spot.
    OTM is returned separately so callers can observe it without selecting it.
    """
    if side not in ("LONG", "SHORT") or not isinstance(spot, (int, float)) or spot <= 0:
        return {"ATM": None, "ITM": None, "OTM": None}
    records = uni.options.get(underlying) or []
    wanted = "CE" if side == "LONG" else "PE"
    records = [
        rec for rec in records
        if rec.otype == wanted
        and (rec.expiry.date() - today.date()).days >= OPTION_MIN_DAYS
        and rec.strike > 0 and rec.key
    ]
    if not records:
        return {"ATM": None, "ITM": None, "OTM": None}

    expiry = min(rec.expiry for rec in records)
    same_expiry = [rec for rec in records if rec.expiry == expiry]
    atm = min(same_expiry, key=lambda rec: (abs(rec.strike - spot), rec.strike))

    if side == "LONG":
        itm_rows = [rec for rec in same_expiry if rec.strike < spot]
        otm_rows = [rec for rec in same_expiry if rec.strike > spot]
        itm = max(itm_rows, key=lambda rec: rec.strike) if itm_rows else None
        otm = min(otm_rows, key=lambda rec: rec.strike) if otm_rows else None
    else:
        itm_rows = [rec for rec in same_expiry if rec.strike > spot]
        otm_rows = [rec for rec in same_expiry if rec.strike < spot]
        itm = min(itm_rows, key=lambda rec: rec.strike) if itm_rows else None
        otm = max(otm_rows, key=lambda rec: rec.strike) if otm_rows else None

    return {"ATM": atm, "ITM": itm, "OTM": otm}


def nearby_options(uni: Universe, underlying: str, spot: float, side: str,
                   today: datetime, candidate_count: int = 5) -> list[OptionRec]:
    """Return nearest-expiry contracts around ATM, nearest strike first."""
    records = uni.options.get(underlying) or []
    wanted = "CE" if side == "LONG" else "PE"
    records = [r for r in records if r.otype == wanted
               and (r.expiry.date() - today.date()).days >= OPTION_MIN_DAYS]
    if not records:
        return []
    expiry = min(r.expiry for r in records)
    same_expiry = [r for r in records if r.expiry == expiry]
    same_expiry.sort(key=lambda r: (abs(r.strike - spot), r.strike))
    out, seen = [], set()
    for rec in same_expiry:
        if rec.key in seen:
            continue
        seen.add(rec.key)
        out.append(rec)
        if len(out) >= max(1, int(candidate_count)):
            break
    return out



def build_universe(today: Optional[datetime] = None, nse_rows=None) -> Universe:
    today = today or datetime.now(IST)
    master_started = _time.monotonic()
    try:
        rows = nse_rows if nse_rows is not None else stream_master("NSE")
        S.validate_fixed_universe()
        uni = resolve_nse(
            rows, today, S.FIXED_STOCK_SYMBOLS, [],
            index_allowlist=S.FIXED_INDEX_SYMBOLS, require_options=True,
        )
    except Exception:
        log.exception("NSE instrument-master download/parse/resolve failed after %.2fs",
                      _time.monotonic() - master_started)
        raise
    log.info("NSE instrument-master download/parse/resolve completed in %.2fs",
             _time.monotonic() - master_started)
    uni.configured_symbols = list(S.FIXED_FNO_SYMBOLS)
    stock_count = sum(not item.is_index for item in uni.normal)
    index_count = sum(item.is_index for item in uni.normal)
    log.info(
        "fixed F&O universe: configured=%d active=%d stocks=%d indices=%d invalid=%s",
        len(uni.configured_symbols), len(uni.normal), stock_count, index_count, uni.dropped,
    )
    configured = set(uni.configured_symbols)
    validated = {item.symbol for item in uni.normal}
    missing = sorted(configured - validated)
    unexpected = sorted(validated - configured)
    validation_errors = []
    if len(uni.configured_symbols) != S.EXPECTED_UNIVERSE_SIZE:
        validation_errors.append(
            f"configured universe count {len(uni.configured_symbols)} != {S.EXPECTED_UNIVERSE_SIZE}"
        )
    if len(uni.normal) != S.EXPECTED_UNIVERSE_SIZE:
        validation_errors.append(
            f"validated universe count {len(uni.normal)} != {S.EXPECTED_UNIVERSE_SIZE}"
        )
    if missing:
        validation_errors.append(f"missing configured underlyings: {missing}")
    if unexpected:
        validation_errors.append(f"unexpected underlyings: {unexpected}")
    uni.validation_errors = validation_errors
    uni.ready = not validation_errors
    if not uni.ready:
        log.error("fixed F&O universe is incomplete: %s", validation_errors)
    return uni


def pick_option(uni: Universe, underlying: str, spot: float, side: str,
                today: datetime, is_index: bool) -> Optional[OptionRec]:
    """Nearest available expiry, ATM CE for LONG or PE for SHORT."""
    records = uni.options.get(underlying) or []
    wanted = "CE" if side == "LONG" else "PE"
    records = [r for r in records if r.otype == wanted
               and (r.expiry.date() - today.date()).days >= OPTION_MIN_DAYS]
    if not records:
        return None
    expiry = min(r.expiry for r in records)
    same_expiry = [r for r in records if r.expiry == expiry]
    return min(same_expiry, key=lambda r: abs(r.strike - spot))
