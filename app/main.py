from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
import logging
import bcrypt

from app.database import SessionLocal
from app.models import Product, PriceHistory, PriceAlert
from app.schemas import ProductCreate, ProductRead, ProductUpdate, UserCreate, UserLogin, VerifyCode, ResendCode
from app.crud import create_product, update_product, delete_product, create_user, get_user_by_id,get_user_by_email
from app.scraper import scrape_price_async, scrape_price
from apscheduler.schedulers.background import BackgroundScheduler
from app.mailer import send_verification_email
from app.services import record_price
from app import verification
from app.verification import VerifyResult

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()

app = FastAPI()

#cors - frontend gada z api
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)



def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.get("/")
def root():
    return {"status": "ok"}

# @app.post("/users", response_model=UserRead)
# def add_user(user_in: UserCreate, db: Session = Depends(get_db)):
#     #w przyszlosci logowanie/rejestracja, chwilowo user zawsze nowu
#     user = create_user(db, user_in)
#     return user

# @app.get("/users/{id}", response_model=UserRead)
# def get_user(id: int, db: Session = Depends(get_db)):
#     user = get_user_by_id(db, id)
#     if user is None:
#         raise HTTPException(status_code=404, detail="User not found")
#     return user

@app.post("/register")
def register(user_in: UserCreate, db: Session = Depends(get_db)):
    existing = get_user_by_email(db, user_in.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")

    user = create_user(db, user_in)
    email_sent = _send_new_verification_code(db, user)
    if email_sent:
        message = "Rejestracja udana, sprawdź email i wpisz kod weryfikacyjny."
    else:
        message = "Konto utworzone, ale nie udało się wysłać maila z kodem. Użyj opcji 'Wyślij kod ponownie'."
    return {"message": message, "email_sent": email_sent}


@app.post("/resend-code")
def resend_code(data: ResendCode, db: Session = Depends(get_db)):
    # Ta sama odpowiedz dla nieznanego maila i juz zweryfikowanego konta - nie zdradzamy, ktore konta istnieja.
    generic = {"message": "Jeśli konto istnieje i nie jest zweryfikowane, wysłaliśmy nowy kod."}
    user = get_user_by_email(db, data.email)
    if not user or user.is_verified:
        return generic
    wait = verification.seconds_until_can_send(user)
    if wait:
        raise HTTPException(
            status_code=429,
            detail=f"Za dużo prób wysłania kodu. Spróbuj ponownie za {wait} s.",
            headers={"Retry-After": str(wait)},
        )
    if not _send_new_verification_code(db, user):
        raise HTTPException(status_code=503, detail="Nie udało się wysłać maila, spróbuj ponownie za chwilę.")
    return generic


def _send_new_verification_code(db: Session, user) -> bool:
    """Generuje nowy kod (stary przestaje dzialac) i wysyla go mailem. Zwraca, czy mail wyszedl."""
    code = verification.issue_code(db, user)
    return bool(send_verification_email(user.email, code))

@app.post("/login")
def login(user_in: UserLogin, db: Session = Depends(get_db)):
    user = get_user_by_email(db, user_in.email)
    if not user:
        raise HTTPException(status_code=400, detail="Invalid email or password")
    if not bcrypt.checkpw(user_in.password.encode('utf-8'), user.password.encode('utf-8')):
        raise HTTPException(status_code=400, detail="Invalid email or password")
    if not user.is_verified:
        raise HTTPException(status_code=400, detail="Account not verified")
    return {"user_id": user.id, "email": user.email}

@app.post("/verify")
def verify(data: VerifyCode, db: Session = Depends(get_db)):
    result = verification.check_code(db, data.email, data.code)
    if result is VerifyResult.EXPIRED:
        raise HTTPException(status_code=400, detail="Kod wygasł. Wyślij nowy kod.")
    if result is VerifyResult.TOO_MANY_ATTEMPTS:
        raise HTTPException(status_code=400, detail="Za dużo błędnych prób. Wyślij nowy kod.")
    if result is not VerifyResult.OK:
        raise HTTPException(status_code=400, detail="Invalid code or email")

    return {"message": "Konto zweryfikowane! Możesz się teraz zalogować."}

@app.post("/products", response_model=ProductRead)
def add_product(product_in: ProductCreate, db: Session = Depends(get_db)):
    if not get_user_by_id(db, product_in.user_id):
        raise HTTPException(status_code=404, detail=f"User with ID {product_in.user_id} not found")
    product = create_product(db, product_in)
    return product


@app.get("/products/{user_id}", response_model=list[ProductRead])
def list_products(user_id: int,db: Session = Depends(get_db)):
    return db.query(Product).filter(Product.user_id == user_id).all()

@app.put("/products/{id}", response_model=ProductRead) 
def edit_product(id: int, product_in: ProductUpdate, db: Session = Depends(get_db)):
    product = update_product(db, id, product_in)

    if product is None:
        raise HTTPException(status_code=404, detail=f"Product with ID {id} not found")

    return product
@app.delete("/products/{id}") 
def remove_product(id: int, db: Session = Depends(get_db)):
    result = delete_product(db, id)

    if result is None:
        raise HTTPException(status_code=404, detail=f"Product with ID {id} not found")

    return result

@app.get("/products/{id}/check-price")
async def check_price(id: int, db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.id == id).first()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    price = await scrape_price_async(product.url)

    if price is None:
        raise HTTPException(status_code=400, detail="Cannot extract price from page")

    record_price(db, product, price)

    return {
        "product_id": id,
        "name": product.name,
        "url": product.url,
        "current_price": price
    }


@app.get("/products/{id}/history")
def price_history(id: int, db: Session = Depends(get_db)):
    history = db.query(PriceHistory).filter(PriceHistory.product_id == id).all()
    return [
        {"price": h.price, "checked_at": h.checked_at}
        for h in history
    ]


# schedulert
def scheduled_price_check():
    logger.info("Starting scheduled price check...")
    db = SessionLocal()
    try:
        products = db.query(Product).all()

        for product in products:
            try:
                price = scrape_price(product.url)  # sync wrapper

                if price is None:
                    logger.warning(f"No price found for product ID {product.id}")
                    continue

                record_price(db, product, price)
                logger.info(f"Saved price {price} for product ID {product.id}")

            except Exception:
                db.rollback()
                logger.exception(f"Error while processing product {product.id}")

    except Exception as e:
        logger.error(f"Error during main scheduler loop: {e}")

    finally:
        db.close()
        logger.info("Scheduled price check finished.")


@app.on_event("startup")
def start_scheduler():
    logger.info("Starting APScheduler...")
    scheduler.add_job(
        scheduled_price_check,
        "interval",
        minutes=60,
        id="price_checker",
        replace_existing=True
    )
    scheduler.start()
    logger.info("APScheduler started.")


@app.on_event("shutdown")
def shutdown_scheduler():
    logger.info("Shutting down APScheduler...")
    scheduler.shutdown()
    logger.info("APScheduler shut down.")


@app.get("/run-scheduler-once")
def run_scheduler_once():
    scheduled_price_check()
    return {"status": "manual scheduler run complete"}


@app.get("/products/{id}/alerts")
def product_alerts(id: int, db: Session = Depends(get_db)):
    alerts = db.query(PriceAlert).filter(PriceAlert.product_id == id).all()
    return [
        {
            "id": a.id,
            "price": a.price,
            "created_at": a.created_at
        }
        for a in alerts
    ]

