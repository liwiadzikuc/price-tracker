"""Punkt wejscia: tworzy aplikacje FastAPI i sklada ja z routerow. Bez logiki biznesowej."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, products
from app.api.errors import register_error_handlers
from app.core.config import get_settings
from app.jobs.scheduler import create_scheduler

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler = create_scheduler(get_settings().price_check_interval_minutes)
    scheduler.start()
    logger.info("APScheduler started.")
    yield
    scheduler.shutdown()
    logger.info("APScheduler shut down.")


app = FastAPI(title="Price Tracker", lifespan=lifespan)

# CORS: przegladarka pozwoli czytac odpowiedzi API tylko stronom z tej listy.
# Token idzie w naglowku Authorization (nie w ciasteczku), wiec credentials nie sa potrzebne.
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Retry-After"],  # frontend moze odczytac, ile czekac po 429
)

register_error_handlers(app)
app.include_router(auth.router)
app.include_router(products.router)


@app.get("/")
def root():
    return {"status": "ok"}
