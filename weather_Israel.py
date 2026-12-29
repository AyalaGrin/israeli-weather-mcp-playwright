import re

from mcp.server.fastmcp import FastMCP
from playwright.async_api import TimeoutError as PlaywrightTimeout
from playwright.async_api import async_playwright


mcp = FastMCP("weather-Israel", log_level="WARNING")

FORECAST_URL = "https://www.weather2day.co.il/forecast"
SEARCH_INPUT = "#city_search_forecast"
AUTOCOMPLETE_ITEMS = "#city_search_forecastautocomplete-list > div"

# Browser state is kept between tool calls, because each tool performs
# only one step of the flow (open -> enter city -> select -> read).
_playwright = None
_browser = None
_page = None


async def _get_page():
    """Return the open page, or raise if the browser was not opened yet."""
    if _page is None or _page.is_closed():
        raise RuntimeError(
            "The browser is not open. Call open_weather_forecast_israel first."
        )
    return _page


@mcp.tool()
async def open_weather_forecast_israel() -> str:
    """Step 1 of getting a weather forecast for a city in Israel.
    Opens a browser and navigates to the Israeli weather forecast site (weather2day).
    After this, call enter_weather_forecast_city_israel with the city name.
    """
    global _playwright, _browser, _page

    try:
        if _browser is None or not _browser.is_connected():
            _playwright = await async_playwright().start()
            # headless=False so we can watch the browser work
            _browser = await _playwright.chromium.launch(headless=False)

        if _page is None or _page.is_closed():
            # Netfree replaces SSL certificates, so ignore HTTPS errors
            context = await _browser.new_context(ignore_https_errors=True)
            _page = await context.new_page()

        await _page.goto(FORECAST_URL, wait_until="domcontentloaded", timeout=60000)
        await _page.locator(SEARCH_INPUT).wait_for(state="visible", timeout=15000)
        return f"Opened the forecast site: {FORECAST_URL}"
    except PlaywrightTimeout:
        return "Timed out while loading the forecast site."
    except Exception as e:
        return f"Failed to open the forecast site: {e}"


@mcp.tool()
async def enter_weather_forecast_city_israel(city: str) -> str:
    """Step 2 of getting a weather forecast for a city in Israel.
    Types the city name into the site's search box, which opens a list of matching places.
    Must be called after open_weather_forecast_israel.

    Args:
        city: City name in Hebrew (e.g. ירושלים, תל אביב, חיפה, בני ברק)
    """
    try:
        page = await _get_page()
        search = page.locator(SEARCH_INPUT)
        await search.click()
        await search.fill("")
        # Type letter by letter so the site's autocomplete reacts like for a human
        await search.press_sequentially(city, delay=100)

        items = page.locator(AUTOCOMPLETE_ITEMS)
        await items.first.wait_for(state="visible", timeout=10000)
        options = await items.all_inner_texts()
        return f"Typed '{city}'. Matching places: {', '.join(options)}"
    except PlaywrightTimeout:
        return (
            f"No places matching '{city}' were found on the site. "
            "Try another spelling, or the nearest larger town or settlement to it."
        )
    except Exception as e:
        return f"Failed to enter the city: {e}"


@mcp.tool()
async def select_weather_forecast_city_israel() -> str:
    """Step 3 of getting a weather forecast for a city in Israel.
    Selects the first place in the search results list and opens its forecast page.
    Must be called after enter_weather_forecast_city_israel.
    After this, call get_weather_forecast_content_israel to read the forecast.
    """
    try:
        page = await _get_page()
        first_item = page.locator(AUTOCOMPLETE_ITEMS).first
        await first_item.wait_for(state="visible", timeout=10000)
        name = (await first_item.inner_text()).strip()

        async with page.expect_navigation(wait_until="domcontentloaded", timeout=60000):
            await first_item.click()

        return f"Selected '{name}'. Forecast page is open: {page.url}"
    except PlaywrightTimeout:
        return "The results list is empty or the forecast page did not load."
    except Exception as e:
        return f"Failed to select the city: {e}"


# --- Stage 2: extract the page content for the LLM (the "RAG" part) ---

HOUR_ROW = re.compile(
    r'(\d{2}:\d{2})\s+(-?\d+)°\s+([\d.]+)\s*מ"מ\s+(\d+)%\s+(\d+)\s*קמ"ש\s+(\d+)\s*קמ"ש'
)


def _summarize_day(text: str) -> str | None:
    """Turn one day's hourly table into a short summary line."""
    text = re.sub(r"\s+", " ", text).strip()
    title = re.match(r"תחזית שעתית ליום (\S+ \d{2}/\d{2})", text)
    rows = HOUR_ROW.findall(text)
    if not title or not rows:
        return None

    temps = [int(r[1]) for r in rows]
    rain = sum(float(r[2]) for r in rows)
    humidity = [int(r[3]) for r in rows]
    wind = [int(r[4]) for r in rows]
    gusts = [int(r[5]) for r in rows]
    return (
        f"{title.group(1)}: {min(temps)}°-{max(temps)}°, "
        f'rain {rain:.1f} mm, humidity {min(humidity)}%-{max(humidity)}%, '
        f"wind up to {max(wind)} km/h (gusts {max(gusts)} km/h)"
    )


def _clean_current(text: str) -> str:
    """Keep only the 'current weather' part of the page text."""
    start = text.find("מזג אוויר ")
    end = text.find("Chart")
    if start != -1 and end > start:
        text = text[start:end]
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)


@mcp.tool()
async def get_weather_forecast_content_israel() -> str:
    """Step 4 of getting a weather forecast for a city in Israel.
    Reads the forecast page that is currently open and returns a clean text summary:
    current conditions, warnings and a daily forecast for the coming days.
    Must be called after select_weather_forecast_city_israel.
    Use the returned data to answer the user's question.
    """
    try:
        page = await _get_page()
        if "/forecast" in page.url:
            return "No city forecast page is open. Select a city first."

        await page.wait_for_load_state("domcontentloaded")
        body_text = await page.locator("body").inner_text()
        current = _clean_current(body_text)

        # Hourly tables are inside <details> elements (also the collapsed ones)
        details = await page.locator("details").all_text_contents()
        days = [s for s in (_summarize_day(d) for d in details) if s]

        # Full hourly data for today only, to keep the context small
        today_hours = []
        for d in details:
            rows = HOUR_ROW.findall(re.sub(r"\s+", " ", d))
            if rows:
                today_hours = [
                    f'{t} {temp}° rain {r}mm humidity {h}% wind {w} km/h'
                    for t, temp, r, h, w, _ in rows
                ]
                break

        return (
            f"Source: {page.url}\n\n"
            f"=== Current weather ===\n{current}\n\n"
            f"=== Rest of today (hourly) ===\n" + "\n".join(today_hours) + "\n\n"
            f"=== Daily forecast ===\n" + "\n".join(days)
        )
    except Exception as e:
        return f"Failed to read the forecast page: {e}"


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
