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
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import __version__
from .config import Settings
from .analytics import build_trends, detect_anomalies
from .domain import assess_risk, assess_scenario
from .schemas import (
    InvestigationCaseCreate, InvestigationCaseNoteCreate, InvestigationCaseUpdate,
    LoginRequest, ObservationCreate, PasswordChange, PasswordReset,
    ScenarioAssessmentRequest, UserCreate, UserStatusUpdate,
)
from .auth import hash_password, new_token, token_digest, verify_password
from .cases import ConcurrentCaseUpdate, PostgresCaseStore
from psycopg import Error as PostgresError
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


def create_app(
    settings: Settings | None = None,
    store: SQLiteStore | None = None,
    case_store: PostgresCaseStore | None = None,
) -> FastAPI:
    config = settings or Settings.from_env()
    repository = store or SQLiteStore(config.database_path)
    repository.initialise()
    case_repository = case_store
    if case_repository is None and config.cases_database_url:
        case_repository = PostgresCaseStore(config.cases_database_url)
    if case_repository is not None:
        case_repository.initialise()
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
    application.state.case_store = case_repository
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


    def _require_case_store() -> PostgresCaseStore:
        if case_repository is None:
            raise HTTPException(
                status_code=503,
                detail="Investigation cases are unavailable. Configure FAREN_CASES_DATABASE_URL.",
            )
        return case_repository

    def _case_is_visible(case: dict[str, Any], actor: dict[str, Any]) -> bool:
        if actor["role"] in {"admin", "viewer"}:
            return True
        username = str(actor["username"]).casefold()
        return (
            str(case["created_by_username"]).casefold() == username
            or str(case.get("assigned_to_username") or "").casefold() == username
        )

    def _visible_case(case_id: Any, actor: dict[str, Any]) -> dict[str, Any]:
        case_store_backend = _require_case_store()
        try:
            record = case_store_backend.get_case(case_id)
        except PostgresError as exc:
            LOGGER.exception("PostgreSQL case lookup failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc
        if record is None or not _case_is_visible(record, actor):
            # Hide the existence of cases outside an operator's assigned workload.
            raise HTTPException(status_code=404, detail="Investigation case not found.")
        return record

    def _validate_case_assignee(username: str | None) -> None:
        if username is None:
            return
        candidate = repository.get_user_by_username(username)
        if (
            candidate is None
            or not bool(candidate.get("is_active"))
            or candidate.get("role") not in {"admin", "operator"}
        ):
            raise HTTPException(
                status_code=422,
                detail="Assignee must be an active administrator or operator account.",
            )

    @application.get("/api/v1/cases", tags=["investigations"])
    def list_investigation_cases(
        status: str | None = Query(default=None, pattern="^(open|investigating|monitoring|resolved|closed)$"),
        region: str | None = Query(default=None, max_length=80),
        commodity: str | None = Query(default=None, max_length=80),
        q: str | None = Query(default=None, max_length=120),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0, le=1_000_000),
        actor: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        backend = _require_case_store()
        visible_to = actor["username"] if actor["role"] == "operator" else None
        try:
            return backend.list_cases(
                status=status, region=region, commodity=commodity, q=q,
                visible_to=visible_to, limit=limit, offset=offset,
            )
        except PostgresError as exc:
            LOGGER.exception("PostgreSQL case listing failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc

    @application.post("/api/v1/cases", status_code=201, tags=["investigations"])
    def create_investigation_case(
        payload: InvestigationCaseCreate,
        actor: dict[str, Any] = Depends(require_operator),
    ) -> dict[str, Any]:
        backend = _require_case_store()
        if payload.assigned_to and actor["role"] != "admin":
            raise HTTPException(status_code=403, detail="Only administrators can assign investigation cases.")
        _validate_case_assignee(payload.assigned_to)
        values = payload.model_dump(exclude={"assigned_to"})
        try:
            created = backend.create_case(
                values, created_by=str(actor["username"]), assigned_to=payload.assigned_to,
            )
        except PostgresError as exc:
            LOGGER.exception("PostgreSQL case creation failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc
        _audit(actor, "investigation_case_created", created["case_number"])
        return created

    @application.get("/api/v1/cases/{case_id}", tags=["investigations"])
    def get_investigation_case(
        case_id: UUID,
        actor: dict[str, Any] = Depends(require_user),
    ) -> dict[str, Any]:
        case = _visible_case(case_id, actor)
        try:
            events = _require_case_store().list_events(case_id)
        except PostgresError as exc:
            LOGGER.exception("PostgreSQL case history lookup failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc
        return {"case": case, "events": events}

    @application.patch("/api/v1/cases/{case_id}", tags=["investigations"])
    def update_investigation_case(
        case_id: UUID,
        payload: InvestigationCaseUpdate,
        actor: dict[str, Any] = Depends(require_operator),
    ) -> dict[str, Any]:
        current = _visible_case(case_id, actor)
        if actor["role"] != "admin" and "assigned_to" in payload.model_fields_set:
            raise HTTPException(status_code=403, detail="Only administrators can change case assignments.")
        updates = payload.model_dump(exclude_unset=True, exclude={"version"})
        for field in ("title", "description", "region", "market", "commodity", "severity", "status"):
            if field in updates and updates[field] is None:
                raise HTTPException(status_code=422, detail=f"{field} cannot be null.")
        if "assigned_to" in updates:
            _validate_case_assignee(updates["assigned_to"])
        if not updates:
            raise HTTPException(status_code=422, detail="Supply at least one field to update.")
        try:
            updated = _require_case_store().update_case(
                case_id, updates, actor=str(actor["username"]), expected_version=payload.version,
            )
        except ConcurrentCaseUpdate as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except (PostgresError, ValueError) as exc:
            LOGGER.exception("PostgreSQL case update failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc
        if updated is None:
            raise HTTPException(status_code=404, detail="Investigation case not found.")
        _audit(actor, "investigation_case_updated", updated["case_number"])
        return updated

    @application.post("/api/v1/cases/{case_id}/notes", status_code=201, tags=["investigations"])
    def add_investigation_case_note(
        case_id: UUID,
        payload: InvestigationCaseNoteCreate,
        actor: dict[str, Any] = Depends(require_operator),
    ) -> dict[str, Any]:
        case = _visible_case(case_id, actor)
        try:
            event = _require_case_store().add_note(
                case_id, payload.body, actor=str(actor["username"]),
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Investigation case not found.") from exc
        except PostgresError as exc:
            LOGGER.exception("PostgreSQL case note creation failed")
            raise HTTPException(status_code=503, detail="Investigation storage is temporarily unavailable.") from exc
        _audit(actor, "investigation_case_note_added", case["case_number"])
        return event

    @application.get("/api/v1/health", tags=["system"])
    async def health() -> dict[str, Any]:
        source_counts = repository.source_counts()
        cases_database = "disabled"
        if case_repository is not None:
            try:
                case_repository.ping()
                cases_database = "connected"
            except PostgresError:
                cases_database = "unavailable"
                LOGGER.exception("PostgreSQL case database health check failed")
        return {
            "status": "degraded" if cases_database == "unavailable" else "ok",
            "service": "FAREN", "version": __version__,
            "data_mode": _data_mode(source_counts),
            "observation_count": sum(source_counts.values()), "source_counts": source_counts,
            "investigation_cases_enabled": case_repository is not None,
            "investigation_cases_database": cases_database,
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
