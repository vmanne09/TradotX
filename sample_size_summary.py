import backtest

for days in (45, 90, 180, 365):
    s = backtest.run_backtest(days)
    print(f"DAYS={days} | signals={s['signals']} | total_return_pct={s['total_return_pct']:.2f} | avg_return_pct={s['avg_return_pct']:.2f} | win_rate={s['win_rate']:.2f} | weekly_passes={sum(1 for x in s['weekly_totals'] if x['weekly_target_met'])}")
