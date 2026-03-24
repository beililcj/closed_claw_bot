from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes
from telegram.request import HTTPXRequest
import os
import socket
from urllib.parse import urlparse

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
if not TOKEN:
    raise RuntimeError("请先设置环境变量 TELEGRAM_BOT_TOKEN")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Hello! 我是机器人")


def normalize_proxy(raw: str):
    value = raw.strip().strip('"').strip("'")
    if not value:
        return None
    if value.startswith("socks://"):
        return "socks5://" + value[len("socks://") :]
    if "://" in value:
        return value
    return f"socks5://{value}"


def pick_proxy_url():
    env_keys = [
        "TG_PROXY",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "https_proxy",
        "http_proxy",
        "ALL_PROXY",
        "all_proxy",
    ]

    for key in env_keys:
        raw = os.getenv(key)
        if not raw:
            continue
        proxy = normalize_proxy(raw)
        if proxy:
            return proxy, f"env:{key}"

    common_ports = [7897, 7891, 7890, 10808, 1080]
    for port in common_ports:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.6):
                return f"socks5://127.0.0.1:{port}", f"auto:127.0.0.1:{port}"
        except OSError:
            continue

    return None, None


def check_proxy(url: str):
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    if port is None:
        raise RuntimeError(f"代理地址缺少端口: {url}")
    with socket.create_connection((host, port), timeout=2):
        pass


PROXY_URL, PROXY_SOURCE = pick_proxy_url()
if not PROXY_URL:
    raise RuntimeError(
        "未找到可用代理。请设置 TG_PROXY 或系统代理变量（ALL_PROXY/HTTPS_PROXY/HTTP_PROXY），"
        "例如: TG_PROXY=socks5://127.0.0.1:7897"
    )

check_proxy(PROXY_URL)
request = HTTPXRequest(proxy=PROXY_URL, httpx_kwargs={"trust_env": False})
get_updates_request = HTTPXRequest(proxy=PROXY_URL, httpx_kwargs={"trust_env": False})
app = (
    ApplicationBuilder()
    .token(TOKEN)
    .request(request)
    .get_updates_request(get_updates_request)
    .build()
)
app.add_handler(CommandHandler("start", start))

print(f"Bot is starting with proxy: {PROXY_URL} ({PROXY_SOURCE})")

app.run_polling()
