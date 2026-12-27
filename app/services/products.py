from app.models import PriceAlert, PriceHistory, Product
from app.repositories.prices import PriceRepository
from app.repositories.products import ProductRepository
from app.schemas import ProductCreate, ProductUpdate
from app.services.errors import NotFoundError


class ProductService:
    """Operacje na produktach ZALOGOWANEGO uzytkownika - owner_id zawsze pochodzi z tokenu sesji."""

    def __init__(self, products: ProductRepository, prices: PriceRepository):
        self.products = products
        self.prices = prices

    def create(self, owner_id: int, data: ProductCreate) -> Product:
        product = self.products.add(
            Product(name=data.name, url=data.url, target_price=data.target_price, user_id=owner_id)
        )
        self.products.commit()
        return self.products.refresh(product)

    def list_for_user(self, owner_id: int) -> list[Product]:
        return self.products.list_for_user(owner_id)

    def update(self, owner_id: int, product_id: int, data: ProductUpdate) -> Product:
        product = self._get_owned(owner_id, product_id)
        changes = data.model_dump(exclude_unset=True)  # tylko pola przyslane w zadaniu
        for field, value in changes.items():
            setattr(product, field, value)
        if "target_price" in changes:
            # nowy prog -> alert znow mozliwy przy najblizszym przekroczeniu
            product.alert_sent = False
        self.products.commit()
        return self.products.refresh(product)

    def delete(self, owner_id: int, product_id: int) -> None:
        self.products.delete(self._get_owned(owner_id, product_id))
        self.products.commit()

    def history(self, owner_id: int, product_id: int) -> list[PriceHistory]:
        return self.prices.history_for(self._get_owned(owner_id, product_id).id)

    def alerts(self, owner_id: int, product_id: int) -> list[PriceAlert]:
        return self.prices.alerts_for(self._get_owned(owner_id, product_id).id)

    def _get_owned(self, owner_id: int, product_id: int) -> Product:
        product = self.products.get_owned(product_id, owner_id)
        if product is None:
            raise NotFoundError(f"Product with ID {product_id} not found")
        return product
