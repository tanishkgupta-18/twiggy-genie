"""Account, profile and evaluator HTTP routes."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated, cast

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import Engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.account_schemas import (
    Credentials,
    EvalProfile,
    MeResponse,
    ProfilePatch,
    ProfileResponse,
    Registration,
    TokenResponse,
)
from app.config import Settings
from app.models import Profile, User, WebSession
from app.rate_limits import consume_rate_limit
from app.security import (
    DUMMY_PASSWORD_HASH,
    TokenIdentity,
    TokenPurpose,
    TokenRejected,
    authenticate_principal,
    hash_password,
    issue_token,
    password_hasher,
    refresh_digest,
    verify_password,
)

router = APIRouter(prefix="/api")
REFRESH_COOKIE = "twiggy_refresh"
COOKIE_PATH = "/api/auth"
bearer = HTTPBearer(auto_error=False)


def get_db(request: Request) -> Iterator[Session]:
    engine = cast(Engine | None, request.app.state.database_engine)
    if engine is None:
        raise HTTPException(503, "Database unavailable")
    with Session(engine) as db:
        yield db


def get_settings(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


Db = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def require_jwt(settings: Settings) -> None:
    if settings.jwt_secret is None:
        raise HTTPException(503, "Authentication unavailable")


def unauthorized() -> HTTPException:
    return HTTPException(401, "Authentication failed", headers={"WWW-Authenticate": "Bearer"})


def current_web_principal(
    db: Db,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> tuple[User, TokenIdentity]:
    require_jwt(settings)
    if credentials is None:
        raise unauthorized()
    try:
        return authenticate_principal(db, settings, credentials.credentials, TokenPurpose.WEB)
    except TokenRejected:
        raise unauthorized() from None


WebPrincipal = Annotated[tuple[User, TokenIdentity], Depends(current_web_principal)]


def current_user(principal: WebPrincipal) -> User:
    return principal[0]


CurrentUser = Annotated[User, Depends(current_user)]


def enforce_limit(
    db: Session,
    request: Request,
    settings: Settings,
    action: str,
    *,
    evaluator: bool = False,
) -> None:
    ip_limit = (
        settings.eval_token_limit_per_ip_per_minute
        if evaluator
        else settings.auth_limit_per_ip_per_minute
    )
    global_limit = (
        settings.eval_token_limit_global_per_minute
        if evaluator
        else settings.auth_limit_global_per_minute
    )
    remote = request.client.host if request.client else "unknown"
    retry = consume_rate_limit(db, action, remote, ip_limit, global_limit)
    if retry is not None:
        raise HTTPException(429, "Rate limit exceeded", headers={"Retry-After": str(retry)})


def validate_origin(request: Request, settings: Settings) -> None:
    origin = request.headers.get("origin")
    allowed = {item.strip() for item in settings.allowed_web_origins.split(",") if item.strip()}
    if origin is not None and origin not in allowed:
        raise HTTPException(403, "Origin is not allowed")


def set_session_cookie(
    response: Response,
    settings: Settings,
    token: str,
    expires_at: datetime,
) -> None:
    seconds = max(0, int((expires_at - datetime.now(UTC)).total_seconds()))
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=seconds,
        httponly=True,
        secure=settings.app_env in ("staging", "production"),
        samesite="strict",
        path=COOKIE_PATH,
    )


def new_web_session(
    db: Session,
    response: Response,
    settings: Settings,
    user: User,
) -> TokenResponse:
    refresh = token_urlsafe(32)
    session = WebSession(
        user_id=user.id,
        refresh_digest=refresh_digest(refresh),
        expires_at=datetime.now(UTC) + timedelta(seconds=settings.web_refresh_ttl_seconds),
    )
    db.add(session)
    db.flush()
    token = issue_token(settings, TokenPurpose.WEB, user.id, session.id)
    set_session_cookie(response, settings, refresh, session.expires_at)
    return TokenResponse(token=token)


@router.post("/auth/signup", status_code=201)
def signup(
    body: Registration,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
) -> TokenResponse:
    require_jwt(settings)
    validate_origin(request, settings)
    enforce_limit(db, request, settings, "signup")
    hashed = hash_password(body.password.get_secret_value())
    with db.begin():
        user = db.scalars(
            insert(User)
            .values(kind="web", email=str(body.email), password_hash=hashed)
            .on_conflict_do_nothing(index_elements=["email"])
            .returning(User)
        ).one_or_none()
        if user is None:
            raise HTTPException(409, "Unable to register this account")
        db.add(Profile(user_id=user.id))
        return new_web_session(db, response, settings, user)


@router.post("/auth/login")
def login(
    body: Credentials,
    request: Request,
    response: Response,
    db: Db,
    settings: AppSettings,
) -> TokenResponse:
    require_jwt(settings)
    validate_origin(request, settings)
    enforce_limit(db, request, settings, "login")
    with db.begin():
        user = db.scalar(select(User).where(User.email == str(body.email), User.kind == "web"))
        stored_hash = user.password_hash if user else None
        password = body.password.get_secret_value()
        if not verify_password(password, stored_hash or DUMMY_PASSWORD_HASH) or user is None:
            raise unauthorized()
        if stored_hash is not None and password_hasher.check_needs_rehash(stored_hash):
            user.password_hash = hash_password(password)
        return new_web_session(db, response, settings, user)


def lock_refresh_session(db: Session, request: Request) -> WebSession | None:
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw is None or len(raw) != 43:
        return None
    return db.scalar(
        select(WebSession)
        .where(
            WebSession.refresh_digest == refresh_digest(raw),
            WebSession.revoked_at.is_(None),
        )
        .with_for_update()
    )


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, db: Db, settings: AppSettings) -> TokenResponse:
    require_jwt(settings)
    validate_origin(request, settings)
    enforce_limit(db, request, settings, "refresh")
    with db.begin():
        session = lock_refresh_session(db, request)
        if session is None or session.expires_at <= datetime.now(UTC):
            raise unauthorized()
        raw = token_urlsafe(32)
        session.refresh_digest = refresh_digest(raw)
        token = issue_token(settings, TokenPurpose.WEB, session.user_id, session.id)
        set_session_cookie(response, settings, raw, session.expires_at)
        return TokenResponse(token=token)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: Db, settings: AppSettings) -> None:
    validate_origin(request, settings)
    enforce_limit(db, request, settings, "logout")
    with db.begin():
        session = lock_refresh_session(db, request)
        if session is not None:
            session.revoked_at = datetime.now(UTC)
    response.delete_cookie(
        REFRESH_COOKIE,
        path=COOKIE_PATH,
        httponly=True,
        secure=settings.app_env in ("staging", "production"),
        samesite="strict",
    )


@router.get("/auth/me")
def me(user: CurrentUser) -> MeResponse:
    if user.email is None:
        raise unauthorized()
    return MeResponse(id=user.id, email=user.email)


@router.post("/auth/mcp-token")
def mint_mcp_token(principal: WebPrincipal, settings: AppSettings) -> TokenResponse:
    user, identity = principal
    return TokenResponse(
        token=issue_token(settings, TokenPurpose.EXTERNAL_MCP, user.id, identity.session_id)
    )


def profile_response(profile: Profile) -> ProfileResponse:
    return ProfileResponse(
        address=profile.address,
        city=profile.city,
        lat=profile.lat,
        lng=profile.lng,
        diet=profile.diet,
        allergens=profile.allergens,
        revision=profile.revision,
        budget=profile.budget_paise // 100 if profile.budget_paise is not None else None,
    )


@router.get("/profile")
def get_profile(user: CurrentUser, db: Db) -> ProfileResponse:
    profile = db.get(Profile, user.id)
    if profile is None:
        raise HTTPException(404, "Profile unavailable")
    return profile_response(profile)


@router.patch("/profile")
def edit_profile(body: ProfilePatch, user: CurrentUser, db: Db) -> ProfileResponse:
    profile = db.scalar(select(Profile).where(Profile.user_id == user.id).with_for_update())
    if profile is None:
        raise HTTPException(404, "Profile unavailable")
    changes = body.model_dump(exclude_unset=True)
    if (
        "city" in changes
        and changes["city"] != profile.city
        and not {"lat", "lng"} & changes.keys()
    ):
        changes.update(lat=None, lng=None)
    if "budget" in changes:
        changes["budget_paise"] = body.budget * 100 if body.budget is not None else None
        del changes["budget"]
    for field, value in changes.items():
        setattr(profile, field, value)
    if (profile.lat is None) != (profile.lng is None) or (
        profile.lat is not None and profile.city is None
    ):
        raise HTTPException(422, "Coordinates require a latitude, longitude and supported city")
    if changes and db.is_modified(profile):
        profile.revision += 1
    result = profile_response(profile)
    db.commit()
    return result


@router.post("/eval/token")
def evaluator_token(
    body: EvalProfile,
    request: Request,
    db: Db,
    settings: AppSettings,
) -> TokenResponse:
    if not settings.eval_token_enabled:
        raise HTTPException(404, "Endpoint unavailable")
    require_jwt(settings)
    enforce_limit(db, request, settings, "eval", evaluator=True)
    with db.begin():
        user = User(kind="eval")
        db.add(user)
        db.flush()
        db.add(
            Profile(
                user_id=user.id,
                diet=body.diet,
                allergens=body.allergens,
                city=body.city,
                budget_paise=body.budget * 100,
            )
        )
        return TokenResponse(token=issue_token(settings, TokenPurpose.EVALUATOR, user.id))
