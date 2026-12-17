import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Optional

import aiosqlite
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "@sjjsjshsbns").strip()
ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "185081165,8608989031").split(",")
    if value.strip()
}
DB_PATH = os.getenv("DB_PATH", "data/bot.db")
BOT_USERNAME = "Arminazizibot"
# کانال‌های اصلی جوین اجباری
REQUIRED_CHANNELS = (
    ("@tec_show", "https://t.me/tec_show", "TEC Show"),
    ("@Vasetearminazizi", "https://t.me/Vasetearminazizi", "Vasete Armin Azizi"),
)

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("armin-bot")

dp = Dispatcher()
states: dict[int, dict] = {}
db: Optional[aiosqlite.Connection] = None


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def admin_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="📩 پیام‌های ناشناس", callback_data="admin:inbox", style="primary"),
            InlineKeyboardButton(text="🔗 لینک چت ناشناس", callback_data="admin:link", style="primary"),
        ],
        [
            InlineKeyboardButton(text="📝 ثبت پست", callback_data="admin:post", style="success"),
            InlineKeyboardButton(text="🔴 اعلام لایو", callback_data="admin:live", style="danger"),
        ],
    ])


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="لغو", callback_data="flow:cancel", style="danger")]
    ])


def join_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"عضویت در {title}", url=url, style="primary")]
        for _, url, title in REQUIRED_CHANNELS
    ]
    rows.append([InlineKeyboardButton(text="عضو شدم", callback_data="join:check", style="success")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def welcome_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💌 ارسال پیام ناشناس", callback_data="anon:start", style="primary")]
    ])


def anonymous_reply_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="پاسخ به این پیام", callback_data="anon:reply", style="primary")]
    ])


def skip_description_keyboard(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="بدون توضیحات", callback_data=f"skip:{kind}:description", style="success")],
        [InlineKeyboardButton(text="لغو", callback_data="flow:cancel", style="danger")],
    ])


def message_actions_keyboard(message_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👁 دیدن پیام", callback_data=f"view:{message_id}", style="primary")],
        [
            InlineKeyboardButton(text="💬 جواب دادن", callback_data=f"reply:{message_id}", style="success"),
            InlineKeyboardButton(text="🚫 بلاک", callback_data=f"block:{message_id}", style="danger"),
        ],
    ])


def url_button(label: str, url: str, style: str = "danger") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, url=url, style=style)]
    ])


def valid_url(value: str) -> bool:
    return bool(re.fullmatch(r"https?://\S+", value.strip(), re.IGNORECASE))


async def init_db() -> None:
    global db
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS anon_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            sender_chat_id INTEGER NOT NULL,
            source_message_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Keep compatibility with databases created by earlier bot versions.
    cur = await db.execute("PRAGMA table_info(anon_messages)")
    columns = {row[1] for row in await cur.fetchall()}
    if "source_message_id" not in columns:
        await db.execute("ALTER TABLE anon_messages ADD COLUMN source_message_id INTEGER")
    if "sender_chat_id" not in columns:
        await db.execute("ALTER TABLE anon_messages ADD COLUMN sender_chat_id INTEGER")
        await db.execute("UPDATE anon_messages SET sender_chat_id = sender_id WHERE sender_chat_id IS NULL")
    await db.execute("""
        CREATE TABLE IF NOT EXISTS blocked_users (
            user_id INTEGER PRIMARY KEY,
            blocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    await db.commit()


async def store_anon(sender_id: int, source_message_id: int) -> int:
    cur = await db.execute(
        "INSERT INTO anon_messages(sender_id, sender_chat_id, source_message_id) VALUES (?, ?, ?)",
        (sender_id, sender_id, source_message_id),
    )
    await db.commit()
    return cur.lastrowid


async def anon_record(message_id: int):
    cur = await db.execute(
        "SELECT sender_id, sender_chat_id, source_message_id FROM anon_messages WHERE id = ?",
        (message_id,),
    )
    return await cur.fetchone()


async def sender_for(message_id: int):
    cur = await db.execute("SELECT sender_id FROM anon_messages WHERE id = ?", (message_id,))
    row = await cur.fetchone()
    return row[0] if row else None


async def is_blocked(user_id: int) -> bool:
    cur = await db.execute("SELECT 1 FROM blocked_users WHERE user_id = ?", (user_id,))
    return await cur.fetchone() is not None


async def user_joined_required_channels(bot: Bot, user_id: int) -> bool:
    for channel_id, _, _ in REQUIRED_CHANNELS:
        try:
            member = await bot.get_chat_member(channel_id, user_id)
            if member.status in {"left", "kicked"}:
                return False
            if member.status == "restricted" and not getattr(member, "is_member", False):
                return False
        except Exception:
            log.exception("Membership check failed for %s", channel_id)
            return False
    return True


async def start_anonymous_flow(message: Message, bot: Bot) -> None:
    user_id = message.from_user.id
    if await is_blocked(user_id):
        await message.answer("فعلاً نمی‌تونی از این ربات پیام بفرستی.")
        return
    if not await user_joined_required_channels(bot, user_id):
        await message.answer(
            "برای استفاده از ربات وارد کانال‌های زیر شوید 👇",
            reply_markup=join_keyboard(),
        )
        return
    states[user_id] = {"step": "anon_message"}
    await message.answer("پیام ناشناست، ویس، ویدیو یا هرچی دوست داری رو بفرست 👇")


@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    user_id = message.from_user.id
    payload = (message.text or "").partition(" ")[2].strip()
    states.pop(user_id, None)

    if is_admin(user_id):
        admin_name = message.from_user.first_name or "ادمین"
        await message.answer(f"{admin_name} عزیز خوش اومدی به پنل مدیریت", reply_markup=admin_keyboard())
        return

    if payload in {"anon", "1"}:
        await start_anonymous_flow(message, bot)
        return

    first_name = message.from_user.first_name or "دوست"
    await message.answer(
        f"سلام {first_name} عزیز، به رباتمون خوش اومدی 💙",
        reply_markup=welcome_keyboard(),
    )


@dp.message(Command("panel"))
async def panel(message: Message):
    if is_admin(message.from_user.id):
        admin_name = message.from_user.first_name or "ادمین"
        await message.answer(f"{admin_name} عزیز خوش اومدی به پنل مدیریت", reply_markup=admin_keyboard())


@dp.callback_query(F.data == "anon:start")
async def anonymous_button(callback: CallbackQuery, bot: Bot):
    if is_admin(callback.from_user.id):
        await callback.answer("این دکمه برای کاربرهاست.", show_alert=True)
        return
    if await is_blocked(callback.from_user.id):
        await callback.answer("فعلاً نمی‌تونی پیام بفرستی.", show_alert=True)
        return
    if not await user_joined_required_channels(bot, callback.from_user.id):
        await callback.message.answer(
            "برای استفاده از ربات وارد کانال‌های زیر شوید 👇",
            reply_markup=join_keyboard(),
        )
        await callback.answer()
        return
    states[callback.from_user.id] = {"step": "anon_message"}
    await callback.message.answer("پیام ناشناست، ویس، ویدیو یا هرچی دوست داری رو بفرست 👇")
    await callback.answer()


@dp.callback_query(F.data == "join:check")
async def check_join(callback: CallbackQuery, bot: Bot):
    if await user_joined_required_channels(bot, callback.from_user.id):
        if await is_blocked(callback.from_user.id):
            await callback.answer("فعلاً نمی‌تونی پیام بفرستی.", show_alert=True)
            return
        states[callback.from_user.id] = {"step": "anon_message"}
        await callback.message.answer("عضویتت اوکی شد؛ حالا پیام ناشناست رو بفرست 💌")
        await callback.answer("عضویت تأیید شد.")
    else:
        await callback.answer("هنوز عضو هر دو کانال نشدی.", show_alert=True)


@dp.callback_query(F.data.startswith("admin:"))
async def admin_menu_action(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("این بخش مخصوص ادمین‌هاست.", show_alert=True)
        return

    action = callback.data.split(":", 1)[1]
    await callback.answer()

    if action == "inbox":
        cur = await db.execute("SELECT COUNT(*) FROM anon_messages")
        count = (await cur.fetchone())[0]
        await callback.message.answer(f"تا الان {count} تا پیام ناشناس اومده 📩")
    elif action == "link":
        link = f"https://t.me/{BOT_USERNAME}?start=anon"
        await callback.message.answer(f"لینک چت ناشناس:\n{link}")
    elif action == "post":
        states[callback.from_user.id] = {"step": "post_photo"}
        await callback.message.answer("کاور ویدیوی جدید رو بفرست 🖼", reply_markup=cancel_keyboard())
    elif action == "live":
        states[callback.from_user.id] = {"step": "live_photo"}
        await callback.message.answer(
            "کاور لایو رو بفرست؛ اگه نداری بنویس «بدون عکس».",
            reply_markup=cancel_keyboard(),
        )


@dp.callback_query(F.data == "flow:cancel")
async def cancel_flow(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("این دکمه برای ادمین‌هاست.", show_alert=True)
        return
    states.pop(callback.from_user.id, None)
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("باشه، لغوش کردیم.", reply_markup=admin_keyboard())
    await callback.answer()


@dp.callback_query(F.data == "anon:reply")
async def anonymous_reply_button(callback: CallbackQuery, bot: Bot):
    if is_admin(callback.from_user.id):
        await callback.answer("این دکمه برای کاربرهاست.", show_alert=True)
        return
    if await is_blocked(callback.from_user.id):
        await callback.answer("فعلاً نمی‌تونی پیام بفرستی.", show_alert=True)
        return
    if not await user_joined_required_channels(bot, callback.from_user.id):
        await callback.message.answer(
            "برای استفاده از ربات وارد کانال‌های زیر شوید 👇",
            reply_markup=join_keyboard(),
        )
        await callback.answer()
        return
    states[callback.from_user.id] = {"step": "anon_message"}
    await callback.message.answer("پیامت رو بفرست 👇")
    await callback.answer()


@dp.callback_query(F.data.in_({"skip:post:description", "skip:live:description"}))
async def skip_description(callback: CallbackQuery, bot: Bot):
    if not is_admin(callback.from_user.id):
        await callback.answer("این بخش مخصوص ادمین‌هاست.", show_alert=True)
        return
    state = states.get(callback.from_user.id)
    expected_kind = "post" if callback.data.startswith("skip:post:") else "live"
    expected_step = f"{expected_kind}_description"
    if not state or state.get("step") != expected_step:
        await callback.answer("این مرحله دیگه فعال نیست.", show_alert=True)
        return
    await publish_announcement(callback.message, callback.from_user.id, bot, state, expected_kind, "")
    await callback.answer("بدون توضیحات ثبت شد.")


async def publish_announcement(message: Message, user_id: int, bot: Bot, state: dict, kind: str, description: str) -> None:
    url = state["url"]
    if kind == "post":
        caption = "🎬 ویدیوی جدید آپلود شد دوستان!"
        if description:
            caption += f"\n\n{description}"
        caption += "\n\nبرای دیدنش روی دکمه زیر بزنید 👇"
        try:
            await bot.send_photo(
                chat_id=CHANNEL_ID,
                photo=state["photo"],
                caption=caption,
                reply_markup=url_button("🎬 دیدن ویدیو", url, style="danger"),
            )
            states.pop(user_id, None)
            await message.answer("رفت تو کانال ✅", reply_markup=admin_keyboard())
        except Exception:
            log.exception("Video announcement failed")
            await message.answer("نشد پستش کنم. دسترسی ربات به کانال رو چک کن.", reply_markup=admin_keyboard())
    else:
        caption = "🔴 لایو شدیم دوستان!"
        if description:
            caption += f"\n\n{description}"
        caption += "\n\nبرای اومدن به لایو روی دکمه بزنید 👇"
        try:
            if state.get("photo"):
                await bot.send_photo(
                    chat_id=CHANNEL_ID,
                    photo=state["photo"],
                    caption=caption,
                    reply_markup=url_button("🔴 ورود به لایو", url, style="danger"),
                )
            else:
                await bot.send_message(
                    chat_id=CHANNEL_ID,
                    text=caption,
                    reply_markup=url_button("🔴 ورود به لایو", url, style="danger"),
                )
            states.pop(user_id, None)
            await message.answer("اعلان لایو رفت تو کانال 🔴", reply_markup=admin_keyboard())
        except Exception:
            log.exception("Live announcement failed")
            await message.answer("نشد اعلام لایو رو بفرستم. دسترسی ربات به کانال رو چک کن.", reply_markup=admin_keyboard())


@dp.message()
async def handle_messages(message: Message, bot: Bot):
    user_id = message.from_user.id
    state = states.get(user_id)

    # Admin workflows (the reply step accepts text, voice, video, photos, and other copyable messages).
    if is_admin(user_id) and state:
        step = state.get("step")

        if step == "reply":
            target = state["target"]
            states.pop(user_id, None)
            try:
                await bot.send_message(target, "پاسخ پیام ناشناس شما:")
                await bot.copy_message(
                    chat_id=target,
                    from_chat_id=message.chat.id,
                    message_id=message.message_id,
                    reply_markup=anonymous_reply_keyboard(),
                )
                await message.answer("جوابت رفت براش ✅", reply_markup=admin_keyboard())
            except Exception:
                log.exception("Reply delivery failed")
                await message.answer(
                    "ارسال نشد؛ شاید طرف ربات رو بلاک کرده باشه.",
                    reply_markup=admin_keyboard(),
                )
            return

        if step == "post_photo":
            if not message.photo:
                await message.answer("یه عکس برای کاور بفرست 🖼", reply_markup=cancel_keyboard())
                return
            state["photo"] = message.photo[-1].file_id
            state["step"] = "post_link"
            await message.answer("حالا لینک ویدیوی یوتیوب رو بفرست 🔗", reply_markup=cancel_keyboard())
            return

        if step == "post_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک کامل رو با https:// بفرست.", reply_markup=cancel_keyboard())
                return
            state["url"] = url
            state["step"] = "post_description"
            await message.answer("توضیحات پست رو بفرست", reply_markup=skip_description_keyboard("post"))
            return

        if step == "live_photo":
            if message.photo:
                state["photo"] = message.photo[-1].file_id
            elif (message.text or "").strip() == "بدون عکس":
                state["photo"] = None
            else:
                await message.answer("کاور رو بفرست یا بنویس «بدون عکس».", reply_markup=cancel_keyboard())
                return
            state["step"] = "live_link"
            await message.answer("لینک لایو رو بفرست 🔗", reply_markup=cancel_keyboard())
            return

        if step == "live_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک کامل لایو رو با https:// بفرست.", reply_markup=cancel_keyboard())
                return
            state["url"] = url
            state["step"] = "live_description"
            await message.answer("توضیحات لایو رو بفرست", reply_markup=skip_description_keyboard("live"))
            return

        if step == "post_description":
            if not message.text:
                await message.answer("توضیحات پست رو به صورت متن بفرست یا «بدون توضیحات» رو بزن.", reply_markup=skip_description_keyboard("post"))
                return
            await publish_announcement(message, user_id, bot, state, "post", message.text.strip())
            return

        if step == "live_description":
            if not message.text:
                await message.answer("توضیحات لایو رو به صورت متن بفرست یا «بدون توضیحات» رو بزن.", reply_markup=skip_description_keyboard("live"))
                return
            await publish_announcement(message, user_id, bot, state, "live", message.text.strip())
            return

    if is_admin(user_id):
        return
    if message.text and message.text.startswith("/"):
        return
    if not state or state.get("step") != "anon_message":
        await message.answer(
            "برای فرستادن پیام ناشناس، روی دکمه «ارسال پیام ناشناس» بزن 💌",
            reply_markup=welcome_keyboard(),
        )
        return
    if not await user_joined_required_channels(bot, user_id):
        states.pop(user_id, None)
        await message.answer("برای استفاده از ربات وارد کانال‌های زیر شوید 👇", reply_markup=join_keyboard())
        return
    if await is_blocked(user_id):
        states.pop(user_id, None)
        await message.answer("فعلاً نمی‌تونی از این ربات پیام بفرستی.")
        return

    anon_id = await store_anon(user_id, message.message_id)
    sent_to_admin = False
    keyboard = message_actions_keyboard(anon_id)
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                f"📩 یه پیام ناشناس جدید داری\nشماره: #{anon_id}",
                reply_markup=keyboard,
            )
            sent_to_admin = True
        except Exception:
            log.exception("Could not notify admin %s", admin_id)

    if sent_to_admin:
        await message.answer("پیامت رسید 💌")
    else:
        await message.answer("الان نتونستم بفرستمش؛ یه کم دیگه دوباره امتحان کن.")


@dp.callback_query(F.data.startswith("view:"))
async def view_anon(callback: CallbackQuery, bot: Bot):
    if not is_admin(callback.from_user.id):
        await callback.answer("دسترسی نداری.", show_alert=True)
        return
    anon_id = int(callback.data.split(":", 1)[1])
    record = await anon_record(anon_id)
    if not record:
        await callback.answer("این پیام پیدا نشد.", show_alert=True)
        return
    _, source_chat_id, source_message_id = record
    if not source_message_id:
        await callback.answer("متن اصلی این پیام در دسترس نیست.", show_alert=True)
        return
    try:
        await bot.copy_message(
            chat_id=callback.from_user.id,
            from_chat_id=source_chat_id,
            message_id=source_message_id,
        )
        await callback.answer("فرستادم 👌")
    except Exception:
        log.exception("Could not copy anonymous message")
        await callback.answer("نمایش پیام ممکن نشد.", show_alert=True)


@dp.callback_query(F.data.startswith("block:"))
async def block_anon_sender(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("دسترسی نداری.", show_alert=True)
        return
    anon_id = int(callback.data.split(":", 1)[1])
    target = await sender_for(anon_id)
    if not target:
        await callback.answer("این پیام پیدا نشد.", show_alert=True)
        return
    await db.execute("INSERT OR IGNORE INTO blocked_users(user_id) VALUES (?)", (target,))
    await db.commit()
    await callback.message.answer("دیگه نمی‌تونه پیام بده 🚫")
    await callback.answer("بلاک شد.")


@dp.callback_query(F.data.startswith("reply:"))
async def begin_reply(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("دسترسی نداری.", show_alert=True)
        return
    anon_id = int(callback.data.split(":", 1)[1])
    target = await sender_for(anon_id)
    if not target:
        await callback.answer("این پیام پیدا نشد.", show_alert=True)
        return
    states[callback.from_user.id] = {"step": "reply", "target": target}
    await callback.message.answer(
        f"جوابت به پیام #{anon_id} رو بفرست؛ متن، ویس یا هرچی خواستی 👇",
        reply_markup=cancel_keyboard(),
    )
    await callback.answer()


async def health(request: web.Request):
    return web.json_response({"status": "ok", "service": "armin-telegram-bot"})


async def start_health_server():
    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", "10000"))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    log.info("Health server listening on 0.0.0.0:%s", port)
    return runner


async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing")
    if not CHANNEL_ID:
        raise RuntimeError("CHANNEL_ID is missing")
    if not ADMIN_IDS:
        raise RuntimeError("ADMIN_IDS is empty")

    await init_db()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties())
    runner = await start_health_server()
    try:
        me = await bot.get_me()
        log.info("Bot started as @%s (id=%s)", me.username, me.id)
        # Exactly one polling loop is started by this process.
        await dp.start_polling(
            bot,
            polling_timeout=25,
            allowed_updates=dp.resolve_used_update_types(),
        )
    finally:
        await runner.cleanup()
        if db is not None:
            await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
