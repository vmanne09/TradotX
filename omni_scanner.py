import datetime
import pandas as pd
from alpaca.data.client import StockHistoricalDataClient
from alpaca.data.requests import StockBarsRequest
from alpaca.data.timeframe import TimeFrame
import config
import database
import indicators

def run_omni_market_discovery():
    print("[OMNI-SCAN] Commencing TradotX Broad-Market Search...")
    database.initialize_database()
    data_client = StockHistoricalDataClient(config.API_KEY, config.SECRET_KEY)
    
    omni_universe = ["AAPL", "MSFT", "AMZN", "META", "GOOGL", "XOM", "JNJ", "UNH", "XLU", "TSLA"]
    lookback = datetime.datetime.now() - datetime.timedelta(days=45)

    for ticker in omni_universe:
        try:
            if ticker in ["CAT"]: continue
            bars_request = StockBarsRequest(symbol_or_symbols=ticker, timeframe=TimeFrame.Day, start=lookback)
            bars = data_client.get_stock_bars(bars_request)
            df = bars.df.loc[ticker].copy()
            
            df = indicators.calculate_technical_indicators(df)
            if indicators.is_high_probability_setup(df):
                current_price = df.iloc[-1]['close']
                database.save_proposal(ticker, "TradotX Omni-Sector Anomaly", current_price, current_price * 1.10)
                print(f"[DISCOVERED] TradotX broad sector match verified on {ticker}!")
        except Exception as e:
            pass

if __name__ == "__main__":
    run_omni_market_discovery()