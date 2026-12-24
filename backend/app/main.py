# Infrastructure must initialize before route imports (env + logging).
from contextlib import asynccontextmanager

from app.core.logging import setup_logging, get_logger
from app.core.env import get_allowed_origins, validate_environment

setup_logging()
validate_environment()

from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.auth.auth import require_roles
from app.auth.roles import ADMIN
from app.core.config import app_name, app_version, settings
from app.core.errors import (
    http_exception_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)

logger = get_logger(__name__)

if settings.SENTRY_DSN:
    try:
        import sentry_sdk
        sentry_sdk.init(
            dsn=settings.SENTRY_DSN,
            traces_sample_rate=0.2,
            environment=settings.ENVIRONMENT,
            release=f"{settings.APP_NAME}@{settings.APP_VERSION}",
        )
        logger.info("sentry observability initialized dsn_present=true")
    except Exception as exc:
        logger.warning("sentry initialization failed error=%s", exc)
from app.core.middleware import RequestLoggingMiddleware
from app.core.request_id import RequestIdMiddleware
from app.core.security_middleware import (
    RateLimitMiddleware,
    RequestSizeLimitMiddleware,
    SecurityHeadersMiddleware,
)
from app.db.database import close_mongo_client
from app.routes.auth import router as auth_router
from app.routes.users import router as users_router
from app.routes.restaurant_owner import (
    router as restaurant_owner_router,
)
from app.routes.menu import router as menu_router
from app.routes.restaurant import router as restaurant_router
from app.routes.order import router as order_router
from app.routes.dashboard import (
    router as dashboard_router,
)
from app.routes.delivery_dashboard import (
    router as delivery_dashboard_router,
)
from app.routes.analytics import (
    router as analytics_router,
)
from app.routes.delivery_partner import (
    router as delivery_partner_router,
)

from app.routes.delivery_auth import (
    router as delivery_auth_router,
)
from app.routes.delivery import (
    router as delivery_router,
)
from app.routes.review import (
    router as review_router,
)
from app.routes.health import router as health_router
from app.routers.admin import router as admin_router, alias_router as admin_alias_router
from app.routers.partner import router as partner_router, alias_router as partner_alias_router
from app.routers.delivery import (
    router as delivery_agreement_router,
    alias_router as delivery_agreement_alias_router,
)
from app.routes.partner_onboarding import router as partner_onboarding_router
from app.routes.coupons import router as coupons_router
from app.routes.payment import router as payment_router
from app.routes.payments import router as payments_router
from app.routes.settlements import (
    router as settlements_router,
    alias_router as settlements_alias_router,
)
from app.routes.canteen_payouts import router as canteen_payouts_router
from app.routes.courier import router as courier_router
from app.routes.subscription import router as subscription_router
from app.routes.subscription_billing import router as subscription_billing_router
from app.routes.subscription_plan import router as subscription_plan_router
from app.routes.admin_subscription import router as admin_subscription_router
from app.routes.subscription_payment import (
    admin_router as subscription_payment_admin_router,
    customer_router as subscription_payment_customer_router,
    restaurant_router as subscription_payment_restaurant_router,
)
import os
from fastapi.staticfiles import StaticFiles

from app.db.database import database


@asynccontextmanager
async def lifespan(app: FastAPI):
    from app.db.indexes import ensure_app_indexes
    from app.db.init_indexes import ensure_database_indexes
    from app.services.subscription_scheduler import (
        start_subscription_scheduler,
        stop_subscription_scheduler,
    )

    logger.info("application started app=%s version=%s", app_name(), app_version())
    await ensure_app_indexes()
    await ensure_database_indexes(database)
    logger.info("indexes ensured")
    await start_subscription_scheduler()
    yield
    logger.info("shutting down")
    await stop_subscription_scheduler()
    close_mongo_client()


app = FastAPI(
    title=app_name(),
    version=app_version(),
    lifespan=lifespan,
)

from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler
from app.core.rate_limiter import limiter

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(StarletteHTTPException, http_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

# ----------------------------------------
# Security middleware (CORS registered last = outermost)
# ----------------------------------------
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestSizeLimitMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(RequestIdMiddleware)

allowed_origins = [
    origin.strip()
    for origin in settings.ALLOWED_ORIGINS.split(",")
    if origin.strip() and origin.strip() != "*"
] if settings.ALLOWED_ORIGINS else [
    "https://campusbite-beta.vercel.app",
    "https://campusbite.vercel.app",
    "http://localhost:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
    max_age=600,
    expose_headers=["X-Request-ID"],
)

# ----------------------------------------
# API Routes
# ----------------------------------------
app.include_router(health_router)

app.include_router(auth_router)
app.include_router(users_router)

app.include_router(
    restaurant_owner_router
)

app.include_router(
    restaurant_router,
    prefix="/restaurants",
)
app.include_router(
    restaurant_router,
    prefix="/restaurant",
)

app.include_router(
    menu_router
)

app.include_router(
    order_router
)

app.include_router(payment_router)
app.include_router(payments_router)

app.include_router(subscription_router)
app.include_router(subscription_billing_router)

app.include_router(subscription_plan_router)

app.include_router(admin_subscription_router)

app.include_router(subscription_payment_customer_router)
app.include_router(subscription_payment_admin_router)
app.include_router(subscription_payment_restaurant_router)

app.include_router(
    dashboard_router
)

app.include_router(
    delivery_dashboard_router
)

app.include_router(
    analytics_router
)

app.include_router(
    delivery_auth_router
)

app.include_router(
    delivery_partner_router
)
app.include_router(
    delivery_router
)

# ⭐ Review Routes
app.include_router(
    review_router
)

app.include_router(partner_onboarding_router)
app.include_router(partner_router)
app.include_router(partner_alias_router)
app.include_router(delivery_agreement_router)
app.include_router(delivery_agreement_alias_router)
app.include_router(admin_router)
app.include_router(admin_alias_router)
app.include_router(coupons_router)
app.include_router(settlements_router)
app.include_router(settlements_alias_router)
app.include_router(canteen_payouts_router)
app.include_router(courier_router)

# Ensure local private KYC uploads directory exists.
# NOTE: Public unauthenticated StaticFiles("/uploads") mount removed for security;
# KYC documents are served exclusively via authenticated GET /api/uploads/kyc/{filename}.
os.makedirs("uploads/kyc", exist_ok=True)


# ----------------------------------------
# Root
# ----------------------------------------
@app.get("/")
async def root():
    return {
        "message": "CampusBite API Running 🚀"
    }


# ----------------------------------------
# Database Test
# ----------------------------------------
@app.get("/test-db")
async def test_db(
    _: Annotated[dict, Depends(require_roles(ADMIN))],
):
    collections = await database.list_collection_names()

    return {
        "connected": True,
        "collections": collections,
    }
