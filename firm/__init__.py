"""TradotX Firm: an intraday trading desk organised like a small trading firm.

Each "agent" is a focused, deterministic component with one job:

    ResearchAnalyst    -> picks today's tradable universe (liquid, moving stocks)
    Strategists        -> turn completed 5-minute bars into trade ideas (signals)
    PortfolioManager   -> ranks ideas, removes duplicates, respects open slots
    ComplianceOfficer  -> market hours, blacklist, account status, cash-account rules
    RiskManager        -> sizes every trade by dollar risk, enforces daily limits
    ExecutionTrader    -> sends bracket orders and flattens the book before the close
    Ledger (back office) -> persists every decision, trade and daily state to SQLite
    PerformanceAnalyst -> daily / backtest reporting against the daily goal

`TradingFirm` (firm.firm) is the orchestrator that runs one cycle per completed bar.
The same TradingFirm runs against a simulated broker (backtests) or Alpaca (paper/live).
"""
