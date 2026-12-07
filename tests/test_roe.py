from app.roe import calculate_net_option_roe, summarize_net_roe


def signal(closed_at="2026-12-01T10:00:00+05:30", costs=None):
    return {
        "id": 1, "module": "A", "symbol": "RELIANCE", "side": "LONG",
        "closed_at": closed_at,
        "actual_option_costs": costs or {},
        "option_tracking": {
            "contract_research": {
                "ATM": {
                    "status": "OBSERVATION_ONLY",
                    "instrument_key": "ATM_KEY",
                    "entry_price": 100.0,
                    "entry_source": "ASK",
                    "estimated_total_cost_pct": 1.0,
                },
                "ITM": {
                    "status": "SELECTED",
                    "instrument_key": "ITM_KEY",
                    "entry_price": 200.0,
                    "entry_source": "ASK",
                    "entry_ask_qty": 50,
                    "estimated_total_cost_pct": 0.5,
                    "lot_size": 50,
                },
                "OTM": {
                    "status": "OBSERVATION_ONLY",
                    "instrument_key": "OTM_KEY",
                    "entry_price": 50.0,
                    "estimated_total_cost_pct": 1.0,
                },
            }
        },
    }


def quote(key, stamp, bid, age=1):
    return {
        "signal_id": 1,
        "instrument_key": key,
        "quote_timestamp": stamp,
        "quote_received_at": stamp,
        "book_received_at": stamp,
        "bid": bid,
        "bid_qty": 50,
        "ask": bid + 0.2,
        "quote_age_sec": age,
        "book_quote_age_sec": age,
    }


def test_net_roe_uses_selected_contract_ask_entry_and_fresh_bid_exit():
    row = calculate_net_option_roe(signal(), [
        quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0),
        quote("OTM_KEY", "2026-12-01T10:00:01+05:30", 90.0),
    ])
    assert row["roe_status"] == "CALCULATED"
    assert row["moneyness"] == "ITM"
    assert row["entry_premium"] == 200.0
    assert row["exit_bid"] == 220.0
    assert row["gross_roe_pct"] == 10.0
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["net_roe_pct"] == 9.2717


def test_net_roe_uses_actual_reconciled_costs_when_available():
    row = calculate_net_option_roe(
        signal(costs={
            "quantity": 50,
            "brokerage_rupees": 20,
            "other_fees_rupees": 30,
            "slippage_rupees": 50,
            "total_cost_rupees": 100,
        }),
        [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)],
    )
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["cost_breakdown_completeness"] == "AGGREGATED_OTHER_FEES"
    assert row["cost_per_unit"] == 2.0
    assert row["net_roe_pct"] == 9.0
    assert row["capital_deployed_rupees"] == 10000.0
    assert row["net_pnl_rupees"] == 900.0


def test_net_roe_does_not_use_stale_or_delayed_exit_quote():
    row = calculate_net_option_roe(signal(), [
        quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0, age=25),
        quote("ITM_KEY", "2026-12-01T10:01:00+05:30", 220.0, age=1),
    ])
    assert row["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_requires_closed_signal_and_fresh_entry():
    open_row = calculate_net_option_roe(signal(closed_at=None), [])
    assert open_row["roe_status"] == "SIGNAL_NOT_CLOSED"

    missing = signal()
    missing["option_tracking"]["contract_research"]["ITM"]["entry_price"] = None
    row = calculate_net_option_roe(missing, [])
    assert row["roe_status"] == "NO_FRESH_ENTRY_QUOTE"


def test_net_roe_summary_separates_unknown_trades_and_rupee_weighted_return():
    rows = [
        {"roe_status": "CALCULATED", "net_roe_pct": 9.0,
         "capital_deployed_rupees": 10000.0, "net_pnl_rupees": 900.0,
         "cost_basis": "BROKER_COSTS_RECONCILED"},
        {"roe_status": "CALCULATED", "net_roe_pct": -5.0,
         "capital_deployed_rupees": 5000.0, "net_pnl_rupees": -250.0,
         "cost_basis": "BROKER_COSTS_RECONCILED"},
        {"roe_status": "NO_FRESH_EXIT_BID"},
    ]
    report = summarize_net_roe(rows)
    assert report["signals"] == 3
    assert report["calculated_trades"] == 2
    assert report["unavailable_trades"] == 1
    assert report["average_net_roe_pct"] == 2.0
    assert report["total_capital_deployed_rupees"] == 15000.0
    assert report["total_net_pnl_rupees"] == 650.0
    assert report["capital_turnover_weighted_net_roe_pct"] == 4.3333


def test_net_roe_rejects_missing_or_zero_exit_bid_quantity():
    missing = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    missing.pop("bid_qty")
    assert calculate_net_option_roe(signal(), [missing])["roe_status"] == "NO_FRESH_EXIT_BID"

    zero = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    zero["bid_qty"] = 0
    assert calculate_net_option_roe(signal(), [zero])["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_rejects_entry_without_positive_ask_quantity():
    missing = signal()
    missing["option_tracking"]["contract_research"]["ITM"].pop("entry_ask_qty")
    assert calculate_net_option_roe(missing, [])["roe_status"] == "NO_FRESH_ENTRY_QUOTE"

    zero = signal()
    zero["option_tracking"]["contract_research"]["ITM"]["entry_ask_qty"] = 0
    assert calculate_net_option_roe(zero, [])["roe_status"] == "NO_FRESH_ENTRY_QUOTE"


def test_net_roe_rejects_entry_ask_depth_smaller_than_full_lot():
    row = signal()
    row["option_tracking"]["contract_research"]["ITM"]["entry_ask_qty"] = 49
    result = calculate_net_option_roe(
        row, [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)]
    )
    assert result["roe_status"] == "NO_FRESH_ENTRY_QUOTE"


def test_net_roe_rejects_exit_bid_depth_smaller_than_full_lot():
    shallow = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    shallow["bid_qty"] = 49
    result = calculate_net_option_roe(signal(), [shallow])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_rejects_post_close_trade_update_with_pre_close_order_book():
    row = quote("ITM_KEY", "2026-12-01T10:00:01+05:30", 220.0)
    row["book_received_at"] = "2026-12-01T09:59:59+05:30"
    row["book_quote_age_sec"] = 1
    result = calculate_net_option_roe(signal(), [row])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_requires_an_explicit_order_book_receipt_timestamp():
    row = quote("ITM_KEY", "2026-12-01T10:00:01+05:30", 220.0)
    row.pop("book_received_at")
    result = calculate_net_option_roe(signal(), [row])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_rejects_crossed_entry_book():
    row = signal()
    row["option_tracking"]["contract_research"]["ITM"]["entry_bid"] = 201.0
    result = calculate_net_option_roe(
        row, [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)]
    )
    assert result["roe_status"] == "NO_FRESH_ENTRY_QUOTE"


def test_net_roe_rejects_crossed_exit_book():
    row = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    row["ask"] = 219.9
    result = calculate_net_option_roe(signal(), [row])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"



def test_partial_actual_cost_record_never_turns_missing_fees_into_zero():
    partial = signal(costs={"quantity": 50, "brokerage_rupees": 20})
    row = calculate_net_option_roe(
        partial, [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)]
    )
    assert row["roe_status"] == "CALCULATED"
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["quantity_basis"] == "ACTUAL_QUANTITY"
    assert row["total_cost_rupees"] > 20.0


def test_explicit_actual_total_can_be_used_without_inventing_breakdown():
    row = calculate_net_option_roe(
        signal(costs={"quantity": 50, "total_cost_rupees": 100.0}),
        [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)],
    )
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["cost_breakdown_completeness"] == "TOTAL_ONLY"
    assert row["total_cost_rupees"] == 100.0
    assert row["brokerage_rupees"] is None
    assert row["other_fees_rupees"] is None
    assert row["slippage_rupees"] is None



def test_upstox_estimated_costs_flag_published_ipft_rate_conflict():
    row = calculate_net_option_roe(
        signal(), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)]
    )
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["fee_schedule_status"] == "INDICATIVE_IPFT_PAGE_CONFLICT"
    assert "contract note" in row["fee_schedule_note"]



def test_manual_cost_reconciliation_does_not_mislabel_quote_prices_as_actual_fills():
    row = calculate_net_option_roe(
        signal(costs={
            "quantity": 50,
            "brokerage_rupees": 20,
            "other_fees_rupees": 30,
            "slippage_rupees": 50,
            "total_cost_rupees": 100,
        }),
        [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)],
    )
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["roe_type"] == "QUOTE_BASED_WITH_RECONCILED_COSTS"
    assert row["price_basis"] == "SIGNAL_TIME_ASK_AND_POST_CLOSE_BID_PROXY_NOT_ACTUAL_FILLS"


def test_roe_summary_identifies_quote_based_not_realized_fill_pnl():
    row = calculate_net_option_roe(
        signal(), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)]
    )
    summary = summarize_net_roe([row])
    assert summary["price_basis"] == "QUOTE_BASED_NOT_REALIZED_FILL_PNL"



def test_net_roe_rejects_quote_from_another_signal_even_when_contract_matches():
    wrong_signal_quote = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    wrong_signal_quote["signal_id"] = 999
    result = calculate_net_option_roe(signal(), [wrong_signal_quote])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"


def test_net_roe_accepts_matching_signal_and_selected_contract_quote():
    matching = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    matching["signal_id"] = 1
    result = calculate_net_option_roe(signal(), [matching])
    assert result["roe_status"] == "CALCULATED"
    assert result["instrument_key"] == "ITM_KEY"



def test_net_roe_rejects_quote_without_signal_id():
    unscoped = quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)
    unscoped.pop("signal_id")
    result = calculate_net_option_roe(signal(), [unscoped])
    assert result["roe_status"] == "NO_FRESH_EXIT_BID"



def test_actual_itemized_costs_are_summed_when_total_is_absent():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "brokerage_rupees": 20,
        "exchange_charges_rupees": 10,
        "stt_rupees": 15,
        "stamp_duty_rupees": 3,
        "sebi_charges_rupees": 1,
        "ipft_charges_rupees": 0.1,
        "gst_rupees": 5,
        "other_fees_rupees": 2,
        "slippage_rupees": 4,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["cost_breakdown_completeness"] == "ITEMIZED"
    assert row["total_cost_rupees"] == 60.1
    assert row["net_pnl_rupees"] == 939.9


def test_quantity_only_actual_record_uses_estimate_not_zero_cost():
    row = calculate_net_option_roe(
        signal(costs={"quantity": 50}),
        [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)],
    )
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["total_cost_rupees"] > 0


def test_partial_itemized_actual_costs_use_estimate():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "brokerage_rupees": 20,
        "exchange_charges_rupees": 10,
        "stt_rupees": 15,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["total_cost_rupees"] > 0


def test_explicit_actual_total_with_invalid_component_keeps_component_blank():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "total_cost_rupees": 100,
        "exchange_charges_rupees": -1,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["cost_breakdown_completeness"] == "TOTAL_ONLY"
    assert row["total_cost_rupees"] == 100.0
    assert row["exchange_charges_rupees"] is None



def test_complete_legacy_actual_cost_aggregate_is_accepted_without_total():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "brokerage_rupees": 20,
        "other_fees_rupees": 30,
        "slippage_rupees": 5,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "BROKER_COSTS_RECONCILED"
    assert row["cost_breakdown_completeness"] == "AGGREGATED_OTHER_FEES"
    assert row["total_cost_rupees"] == 55.0
    assert row["net_pnl_rupees"] == 945.0
