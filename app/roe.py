"""Premium-based net ROE for completed option-buy signals.

The calculation is deliberately separate from underlying-price replay. It uses
an ask-side entry reference, a fresh bid-side exit quote after the signal closes,
and actual reconciled costs when available; otherwise it labels costs estimated.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math


def _number(value):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _mapping(value):
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        import json
        try:
            result = json.loads(value)
            return result if isinstance(result, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def _timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def selected_option_state(signal):
    """Return the selected ATM/ITM contract state, never an OTM observation."""
    tracking = _mapping(signal.get("option_tracking"))
    candidates = _mapping(tracking.get("contract_research"))
    for label in ("ATM", "ITM"):
        candidate = _mapping(candidates.get(label))
        if candidate.get("instrument_key") and candidate.get("status") == "SELECTED":
            candidate["lot_size"] = candidate.get("lot_size") or tracking.get("lot_size")
            return candidate, label
    if tracking.get("instrument_key") and tracking.get("entry_price") is not None:
        return tracking, tracking.get("primary_moneyness", "PRIMARY")
    return {}, None


def estimate_upstox_nse_option_costs(entry_premium, exit_bid, quantity):
    """Estimate standard Upstox NSE option round-trip charges (rates as of 2026-12-06).

    Entry ask and exit bid already include the quoted spread. Actual reconciled
    contract-note costs override this estimate; no extra slippage is invented.
    """
    entry = _number(entry_premium)
    exit_price = _number(exit_bid)
    qty = _number(quantity)
    if entry is None or exit_price is None or qty is None or entry <= 0 or exit_price <= 0 or qty <= 0:
        raise ValueError("positive entry, exit and quantity are required")
    buy_turnover = entry * qty
    sell_turnover = exit_price * qty
    turnover = buy_turnover + sell_turnover

    brokerage = 40.0  # ₹20 per executed order, buy + sell
    exchange = turnover * 0.0003553  # NSE options premium transaction charge: 0.03553%
    stt = sell_turnover * 0.0015  # options STT from 1-Apr-2026: 0.15% on sell premium
    stamp = buy_turnover * 0.00003  # stamp duty: 0.003% on buy premium
    sebi = turnover * (10.0 / 10_000_000.0)  # ₹10 per crore
    ipft = turnover * (0.01 / 10_000_000.0)  # ₹0.01 per crore on premium turnover
    gst = 0.18 * (brokerage + exchange + ipft)
    total = brokerage + exchange + stt + stamp + sebi + ipft + gst
    return {
        "fee_schedule_status": "INDICATIVE_IPFT_PAGE_CONFLICT",
        "fee_schedule_note": (
            "Upstox's published charges page lists IPFT as ₹0.01/crore in its current table "
            "but also retains ₹0.50/lakh in a legacy section; confirm against the contract note."
        ),
        "brokerage_rupees": brokerage,
        "exchange_charges_rupees": exchange,
        "stt_rupees": stt,
        "stamp_duty_rupees": stamp,
        "sebi_charges_rupees": sebi,
        "ipft_charges_rupees": ipft,
        "gst_rupees": gst,
        "other_fees_rupees": 0.0,
        "slippage_rupees": 0.0,
        "total_cost_rupees": total,
    }


def calculate_net_option_roe(signal, quote_rows, max_exit_delay_sec=30.0):
    """Calculate completed option-buy ROE from entry ask to post-close bid.

    Actual manually reconciled costs override estimated round-trip cost percent.
    Missing entry, close timestamp, or prompt post-close bid means ROE is unknown;
    it is never filled using a later MFE or stale quote.
    """
    state, moneyness = selected_option_state(signal)
    if not state:
        return {"roe_status": "NO_SELECTED_CONTRACT", "moneyness": moneyness}

    actual = _mapping(signal.get("actual_option_costs"))
    actual_quantity = _number(actual.get("quantity"))
    lot_size = _number(state.get("lot_size"))
    quantity = actual_quantity if actual_quantity is not None and actual_quantity > 0 else lot_size
    if quantity is None or quantity <= 0:
        return {
            "roe_status": "COST_DATA_MISSING",
            "moneyness": moneyness,
            "reason": "selected contract lot size or actual quantity is unavailable",
        }

    entry = _number(state.get("entry_price"))
    entry_bid = _number(state.get("entry_bid"))
    entry_ask_qty = _number(state.get("entry_ask_qty"))
    crossed_entry_book = entry_bid is not None and entry is not None and entry_bid > entry
    if (entry is None or entry <= 0 or state.get("entry_source") != "ASK"
            or entry_ask_qty is None or entry_ask_qty < quantity or crossed_entry_book):
        return {
            "roe_status": "NO_FRESH_ENTRY_QUOTE",
            "moneyness": moneyness,
            "reason": "fresh non-crossed ask depth must cover the full calculated quantity",
        }

    closed_at = _timestamp(signal.get("closed_at"))
    if closed_at is None:
        return {"roe_status": "SIGNAL_NOT_CLOSED", "moneyness": moneyness}

    instrument_key = state.get("instrument_key")
    candidates = []
    for quote in quote_rows or []:
        # The exporter already groups by signal_id; keep this guard here too so
        # direct callers cannot accidentally pass another signal's quote tape.
        quote_signal_id = quote.get("signal_id")
        signal_id = signal.get("id")
        # A quote without both identifiers cannot be proven to belong to this
        # exact signal. Fail closed instead of accepting an unscoped quote row.
        if (signal_id is None or quote_signal_id is None
                or str(quote_signal_id) != str(signal_id)):
            continue
        if instrument_key and quote.get("instrument_key") != instrument_key:
            continue
        # The order-book receipt time, not a later LTP/stream update, must
        # prove that this bid was refreshed after the underlying signal closed.
        stamp = _timestamp(quote.get("book_received_at"))
        if stamp is None or stamp < closed_at:
            continue
        received_stamp = _timestamp(quote.get("quote_received_at") or quote.get("quote_timestamp"))
        if received_stamp is not None and received_stamp < stamp:
            continue
        delay = (stamp - closed_at).total_seconds()
        if delay > max_exit_delay_sec:
            continue
        book_age = _number(quote.get("book_quote_age_sec"))
        bid = _number(quote.get("bid"))
        ask = _number(quote.get("ask"))
        bid_qty = _number(quote.get("bid_qty"))
        crossed_exit_book = ask is not None and ask > 0 and bid is not None and ask < bid
        if (book_age is None or book_age < 0 or book_age > 20
                or bid is None or bid <= 0 or bid_qty is None or bid_qty < quantity
                or crossed_exit_book):
            continue
        candidates.append((delay, stamp, bid, quote))
    if not candidates:
        return {
            "roe_status": "NO_FRESH_EXIT_BID",
            "moneyness": moneyness,
            "entry_premium": entry,
            "closed_at": closed_at.isoformat(),
        }

    delay, exit_stamp, exit_bid, quote = min(candidates, key=lambda item: (item[0], item[1]))
    gross_per_unit = exit_bid - entry
    gross_roe_pct = gross_per_unit / entry * 100.0

    # A partial reconciliation is not a complete cost total. In particular,
    # missing exchange/STT/stamp/GST fields must never silently become zero.
    # The database reconciliation writer stores an explicit total_cost_rupees;
    # without it, fall back to the transparent Upstox estimate.
    total_actual_cost = _number(actual.get("total_cost_rupees"))

    if (actual_quantity is not None and actual_quantity > 0
            and total_actual_cost is not None and total_actual_cost >= 0):
        cost_per_unit = total_actual_cost / actual_quantity
        cost_basis = "BROKER_COSTS_RECONCILED"
        quantity_basis = "ACTUAL_QUANTITY"
        component_keys = ("brokerage_rupees", "other_fees_rupees", "slippage_rupees")
        cost_breakdown = {
            key: _number(actual.get(key)) for key in component_keys
        }
        cost_breakdown["total_cost_rupees"] = total_actual_cost
        cost_breakdown_completeness = (
            "AGGREGATED_OTHER_FEES"
            if all(value is not None for value in cost_breakdown.values())
            else "TOTAL_ONLY"
        )
        quantity = actual_quantity
    else:
        cost_breakdown = estimate_upstox_nse_option_costs(entry, exit_bid, quantity)
        cost_per_unit = cost_breakdown["total_cost_rupees"] / quantity
        cost_basis = "UPSTOX_NSE_ESTIMATE"
        cost_breakdown_completeness = "ITEMIZED_ESTIMATE"
        quantity_basis = (
            "ACTUAL_QUANTITY" if actual_quantity is not None and actual_quantity > 0
            else "ONE_LOT_ASSUMED"
        )

    net_per_unit = gross_per_unit - cost_per_unit
    net_roe_pct = net_per_unit / entry * 100.0
    capital = entry * quantity
    net_pnl = net_per_unit * quantity
    return {
        "roe_status": "CALCULATED",
        "roe_type": (
            "QUOTE_BASED_WITH_RECONCILED_COSTS"
            if cost_basis == "BROKER_COSTS_RECONCILED"
            else "QUOTE_BASED_ESTIMATE"
        ),
        "price_basis": "SIGNAL_TIME_ASK_AND_POST_CLOSE_BID_PROXY_NOT_ACTUAL_FILLS",
        "moneyness": moneyness,
        "instrument_key": instrument_key,
        "entry_premium": round(entry, 4),
        "entry_source": state.get("entry_source"),
        "exit_bid": round(exit_bid, 4),
        "exit_quote_timestamp": exit_stamp.isoformat(),
        "exit_quote_delay_sec": round(delay, 3),
        "gross_pnl_per_unit": round(gross_per_unit, 4),
        "gross_roe_pct": round(gross_roe_pct, 4),
        "cost_per_unit": round(cost_per_unit, 4),
        "cost_basis": cost_basis,
        "fee_schedule_status": cost_breakdown.get("fee_schedule_status", "BROKER_RECONCILED"),
        "fee_schedule_note": cost_breakdown.get("fee_schedule_note"),
        "cost_breakdown_completeness": cost_breakdown_completeness,
        "quantity_basis": quantity_basis,
        "net_pnl_per_unit": round(net_per_unit, 4),
        "net_roe_pct": round(net_roe_pct, 4),
        "quantity": int(quantity),
        "capital_deployed_rupees": round(capital, 2),
        "net_pnl_rupees": round(net_pnl, 2),
        "brokerage_rupees": (round(_number(cost_breakdown.get("brokerage_rupees")), 4) if _number(cost_breakdown.get("brokerage_rupees")) is not None else None),
        "exchange_charges_rupees": (round(_number(cost_breakdown.get("exchange_charges_rupees")), 4) if _number(cost_breakdown.get("exchange_charges_rupees")) is not None else None),
        "stt_rupees": (round(_number(cost_breakdown.get("stt_rupees")), 4) if _number(cost_breakdown.get("stt_rupees")) is not None else None),
        "stamp_duty_rupees": (round(_number(cost_breakdown.get("stamp_duty_rupees")), 4) if _number(cost_breakdown.get("stamp_duty_rupees")) is not None else None),
        "sebi_charges_rupees": (round(_number(cost_breakdown.get("sebi_charges_rupees")), 4) if _number(cost_breakdown.get("sebi_charges_rupees")) is not None else None),
        "ipft_charges_rupees": (round(_number(cost_breakdown.get("ipft_charges_rupees")), 6) if _number(cost_breakdown.get("ipft_charges_rupees")) is not None else None),
        "gst_rupees": (round(_number(cost_breakdown.get("gst_rupees")), 4) if _number(cost_breakdown.get("gst_rupees")) is not None else None),
        "other_fees_rupees": (round(_number(cost_breakdown.get("other_fees_rupees")), 4) if _number(cost_breakdown.get("other_fees_rupees")) is not None else None),
        "slippage_rupees": (round(_number(cost_breakdown.get("slippage_rupees")), 4) if _number(cost_breakdown.get("slippage_rupees")) is not None else None),
        "total_cost_rupees": (round(_number(cost_breakdown.get("total_cost_rupees")), 4) if _number(cost_breakdown.get("total_cost_rupees")) is not None else None),
        "exit_book_age_sec": round(_number(quote.get("book_quote_age_sec")), 3),
    }


def summarize_net_roe(rows):
    """Summarize only completed premium trades with a calculated net ROE."""
    calculated = [row for row in rows if row.get("roe_status") == "CALCULATED"]
    returns = [_number(row.get("net_roe_pct")) for row in calculated]
    returns = [value for value in returns if value is not None]
    wins = [value for value in returns if value > 0]
    losses = [value for value in returns if value < 0]
    capital_rows = [row for row in calculated
                    if _number(row.get("capital_deployed_rupees")) is not None
                    and _number(row.get("net_pnl_rupees")) is not None]
    total_capital = sum(float(row["capital_deployed_rupees"]) for row in capital_rows)
    total_pnl = sum(float(row["net_pnl_rupees"]) for row in capital_rows)
    gross_profit = sum(float(row["net_pnl_rupees"]) for row in capital_rows
                       if float(row["net_pnl_rupees"]) > 0)
    gross_loss = abs(sum(float(row["net_pnl_rupees"]) for row in capital_rows
                         if float(row["net_pnl_rupees"]) < 0))
    return {
        "signals": len(rows),
        "calculated_trades": len(calculated),
        "unavailable_trades": len(rows) - len(calculated),
        "win_rate_pct": round(100 * len(wins) / len(returns), 2) if returns else None,
        "average_net_roe_pct": round(sum(returns) / len(returns), 4) if returns else None,
        "median_net_roe_pct": (round((sorted(returns)[(len(returns) - 1) // 2] + sorted(returns)[len(returns) // 2]) / 2.0, 4) if returns else None),
        "total_capital_deployed_rupees": round(total_capital, 2) if capital_rows else None,
        "total_net_pnl_rupees": round(total_pnl, 2) if capital_rows else None,
        "capital_turnover_weighted_net_roe_pct": (
            round(total_pnl / total_capital * 100.0, 4) if total_capital > 0 else None
        ),
        "profit_factor": (
            round(gross_profit / gross_loss, 4) if gross_loss > 0
            else (None if gross_profit == 0 else "inf")
        ) if capital_rows else None,
        "cost_basis": (
            "MIXED_ACTUAL_AND_UPSTOX_ESTIMATE"
            if len({row.get("cost_basis") for row in calculated}) > 1
            else next(iter({row.get("cost_basis") for row in calculated}), None)
        ) if calculated else None,
        "price_basis": "QUOTE_BASED_NOT_REALIZED_FILL_PNL",
        "portfolio_roe_note": (
            "Capital-turnover-weighted quote-based trade ROE, not account-level portfolio ROE; "
            "concurrent exposure and account sizing are not modelled."
        ),
    }
