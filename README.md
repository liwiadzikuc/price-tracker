# Price Tracker – system monitorowania cen

## Opis projektu
Price Tracker to aplikacja webowa do śledzenia cen produktów z wybranych stron internetowych.  
Użytkownik może dodać produkt, ustawić cenę docelową i sprawdzać, jak cena zmienia się w czasie.  
System zapisuje historię cen w bazie danych oraz wysyła powiadomienia e-mail, gdy cena spadnie poniżej ustalonego progu.

Projekt składa się z backendu w Pythonie oraz prostego frontendu w HTML, CSS i JavaScript.

---

## Architektura i technologie

| Komponent | Technologia | Funkcja |
| :--- | :--- | :--- |
| **Backend** | **Python (FastAPI)** | REST API obsługujące użytkowników, produkty oraz historię cen (CRUD). |
| **Baza danych** | **PostgreSQL + SQLAlchemy + Alembic** | Relacyjny model danych (User → Product), przechowywanie cen i alertów, migracje schematu. |
| **Scraping cen** | **HTTPX / Regex / Selenium** | Pobieranie aktualnych cen produktów, także ze stron dynamicznych. |
| **Logika aplikacji** | **APScheduler** | Okresowe sprawdzanie cen produktów w tle. |
| **Powiadomienia** | **SMTP (e-mail)** | Wysyłanie e-maili, gdy cena osiągnie ustawiony próg. |
| **Bezpieczeństwo** | **bcrypt** | Hashowanie haseł użytkowników przed zapisem w bazie. |
| **Frontend** | **HTML / CSS / JavaScript** | Prosty interfejs użytkownika komunikujący się z API przez Fetch API. |



---

## Struktura kodu

```
app/
  main.py          składa aplikację: routery, CORS, scheduler (bez logiki)
  api/             endpointy HTTP + deps.py (dependency injection) + errors.py (błędy -> kody HTTP)
  services/        logika biznesowa (rejestracja, weryfikacja, produkty, sprawdzanie cen)
  repositories/    jedyne miejsce z zapytaniami do bazy
  integrations/    świat zewnętrzny za interfejsami: mailer (SMTP), scraper (HTTP/AI/Selenium)
  jobs/            scheduler sprawdzający ceny w tle
  core/            konfiguracja (.env), baza, hasła, zegar
  models.py        tabele (SQLAlchemy)
  schemas.py       dane wejścia/wyjścia API (Pydantic)
```

Zależności idą w jedną stronę: `api → services → repositories → models`. Serwisy dostają repozytoria, mailera i scraper przez konstruktor, a `api/deps.py` składa je przez `Depends`. W testach podmienia się je przez `app.dependency_overrides`. Podział pilnuje `tests/test_architecture.py`.

---

## Uruchomienie w Dockerze (cała aplikacja)

Wymagania: Docker Desktop.

```bash
cp .env.example .env
docker compose up -d --build
```

Strona: http://localhost:8080, dokumentacja API: http://localhost:8080/api/docs.

| Kontener | Co robi |
| :--- | :--- |
| `web` | nginx: serwuje frontend i przekazuje `/api/...` do backendu (jeden adres, bez CORS) |
| `api` | FastAPI + scheduler + scraper z Chromium (Selenium headless); przy starcie sam robi `alembic upgrade head` |
| `db` | PostgreSQL 18, dane w wolumenie `db_data_pg18` |

Backend nie ma opublikowanego portu — dostaje się do niego tylko nginx. Po zmianach w kodzie: `docker compose up -d --build`.

---

## Uruchomienie lokalne (development)

Wymagania: Python 3.11, Docker Desktop (tylko baza).

```bash
cp .env.example .env
docker compose up -d db
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
alembic upgrade head             
uvicorn app.main:app --reload
```

Frontend (w drugim terminalu) — musi działać pod adresem z `CORS_ORIGINS` w `.env` (domyślnie port 5500):

```bash
python -m http.server 5500 -d frontend
```

i otwórz http://localhost:5500. Zamiast tego możesz użyć rozszerzenia Live Server w VS Code (też port 5500). Otwarcie `index.html` prosto z dysku (`file://`) nie zadziała — API odpowiada tylko adresom z listy.

---

## Baza danych i migracje (Alembic)

Schematem bazy zarządza Alembic (`migrations/`). Aplikacja **nie tworzy tabel sama** — przed pierwszym uruchomieniem i po każdym pullu z nową migracją:

```bash
alembic upgrade head
```

Adres bazy jest brany z `DATABASE_URL` w pliku `.env`.

**Baza utworzona przed wprowadzeniem Alembica** (tabele już istnieją): oznacz stan początkowy jako wykonany, potem zastosuj resztę migracji:

```bash
alembic stamp 0001
alembic upgrade head
```

**Zmiana modelu** (`app/models.py`) zawsze wymaga migracji:

```bash
alembic revision --autogenerate -m "opis zmiany"
# przejrzyj wygenerowany plik w migrations/versions/, potem:
alembic upgrade head
```

Test `tests/test_migrations.py::test_migrations_match_models` pada, jeśli model i migracje się rozjadą — także na CI.

Podgląd SQL bez łączenia z bazą: `alembic upgrade head --sql`.

---

## Testy

```bash
pip install -r requirements-dev.txt
pytest
ruff check .
```

Testy używają SQLite w pamięci i mocków (mail, scraper, OpenAI) — nie potrzebują Postgresa ani sieci.
