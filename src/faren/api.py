"""FAREN HTTP API and static dashboard application."""

from __future__ import annotations

import logging
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Settings
from .analytics import build_trends, detect_anomalies
from .domain import assess_risk, assess_scenario
from .schemas import ObservationCreate, ScenarioAssessmentRequest
from .security import RequestBodyLimitMiddleware
from .storage import SQLiteStore

LOGGER = logging.getLogger("faren")
STATIC_DIR = Path(__file__).parent / "static"


def _enrich(row: dict[str, Any]) -> dict[str, Any]:
    return {**row, **assess_risk(row)}


def _data_mode(source_counts: dict[str, int]) -> str:
    """Classify the complete dataset from exact database provenance counts."""
    synthetic, operator = source_counts.get("synthetic", 0), source_counts.get("operator", 0)
    if not synthetic and not operator:
        return "empty"
    if synthetic and operator:
        return "mixed"
    return "synthetic-demo" if synthetic else "operator-submitted"


def create_app(settings: Settings | None = None, store: SQLiteStore | None = None) -> FastAPI:
    config = settings or Settings.from_env()
    repository = store or SQLiteStore(config.database_path)
    repository.initialise()
    if config.demo_data_enabled:
        repository.seed_demo_data()

    application = FastAPI(
        title="FAREN Food Availability Risk Early-Warning Network",
        description=(
            "An explainable monitoring workspace for food availability indicators. "
            "Scores are triage signals, not verified forecasts."
        ),
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    application.add_middleware(RequestBodyLimitMiddleware, max_bytes=config.max_request_bytes)
    application.state.store = repository
    application.state.settings = config
    application.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

    @application.middleware("http")
    async def apply_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
        )
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        safe_errors = [
            {"loc": list(error.get("loc", ())), "msg": error.get("msg", "Invalid value"), "type": error.get("type", "value_error")}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": "Request validation failed.", "errors": safe_errors})

    @application.get("/", include_in_schema=False)
    async def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})

    @application.get("/api/v1/health", tags=["system"])
    async def health() -> dict[str, Any]:
        source_counts = repository.source_counts()
        return {
            "status": "ok", "service": "FAREN", "version": __version__,
            "data_mode": _data_mode(source_counts),
            "observation_count": sum(source_counts.values()), "source_counts": source_counts,
        }

    @application.get("/api/v1/options", tags=["observations"])
    async def options() -> dict[str, list[str]]:
        return repository.options()

    @application.get("/api/v1/observations", tags=["observations"])
    async def observations(
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        q: str | None = Query(default=None, max_length=120, description="Substring search across region, market, commodity and source"),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=1_000_000),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=limit, offset=offset)
        total_count = repository.count(region=region, commodity=commodity, q=q)
        return {"items": [_enrich(row) for row in rows], "count": len(rows), "total_count": total_count,
                "limit": limit, "offset": offset, "has_more": offset + len(rows) < total_count}

    @application.post("/api/v1/observations", status_code=201, tags=["observations"])
    async def add_observation(payload: ObservationCreate) -> dict[str, Any]:
        try:
            created = repository.create(payload.model_dump())
        except (OSError, sqlite3.Error) as exc:
            LOGGER.exception("Unable to persist an observation")
            raise HTTPException(status_code=503, detail="Storage is temporarily unavailable.") from exc
        return _enrich(created)

    @application.get("/api/v1/alerts", tags=["monitoring"])
    async def alerts(limit: int = Query(default=20, ge=1, le=100)) -> dict[str, Any]:
        rows = repository.list(limit=10_000)
        enriched = [_enrich(row) for row in rows]
        active = [row for row in enriched if row["risk_score"] >= 30]
        active.sort(key=lambda row: (row["risk_score"], row["observed_at"]), reverse=True)
        return {"items": active[:limit], "count": len(active)}

    @application.get("/api/v1/summary", tags=["monitoring"])
    async def summary(
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        q: str | None = Query(default=None, max_length=120),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=10_000)
        enriched = [_enrich(row) for row in rows]
        total_count = repository.count(region=region, commodity=commodity, q=q)
        scores = [row["risk_score"] for row in enriched]
        distribution = {"Low": 0, "Moderate": 0, "High": 0, "Critical": 0}
        by_commodity: dict[str, list[float]] = defaultdict(list)
        for row in enriched:
            distribution[row["risk_level"]] += 1
            by_commodity[row["commodity"]].append(row["risk_score"])
        commodity_risk = [
            {"commodity": name, "average_risk": round(sum(values) / len(values), 1), "observations": len(values)}
            for name, values in by_commodity.items()
        ]
        commodity_risk.sort(key=lambda item: item["average_risk"], reverse=True)
        top_alerts = [row for row in enriched if row["risk_score"] >= 30]
        top_alerts.sort(key=lambda row: row["risk_score"], reverse=True)
        return {
            "observation_count": total_count, "analyzed_observation_count": len(enriched),
            "analysis_truncated": total_count > len(enriched), "analysis_limit": 10_000,
            "average_risk": round(sum(scores) / len(scores), 1) if scores else 0,
            "critical_count": distribution["Critical"], "high_count": distribution["High"],
            "active_alert_count": sum(distribution[level] for level in ("Moderate", "High", "Critical")),
            "risk_distribution": distribution, "commodity_risk": commodity_risk,
            "top_alerts": top_alerts[:5], "data_mode": _data_mode(repository.source_counts(region=region, commodity=commodity, q=q)),
        }

    @application.get("/api/v1/analytics/trends", tags=["analytics"])
    async def analytics_trends(
        days: int = Query(default=30, ge=1, le=365),
        bucket: str = Query(default="day", pattern="^(day|week)$"),
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        q: str | None = Query(default=None, max_length=120),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=10_000)
        result = build_trends(rows, days=days, bucket=bucket)
        total_count = repository.count(region=region, commodity=commodity, q=q)
        return {**result, "total_observation_count": total_count, "analysis_truncated": total_count > len(rows), "analysis_limit": 10_000}

    @application.get("/api/v1/analytics/anomalies", tags=["analytics"])
    async def analytics_anomalies(
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        baseline_window: int = Query(default=12, ge=5, le=30),
        q: str | None = Query(default=None, max_length=120),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=10_000)
        result = detect_anomalies(rows, baseline_window=baseline_window)
        total_count = repository.count(region=region, commodity=commodity, q=q)
        return {**result, "total_observation_count": total_count, "analysis_truncated": total_count > len(rows), "analysis_limit": 10_000}

    @application.post("/api/v1/scenarios/assess", tags=["scenarios"])
    async def assess_scenario_endpoint(payload: ScenarioAssessmentRequest) -> dict[str, Any]:
        return assess_scenario(
            payload.baseline.model_dump(),
            payload.adjustments.model_dump(),
        )

    return application


app = create_app()
