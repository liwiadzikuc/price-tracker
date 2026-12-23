from app.models import PriceAlert, PriceHistory
from app.repositories.base import Repository


class PriceRepository(Repository):
    def add_history(self, product_id: int, price: float) -> None:
        self.db.add(PriceHistory(product_id=product_id, price=price))

    def add_alert(self, product_id: int, price: float) -> None:
        self.db.add(PriceAlert(product_id=product_id, price=price))

    def history_for(self, product_id: int) -> list[PriceHistory]:
        return self.db.query(PriceHistory).filter(PriceHistory.product_id == product_id).all()

    def alerts_for(self, product_id: int) -> list[PriceAlert]:
        return self.db.query(PriceAlert).filter(PriceAlert.product_id == product_id).all()
