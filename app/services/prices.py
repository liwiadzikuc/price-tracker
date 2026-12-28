import asyncio
import logging
from dataclasses import dataclass

from app.integrations.mailer import EmailSender
from app.integrations.scraper import PriceScraper
from app.models import Product
from app.repositories.prices import PriceRepository
from app.repositories.products import ProductRepository
from app.repositories.users import UserRepository
from app.services.errors import NotFoundError, RejectedError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProductTarget:

    id: int
    name: str
    url: str


@dataclass(frozen=True)
class PriceCheck:
    product_id: int
    name: str
    url: str
    price: float


@dataclass(frozen=True)
class AlertMail:
    recipient_email: str
    product_name: str
    price: float
    target_price: float
    product_url: str


class PriceService:

    def __init__(
        self,
        products: ProductRepository,
        prices: PriceRepository,
        users: UserRepository,
        mailer: EmailSender,
        scraper: PriceScraper,
    ):
        self.products = products
        self.prices = prices
        self.users = users
        self.mailer = mailer
        self.scraper = scraper

    async def check_product(self, owner_id: int, product_id: int) -> PriceCheck:
        target = await asyncio.to_thread(self._load_owned, owner_id, product_id)

        price = await self.scraper.get_price(target.url)
        if price is None:
            raise RejectedError("Cannot extract price from page")

        await self._save_and_notify(target.id, price)
        return PriceCheck(product_id=target.id, name=target.name, url=target.url, price=price)

    async def check_all(self) -> None:
        """Blad przy jednym produkcie nie przerywa sprawdzania pozostalych."""
        for target in await asyncio.to_thread(self._load_all):
            try:
                price = await self.scraper.get_price(target.url)
                if price is None:
                    logger.warning(f"No price found for product ID {target.id}")
                    continue
                await self._save_and_notify(target.id, price)
                logger.info(f"Saved price {price} for product ID {target.id}")
            except Exception:
                # rollback, zeby niezapisane zmiany tego produktu nie trafily do commita nastepnego
                await asyncio.to_thread(self.products.rollback)
                logger.exception(f"Error while processing product {target.id}")

    async def _save_and_notify(self, product_id: int, price: float) -> None:
        mail = await asyncio.to_thread(self._record_price, product_id, price)
        if mail is not None:
            await asyncio.to_thread(
                self.mailer.send_price_alert,
                recipient_email=mail.recipient_email,
                product_name=mail.product_name,
                price=mail.price,
                target_price=mail.target_price,
                product_url=mail.product_url,
            )

    # ---------- praca z baza (synchroniczna, uruchamiana w watku) ----------

    def _load_owned(self, owner_id: int, product_id: int) -> ProductTarget:
        product = self.products.get_owned(product_id, owner_id)
        if product is None:
            raise NotFoundError("Product not found")
        return _target(product)

    def _load_all(self) -> list[ProductTarget]:
        return [_target(p) for p in self.products.list_all()]

    def _record_price(self, product_id: int, price: float) -> AlertMail | None:
        """Zapisuje cene w historii; alert (wpis + mail) tylko przy PRZEKROCZENIU progu.

        Dopoki cena zostaje <= progu, kolejne sprawdzenia nie wysylaja nic. Gdy cena wroci
        powyzej progu, alert sie "uzbraja" i nastepny spadek znow wysle maila.
        Historia, alert i flaga zapisuja sie jednym commitem. Zwraca dane maila, jesli powstal
        nowy alert (wysylka po stronie wolajacego), inaczej None.
        """
        product = self.products.get(product_id)
        if product is None:  # usuniety w trakcie sprawdzania
            raise NotFoundError("Product not found")

        self.prices.add_history(product.id, price)
        below_target = price <= product.target_price
        alert_triggered = below_target and not product.alert_sent
        if alert_triggered:
            self.prices.add_alert(product.id, price)
        product.alert_sent = below_target

        # dane do maila odczytujemy PRZED commitem (potem obiekt jest wygaszony)
        mail = None
        if alert_triggered:
            logger.info(f"ALERT! Price dropped for product {product.id}: {price}")
            recipient_email = self.users.get_email(product.user_id)
            if recipient_email:
                mail = AlertMail(
                    recipient_email=recipient_email,
                    product_name=product.name,
                    price=price,
                    target_price=product.target_price,
                    product_url=product.url,
                )
            else:
                logger.warning(f"Product {product.id} has no owner email, alert not sent")

        self.prices.commit()
        return mail


def _target(product: Product) -> ProductTarget:
    return ProductTarget(id=product.id, name=product.name, url=product.url)
