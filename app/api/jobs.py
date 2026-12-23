from fastapi import APIRouter, Depends

from app.api.deps import get_price_service
from app.services.prices import PriceService

router = APIRouter(tags=["jobs"])


@router.get("/run-scheduler-once")
async def run_scheduler_once(prices: PriceService = Depends(get_price_service)):
    """Reczne uruchomienie tego, co scheduler robi co godzine."""
    await prices.check_all()
    return {"status": "manual scheduler run complete"}
