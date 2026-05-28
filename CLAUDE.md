# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

ValueScreen is a full-stack value investing terminal. The frontend is a React SPA deployed on Vercel; the backend is a FastAPI app deployed on Railway. The frontend proxies all `/api/*` requests to the Railway backend via `frontend/vercel.json` rewrites.

## Dev Commands

### Local development (without Docker)

```bash
# Backend
cd backend
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload  # runs on port 8000

# Frontend (separate terminal)
cd frontend
npm install
npm run dev  # runs on port 5173
```

### Docker (full stack)

```bash
docker compose up --build
```

Startup order: PostgreSQL → Redis → Backend (auto-runs migrations) → Frontend.

### Database migrations

```bash
alembic revision --autogenerate -m "description"  # generate from model changes
alembic upgrade head                               # apply all pending
alembic downgrade -1                               # rollback one
alembic current                                    # check current version
```

### Data seeding (via HTTP)

```
POST /api/us-stocks/seed   # bulk seed all US stocks (fast, basic data, low FMP quota)
POST /api/stocks/seed      # seed 40 curated tickers with full metrics
POST /api/sp500/seed       # deep seed S&P 500 (high FMP quota cost)
POST /api/stocks/rescore   # recompute GuruScore for all stocks from existing DB data (no FMP calls)
```

## Architecture

### Request flow for a stock lookup

1. `GET /api/stocks/{ticker}` (optionally `?force=true` to bypass cache)
2. Redis cache check → return if hit
3. DB lookup → check if stale (>24h)
4. If stale/missing: `_refresh_stock()` parallelizes 7 FMP calls via `asyncio.gather()`: profile, ratios (10yr), growth, key_metrics, income, balance_sheet, cash_flow
5. Compute Piotroski F-Score, Altman Z-Score, GuruScore, SWOT/Moat analysis, valuation review, default DCF
6. Persist to `stocks` + `financials` tables; cache result for 24h

### Data source fallback chain

FMP (primary) → yfinance (secondary) → Polygon.io (tertiary, if `POLYGON_API_KEY` set). Each failure is logged at WARNING level. Never throws — returns `{}` on total failure.

### Caching strategy

- Redis with key pattern `vs:{prefix}:{MD5 of sorted JSON kwargs}`
- TTLs: 3600s (1h) default, 86400s (24h) for fundamentals/analysis
- On stock refresh, all related Redis keys for that ticker are bulk-deleted
- Client-side: React Query with 24h `staleTime` for stock detail data

### Backend structure

```
backend/app/
  main.py          # FastAPI app + router registration
  config.py        # Pydantic BaseSettings (lru_cache'd), reads from .env
  database.py      # SQLAlchemy engine, session factory, Redis client
  models/stock.py  # All ORM models: Stock, Financial, DCFResult, InsiderTransaction
  schemas/stock.py # Pydantic response models
  routers/         # One file per feature area; each imports APIRouter
  services/
    fmp.py         # FMP API wrapper with yfinance/Polygon fallbacks
    scores.py      # All scoring logic: Piotroski, Altman Z, GuruScore, SWOT, Moat, valuation review (1200+ lines)
    dcf_calculator.py
    cache.py       # Redis get/set/delete helpers
    yf_service.py  # yfinance async wrapper (ThreadPoolExecutor)
    polygon_service.py
```

### Frontend structure

```
frontend/src/
  lib/api.js       # All Axios fetch functions (base URL /api, 30s timeout)
  hooks/           # TanStack React Query hooks; one per data domain
  pages/
    Dashboard.jsx  # Main screener — tabs: News, Screener, Watchlist
    StockDetail.jsx  # 9-tab stock detail view
  components/      # Reusable UI (charts, tables, cards, modals)
```

### Adding a new backend endpoint

1. Create or extend a file in `routers/`
2. Follow the cache-check pattern:
   ```python
   cache_key = cache.make_key("name", ticker=t)
   if cached := cache.cache_get(cache_key):
       return cached
   # ... compute ...
   cache.cache_set(cache_key, result, ttl=3600)
   return result
   ```
3. Register router in `main.py`: `app.include_router(router, prefix="/api/...", tags=[...])`
4. Define Pydantic response model in `schemas/stock.py`

### Adding a new frontend data hook

1. Add fetch function to `lib/api.js`
2. Create hook in `hooks/`:
   ```javascript
   export function useNewData(param) {
     return useQuery({
       queryKey: ["name", param],
       queryFn: () => fetchNewData(param),
       enabled: !!param,
       staleTime: 1000 * 60 * 60 * 24,
     });
   }
   ```

## Scoring Systems

- **GuruScore (0–100):** Quality 40% (ROE, ROIC, gross margin, Piotroski) + Growth 25% (revenue, EPS×0.5, FCF) + Strength 25% (Altman Z×0.5, D/E×0.3, current ratio×0.2) + Value 10% (P/E, P/FCF, EV/EBITDA inverted)
- **Piotroski F-Score (0–9):** Profitability (4 points) + Leverage/Liquidity (3) + Efficiency (2)
- **Altman Z-Score:** Safe >2.99 / Grey 1.81–2.99 / Distress <1.81
- **Valuation Review:** Consensus of 6 methods — DCF, Graham Number, Graham P/E, Sector P/E, P/FCF, EV/EBITDA

## Environment Variables

Required:
```
FMP_API_KEY=
DATABASE_URL=postgresql://valuescreen:valuescreen_pass@localhost:5432/valuescreen
REDIS_URL=redis://localhost:6379
```

Optional:
```
ANTHROPIC_API_KEY=   # enables AI-generated market research narratives
POLYGON_API_KEY=     # enables Polygon as tertiary data fallback
CORS_ORIGINS=        # comma-separated (default: http://localhost:5173)
CACHE_TTL=3600
```

Place `.env` at the project root. Docker Compose reads it automatically; local backend reads it via pydantic-settings.

## Deployment

- **Frontend → Vercel**: Auto-deploys on `git push`. `vercel.json` rewrites `/api/*` to Railway backend and `/*` to `index.html`.
- **Backend → Railway**: Uses `nixpacks.toml`. On deploy, Railway runs `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT` automatically.
- Always verify all files are committed before pushing — Railway and Vercel deploy from git, not local files.

## Chart colour palette (`frontend/src/components/Charts.jsx`)

All bar charts use explicit `fill` colours — do not remove them or Recharts falls back to its default palette which clashes with the dark theme.

| Chart | Figures mode fill | Growth mode |
|-------|------------------|-------------|
| Revenue | `#6366f1` indigo | `growthFill()` per bar |
| Gross Profit | `#818cf8` light indigo | `growthFill()` per bar |
| EPS | `#3b82f6` blue | `growthFill()` per bar |
| Net Income | `#06b6d4` cyan | `growthFill()` per bar |
| Op. Cash Flow | `#10b981` emerald | `growthFill()` per bar |
| Free Cash Flow | `#22c55e` green | `growthFill()` per bar |

`growthFill(v)`: green `#22c55e` (≥0), red `#ef4444` (<0), grey `#4b5563` (null).  
`ReferenceLine y={0}` renders **only in growth mode** — never in figures mode.

## StockDetail tab layout (`frontend/src/pages/StockDetail.jsx`)

| Tab | Charts shown |
|-----|-------------|
| Profitability | Revenue (full-width), Net Income, EPS |
| Growth | Revenue (full-width), EPS, Net Income, FCF (full-width) |
| Cash Flow | FCF, Debt |
| Balance Sheet | Debt (full-width) |

Growth tab shows all four chart types — do not revert to Revenue-only.

## Known Quirks

- **Dual-class share deduplication**: Screener drops shadow-class tickers (GOOG, BRK.A, FOX) when the primary (GOOGL, BRK.B, FOXA) is also present. Logic lives in `routers/stocks.py`.
- **Raw ratios caching**: During stock refresh, 10-year ratios from FMP are cached separately to avoid re-fetching for the multiples-history endpoint.
- **React hooks**: Never call hooks conditionally or inside callbacks — the Analysis tab previously crashed this way.
- **FMP quota**: The free tier rate-limits aggressively. Use `POST /api/stocks/rescore` to recompute scores from existing DB data without burning quota.
