# TradotX Combo 2-Week Test Deployment Guide

## Test Parameters
- **Duration**: June 21 - July 5, 2026 (2 weeks)
- **Strategy**: Best combo from optimizer (189% total return on backtest)
- **Trading Mode**: Paper trading (ALPACA_PAPER = true)
- **Base Capital**: $1,000
- **Target Weekly Return**: 5% ($50/week)
- **Conservative Expected Return**: $37.66/week (historical avg)
- **Total 2-Week Target**: $75-100

## Best Combo Parameters (ACTIVE)
```
ENTRY_RSI_MIN: 35.0
ENTRY_RSI_MAX: 50.0
ENTRY_RVOL_MIN: 0.95
EXIT_RSI_MIN: 58.0
EXIT_RVOL_MAX: 0.9
RSI_RECOVERY_DELTA_MIN: 0.0
REQUIRE_UPTREND: false
```

## Risk Controls (ACTIVE)
- Max open positions: 8
- Max position per stock: 35% of capital
- Weekly profit lock threshold: 100% of target
- Max weekly drawdown: 3%
- Max hold time: 5 days

## Pre-Flight Checklist

### 1. Verify Environment
```powershell
# Check Python environment is configured
python --version

# Verify .env file has API keys
# Required:
#   - ALPACA_API_KEY
#   - ALPACA_SECRET_KEY
#   - TRADOTX_DATA_API_KEY
#   - TRADOTX_DATA_SECRET_KEY
#   - (Optional) TRADOTX_ENABLE_LIVE_TRADING=false
#   - (Optional) TRADOTX_FORCE_PAPER_MODE=true
```

### 2. Verify Database
```powershell
# Database will auto-initialize on first run
# Check database.py for schema
```

### 3. Start the Bot
```powershell
# From TradotX folder
cd c:\Users\vnike\OneDrive\Desktop\TradotX

# Activate Python environment if needed
python main.py
```

## Daily Monitoring

### During Market Hours (9:30 AM - 4:00 PM EST)
The bot runs strategy evaluation cycles continuously. Monitor:
- Dashboard: http://localhost:8080 (check for open positions, signals)
- Bot logs in database: Last 50 logs visible in dashboard
- P&L tracking in SQLite

### Record Daily Checkpoint (End of Day)
```powershell
# Snapshot current equity
python test_combo_2week.py checkpoint

# Or manually log
python test_combo_2week.py log 2026-06-21 1050.00 "Day 1 closing"
```

### Weekly Summary (Friday EOD)
```powershell
# View performance summary
python test_combo_2week.py summary
```

## Performance Targets

### Week 1 (Jun 21-27)
- Conservative Target: $37.66
- Optimistic Target: $50.00
- Acceptable Loss: -$135.54

### Week 2 (Jun 28-Jul 5)
- Conservative Target: $37.66
- Optimistic Target: $50.00
- Acceptable Loss: -$135.54

### Success Criteria
- ✓ EXCEEDING: Total P&L ≥ $100
- ✓ MEETING: Total P&L ≥ $75
- ⚠ ACCEPTABLE: Total P&L ≥ $50
- ✗ FAILING: Total P&L < $50

## Troubleshooting

### Bot Not Starting
1. Check .env file exists and has API keys
2. Verify Python environment: `python -c "import alpaca; print('OK')"`
3. Check database permissions

### No Signals Generated
1. Verify market is open (9:30-4:00 PM EST)
2. Check daily bars available for all 40 target symbols
3. Review bot logs on dashboard for errors

### Positions Not Opening
1. Check account has sufficient capital
2. Verify weekly governor isn't blocking entries (check logs)
3. Confirm broker connection is active

## Important Notes

- **Paper Trading Only**: No real money at risk
- **Monitor Actively**: Check status daily, especially first 2 days
- **Database is Master**: All P&L tracking persists in SQLite
- **Governor Rules**: Weekly profit lock and max drawdown may auto-disable new entries
- **Max Positions**: Limited to 8 concurrent, will queue signals

## Next Steps After 2 Weeks

1. **Analyze Performance**
   - Pull performance summary
   - Compare vs targets
   - Review win rate and drawdown

2. **Decision Points**
   - Hit targets? → Consider live deployment
   - Near targets? → Optimize further or extend test
   - Miss targets? → Revert to optimization sweep

3. **Logging**
   - Export all trades and performance data
   - Update memory with lessons learned
   - Document any parameter tweaks made

---
**Last Updated**: 2026-06-21
**Deployed By**: TradotX Combo Test v1.0
