import httpx
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from ..config import get_settings

router = APIRouter()
settings = get_settings()

FMP_V3 = "https://financialmodelingprep.com/api/v3"
CHUNK = 50  # FMP quote-short supports up to 50 symbols per call


@router.get("")
async def get_prices(
    symbols: str = Query(..., description="Comma-separated tickers e.g. AAPL,MSFT,0700.HK"),
):
    """
    Live prices for portfolio dashboard. No caching — always fresh from FMP.
    Returns {SYMBOL: price, ...}. Accessible from file:// via explicit CORS header.
    """
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    result: dict[str, float] = {}

    async with httpx.AsyncClient(timeout=15.0) as client:
        for i in range(0, len(syms), CHUNK):
            chunk = syms[i : i + CHUNK]
            try:
                r = await client.get(
                    f"{FMP_V3}/quote-short/{','.join(chunk)}",
                    params={"apikey": settings.fmp_api_key},
                )
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list):
                        for item in data:
                            sym = item.get("symbol")
                            price = item.get("price")
                            if sym and price and float(price) > 0:
                                result[sym] = float(price)
            except Exception:
                pass

    # Explicit CORS header so file:// origin (null) is accepted by the browser
    return JSONResponse(result, headers={"Access-Control-Allow-Origin": "*"})
