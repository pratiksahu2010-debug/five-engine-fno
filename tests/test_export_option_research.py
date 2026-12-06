from scripts.export_option_research import COLUMNS, ROE_COLUMNS, flatten_option_research


def test_export_flattens_atm_itm_otm_rows_without_database_mutation():
    signal = {
        "id": 42,
        "module": "A",
        "symbol": "RELIANCE",
        "side": "LONG",
        "bar_ts": "2026-12-01T04:00:00+00:00",
        "trade_day": "2026-12-01",
        "status": "CLOSED",
        "entry": 1500.0,
        "sl": 1490.0,
        "tp1": 1515.0,
        "option_tracking": {
            "contract_research": {
                "ATM": {
                    "instrument_key": "NSE_FO|ATM",
                    "status": "OBSERVATION_ONLY",
                    "tracking_status": "TRACKING",
                    "entry_price": 100.0,
                    "mfe_pct": 8.0,
                    "quote_samples": 5,
                },
                "ITM": {
                    "instrument_key": "NSE_FO|ITM",
                    "status": "SELECTED",
                    "tracking_status": "TRACKING",
                    "entry_price": 120.0,
                    "mfe_pct": 6.0,
                    "quote_samples": 5,
                },
                "OTM": {
                    "instrument_key": "NSE_FO|OTM",
                    "status": "OBSERVATION_ONLY",
                    "tracking_status": "MISSING_ENTRY_QUOTE",
                    "entry_price": None,
                    "mfe_pct": None,
                    "quote_samples": 0,
                },
            }
        },
    }

    rows = flatten_option_research([signal])
    assert [row["moneyness"] for row in rows] == ["ATM", "ITM", "OTM"]
    assert rows[1]["candidate_status"] == "SELECTED"
    assert rows[1]["instrument_key"] == "NSE_FO|ITM"
    assert rows[0]["underlying_entry"] == 1500.0
    assert rows[2]["tracking_status"] == "MISSING_ENTRY_QUOTE"
    assert set(rows[0]).issubset(set(COLUMNS))


def test_export_accepts_json_encoded_tracking_and_skips_missing_candidates():
    signal = {
        "id": 7,
        "module": "A",
        "symbol": "NIFTY",
        "side": "SHORT",
        "option_tracking": '{"contract_research":{"PUT_ATM":{"instrument_key":"NSE_FO|PUT_ATM"}}}',
    }
    assert flatten_option_research([signal]) == []



def test_net_roe_export_includes_quote_and_cost_quality_labels():
    assert {
        "roe_type", "price_basis", "fee_schedule_status", "fee_schedule_note",
        "cost_breakdown_completeness",
    }.issubset(set(ROE_COLUMNS))
