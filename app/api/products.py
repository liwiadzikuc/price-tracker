from fastapi import APIRouter, Depends

from app.api.deps import get_price_service, get_product_service
from app.schemas import ProductCreate, ProductRead, ProductUpdate
from app.services.prices import PriceService
from app.services.products import ProductService

router = APIRouter(prefix="/products", tags=["products"])


@router.post("", response_model=ProductRead)
def add_product(data: ProductCreate, products: ProductService = Depends(get_product_service)):
    return products.create(data)


@router.get("/{user_id}", response_model=list[ProductRead])
def list_products(user_id: int, products: ProductService = Depends(get_product_service)):
    return products.list_for_user(user_id)


@router.put("/{id}", response_model=ProductRead)
def edit_product(id: int, data: ProductUpdate, products: ProductService = Depends(get_product_service)):
    return products.update(id, data)


@router.delete("/{id}")
def remove_product(id: int, products: ProductService = Depends(get_product_service)):
    products.delete(id)
    return {"message": f"Product with ID {id} deleted successfully"}


@router.get("/{id}/check-price")
async def check_price(id: int, prices: PriceService = Depends(get_price_service)):
    check = await prices.check_product(id)
    return {
        "product_id": id,
        "name": check.product.name,
        "url": check.product.url,
        "current_price": check.price,
    }


@router.get("/{id}/history")
def price_history(id: int, products: ProductService = Depends(get_product_service)):
    return [{"price": h.price, "checked_at": h.checked_at} for h in products.history(id)]


@router.get("/{id}/alerts")
def product_alerts(id: int, products: ProductService = Depends(get_product_service)):
    return [{"id": a.id, "price": a.price, "created_at": a.created_at} for a in products.alerts(id)]
