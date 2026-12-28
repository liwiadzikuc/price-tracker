from fastapi import APIRouter, Depends

from app.api.deps import get_current_user, get_price_service, get_product_service
from app.schemas import (
    PriceAlertRead,
    PriceCheckRead,
    PriceHistoryRead,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)
from app.services.prices import PriceService
from app.services.products import ProductService

# Wszystkie endpointy wymagaja zalogowania i dzialaja tylko na produktach zalogowanego uzytkownika.
router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=list[ProductRead])
def list_products(user=Depends(get_current_user), products: ProductService = Depends(get_product_service)):
    return products.list_for_user(user.id)


@router.post("", response_model=ProductRead)
def add_product(
    data: ProductCreate, user=Depends(get_current_user), products: ProductService = Depends(get_product_service)
):
    return products.create(user.id, data)


@router.put("/{id}", response_model=ProductRead)
def edit_product(
    id: int,
    data: ProductUpdate,
    user=Depends(get_current_user),
    products: ProductService = Depends(get_product_service),
):
    return products.update(user.id, id, data)


@router.delete("/{id}")
def remove_product(id: int, user=Depends(get_current_user), products: ProductService = Depends(get_product_service)):
    products.delete(user.id, id)
    return {"message": f"Product with ID {id} deleted successfully"}


@router.get("/{id}/check-price", response_model=PriceCheckRead)
async def check_price(id: int, user=Depends(get_current_user), prices: PriceService = Depends(get_price_service)):
    check = await prices.check_product(user.id, id)
    return PriceCheckRead(product_id=check.product_id, name=check.name, url=check.url, current_price=check.price)


@router.get("/{id}/history", response_model=list[PriceHistoryRead])
def price_history(id: int, user=Depends(get_current_user), products: ProductService = Depends(get_product_service)):
    return products.history(user.id, id)


@router.get("/{id}/alerts", response_model=list[PriceAlertRead])
def product_alerts(id: int, user=Depends(get_current_user), products: ProductService = Depends(get_product_service)):
    return products.alerts(user.id, id)
