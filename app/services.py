import logging

from sqlalchemy.orm import Session

from app.crud import get_user_email
from app.mailer import send_price_alert_email
from app.models import PriceAlert, PriceHistory, Product

logger = logging.getLogger(__name__)


def record_price(db: Session, product: Product, price: float) -> bool:
    db.add(PriceHistory(product_id=product.id, price=price))

    below_target = price <= product.target_price
    alert_triggered = below_target and not product.alert_sent
    if alert_triggered:
        db.add(PriceAlert(product_id=product.id, price=price))
    product.alert_sent = below_target

    db.commit()

    if alert_triggered:
        logger.info(f"ALERT! Price dropped for product {product.id}: {price}")
        recipient_email = get_user_email(db, product.user_id)
        if recipient_email:
            send_price_alert_email(
                recipient_email=recipient_email,
                product_name=product.name,
                price=price,
                target_price=product.target_price,
                product_url=product.url,
            )
        else:
            logger.warning(f"Product {product.id} has no owner email, alert not sent")

    return alert_triggered
