# Five-engine research index — 2026-12-05

These are research-only findings from the 144-stock historical underlying-candle archive. They do not represent options-premium P&L or live approval.

## Module reports

- [Engine A — EMA crossover](ENGINE_A_MODULE_RESEARCH_2026-12-05.md): carry a filtered SHORT candidate; current LONG side fails.
- [Engine A — stop-loss diagnosis](ENGINE_A_STOP_LOSS_DIAGNOSIS_2026-12-05.md): LONG losses show weak follow-through; wider stops reduce SL frequency but do not repair expectancy.
- [Engine D — Donchian breakout](ENGINE_D_MODULE_RESEARCH_2026-12-05.md): carry a tighter SHORT candidate; LONG remains marginal.
- [Engine G — opening-range breakout](ENGINE_G_MODULE_RESEARCH_2026-12-05.md): two provisional time/direction gates; holdout uncertainty remains high.
- [Morning V1](ENGINE_MORNING_V1_MODULE_RESEARCH_2026-12-05.md): sample too small to optimise responsibly.
- [Hybrid](ENGINE_HYBRID_MODULE_RESEARCH_2026-12-05.md): retain existing SHORT rules; no additional filter justified; CALL sample inadequate.

## Cross-module conclusions

1. The current A LONG configuration should not be considered a proven edge.
2. A SHORT and D SHORT are the strongest filter candidates from this first module pass.
3. G directional filters are provisional, not production-ready.
4. Morning V1 and Hybrid CALL require more observations.
5. Hybrid SHORT remains promising, but the additional training-selected filter did not improve holdout performance.
6. Every result is gross underlying-price R. Historical CE/PE candles, realistic bid/ask fills, brokerage/taxes, portfolio concurrency and symbol/sector correlation remain outstanding.

No production rules, engine enable flags, Render service, Neon database, credentials or environment settings were changed. No orders were placed.
