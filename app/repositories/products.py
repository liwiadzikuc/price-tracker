from app.models import Product
from app.repositories.base import Repository


class ProductRepository(Repository):
    def get(self, product_id: int) -> Product | None:
        return self.db.get(Product, product_id)

    def list_for_user(self, user_id: int) -> list[Product]:
        return self.db.query(Product).filter(Product.user_id == user_id).all()

    def list_all(self) -> list[Product]:
        return self.db.query(Product).all()

    def add(self, product: Product) -> Product:
        self.db.add(product)
        self.db.flush()
        return product

    def delete(self, product: Product) -> None:
        self.db.delete(product)

    def refresh(self, product: Product) -> Product:
        self.db.refresh(product)
        return product
