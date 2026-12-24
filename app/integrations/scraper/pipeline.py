import asyncio
import httpx
from openai import OpenAI
import random
from app.integrations.scraper.browser import scrape_price_selenium
from app.integrations.scraper.parsing import PRICE_KEYWORDS, extract_price, parse_price

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
]
async def scrape_raw_html(url: str) -> str | None:
    headers = {
        "User-Agent": random.choice(USER_AGENTS) 
    }
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(url, follow_redirects=True,headers=headers)
            if response.status_code == 200:
                return response.text
            return None
    except Exception as e:
        print("HTTPX ERROR:", e)
        return None

def extract_price_fragments(html: str) -> str:
    if not html:
        return ""
    html_lower = html.lower()
    lines = html_lower.splitlines()
    matched = []
    for line in lines:
        if any(keyword in line for keyword in PRICE_KEYWORDS):
            matched.append(line.strip())
    fragment = "\n".join(matched)
    #fragment = "\n".join([line for line in html.splitlines() if "price" in line.lower()])
    return fragment[:5000]


def scrape_price_ai(fragment: str, api_key: str | None = None) -> float | None:
    if not fragment:
        return None

    try:
        client = OpenAI(api_key=api_key)


        prompt = (
            "Extract the price from the following HTML snippet. "
            "Return only the number (no currency):\n\n"
            f"{fragment}"
        )

        response = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            max_tokens=15
        )

        return parse_price(response.choices[0].message.content)

    except Exception as e:
        print("AI SCRAPER ERROR:", e)
        return None

async def scrape_price_async(url: str, api_key: str | None = None) -> float | None:
    print("\n--- AI/HEURISTIC SCRAPER START ---")
    html = await scrape_raw_html(url)
    price_regex = extract_price(html)  # dane strukturalne, potem heurystyka regex
    print("HEURISTIC REGEX RESULT:", price_regex)
    if price_regex is not None:
        print("--- HEURISTIC REGEX SUCCESS ---")
        return price_regex
    print("--- HEURISTIC SCRAPER FAILED, switching to AI ---")
    if html:
        fragment = extract_price_fragments(html)
        price_ai = scrape_price_ai(fragment, api_key)

        print("AI SCRAPER RESULT:", price_ai)

        if price_ai is not None:
            print("--- AI SCRAPER SUCCESS ---")
            return price_ai

    print("--- AI SCRAPER FAILED, switching to SELENIUM ---")

    # 3 selenium
    price_browser = scrape_price_selenium(url)
    print("SELENIUM RESULT:", price_browser)
    return price_browser

def scrape_price(url: str) -> float | None:
    return asyncio.run(scrape_price_async(url))

