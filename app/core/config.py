from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# .env w katalogu glownym repo - niezaleznie od tego, z jakiego katalogu uruchomiono aplikacje
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    # zmienne srodowiskowe maja pierwszenstwo przed .env (tak testy podaja swoja baze)
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    database_url: str

    openai_api_key: str | None = None

    smtp_server: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    # bez limitu czasu wysylka czekalaby w nieskonczonosc, gdy serwer pocztowy nie odpowiada
    smtp_timeout_seconds: float = 10.0

    price_check_interval_minutes: int = 60

    # przegladarka (ostatni fallback scrapera); SELENIUM_HEADLESS=false pokazuje okno - przydatne przy debugowaniu
    selenium_headless: bool = True
    selenium_timeout_seconds: float = 20.0
    chrome_binary_path: str | None = None
    chromedriver_path: str | None = None

    # Adresy, z ktorych frontend moze wolac API (CORS), oddzielone przecinkami.
    # Domyslnie Live Server z VS Code; inny port/serwer -> ustaw CORS_ORIGINS w .env.
    cors_origins: str = "http://localhost:5500,http://127.0.0.1:5500"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
