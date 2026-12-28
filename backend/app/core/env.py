"""Startup environment validation (fail fast on missing config)."""

from __future__ import annotations

import os

from dotenv import load_dotenv

from app.core.logging import get_logger

logger = get_logger(__name__)

# Always required for API boot
ALWAYS_REQUIRED = (
    "MONGODB_URL",
    "DATABASE_NAME",
)


class EnvironmentValidationError(RuntimeError):
    """Raised when required environment variables are missing."""


def _is_truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _resolve_secret_key() -> None:
    """
    Prefer SECRET_KEY; accept JWT_SECRET as an alias for compatibility.
    Does not log secret values.
    """
    secret = (os.getenv("SECRET_KEY") or "").strip()
    jwt_secret = (os.getenv("JWT_SECRET") or "").strip()

    if not secret and jwt_secret:
        os.environ["SECRET_KEY"] = jwt_secret


def get_allowed_origins() -> list[str]:
    """
    Parse ALLOWED_ORIGINS from environment.

    Supports comma-separated or newline-separated values.
    Strictly excludes wildcard '*' to protect credentialed requests.
    Defaults to canonical production Vercel and local dev origins when unset.
    """
    from app.core.config import settings

    raw = (getattr(settings, "ALLOWED_ORIGINS", "") or os.getenv("ALLOWED_ORIGINS") or "").strip()
    default_origins = [
        "https://campusbite-beta.vercel.app",
        "https://campusbite.vercel.app",
        "http://localhost:3000",
    ]
    if not raw:
        return default_origins

    parts: list[str] = []
    for chunk in raw.replace("\n", ",").split(","):
        origin = chunk.strip()
        if origin and origin != "*":
            parts.append(origin)
    return parts or default_origins


def is_environment_ready() -> tuple[bool, list[str]]:
    """Check required env vars without raising (for readiness probe)."""
    missing: list[str] = []

    for name in ALWAYS_REQUIRED:
        if not (os.getenv(name) or "").strip():
            missing.append(name)

    if not (os.getenv("SECRET_KEY") or "").strip():
        missing.append("SECRET_KEY (or JWT_SECRET)")

    return (len(missing) == 0, missing)


def validate_environment() -> None:
    """
    Validate required environment variables during startup.

    Missing required variables fail fast with a clear message.
    Never logs secret values.
    """
    load_dotenv()
    _resolve_secret_key()

    missing: list[str] = []

    for name in ALWAYS_REQUIRED:
        if not (os.getenv(name) or "").strip():
            missing.append(name)

    if not (os.getenv("SECRET_KEY") or "").strip():
        missing.append("SECRET_KEY (or JWT_SECRET)")

    # Razorpay credentials required unless explicit mock mode
    env_name = (os.getenv("ENVIRONMENT") or "development").strip().lower()
    is_prod = env_name in {"production", "prod"}
    razorpay_mock = _is_truthy(os.getenv("RAZORPAY_MOCK"))
    key_id = (os.getenv("RAZORPAY_KEY_ID") or "").strip()
    key_secret = (os.getenv("RAZORPAY_KEY_SECRET") or "").strip()
    webhook_secret = (os.getenv("RAZORPAY_WEBHOOK_SECRET") or "").strip()
    secret_key = (os.getenv("SECRET_KEY") or "").strip()

    if is_prod:
        prod_errors: list[str] = []
        if razorpay_mock:
            prod_errors.append("RAZORPAY_MOCK cannot be enabled in production")
        if key_id.startswith("rzp_test_"):
            prod_errors.append("RAZORPAY_KEY_ID cannot be a test key (rzp_test_*) in production")
        if not key_id:
            missing.append("RAZORPAY_KEY_ID")
        if not key_secret:
            missing.append("RAZORPAY_KEY_SECRET")
        if not webhook_secret:
            missing.append("RAZORPAY_WEBHOOK_SECRET")

        weak_defaults = {
            "secret",
            "changeme",
            "default",
            "dev",
            "test",
            "campusbite",
            "campusbite_secret",
            "your-secret-key",
        }
        if secret_key and (len(secret_key) < 32 or secret_key.lower() in weak_defaults):
            prod_errors.append("SECRET_KEY / JWT_SECRET is too weak or uses a default value in production (min 32 chars required)")

        if prod_errors and not missing:
            err_msg = "Production safety validation failed: " + "; ".join(prod_errors)
            logger.error("%s", err_msg)
            raise EnvironmentValidationError(err_msg)
        if prod_errors and missing:
            err_msg = (
                "Missing required environment variables: "
                + ", ".join(missing)
                + "; Production safety validation failed: "
                + "; ".join(prod_errors)
            )
            logger.error("%s", err_msg)
            raise EnvironmentValidationError(err_msg)
    else:
        if not razorpay_mock:
            # Allow legacy implicit mock only outside production
            if key_id.startswith("rzp_test_mock"):
                razorpay_mock = True

        if not razorpay_mock:
            if not key_id:
                missing.append("RAZORPAY_KEY_ID")
            if not key_secret:
                missing.append("RAZORPAY_KEY_SECRET")

    if missing:
        joined = ", ".join(missing)
        message = (
            "Missing required environment variables: "
            f"{joined}. Set them in backend/.env and restart."
        )
        logger.error("Environment validation failed: %s", joined)
        raise EnvironmentValidationError(message)

    if is_prod:
        frontend_url = (os.getenv("FRONTEND_URL") or "").strip().lower()
        if not frontend_url or "localhost" in frontend_url or "127.0.0.1" in frontend_url or "campusbite-beta.vercel.app" in frontend_url:
            logger.warning(
                "Production startup warning: FRONTEND_URL is unset or points to a localhost/beta default."
            )

        allowed_origins_raw = (os.getenv("ALLOWED_ORIGINS") or "").strip().lower()
        if not allowed_origins_raw or "localhost" in allowed_origins_raw or "127.0.0.1" in allowed_origins_raw or "campusbite-beta.vercel.app" in allowed_origins_raw:
            logger.warning(
                "Production startup warning: ALLOWED_ORIGINS is unset or includes a localhost/beta default."
            )

        resend_key = (os.getenv("RESEND_API_KEY") or "").strip()
        smtp_password = (os.getenv("SMTP_PASSWORD") or "").strip()
        if not resend_key and not smtp_password.startswith("re_"):
            logger.warning(
                "Production startup warning: RESEND_API_KEY is unset; transactional emails may not be delivered."
            )

        sentry_dsn = (os.getenv("SENTRY_DSN") or "").strip()
        if not sentry_dsn:
            logger.warning(
                "Production startup warning: SENTRY_DSN is unset; backend error reporting is disabled."
            )

    logger.info(
        "Environment validation passed (razorpay_mode=%s)",
        "mock" if (not is_prod and (razorpay_mock or key_id.startswith("rzp_test_mock"))) else "configured",
    )
