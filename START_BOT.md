# 🚀 START COMBO 2-WEEK TEST HERE

## Quick Start (2 commands)

### 1. Start the Trading Bot
```powershell
cd c:\Users\vnike\OneDrive\Desktop\TradotX
.\.venv\Scripts\python.exe main.py
```

The bot will:
- Start strategy evaluation cycles
- Log all activity to database
- Open positions based on signals
- Enforce weekly risk limits
- Display real-time activity in console

### 2. Monitor Performance (in another terminal)
```powershell
cd c:\Users\vnike\OneDrive\Desktop\TradotX

# View summary (run anytime)
.\.venv\Scripts\python.exe test_combo_2week.py summary

# Record daily checkpoint (run at market close)
.\.venv\Scripts\python.exe test_combo_2week.py checkpoint

# View dashboard (if enabled)
.\.venv\Scripts\python.exe -m streamlit run dashboard.py
```

## System Status ✓

| Component | Status | Details |
|-----------|--------|---------|
| Python Env | ✓ Ready | 3.14.5 virtual environment |
| Broker | ✓ Connected | Alpaca Paper Trading |
| Account | ✓ Active | $98,514.33 equity |
| Database | ✓ Ready | tradotx.db initialized |
| Config | ✓ Loaded | Best combo parameters active |
| Dependencies | ✓ Installed | All requirements met |

## Test Targets 🎯

| Timeframe | Conservative | Optimistic | Acceptable |
|-----------|--------------|-----------|-----------|
| Week 1 | $37.66 | $50.00 | $25+ |
| Week 2 | $37.66 | $50.00 | $25+ |
| **Total 2-Weeks** | **$75.32** | **$100.00** | **$50+** |

## What to Expect

### During Market Hours (9:30 AM - 4:00 PM EST)
- Bot scans 40 target stocks every cycle
- Enters new positions when signals align
- Manages existing positions with exit logic
- Logs all decisions to database
- Enforces weekly profit lock & max drawdown

### Current Live Parameters
- Entry RSI: 36.0 - 52.0
- Entry RVol: 0.9+
- Exit RSI: 56.0+
- Exit RVol: 0.95 or less
- Require Uptrend: True
- RSI Recovery Min: 0.2

### Daily Monitoring Checklist
- [ ] 9:35 AM - Check bot started successfully
- [ ] 12:00 PM - Verify positions opening normally
- [ ] 3:55 PM - Check for any error logs
- [ ] 4:05 PM - Record daily checkpoint

### Weekly Review
- [ ] Friday EOD - Run test_combo_2week.py summary
- [ ] Compare vs $37.66/week target
- [ ] Note any unusual market conditions
- [ ] Check max drawdown hasn't exceeded 3%

## How to Stop the Bot

```powershell
# In terminal where main.py is running:
Ctrl + C
```

This will:
- Cleanly exit all active cycles
- Close database connections
- NOT close open positions (they continue until exit signals)

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Bot won't start | Run `startup_check.py` to diagnose |
| No signals generating | Check market hours (9:30-4:00 PM EST) |
| High drawdown warning | Check weekly governor limits in config |
| Database locked error | Ensure only one bot instance running |

## Files Reference

- **main.py** - Main bot trading loop (START THIS)
- **test_combo_2week.py** - Performance tracking
- **config.py** - All strategy parameters
- **startup_check.py** - Pre-flight validation
- **COMBO_TEST_GUIDE.md** - Detailed documentation
- **tradotx.db** - SQLite database with all trades/logs

---

**Ready? Let's go!** Execute the Quick Start commands above.

Last Updated: 2026-06-21
