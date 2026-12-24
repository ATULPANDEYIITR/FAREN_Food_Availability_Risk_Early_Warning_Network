"""Application entry point."""

from __future__ import annotations

import logging

import uvicorn

from .config import Settings


def run() -> None:
    settings = Settings.from_env()
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
    uvicorn.run(
        "faren.api:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level,
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    run()
