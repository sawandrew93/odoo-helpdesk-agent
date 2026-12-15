#!/usr/bin/env python3
"""Entry point for Starlette-based app."""

import uvicorn
from app.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.starlette_app:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.is_local,
    )