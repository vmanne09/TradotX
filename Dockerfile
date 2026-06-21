FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    pandas \
    numpy \
    alpaca-py \
    alpaca-trade-api \
    streamlit \
    streamlit-autorefresh \
    plotly \
    python-dotenv

COPY . .

EXPOSE 8501