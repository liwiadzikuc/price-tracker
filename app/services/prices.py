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


@dataclass
class PriceCheck:
    product: Product
    price: float


class PriceService:
    """Sprawdzanie cen: jeden produkt (endpoint) albo wszystkie (scheduler) - ta sama logika."""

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
        product = self.products.get_owned(product_id, owner_id)
        if product is None:
            raise NotFoundError("Product not found")

        price = await self.scraper.get_price(product.url)
        if price is None:
            raise RejectedError("Cannot extract price from page")

        if self.record_price(product, price):
            await self._notify_owner(product, price)
        return PriceCheck(product=product, price=price)

    async def check_all(self) -> None:
        """Blad przy jednym produkcie nie przerywa sprawdzania pozostalych."""
        for product in self.products.list_all():
            product_id = product.id
            try:
                price = await self.scraper.get_price(product.url)
                if price is None:
                    logger.warning(f"No price found for product ID {product_id}")
                    continue
                alert_triggered = self.record_price(product, price)
                logger.info(f"Saved price {price} for product ID {product_id}")
                if alert_triggered:
                    await self._notify_owner(product, price)
            except Exception:
                # rollback, zeby niezapisane zmiany tego produktu nie trafily do commita nastepnego
                self.products.rollback()
                logger.exception(f"Error while processing product {product_id}")

    def record_price(self, product: Product, price: float) -> bool:
        """Zapisuje cene w historii; alert (wpis + mail) tylko przy PRZEKROCZENIU progu.

        Dopoki cena zostaje <= progu, kolejne sprawdzenia nie wysylaja nic. Gdy cena wroci
        powyzej progu, alert sie "uzbraja" i nastepny spadek znow wysle maila.
        Historia, alert i flaga zapisuja sie jednym commitem. Tylko baza - maila wysyla wolajacy
        (_notify_owner), gdy zwrocone zostanie True (= powstal nowy alert).
        """
        self.prices.add_history(product.id, price)

        below_target = price <= product.target_price
        alert_triggered = below_target and not product.alert_sent
        if alert_triggered:
            self.prices.add_alert(product.id, price)
        product.alert_sent = below_target

        self.prices.commit()

        if alert_triggered:
            logger.info(f"ALERT! Price dropped for product {product.id}: {price}")

        return alert_triggered

    async def _notify_owner(self, product: Product, price: float) -> None:
        recipient_email = self.users.get_email(product.user_id)
        if not recipient_email:
            logger.warning(f"Product {product.id} has no owner email, alert not sent")
            return
        # SMTP jest synchroniczne (polaczenie + TLS + logowanie = nawet kilka sekund) - w osobnym
        # watku, zeby nie wstrzymywac petli zdarzen. Baze czytamy wyzej, w watku petli (sesja nie
        # jest thread-safe), do watku idzie tylko wysylka.
        await asyncio.to_thread(
            self.mailer.send_price_alert,
            recipient_email=recipient_email,
            product_name=product.name,
            price=price,
            target_price=product.target_price,
            product_url=product.url,
        )
