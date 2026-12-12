import json
import logging
import sys
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from app.api.health import router as health_router
from app.core.config import get_settings

class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"level": record.levelname.lower(), "logger": record.name, "message": record.getMessage()})

def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)

@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    logging.getLogger(__name__).info("api_started")
    yield
    logging.getLogger(__name__).info("api_stopped")

def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(title="NetPulse API", version="0.1.0", lifespan=lifespan)
    application.include_router(health_router, prefix="/api/v1")
    @application.exception_handler(Exception)
    async def unexpected_error(_: Request, __: Exception) -> JSONResponse:
        logging.getLogger(__name__).exception("unhandled_request_error")
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})
    application.state.environment = settings.environment
    return application

app = create_app()
