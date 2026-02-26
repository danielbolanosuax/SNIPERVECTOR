# ============================================================
# API SERVER — Grafana JSON Datasource
# Puerto: 8000
# ============================================================
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import pandas as pd
import json
import os
from datetime import datetime

app = FastAPI(title="Snipers API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

RESULTS_FILE = "data/sniper_results.csv"
LOG_FILE     = "data/scan_log.json"

# ---- Endpoints que Grafana va a consumir ----

@app.get("/")
def health():
    return {"status": "ok", "timestamp": datetime.now().isoformat()}

@app.get("/results")
def get_results(min_score: int = 0, limit: int = 100):
    """Todos los resultados filtrados por score mínimo"""
    if not os.path.exists(RESULTS_FILE):
        return []
    df = pd.read_csv(RESULTS_FILE)
    df = df[df["score"] >= min_score].sort_values("score", ascending=False)
    return df.head(limit).to_dict(orient="records")

@app.get("/signals")
def get_signals():
    """Solo tickers con señal activa (score >= threshold)"""
    if not os.path.exists(RESULTS_FILE):
        return []
    df = pd.read_csv(RESULTS_FILE)
    signals = df[df["score"] >= 85].sort_values("score", ascending=False)
    return signals.to_dict(orient="records")

@app.get("/top20")
def get_top20():
    """Top 20 por score para el ranking chart de Grafana"""
    if not os.path.exists(RESULTS_FILE):
        return []
    df = pd.read_csv(RESULTS_FILE)
    return df.nlargest(20, "score")[
        ["ticker", "score", "close", "rsi", "koncorde", "bvb_bull", "trend_bullish", "date"]
    ].to_dict(orient="records")

@app.get("/stats")
def get_stats():
    """Estadísticas globales del scanner para el panel de estado"""
    if not os.path.exists(RESULTS_FILE):
        return {}
    df = pd.read_csv(RESULTS_FILE)
    log = {}
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            log = json.load(f)
    return {
        "total_tickers_scanned": len(df),
        "signals_active":        int((df["score"] >= 85).sum()),
        "avg_score":             round(df["score"].mean(), 2),
        "max_score":             int(df["score"].max()),
        "last_scan":             log.get("last_run", "N/A"),
        "last_status":           log.get("last_status", "N/A"),
        "score_distribution": {
            "0-40":   int((df["score"] < 40).sum()),
            "40-60":  int(((df["score"] >= 40) & (df["score"] < 60)).sum()),
            "60-80":  int(((df["score"] >= 60) & (df["score"] < 80)).sum()),
            "80-100": int((df["score"] >= 80).sum()),
        }
    }

@app.get("/history")
def get_history():
    """Log de ejecuciones del scheduler"""
    if not os.path.exists(LOG_FILE):
        return []
    with open(LOG_FILE) as f:
        log = json.load(f)
    return log.get("runs", [])[-20:]

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=False)
