from fastapi import APIRouter, Depends

from app.api.deps import get_auth_service, get_bearer_token
from app.schemas import ResendCode, UserCreate, UserLogin, VerifyCode
from app.services.auth import AuthService

router = APIRouter(tags=["auth"])

RESEND_MESSAGE = "Jeśli konto istnieje i nie jest zweryfikowane, wysłaliśmy nowy kod."


@router.post("/register")
def register(data: UserCreate, auth: AuthService = Depends(get_auth_service)):
    result = auth.register(data.email, data.password)
    if result.email_sent:
        message = "Rejestracja udana, sprawdź email i wpisz kod weryfikacyjny."
    else:
        message = "Konto utworzone, ale nie udało się wysłać maila z kodem. Użyj opcji 'Wyślij kod ponownie'."
    return {"message": message, "email_sent": result.email_sent}


@router.post("/resend-code")
def resend_code(data: ResendCode, auth: AuthService = Depends(get_auth_service)):
    # ta sama odpowiedz dla nieznanego maila i zweryfikowanego konta - nie zdradzamy, ktore konta istnieja
    auth.resend_code(data.email)
    return {"message": RESEND_MESSAGE}


@router.post("/verify")
def verify(data: VerifyCode, auth: AuthService = Depends(get_auth_service)):
    auth.verify(data.email, data.code, data.password)
    return {"message": "Konto zweryfikowane! Możesz się teraz zalogować."}


@router.post("/login")
def login(data: UserLogin, auth: AuthService = Depends(get_auth_service)):
    result = auth.login(data.email, data.password)
    return {
        "access_token": result.access_token,
        "token_type": "bearer",
        "user_id": result.user.id,
        "email": result.user.email,
    }


@router.post("/logout")
def logout(token: str | None = Depends(get_bearer_token), auth: AuthService = Depends(get_auth_service)):
    auth.logout(token)
    return {"message": "Wylogowano."}
