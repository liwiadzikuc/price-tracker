from app.models import PriceAlert, PriceHistory, Product
from app.repositories.prices import PriceRepository
from app.repositories.products import ProductRepository
from app.repositories.users import UserRepository
from app.schemas import ProductCreate, ProductUpdate
from app.services.errors import NotFoundError


class ProductService:
    def __init__(self, products: ProductRepository, users: UserRepository, prices: PriceRepository):
        self.products = products
        self.users = users
        self.prices = prices

    def create(self, data: ProductCreate) -> Product:
        if not self.users.get(data.user_id):
            raise NotFoundError(f"User with ID {data.user_id} not found")
        product = self.products.add(
            Product(name=data.name, url=data.url, target_price=data.target_price, user_id=data.user_id)
        )
        self.products.commit()
        return self.products.refresh(product)

    def list_for_user(self, user_id: int) -> list[Product]:
        return self.products.list_for_user(user_id)

    def update(self, product_id: int, data: ProductUpdate) -> Product:
        product = self._get(product_id)
        changes = data.model_dump(exclude_unset=True)  # tylko pola przyslane w zadaniu
        for field, value in changes.items():
            setattr(product, field, value)
        if "target_price" in changes:
            # nowy prog -> alert znow mozliwy przy najblizszym przekroczeniu
            product.alert_sent = False
        self.products.commit()
        return self.products.refresh(product)

    def delete(self, product_id: int) -> None:
        self.products.delete(self._get(product_id))
        self.products.commit()

    def history(self, product_id: int) -> list[PriceHistory]:
        return self.prices.history_for(product_id)

    def alerts(self, product_id: int) -> list[PriceAlert]:
        return self.prices.alerts_for(product_id)

    def _get(self, product_id: int) -> Product:
        product = self.products.get(product_id)
        if product is None:
            raise NotFoundError(f"Product with ID {product_id} not found")
        return product
