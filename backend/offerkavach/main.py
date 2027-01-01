"""FastAPI application. Routers are owned by their modules; keep this file thin."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from offerkavach.api import alerts, auth, companies, dashboard, evidence, offers, webhooks
from offerkavach.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    settings.require_api_secrets()
    app = FastAPI(title="OfferKavach API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    prefix = "/api/v1"
    app.include_router(auth.router, prefix=f"{prefix}/auth", tags=["auth"])
    app.include_router(offers.router, prefix=f"{prefix}/offers", tags=["offers"])
    app.include_router(companies.router, prefix=f"{prefix}/companies", tags=["companies"])
    app.include_router(alerts.router, prefix=f"{prefix}/alerts", tags=["alerts"])
    app.include_router(dashboard.router, prefix=f"{prefix}/dashboard", tags=["dashboard"])
    app.include_router(evidence.router, prefix=f"{prefix}/evidence", tags=["evidence"])
    app.include_router(webhooks.router, prefix=f"{prefix}/webhooks", tags=["webhooks"])
    return app


app = create_app()
