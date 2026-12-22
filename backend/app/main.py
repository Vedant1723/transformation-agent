"""ASGI entry point with the public service context path."""
import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.application import create_application

CONTEXT_PATH = '/transformation-agent'


@asynccontextmanager
async def running(_app):
    # Only the outermost application gets start and stop events, so background work starts here.
    from app.services import uploads
    cleaning = asyncio.create_task(uploads.keep_clean())
    try:
        yield
    finally:
        cleaning.cancel()


# Mount the complete service so APIs, documentation and probes share a prefix.
# The ingress must preserve this path (no prefix-stripping rewrite).
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=running)
service = create_application()
app.state.integration_api = service.state.integration_api
app.mount(CONTEXT_PATH, service)
