from app.database import Base, engine
from app.models import Product, PriceHistory, PriceAlert  # noqa: F401 - import rejestruje tabele w Base.metadata

Base.metadata.create_all(bind=engine)
