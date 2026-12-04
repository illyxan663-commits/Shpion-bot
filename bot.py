import asyncio
import os
import secrets
import string
from datetime import datetime

import aiohttp
import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
BASE_URL = os.getenv("BASE_URL", "").strip().rstrip("/")


bot = Bot(token=BOT_TOKEN)
dp = Dispatcher()

DB_PATH = "links.db"

# ====================== БАЗА ДАННЫХ ======================

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS links (
                code TEXT PRIMARY KEY,
                original_url TEXT NOT NULL,
                created_at TEXT NOT NULL,
                clicks INTEGER DEFAULT 0
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS clicks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT,
                ip TEXT,
                user_agent TEXT,
                referer TEXT,
                country TEXT,
                city TEXT,
                clicked_at TEXT
            )
        """)
        await db.commit()

async def create_short_link(original_url: str) -> str:
    code = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO links (code, original_url, created_at) VALUES (?, ?, ?)",
            (code, original_url, datetime.utcnow().isoformat())
        )
        await db.commit()
    return f"{BASE_URL}/s/{code}"

async def get_original_url(code: str) -> str | None:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT original_url FROM links WHERE code = ?", (code,)) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else None

async def log_click(code: str, ip: str, user_agent: str, referer: str, country: str = "", city: str = ""):
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO clicks (code, ip, user_agent, referer, country, city, clicked_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (code, ip, user_agent, referer, country, city, datetime.utcnow().isoformat())
        )
        await db.execute("UPDATE links SET clicks = clicks + 1 WHERE code = ?", (code,))
        await db.commit()



@dp.message(Command("start"))
async def cmd_start(message: Message):
    if message.from_user.id != ADMIN_ID:
        await message.answer("Этот бот только для владельца.")
        return
    await message.answer(
        "Пришли мне любую ссылку — я сделаю короткую.\n"
        "Когда кто-то перейдёт по ней, я пришлю тебе информацию."
    )

@dp.message(F.text)
async def handle_link(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    text = message.text.strip()
    if not (text.startswith("http://") or text.startswith("https://")):
        await message.answer("Пришли нормальную ссылку, начинающуюся с http:// или https://")
        return

    short = await create_short_link(text)
    await message.answer(
        f"✅ Короткая ссылка создана:\n\n"
        f"<code>{short}</code>\n\n"
        f"Оригинал: {text}",
        parse_mode="HTML"
    )


async def handle_redirect(request: web.Request):
    from datetime import timezone, timedelta

    code = request.match_info.get("code")
    original = await get_original_url(code)

    if not original:
        return web.Response(text="Ссылка не найдена", status=404)

    ip = (
        request.headers.get("CF-Connecting-IP")
        or request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        or request.headers.get("X-Real-IP")
        or request.remote
    )
    ip_version = "IPv6" if ":" in ip else "IPv4"
    user_agent = request.headers.get("User-Agent", "unknown")
    referer = request.headers.get("Referer", "прямой переход")
    ua = user_agent.lower()
    if "telegrambot" in ua or "twitterbot" in ua:
        raise web.HTTPFound(original)


   
    if "iphone" in ua:
        os_name = "iPhone (iOS)"
    elif "ipad" in ua:
        os_name = "iPad (iPadOS)"
    elif "android" in ua:
        os_name = "Android"
    elif "windows" in ua:
        os_name = "Windows (ПК)"
    elif "mac os" in ua:
        os_name = "Mac (macOS)"
    else:
        os_name = "Другое устройство"

    if "edg" in ua:
        browser = "Edge"
    elif "opr" in ua or "opera" in ua:
        browser = "Opera"
    elif "firefox" in ua or "fxios" in ua:
        browser = "Firefox"
    elif "chrome" in ua or "crios" in ua:
        browser = "Chrome"
    elif "safari" in ua:
        browser = "Safari"
    else:
        browser = "Другой браузер"

    device_info = f"{os_name} • {browser}"

    # Определение языка системы из заголовка браузера
    raw_lang = request.headers.get("Accept-Language", "")
    lang_code = raw_lang.split(",")[0].strip() if raw_lang else "-"

    # Геолокация, провайдер и тип сети (4G / Wi-Fi / VPN)
        country = city = isp = ""
    net_type = "Неизвестно"
    try:
        api_url = "https://ipwho.is" + ip
        async with request.app["session"].get(api_url, timeout=5) as resp:
            data = await resp.json()
            if data.get("success"):
                country = data.get("country", "")
                city = data.get("city", "")
                conn = data.get("connection", {})
                isp = conn.get("isp") or conn.get("org") or ""
                sec = data.get("security", {})
                if sec.get("vpn") or sec.get("proxy") or sec.get("tor"):
                    net_type = "VPN / Прокси"
                elif "kyivstar" in isp.lower() or "vodafone" in isp.lower() or "lifecell" in isp.lower():
                    net_type = "Мобильный интернет (4G)"
                else:
                    net_type = "Wi-Fi / Проводной"
    except Exception as e:
        print("GeoIP error:", e)


    await log_click(code, ip, user_agent, referer, country, city)

  
    kyiv_time = datetime.now(timezone(timedelta(hours=2))).strftime("%d.%m.%Y %H:%M:%S")

    
    info = (
        f"🔔 <b>Переход по ссылке · {code}</b>\n\n"
        f"<blockquote>"
        f"🌐 <b>IP:</b> <code>{ip}</code>\n"
        f"📍 <b>Локация:</b> {city or '-'}, {country or '-'}\n"
        f"🏢 <b>Провайдер:</b> {isp or '-'}\n"
        f"📡 <b>Сеть:</b> {net_type}\n"
        f"📱 <b>Устройство:</b> {device_info}\n"
        f"🗣 <b>Язык:</b> {lang_code}\n"
        f"🔗 <b>Источник:</b> {referer}\n"
        f"🕒 <b>Время (Киев):</b> {kyiv_time}"
        f"</blockquote>"
    )

    try:
        await bot.send_message(ADMIN_ID, info, parse_mode="HTML")
    except Exception as e:
        print("Не удалось отправить уведомление:", e)

    raise web.HTTPFound(original)




async def on_startup(app: web.Application):
    app["session"] = aiohttp.ClientSession()

async def on_cleanup(app: web.Application):
    await app["session"].close()



async def main():
    await init_db()

    # Веб-сервер
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text="OK"))
    app.router.add_get("/s/{code}", handle_redirect)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()

    print(f"Веб-сервер запущен на порту {port}")
    print(f"Короткие ссылки будут вида: {BASE_URL}/s/xxxxxx")

    # Запуск бота
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())

 
