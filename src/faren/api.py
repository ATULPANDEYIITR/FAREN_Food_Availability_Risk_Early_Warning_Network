"""FAREN HTTP API and static dashboard application."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import __version__
from .config import Settings
from .analytics import build_trends, detect_anomalies
from .domain import assess_risk, assess_scenario
from .schemas import LoginRequest, ObservationCreate, PasswordChange, PasswordReset, ScenarioAssessmentRequest, UserCreate, UserStatusUpdate
from .auth import hash_password, new_token, token_digest, verify_password
from .security import RequestBodyLimitMiddleware, SecurityHeadersMiddleware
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
    dummy_password_hash = hash_password(secrets.token_urlsafe(32)) if config.auth_enabled else None
    now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
    repository.cleanup_expired_sessions(now_utc)
    if config.auth_enabled and repository.count_users() == 0:
        if not config.bootstrap_admin_username or not config.bootstrap_admin_password:
            raise RuntimeError(
                "FAREN authentication is enabled but no users exist. Set "
                "FAREN_BOOTSTRAP_ADMIN_USERNAME and FAREN_BOOTSTRAP_ADMIN_PASSWORD for first startup."
            )
        bootstrap_password = config.bootstrap_admin_password
        if len(bootstrap_password) < 16 or any(
            marker in bootstrap_password.lower()
            for marker in ("change_me", "replace_with", "example_password")
        ):
            raise RuntimeError("The bootstrap administrator password must be a unique secret of at least 16 characters.")
        admin = repository.create_user(config.bootstrap_admin_username, hash_password(bootstrap_password), "admin", now_utc)
        repository.add_audit_event(None, "admin_bootstrapped", admin["username"], now_utc)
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
    application.add_middleware(SecurityHeadersMiddleware)
    application.state.store = repository
    application.state.settings = config

    def _now() -> datetime:
        return datetime.now(timezone.utc)

    def _audit(actor: dict[str, Any] | None, action: str, subject: str) -> None:
        actor_id = actor.get("id") if actor else None
        repository.add_audit_event(
            actor_id if isinstance(actor_id, int) and actor_id > 0 else None,
            action, subject, _now().isoformat(timespec="seconds"),
        )

    def _session_for(request: Request) -> dict[str, Any] | None:
        if not config.auth_enabled:
            return {"user": {"id": 0, "username": "local-development", "role": "admin", "active": True}, "csrf_hash": None}
        raw_token = request.cookies.get("faren_session")
        if not raw_token:
            return None
        return repository.get_session(token_digest(raw_token), _now().isoformat(timespec="seconds"))

    async def require_user(request: Request) -> dict[str, Any]:
        session = _session_for(request)
        if session is None:
            raise HTTPException(status_code=401, detail="Authentication required.")
        if config.auth_enabled and request.method not in {"GET", "HEAD", "OPTIONS"}:
            cookie_token = request.cookies.get("faren_csrf", "")
            header_token = request.headers.get("x-csrf-token", "")
            if (
                not cookie_token or not header_token
                or not hmac.compare_digest(cookie_token, header_token)
                or not hmac.compare_digest(token_digest(cookie_token), session["csrf_hash"])
            ):
                raise HTTPException(status_code=403, detail="CSRF validation failed.")
        return session["user"]

    async def require_operator(request: Request) -> dict[str, Any]:
        user = await require_user(request)
        if user["role"] not in {"operator", "admin"}:
            raise HTTPException(status_code=403, detail="Operator permission required.")
        return user

    async def require_admin(request: Request) -> dict[str, Any]:
        user = await require_user(request)
        if user["role"] != "admin":
            raise HTTPException(status_code=403, detail="Administrator permission required.")
        return user

    @application.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError):
        safe_errors = [
            {"loc": list(error.get("loc", ())), "msg": error.get("msg", "Invalid value"), "type": error.get("type", "value_error")}
            for error in exc.errors()
        ]
        return JSONResponse(status_code=422, content={"detail": "Request validation failed.", "errors": safe_errors})

    @application.get("/", include_in_schema=False)
    async def dashboard() -> HTMLResponse:
        page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        return HTMLResponse(page, headers={"Cache-Control": "no-cache"})

    @application.get("/assets/{asset_name}", include_in_schema=False)
    async def dashboard_asset(asset_name: str) -> Response:
        asset_types = {"app.js": "application/javascript", "app.css": "text/css"}
        media_type = asset_types.get(asset_name)
        if media_type is None:
            raise HTTPException(status_code=404, detail="Asset not found.")
        try:
            content = (STATIC_DIR / asset_name).read_bytes()
        except OSError as exc:
            LOGGER.exception("Unable to read dashboard asset %s", asset_name)
            raise HTTPException(status_code=404, detail="Asset not found.") from exc
        return Response(
            content=content,
            media_type=media_type,
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @application.post("/api/v1/auth/login", tags=["authentication"])
    async def auth_login(payload: LoginRequest, request: Request) -> JSONResponse:
        if not config.auth_enabled:
            raise HTTPException(status_code=404, detail="Authentication is disabled in this environment.")
        address = request.client.host if request.client else "unknown"
        principal = hashlib.sha256((payload.username.casefold() + "|" + address).encode("utf-8")).hexdigest()
        now = _now()
        now_text = now.isoformat(timespec="seconds")
        if repository.is_login_locked(principal, now_text):
            raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
        candidate = repository.get_user_by_username(payload.username)
        stored_hash = str(candidate["password_hash"]) if candidate else dummy_password_hash
        password_matches = verify_password(payload.password, stored_hash) if stored_hash else False
        valid = bool(candidate and candidate["is_active"] and password_matches)
        if not valid:
            locked = repository.record_login_failure(principal, now_text)
            _audit(None, "login_failed", payload.username)
            if locked:
                raise HTTPException(status_code=429, detail="Too many login attempts. Try again later.")
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        repository.clear_login_failures(principal)
        session_token, csrf_token = new_token(), new_token()
        expires = now + timedelta(hours=config.session_hours)
        repository.create_session(
            token_digest(session_token), token_digest(csrf_token), int(candidate["id"]),
            now_text, expires.isoformat(timespec="seconds"),
        )
        repository.update_user_last_login(int(candidate["id"]), now_text)
        _audit({"id": int(candidate["id"])}, "login_succeeded", str(candidate["username"]))
        response = JSONResponse({"authenticated": True, "user": {"id": int(candidate["id"]), "username": candidate["username"], "role": candidate["role"]}})
        options = {"path": "/", "secure": config.cookie_secure, "samesite": "strict", "max_age": config.session_hours * 3600}
        response.set_cookie("faren_session", session_token, httponly=True, **options)
        response.set_cookie("faren_csrf", csrf_token, httponly=False, **options)
        return response

    @application.get("/api/v1/auth/me", tags=["authentication"])
    async def auth_me(request: Request) -> dict[str, Any]:
        session = _session_for(request)
        if session is None:
            return {"auth_enabled": config.auth_enabled, "authenticated": False, "user": None}
        user = session["user"]
        return {"auth_enabled": config.auth_enabled, "authenticated": True,
                "user": {"id": user["id"], "username": user["username"], "role": user["role"]}}

    @application.post("/api/v1/auth/logout", tags=["authentication"])
    async def auth_logout(request: Request, user: dict[str, Any] = Depends(require_user)) -> JSONResponse:
        raw_token = request.cookies.get("faren_session")
        if config.auth_enabled and raw_token:
            repository.delete_session(token_digest(raw_token))
            _audit(user, "logout", user["username"])
        response = JSONResponse({"authenticated": False})
        response.delete_cookie("faren_session", path="/", secure=config.cookie_secure, httponly=True, samesite="strict")
        response.delete_cookie("faren_csrf", path="/", secure=config.cookie_secure, httponly=False, samesite="strict")
        return response

    @application.post("/api/v1/auth/password", tags=["authentication"])
    async def auth_change_password(
        payload: PasswordChange,
        user: dict[str, Any] = Depends(require_user),
    ) -> JSONResponse:
        if not config.auth_enabled:
            raise HTTPException(status_code=404, detail="Authentication is disabled in this environment.")
        stored = repository.get_user_by_username(user["username"])
        if stored is None or not verify_password(payload.current_password, str(stored["password_hash"])):
            raise HTTPException(status_code=401, detail="Current password is incorrect.")
        if verify_password(payload.new_password, str(stored["password_hash"])):
            raise HTTPException(status_code=422, detail="New password must differ from the current password.")
        now_text = _now().isoformat(timespec="seconds")
        repository.update_user_password(int(user["id"]), hash_password(payload.new_password), now_text)
        repository.revoke_user_sessions(int(user["id"]))
        _audit(user, "password_changed", user["username"])
        response = JSONResponse({"password_updated": True, "authenticated": False})
        response.delete_cookie("faren_session", path="/", secure=config.cookie_secure, httponly=True, samesite="strict")
        response.delete_cookie("faren_csrf", path="/", secure=config.cookie_secure, httponly=False, samesite="strict")
        return response

    @application.post("/api/v1/auth/users/{user_id}/password", tags=["administration"])
    async def auth_reset_user_password(
        user_id: int,
        payload: PasswordReset,
        user: dict[str, Any] = Depends(require_admin),
    ) -> dict[str, Any]:
        target = repository.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found.")
        now_text = _now().isoformat(timespec="seconds")
        repository.update_user_password(user_id, hash_password(payload.new_password), now_text)
        revoked = repository.revoke_user_sessions(user_id)
        _audit(user, "password_reset", target["username"])
        return {"password_reset": True, "revoked_sessions": revoked}

    @application.get("/api/v1/auth/users", tags=["administration"])
    async def auth_users(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
        return {"items": repository.list_users(), "count": repository.count_users()}

    @application.post("/api/v1/auth/users", status_code=201, tags=["administration"])
    async def auth_create_user(payload: UserCreate, user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
        try:
            created = repository.create_user(payload.username, hash_password(payload.password), payload.role, _now().isoformat(timespec="seconds"))
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="A user with that username already exists.") from exc
        _audit(user, "user_created", created["username"] + ":" + created["role"])
        return created

    @application.patch("/api/v1/auth/users/{user_id}/status", tags=["administration"])
    async def auth_set_user_status(
        user_id: int, payload: UserStatusUpdate, user: dict[str, Any] = Depends(require_admin)
    ) -> dict[str, Any]:
        target = repository.get_user(user_id)
        if target is None:
            raise HTTPException(status_code=404, detail="User not found.")
        try:
            updated = repository.set_user_active(user_id, payload.active, _now().isoformat(timespec="seconds"))
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="User not found.")
        _audit(user, "user_activated" if payload.active else "user_deactivated", target["username"])
        return updated

    @application.get("/api/v1/auth/audit", tags=["administration"])
    async def auth_audit(
        limit: int = Query(default=100, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=1_000_000),
        user: dict[str, Any] = Depends(require_admin),
    ) -> dict[str, Any]:
        return {"items": repository.list_audit_events(limit=limit, offset=offset), "limit": limit, "offset": offset}

    @application.get("/api/v1/health", tags=["system"])
    async def health() -> dict[str, Any]:
        source_counts = repository.source_counts()
        return {
            "status": "ok", "service": "FAREN", "version": __version__,
            "data_mode": _data_mode(source_counts),
            "observation_count": sum(source_counts.values()), "source_counts": source_counts,
        }

    @application.get("/api/v1/options", tags=["observations"])
    async def options(
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, list[str]]:
        return repository.options()

    @application.get("/api/v1/observations", tags=["observations"])
    async def observations(
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        q: str | None = Query(default=None, max_length=120, description="Substring search across region, market, commodity and source"),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0, le=1_000_000),
            user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=limit, offset=offset)
        total_count = repository.count(region=region, commodity=commodity, q=q)
        return {"items": [_enrich(row) for row in rows], "count": len(rows), "total_count": total_count,
                "limit": limit, "offset": offset, "has_more": offset + len(rows) < total_count}

    @application.post("/api/v1/observations", status_code=201, tags=["observations"])
    async def add_observation(
        payload: ObservationCreate,
        user: dict[str, Any] = Depends(require_operator),
    ) -> dict[str, Any]:
        try:
            created = repository.create(payload.model_dump())
        except (OSError, sqlite3.Error) as exc:
            LOGGER.exception("Unable to persist an observation")
            raise HTTPException(status_code=503, detail="Storage is temporarily unavailable.") from exc
        _audit(user, "observation_created", str(created["commodity"]) + "@" + str(created["market"]))
        return _enrich(created)

    @application.get("/api/v1/alerts", tags=["monitoring"])
    async def alerts(
        limit: int = Query(default=20, ge=1, le=100),
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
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
            user: dict[str, Any] = Depends(require_user),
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
            user: dict[str, Any] = Depends(require_user),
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
            user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        rows = repository.list(region=region, commodity=commodity, q=q, limit=10_000)
        result = detect_anomalies(rows, baseline_window=baseline_window)
        total_count = repository.count(region=region, commodity=commodity, q=q)
        return {**result, "total_observation_count": total_count, "analysis_truncated": total_count > len(rows), "analysis_limit": 10_000}

    @application.post("/api/v1/scenarios/assess", tags=["scenarios"])
    async def assess_scenario_endpoint(
        payload: ScenarioAssessmentRequest,
        user: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        return assess_scenario(
            payload.baseline.model_dump(),
            payload.adjustments.model_dump(),
        )

    return application


app = create_app()
