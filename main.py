from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import MessageHandler, filters
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes
)
import requests
import sqlite3
import random
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import asyncio
from telegram.error import Forbidden


# ============================================================
# CONFIG
# ============================================================

TOKEN = os.getenv("TOKEN")
CMC_API_KEY = os.getenv("CMC_API_KEY")
ADMIN_ID = int(os.getenv("ADMIN_ID"))

ODD_ID_PRICE_EUR = 9.99
EVEN_ID_PRICE_EUR = 14.99


def get_final_user_price(user_id, context):

    price = get_user_price(user_id)

    discount = context.user_data.get(
        "discount_percent", 0
    )

    return price * (1 - discount / 100)


def get_user_price(user_id: int) -> float:
    """Return the membership price based on the Telegram user's ID."""
    return ODD_ID_PRICE_EUR if user_id % 2 else EVEN_ID_PRICE_EUR

random_names = [
    "Gabija 🔞", "Emilija 🔞", "Austėja 🔞", "Ugnė 🔞", "Ieva 🔞",
    "Viktorija 🔞", "Greta 🔞", "Karolina 🔞", "Monika 🔞", "Eglė 🔞",
    "Rugilė 🔞", "Kamilė 🔞", "Gabrielė 🔞", "Paulina 🔞", "Justė 🔞",
    "Gintarė 🔞", "Miglė 🔞", "Aistė 🔞", "Agnė 🔞", "Laura 🔞",
    "Simona 🔞", "Erika 🔞", "Kristina 🔞", "Rūta 🔞", "Indrė 🔞",
    "Akvilė 🔞", "Augustė 🔞", "Kotryna 🔞", "Patricija 🔞", "Liepa 🔞",
    "Luknė 🔞", "Amelija 🔞", "Elzė 🔞", "Smiltė 🔞", "Saulė 🔞",
    "Viltė 🔞", "Milėja 🔞", "Adrija 🔞", "Danielė 🔞", "Ema 🔞",
    "Meda 🔞", "Neringa 🔞", "Vaida 🔞", "Inga 🔞", "Dovilė 🔞",
    "Jurgita 🔞", "Renata 🔞", "Sandra 🔞", "Rasa 🔞", "Lina 🔞",
    "Giedrė 🔞", "Daiva 🔞", "Edita 🔞", "Aurelija 🔞", "Vilma 🔞",
    "Raminta 🔞", "Deimantė 🔞", "Dominyka 🔞", "Julija 🔞", "Marija 🔞",
    "Sofija 🔞", "Adelė 🔞", "Barbora 🔞", "Elena 🔞", "Olivija 🔞",
    "Tėja 🔞", "Vakarė 🔞", "Jorė 🔞", "Rusnė 🔞", "Urtė 🔞",
    "Ariana 🔞", "Beatričė 🔞", "Diana 🔞", "Elžbieta 🔞", "Fausta 🔞",
    "Gerda 🔞", "Ignė 🔞", "Jolanta 🔞", "Kornelija 🔞", "Liveta 🔞",
    "Margarita 🔞", "Natalija 🔞", "Odeta 🔞", "Roberta 🔞", "Silvija 🔞",
    "Toma 🔞", "Valerija 🔞", "Evita 🔞"
]

bielkos_videku_id = []

# ============================================================
# DATABASE
# ============================================================

# Railway persistent volume is mounted at /data
# If running locally, use users.db instead.
if os.path.exists("/data"):
    DB_PATH = "/data/users.db"
else:
    DB_PATH = "users.db"


db = sqlite3.connect(DB_PATH, check_same_thread=False)
cursor = db.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS users (
    chat_id INTEGER PRIMARY KEY
)
""")

cursor.execute("""
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL
)
""")

# Store the latest successful EUR price for each cryptocurrency.
# This survives bot restarts because it is saved in the SQLite database.
cursor.execute("""
CREATE TABLE IF NOT EXISTS crypto_prices (
    symbol TEXT PRIMARY KEY,
    price_eur REAL NOT NULL
)
""")


#discount database
cursor.execute("""
CREATE TABLE IF NOT EXISTS discount_codes (
    code TEXT PRIMARY KEY,
    discount_percent INTEGER NOT NULL,
    created_at TEXT NOT NULL
)
""")


db.commit()


# ============================================================
# CRYPTO PRICE
# ============================================================

def get_crypto_amount(symbol, membership_price_eur):

    url = "https://pro-api.coinmarketcap.com/v2/cryptocurrency/quotes/latest"

    headers = {
        "X-CMC_PRO_API_KEY": CMC_API_KEY,
        "Accepts": "application/json"
    }

    params = {
        "symbol": symbol,
        "convert": "EUR"
    }

    response = requests.get(
        url,
        headers=headers,
        params=params,
        timeout=10
    )

    try:
        response.raise_for_status()
        data = response.json()
        price_eur = float(data["data"][symbol][0]["quote"]["EUR"]["price"])

        if price_eur <= 0:
            raise ValueError(f"Invalid EUR price returned for {symbol}: {price_eur}")

        # Cache only successful, valid API prices.
        cursor.execute(
            """
            INSERT INTO crypto_prices (symbol, price_eur)
            VALUES (?, ?)
            ON CONFLICT(symbol) DO UPDATE SET price_eur = excluded.price_eur
            """,
            (symbol, price_eur)
        )
        db.commit()

    except Exception as api_error:
        print(f"CoinMarketCap API error for {symbol}: {api_error}")

        # Fall back to the most recently saved successful price for this coin.
        cursor.execute(
            "SELECT price_eur FROM crypto_prices WHERE symbol = ?",
            (symbol,)
        )
        cached_price = cursor.fetchone()

        if cached_price is None:
            # No successful price has ever been saved for this coin.
            raise RuntimeError(
                f"No cached EUR price is available for {symbol}"
            ) from api_error

        price_eur = cached_price[0]
        print(f"Using cached {symbol} price: €{price_eur}")

    return membership_price_eur / price_eur


# ============================================================
# /START
# ============================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

        # Check if user is new
    chat_id = update.effective_chat.id
    user = update.effective_user
    membership_price = get_user_price(user.id)

    cursor.execute(
        "SELECT chat_id FROM users WHERE chat_id = ?",
        (chat_id,)
    )

    is_new_user = cursor.fetchone() is None

    # Save user
    cursor.execute(
        "INSERT OR IGNORE INTO users (chat_id) VALUES (?)",
        (chat_id,)
    )

    db.commit()

    # Log new users to console
    if is_new_user:
        username = f"@{user.username}" if user.username else "No username"

        print(
            f"🆕 NEW USER | "
            f"Username: {username} | "
            f"Name: {user.full_name} | "
            f"ID: {user.id}",
            flush=True
        )

    # Save user
    cursor.execute(
        "INSERT OR IGNORE INTO users (chat_id) VALUES (?)",
        (update.effective_chat.id,)
    )

    db.commit()

    username = (
        f"@{update.effective_user.username}"
        if update.effective_user.username
        else "User"
    )

    message = f"""👋 Sveikas, {username}!

Šita vieta ne kiekvienam. Čia susirenka vyrai, kuriems patinka atviresnis turinys, drąsesnės temos ir dalykai, apie kuriuos viešai ne visada kalbama.

🎥 Lietuviškas turinys ir privati medžiaga, kurios viešai nepamatysi. 😉
💬 Jokių bereikalingų kalbų – atvira vyrų bendruomenė ir temos, kurios iš tikrųjų domina.
👀 Jei supranti, apie ką čia, turbūt ilgai aiškinti nereikia.

⸻

💳 {username}, pasirink mokėjimo planą (tai ne automatinė prenumerata) ir atsiskaitymo būdą, kad gautum pilną prieigą prie privataus turinio ir diskusijų."""

    keyboard = [
        [
            InlineKeyboardButton(
                f"💳 MĖNESIO NARYSTĖ: {membership_price:.2f}€ CRYPTO",
                callback_data="mokejimas"
            )
        ]
    ]

    await update.message.reply_text(
        message,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


# ============================================================
# HOURLY VIDEO
# ============================================================

async def hourly_video(context: ContextTypes.DEFAULT_TYPE, force=False):

    # Always use Lithuanian time, regardless of server location/timezone
    lithuania_tz = ZoneInfo("Europe/Vilnius")
    now = datetime.now(lithuania_tz)

    print(f"Hourly job triggered. Lithuanian time: {now:%Y-%m-%d %H:%M:%S}")

    # Don't send videos between 00:00 and 08:00 Lithuanian time
    if not force and 0 <= now.hour < 8:
        print("Night time in Lithuania - skipping video.")
        return

    print("Sending hourly video...")

    cursor.execute("SELECT id, file_id FROM videos")
    videos = cursor.fetchall()

    if not videos:
        print("No videos available.")
        return

    # Pick one main video; if it fails for a user, try the other videos.
    first_video = random.choice(videos)
    other_videos = [video for video in videos if video != first_video]
    random.shuffle(other_videos)
    video_attempts = [first_video] + other_videos

    cursor.execute("SELECT chat_id FROM users")
    users = cursor.fetchall()

    for (chat_id,) in users:

        for video_id, file_id in video_attempts:
            try:
                randname = random.choice(random_names)
                if video_id in bielkos_videku_id:
                    randname = "Gerda 🔞"

                caption = f"""{randname}
Pilnas video TIK mūsų grupėje‼️ 😎

<b>TIK VYRAMS 🔑</b> grupėje daugiau kaip <b>64 000 lietuviškų 🔞 failų</b>, ir ji kasdien pildoma nauju turiniu. 📼

<b>TIK VYRAMS 🔑</b> – tai privati ir unikali „Telegram“ bendruomenė, kurioje dalijamės lietuvišku OnlyFans turiniu, Snapchat įrašais, įvairiais archyvais ir daugiau. Taip pat kalbame apie laisvai prieinamas merginas, dalinamės snapchat kontaktais bei aptariame tinder pasimatymų užkulisius.

🎯 Visa medžiaga – tik lietuviška. Jokio užsienietiško turinio.

<b>Nori prisijungti?</b>
Spausk čia 👉 <b>/START</b>"""

                # Try different media types
                send_methods = [
                    ("video", context.bot.send_video),
                    ("photo", context.bot.send_photo),
                    ("document", context.bot.send_document)
                ]

                sent = False

                for media_type, send_method in send_methods:
                    try:
                        await send_method(
                            chat_id=chat_id,
                            **{media_type: file_id},
                            caption=caption,
                            parse_mode="HTML"
                        )

                        print(
                            f"Successfully sent media ID {video_id} "
                            f"to {chat_id} as {media_type}"
                        )

                        sent = True
                        break

                    except Forbidden:
                        raise

                    except Exception as e:
                        print(
                            f"Failed to send ID {video_id} as {media_type}: {e}"
                        )

                # Successfully sent; don't try any more videos for this user.
                if sent:
                    break

            except Forbidden:
                # User blocked the bot / bot cannot contact them anymore
                print(f"User {chat_id} blocked the bot. Removing from database.")

                cursor.execute(
                    "DELETE FROM users WHERE chat_id = ?",
                    (chat_id,)
                )
                db.commit()
                break

            except Exception as e:
                # Try another saved video for this user.
                print(
                    f"Failed to send video {video_id} to {chat_id}: {e}. "
                    "Trying another video..."
                )

        else:
            print(f"All saved videos failed to send to {chat_id}.")


# ============================================================
# /POST
# ============================================================

async def post_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    # Admin only
    if update.effective_user.id != ADMIN_ID:
        return

    await update.message.reply_text(
        "📤 Sending hourly video to all users..."
    )

    # Trigger the existing hourly video function
    await hourly_video(context, force=True)

    await update.message.reply_text(
        "✅ Post completed!"
    )


# ============================================================
# /ADDVIDEO
# ============================================================

async def add_video(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print('add video')
    # Admin only
    if update.effective_user.id != ADMIN_ID:
        print('not admin')
        print(update.effective_user.id)
        return

    # Must reply to a message
    if not update.message.reply_to_message:

        await update.message.reply_text(
            "❌ Reply to a video with /addvideo"
        )

        return

    video = update.message.reply_to_message.video

    if not video:

        await update.message.reply_text(
            "❌ The message you're replying to doesn't contain a video."
        )

        return

    # Save Telegram file_id
    cursor.execute(
        "INSERT INTO videos (file_id) VALUES (?)",
        (video.file_id,)
    )

    db.commit()

    video_id = cursor.lastrowid

    await update.message.reply_text(
        f"✅ Video added!\n\nVideo ID: {video_id}"
    )


# ============================================================
# /VIDEOS
# ============================================================

async def list_videos(update: Update, context: ContextTypes.DEFAULT_TYPE):
    print('LIST')
    if update.effective_user.id != ADMIN_ID:
        return

    cursor.execute(
        "SELECT id FROM videos ORDER BY id"
    )

    videos = cursor.fetchall()

    if not videos:

        await update.message.reply_text(
            "📭 No videos saved."
        )

        return

    message = "🎥 Saved videos:\n\n"

    for (video_id,) in videos:

        message += f"ID: {video_id}\n"

    message += "\nDelete with /deletevideo ID"

    await update.message.reply_text(message)


# ============================================================
# /DELETEVIDEO
# ============================================================

async def delete_video(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:

        await update.message.reply_text(
            "Usage:\n/deletevideo ID"
        )

        return

    try:

        video_id = int(context.args[0])

    except ValueError:

        await update.message.reply_text(
            "❌ Video ID must be a number."
        )

        return

    cursor.execute(
        "DELETE FROM videos WHERE id = ?",
        (video_id,)
    )

    db.commit()

    if cursor.rowcount == 0:

        await update.message.reply_text(
            "❌ Video not found."
        )

    else:

        await update.message.reply_text(
            f"🗑️ Video {video_id} deleted."
        )


# ============================================================
# /USERS
# ============================================================

async def users_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    cursor.execute(
        "SELECT COUNT(*) FROM users"
    )

    count = cursor.fetchone()[0]

    await update.message.reply_text(
        f"👥 Stored users: {count}"
    )


# ============================================================
# /TESTVIDEO
# ============================================================

async def test_video(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    # Specific ID or random video
    if context.args:
        try:
            requested_id = int(context.args[0])
        except ValueError:
            await update.message.reply_text("❌ Video ID must be a number.")
            return

        cursor.execute(
            "SELECT id, file_id FROM videos WHERE id = ?",
            (requested_id,)
        )
        video = cursor.fetchone()

        if not video:
            await update.message.reply_text(
                f"❌ Video ID {requested_id} not found."
            )
            return

        video_id, file_id = video

    else:
        cursor.execute("SELECT id, file_id FROM videos")
        videos = cursor.fetchall()

        if not videos:
            await update.message.reply_text("❌ No videos saved.")
            return

        video_id, file_id = random.choice(videos)

    caption = f"🧪 Test media\nID: {video_id}"

    # Try different Telegram media types
    send_methods = [
        ("video", context.bot.send_video),
        ("photo", context.bot.send_photo),
        ("document", context.bot.send_document)
    ]

    errors = []

    for media_type, send_method in send_methods:
        try:
            await send_method(
                chat_id=update.effective_chat.id,
                **{media_type: file_id},
                caption=caption
            )

            print(f"Successfully sent ID {video_id} as {media_type}")
            return

        except Exception as e:
            errors.append(f"{media_type}: {e}")
            print(f"Failed to send ID {video_id} as {media_type}: {e}")

    await update.message.reply_text(
        f"❌ Could not send media ID {video_id}.\n\n"
        + "\n".join(errors)
    )


# ============================================================
# /BROADCAST
# ============================================================

# ============================================================
# /BROADCAST
# ============================================================

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    # Check if replying to a message
    replied_message = update.message.reply_to_message

    if not replied_message and not context.args:
        await update.message.reply_text(
            "Usage:\n"
            "/broadcast Your message\n\n"
            "Or reply to a message with /broadcast"
        )
        return

    # Get all users
    cursor.execute("SELECT chat_id FROM users")
    users = cursor.fetchall()

    sent = 0
    failed = 0

    await update.message.reply_text(
        f"📤 Sending broadcast to {len(users)} users..."
    )

    for (chat_id,) in users:

        try:

            if replied_message:
                # Copy the replied message without showing forward attribution
                await context.bot.copy_message(
                    chat_id=chat_id,
                    from_chat_id=replied_message.chat_id,
                    message_id=replied_message.message_id
                )

            else:
                # Send regular text broadcast
                await context.bot.send_message(
                    chat_id=chat_id,
                    text=" ".join(context.args)
                )

            sent += 1

        except Exception as e:
            print(f"Broadcast failed for {chat_id}: {e}")
            failed += 1

    await update.message.reply_text(
        f"✅ Broadcast completed!\n\n"
        f"Sent: {sent}\n"
        f"Failed: {failed}"
    )


# ============================================================
# /COMMANDS
# ============================================================

async def admin_commands(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if update.effective_user.id != ADMIN_ID:
        return

    message = """
🛠 ADMIN COMMANDS

/post - Send hourly video to everyone
/addvideo - Add a video
/videos - List saved videos
/deletevideo ID - Delete a video
/testvideo - Test a random video
/users - Show total users
/broadcast MESSAGE - Message everyone
/allusers - Browse all users
/commands - Show this list
/discount - creates discount
/listdiscounts - lists all discounts
/deldiscount - deletes discount
"""

    await update.message.reply_text(message)


# ============================================================
# 1. CREATE DISCOUNT CODE
# ============================================================

async def create_discount(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if update.effective_user.id != ADMIN_ID:
        return

    if len(context.args) != 2:
        await update.message.reply_text(
            "Usage:\n/creatediscount CODE PERCENTAGE\n\n"
            "Example:\n/creatediscount WELCOME20 20"
        )
        return

    code = context.args[0].upper()

    try:
        discount = int(context.args[1])
    except ValueError:
        await update.message.reply_text(
            "Discount must be a number."
        )
        return

    if not 1 <= discount <= 100:
        await update.message.reply_text(
            "Discount must be between 1 and 100%."
        )
        return

    try:
        cursor.execute("""
            INSERT INTO discount_codes
            (code, discount_percent, created_at)
            VALUES (?, ?, ?)
        """, (
            code,
            discount,
            datetime.now(
                ZoneInfo("Europe/Vilnius")
            ).isoformat()
        ))

        db.commit()

        await update.message.reply_text(
            f"Discount code created!\n\n"
            f"Code: {code}\n"
            f"Discount: {discount}%"
        )

    except sqlite3.IntegrityError:
        await update.message.reply_text(
            "This discount code already exists."
        )


# ============================================================
# /listdiscounts
# ============================================================

async def list_discounts(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute("""
        SELECT code, discount_percent, created_at
        FROM discount_codes
        ORDER BY created_at DESC
    """)
    discounts = cur.fetchall()
    conn.close()

    if not discounts:
        await update.message.reply_text("No discount codes found.")
        return

    message = "🎟️ **Discount codes:**\n\n"
    for code, percentage, created_at in discounts:
        message += f"`{code}` — {percentage}% off\n"

    await update.message.reply_text(message, parse_mode="Markdown")


# ============================================================
# /deletediscount
# ============================================================

async def delete_discount(update, context):
    if update.effective_user.id != ADMIN_ID:
        return

    if not context.args:
        await update.message.reply_text(
            "Usage: /deletediscount CODE"
        )
        return

    code = context.args[0].upper()

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.execute(
        "DELETE FROM discount_codes WHERE code = ?",
        (code,)
    )
    deleted = cur.rowcount

    conn.commit()
    conn.close()

    if deleted:
        await update.message.reply_text(
            f"✅ Discount code `{code}` deleted.",
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(
            f"❌ Discount code `{code}` doesn't exist."
        )


#handle discount

async def handle_discount_message(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):
    if not context.user_data.get("awaiting_discount"):
        return

    code = update.message.text.strip().upper()

    context.user_data["awaiting_discount"] = False

    cursor.execute("""
        SELECT discount_percent
        FROM discount_codes
        WHERE code = ?
    """, (code,))

    result = cursor.fetchone()

    if not result:
        await update.message.reply_text(
            "❌ Neteisingas nuolaidos kodas."
        )
        return

    discount_percent = result[0]

    context.user_data["discount_percent"] = discount_percent

    await update.message.reply_text(
        f"✅ Nuolaidos kodas pritaikytas!\n\n"
        f"Nuolaida: {discount_percent}%"
    )


# ============================================================
# BUTTONS
# ============================================================

async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    # --------------------------------------------------------
    # CHECK PAYMENT
    # --------------------------------------------------------

    if query.data == "checkpayment":

        await asyncio.sleep(random.uniform(0.3, 3))

        msg = """Mokėjimas dar negautas, prašome patikrinti vėliau."""

        await query.message.reply_text(
            msg,
            parse_mode="Markdown"
        )

        return

    # --------------------------------------------------------
    # PAYMENT OPTIONS
    # --------------------------------------------------------

    if query.data == "mokejimas":

        membership_price = get_final_user_price(
            query.from_user.id, context
        )

        keyboard = [
            [
                InlineKeyboardButton("$SOL", callback_data="sol"),
                InlineKeyboardButton("$ETH", callback_data="eth"),
                InlineKeyboardButton("$USDT", callback_data="usdt"),
                InlineKeyboardButton("$BTC", callback_data="btc"),
            ],
            [
                InlineKeyboardButton(
                    "⬅️ Grįžti",
                    callback_data="back"
                )
            ],
            [
                InlineKeyboardButton(
                    "🎟 Įvesti nuolaidos kodą",
                    callback_data="enterdiscount"
                )
            ]
        ]

        msg = f"""💳 Mėnesio narystė

📅 Trukmė 1 mėnuo
💰 Kaina {membership_price:.2f} €
⏳ Narystė galios 30 dienų nuo apmokėjimo patvirtinimo.

Kaip atsiskaityti:
1️⃣ Pasirink norimą kriptovaliutą.
2️⃣ Nukopijuok pateiktą mokėjimo adresą.
3️⃣ Išsiųsk tiksliai nurodytą sumą į pateiktą adresą.
4️⃣ Palauk, kol mokėjimas bus patvirtintas.

⚠️ Įsitikink, kad siunčiama suma yra visiškai tiksli. Mokėjimo patvirtinimas gali užtrukti iki 30 minučių.

👇 Pasirink kriptovaliutą atsiskaitymui:"""

        await query.edit_message_text(
            msg,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

        return

    # --------------------------------------------------------
    # CRYPTO PAYMENT
    # --------------------------------------------------------

    if query.data in ["sol", "eth", "usdt", "btc"]:

        membership_price = get_final_user_price(
            query.from_user.id, context
        )

        crypto_info = {

            "sol": {
                "symbol": "SOL",
                "name": "SOLANA",
                "network": "Solana",
                "address": "3en3sLwfQ5d4RNUKWa2aLhhhmEmXYg8rMv5kbA6dUPKN"
            },

            "eth": {
                "symbol": "ETH",
                "name": "ETHEREUM",
                "network": "Ethereum",
                "address": "0x015B97f6fD04A16B1790d3F0BE1567334a72812b"
            },

            "usdt": {
                "symbol": "USDT",
                "name": "USDT",
                "network": "TRC20",
                "address": "TBJbSEnGZg5HjLpk72TxGNWkGGyevkFzM4"
            },

            "btc": {
                "symbol": "BTC",
                "name": "BTC",
                "network": "BTC",
                "address": "bc1q9zmhss0pqhr8l762unqnfcq6nrvcnv9l2gnncz"
            }

        }

        coin = crypto_info[query.data]

        try:

            amount = get_crypto_amount(
                coin["symbol"], membership_price
            )

            amount = str(amount)[:8]

            keyboard = [
                [
                    InlineKeyboardButton(
                        "Patikrinti mokėjimą",
                        callback_data="checkpayment"
                    )
                ],
                [
                    InlineKeyboardButton(
                        "⬅️ Grįžti",
                        callback_data="mokejimas"
                    )
                ]
            ]

            msg = f"""💳 {coin["name"]} pavedimas

🏦 Adresas: (Paspausk, kad nukopijuotum)
{coin["address"]}

⚡ Tinklas: {coin["network"]}

💵 Kiekis: {amount} {coin["symbol"]}
Perveskite TIKSLIAI tiek

Po pavedimo, prašome palaukti bent 10 minučių prieš susisiekiant su mumis.

Užsakymas bus automatiškai atšauktas po 20 minučių negavus pavedimo."""

            await query.edit_message_text(
                msg,
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup(keyboard)
            )

        except Exception as e:

            print(
                "CoinMarketCap API error:",
                e
            )

            await query.edit_message_text(
                "❌ Nepavyko gauti dabartinės kriptovaliutos kainos.",
                parse_mode="Markdown"
            )

        return

    # --------------------------------------------------------
    # ENTER DISCOUNT CODE
    # --------------------------------------------------------

    if query.data == "enterdiscount":

        context.user_data["awaiting_discount"] = True

        await query.message.reply_text(
            "🎟 Įvesk savo nuolaidos kodą:"
        )

        return


    # --------------------------------------------------------
    # BACK
    # --------------------------------------------------------

    if query.data == "back":

        membership_price = get_final_user_price(
            query.from_user.id, context
        )

        username = (
            f"@{query.from_user.username}"
            if query.from_user.username
            else "User"
        )

        message = f"""👋 Sveikas, {username}!

Šita vieta ne kiekvienam. Čia susirenka vyrai, kuriems patinka atviresnis turinys, drąsesnės temos ir dalykai, apie kuriuos viešai ne visada kalbama.

🎥 Lietuviškas turinys ir privati medžiaga, kurios viešai nepamatysi. 😉
💬 Jokių bereikalingų kalbų – atvira vyrų bendruomenė ir temos, kurios iš tikrųjų domina.
👀 Jei supranti, apie ką čia, turbūt ilgai aiškinti nereikia.

⸻

💳 {username}, pasirink mokėjimo planą (tai ne automatinė prenumerata) ir atsiskaitymo būdą, kad gautum pilną prieigą prie privataus turinio ir diskusijų."""

        keyboard = [
            [
                InlineKeyboardButton(
                    f"💳 MĖNESIO NARYSTĖ: {membership_price:.2f}€ CRYPTO",
                    callback_data="mokejimas"
                )
            ]
        ]

        await query.edit_message_text(
            message,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )

        return


# ============================================================
# HELP
# ============================================================

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        "Commands:\n"
        "/start - Start the bot\n"
        "/help - Show this message"
    )


# ============================================================
# APP
# ============================================================

app = Application.builder().token(TOKEN).build()


# Normal commands
app.add_handler(CommandHandler("start", start))
app.add_handler(CommandHandler("help", help_command))


# Admin video commands
app.add_handler(CommandHandler("addvideo", add_video))
app.add_handler(CommandHandler("videos", list_videos))
app.add_handler(CommandHandler("deletevideo", delete_video))
app.add_handler(CommandHandler("users", users_command))
app.add_handler(CommandHandler("testvideo", test_video))
app.add_handler(CommandHandler("post", post_command))
app.add_handler(CommandHandler("broadcast", broadcast))
app.add_handler(CommandHandler("commands", admin_commands))
app.add_handler(CommandHandler("discount", create_discount))
app.add_handler(CommandHandler("listdiscounts", list_discounts))
app.add_handler(CommandHandler("deldiscount", delete_discount))


# Text messages
app.add_handler(
    MessageHandler(
        filters.TEXT & ~filters.COMMAND,
        handle_discount_message
    )
)

# Button handler
app.add_handler(
    CallbackQueryHandler(button_click)
)


# ============================================================
# HOURLY JOB
# ============================================================

app.job_queue.run_repeating(
    hourly_video,
    interval=2000,
    first=2000
)


# ============================================================
# START
# ============================================================

print("Bot is running...")
print(f"Database: {DB_PATH}")

app.run_polling()
