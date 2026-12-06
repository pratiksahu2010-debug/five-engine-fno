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
        "instrument_key": key,
        "quote_timestamp": stamp,
        "quote_received_at": stamp,
        "bid": bid,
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
    assert row["cost_basis"] == "ACTUAL_RECONCILED"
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
         "cost_basis": "ACTUAL_RECONCILED"},
        {"roe_status": "CALCULATED", "net_roe_pct": -5.0,
         "capital_deployed_rupees": 5000.0, "net_pnl_rupees": -250.0,
         "cost_basis": "ACTUAL_RECONCILED"},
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
    assert row["cost_basis"] == "ACTUAL_RECONCILED"
    assert row["cost_breakdown_status"] == "ITEMIZED"
    assert row["total_cost_rupees"] == 60.1
    assert row["net_pnl_rupees"] == 939.9


def test_quantity_only_actual_record_does_not_become_zero_cost():
    row = calculate_net_option_roe(
        signal(costs={"quantity": 50}),
        [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)],
    )
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["cost_breakdown_status"] == "ESTIMATED"
    assert row["total_cost_rupees"] > 0


def test_partial_actual_itemized_costs_are_not_mistaken_for_complete_reconciliation():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "brokerage_rupees": 20,
        "exchange_charges_rupees": 10,
        "stt_rupees": 15,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "UPSTOX_NSE_ESTIMATE"
    assert row["cost_breakdown_status"] == "ESTIMATED"


def test_actual_total_without_itemized_components_does_not_fabricate_zero_breakdown():
    row = calculate_net_option_roe(signal(costs={
        "quantity": 50,
        "total_cost_rupees": 100,
    }), [quote("ITM_KEY", "2026-12-01T10:00:02+05:30", 220.0)])
    assert row["cost_basis"] == "ACTUAL_RECONCILED"
    assert row["cost_breakdown_status"] == "TOTAL_ONLY"
    assert row["total_cost_rupees"] == 100.0
    assert row["exchange_charges_rupees"] is None
