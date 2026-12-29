# תחזית מזג אוויר MCP – תוצרת הארץ 🦚

MCP Server שנותן למודל שפה (LLM) את תחזית מזג האוויר בישראל.
הוא לא פונה ל-API של מזג אוויר. הוא פותח דפדפן אמיתי בעזרת **Playwright**, נכנס לאתר
[weather2day.co.il](https://www.weather2day.co.il/forecast), מחפש את העיר כמו שאדם היה מחפש, וקורא את דף התחזית.

## מטרת הפרויקט

- לבנות **MCP Server** עצמאי בעזרת ה-SDK הרשמי של MCP לפייתון (`FastMCP`).
- להשתמש ב-**Playwright** כדי לתת ל-LLM שליטה בדפדפן בלי מגע יד אדם.
- להחזיר את תוכן הדף ל-LLM כדי שיוכל לענות בעצמו בצ'אט (RAG פשוט).

## איך זה עובד

```
שאלת המשתמש ──► host.py (צ'אט + LLM) ──► client.py (MCP Client)
                                                   │ stdio
                         ┌─────────────────────────┴───────────────┐
                         ▼                                         ▼
                 weather_USA.py                           weather_Israel.py
               (NWS REST API)                        (Playwright ► weather2day)
```

1. המשתמש כותב שאלה בטרמינל.
2. `host.py` שולח ל-LLM את השאלה יחד עם רשימת הכלים (Tools) מכל שרתי ה-MCP.
3. ה-LLM מחליט בעצמו אילו כלים להפעיל ובאיזה סדר.
4. `host.py` מפעיל את הכלים דרך `client.py` ומחזיר ל-LLM את התוצאות.
5. כשה-LLM מקבל מספיק מידע, הוא כותב תשובה סופית.

### הכלים של `weather_Israel.py`

| # | כלי | מה הוא עושה |
|---|------|--------------|
| 1 | `open_weather_forecast_israel` | פותח את Chromium ונכנס לדף התחזית |
| 2 | `enter_weather_forecast_city_israel(city)` | מקליד את שם העיר בשדה החיפוש ומחזיר את ההצעות שנפתחו |
| 3 | `select_weather_forecast_city_israel` | לוחץ על ההצעה הראשונה ופותח את דף התחזית של העיר |
| 4 | `get_weather_forecast_content_israel` | מחלץ ומנקה את טקסט הדף: מזג האוויר כרגע, שאר היום לפי שעות, וסיכום יומי לכ-12 ימים |

הדפדפן נשאר פתוח בין הקריאות, כי כל כלי מבצע רק צעד אחד בתהליך.

כלי 4 לא שולח ל-LLM את כל ה-HTML. הוא מפענח את הטבלאות השעתיות (שמוסתרות בתוך אלמנטים מסוג `<details>`)
ומסכם כל יום בשורה אחת: טמפרטורה מינימלית ומקסימלית, כמות גשם, לחות ורוח. כך ה-LLM מקבל מידע קצר וממוקד.

### שלבי המטלה

- **שלב א' – Tools עם Playwright:** כלים 1–3. כל אחד מוגדר כ-MCP Tool עם ה-decorator `@mcp.tool()`,
  והשרת נוסף לרשימת ה-MCPs ב-`host.py`. בסוף השלב דף התחזית של העיר פתוח בדפדפן.
- **שלב ב' – ה-LLM עונה עד הסוף (RAG):** כלי 4 מחלץ את תוכן הדף, מנקה אותו ומעביר אותו ל-LLM,
  שעונה על השאלה ישירות בצ'אט.

### שינויים לעומת התבנית

- **ספק ה-LLM:** במקום Anthropic (בתשלום), `host.py` עובד עם כל ספק בפורמט OpenAI. ברירת המחדל היא Gemini, שהוא חינמי.
- **System Prompt:** מנחה את המודל להפעיל את הכלים לפי הסדר, ואם מקום לא נמצא באתר, לנסות את היישוב הקרוב ולציין זאת בתשובה.
- **תצוגה:** התשובה מוצגת בטרמינל בעיצוב (הספרייה `rich`), וכל קריאה לכלי מופיעה בזמן אמת.

## מבנה הפרויקט

```
├── README.md
├── pyproject.toml     # התלויות (uv)
├── .env.example       # תבנית לקובץ .env עם מפתח ה-API
├── client.py          # MCP Client גנרי (מפעיל סקריפט של שרת דרך stdio)
├── host.py            # צ'אט בטרמינל: LLM + כל שרתי ה-MCP
├── weather_USA.py     # MCP Server לארה"ב (NWS API)
└── weather_Israel.py  # MCP Server לישראל (Playwright)
```

## איך מריצים

צריך Python 3.13 ו-[uv](https://docs.astral.sh/uv/).

```bash
uv sync                              # התקנת התלויות
uv run playwright install chromium   # הורדת הדפדפן ל-Playwright
cp .env.example .env                 # ב-cmd של Windows: copy .env.example .env
uv run host.py
```

לפני ההרצה מכניסים לקובץ `.env` מפתח API בשדה `LLM_API_KEY`.
כותבים שאלה בצ'אט, או `quit` כדי לצאת. חלון כרום ייפתח, ואפשר לראות אותו מחפש את העיר.

### ספק ה-LLM

`host.py` משתמש בספרייה `openai`, ולכן הוא עובד עם כל ספק שתומך בפורמט של OpenAI.
את הספק בוחרים בקובץ `.env` (`LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`).
ברירת המחדל היא **Google Gemini** (`gemini-3.5-flash-lite`), שיש לו מסלול חינמי שתומך בהפעלת כלים.
מפתח מקבלים כאן: [aistudio.google.com/apikey](https://aistudio.google.com/apikey).

### עבודה מאחורי נטפרי (או כל Proxy שבודק SSL)

נטפרי מחליף את תעודות ה-SSL של האתרים, ולכן היה צריך:

- **בהורדת הדפדפן:** לבטל את בדיקת התעודות רק לפקודה הזו. ב-PowerShell:
  ```powershell
  $env:NODE_TLS_REJECT_UNAUTHORIZED = "0"; uv run playwright install chromium
  ```
- **בדפדפן:** הוא נפתח עם `ignore_https_errors=True`.
- **בבקשות לרשת:** ה-LLM ושרת ארה"ב משתמשים ב-`httpx` עם `verify=False`.
- **בבחירת הספק:** נטפרי חוסם את כתובת הצ'אט של Groq, ולכן בחרנו ב-Gemini.

## דוגמאות לשאלות

- `מה מזג האוויר עכשיו בירושלים?`
- `האם ירד גשם מחר בחיפה?`
- `כמה מעלות יהיו בבני ברק ביום שישי?`
- `איפה יהיה חם יותר היום, באילת או בצפת?` (ה-Agent מפעיל את התהליך פעמיים ומשווה)
- `מה מזג האוויר בבת עין?` (המקום לא קיים באתר, וה-Agent עובר ליישוב קרוב ומציין זאת)
- `What will the weather be like in Tel Aviv this weekend?` (שאלה באנגלית, החיפוש באתר נעשה בעברית)
- `What is the forecast for New York?` (משתמש בשרת של ארה"ב)

### דוגמת הרצה

```
Query: האם ירד גשם מחר בחיפה?
  🔧 weather_Israel__open_weather_forecast_israel {}
  🔧 weather_Israel__enter_weather_forecast_city_israel {'city': 'חיפה'}
  🔧 weather_Israel__select_weather_forecast_city_israel {}
  🔧 weather_Israel__get_weather_forecast_content_israel {}
┌──────────────────────── Answer ────────────────────────┐
│ על פי התחזית לחיפה (חוף הסטודנטים), כן, צפוי לרדת גשם  │
│ מחר (יום רביעי, 30/12) - כמות משקעים של כ-9.7 מ"מ.      │
└────────────────────────────────────────────────────────┘
```

## מגבלות ידועות

- כלי 3 בוחר את **הפריט הראשון** ברשימה, כמו שמוגדר במטלה. לכן לפעמים נבחרת תחנה בתוך העיר
  (למשל "חוף הסטודנטים, חיפה" במקום "חיפה").
- הכלים תלויים במבנה האתר (ה-selectors `#city_search_forecast` ו-`#city_search_forecastautocomplete-list`).
  אם האתר ישתנה, צריך לעדכן אותם.
