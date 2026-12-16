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
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardRemove
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()
ADMIN_IDS = {
    int(value.strip())
    for value in os.getenv("ADMIN_IDS", "").split(",")
    if value.strip()
}
DB_PATH = os.getenv("DB_PATH", "data/bot.db")

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("armin-bot")

dp = Dispatcher()
states = {}  # user_id -> state dict
db: Optional[aiosqlite.Connection] = None


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def admin_keyboard():
    # Telegram doesn't allow bots to set custom inline-button background colors.
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📩 پیام‌های ناشناس", callback_data="admin:inbox"),
         InlineKeyboardButton(text="🔗 لینک چت ناشناس", callback_data="admin:link")],
        [InlineKeyboardButton(text="📝 ثبت پست", callback_data="admin:post"),
         InlineKeyboardButton(text="🔴 اعلام لایو", callback_data="admin:live")],
    ])


def cancel_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ بی‌خیال", callback_data="flow:cancel")]
    ])


def join_keyboard():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="عضویت در کانال اول", url="https://t.me/tec_show")],
        [InlineKeyboardButton(text="عضویت در کانال دوم", url="https://t.me/Vasetearminazizi")],
        [InlineKeyboardButton(text="✅ عضو شدم", callback_data="join:check")],
    ])


def url_button(label: str, url: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, url=url)]
    ])


def valid_url(value: str) -> bool:
    return bool(re.fullmatch(r"https?://\S+", value.strip(), re.IGNORECASE))


async def init_db():
    global db
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS anon_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sender_id INTEGER NOT NULL,
            sender_chat_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    await db.execute("""
        CREATE TABLE IF NOT EXISTS blocked_users (
            user_id INTEGER PRIMARY KEY,
            blocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    try:
        await db.execute("ALTER TABLE anon_messages ADD COLUMN source_message_id INTEGER")
    except Exception:
        pass
    await db.commit()


async def store_anon(sender_id: int, source_message_id: int) -> int:
    cur = await db.execute(
        "INSERT INTO anon_messages(sender_id, sender_chat_id, source_message_id) VALUES (?, ?, ?)",
        (sender_id, sender_id, source_message_id),
    )
    await db.commit()
    return cur.lastrowid


async def sender_for(message_id: int):
    cur = await db.execute(
        "SELECT sender_id FROM anon_messages WHERE id = ?", (message_id,)
    )
    row = await cur.fetchone()
    return row[0] if row else None


async def anon_record(message_id: int):
    cur = await db.execute(
        "SELECT sender_id, sender_chat_id, source_message_id FROM anon_messages WHERE id = ?",
        (message_id,),
    )
    return await cur.fetchone()


async def is_blocked(user_id: int) -> bool:
    cur = await db.execute("SELECT 1 FROM blocked_users WHERE user_id = ?", (user_id,))
    return await cur.fetchone() is not None


async def send_admin_notice(bot: Bot, text: str, reply_markup=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception as exc:
            log.warning("Could not message admin %s: %s", admin_id, exc)


REQUIRED_CHANNELS = ("@tec_show", "@Vasetearminazizi")


async def user_joined_required_channels(bot: Bot, user_id: int) -> bool:
    for channel in REQUIRED_CHANNELS:
        try:
            member = await bot.get_chat_member(channel, user_id)
            if member.status in {"left", "kicked"}:
                return False
        except Exception as exc:
            log.warning("Membership check failed for %s: %s", channel, exc)
            return False
    return True


@dp.callback_query(F.data == "join:check")
async def check_join(callback: CallbackQuery, bot: Bot):
    if await user_joined_required_channels(bot, callback.from_user.id):
        states[callback.from_user.id] = {"step": "anon_message"}
        await callback.message.answer("دمت گرم 👌 حالا پیام ناشناست رو بفرست 💌")
        await callback.answer("عضویتت تأیید شد.")
    else:
        await callback.answer("هنوز عضو هر دو کانال نشدی.", show_alert=True)


@dp.callback_query(F.data == "flow:cancel")
async def cancel_flow(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("این دکمه برای ادمین‌هاست.", show_alert=True)
        return
    states.pop(callback.from_user.id, None)
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("باشه، بی‌خیال شدیم.")
    await callback.answer()


@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    payload = (message.text or "").partition(" ")[2].strip()
    if is_admin(message.from_user.id):
        states.pop(message.from_user.id, None)
        await message.answer(
            "سلام 👋\\nچیکار داریم؟",
            reply_markup=ReplyKeyboardRemove()
        )
        await message.answer("پنل آرمین 👇", reply_markup=admin_keyboard())
        return

    if payload in {"anon", "1"}:
        if not await user_joined_required_channels(bot, message.from_user.id):
            await message.answer(
                "برای فرستادن پیام، اول عضو این دوتا کانال شو 👇",
                reply_markup=join_keyboard()
            )
            return
        states[message.from_user.id] = {"step": "anon_message"}
        await message.answer("پیام ناشناست رو برام بفرست 💌")
    else:
        await message.answer(
            "سلام 👋\\nبرای فرستادن پیام ناشناس از لینک اختصاصی آرمین وارد شو."
        )


@dp.message(Command("panel"))
async def panel(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer("پنل آرمین 👇", reply_markup=admin_keyboard())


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
        await callback.message.answer(f"تا الان {count} تا پیام ناشناس ثبت شده 📩")
    elif action == "link":
        await callback.message.answer("لینک چت ناشناس آرمین 👇\nhttps://t.me/Arminazizibot?start=anon")
    elif action == "post":
        states[callback.from_user.id] = {"step": "post_photo"}
        await callback.message.answer("عکس پست رو بفرست 🖼", reply_markup=cancel_keyboard())
    elif action == "live":
        states[callback.from_user.id] = {"step": "live_photo"}
        await callback.message.answer("عکس کاور لایو رو بفرست؛ اگه نداری بنویس «بدون عکس».", reply_markup=cancel_keyboard())


@dp.message()
async def handle_messages(message: Message, bot: Bot):
    user_id = message.from_user.id
    state = states.get(user_id)

    # Admin workflows
    if is_admin(user_id) and state:
        step = state.get("step")

        if step == "reply":
            if not message.text:
                await message.answer("لطفاً پاسخ را به‌صورت متن بفرست.")
                return
            target = state["target"]
            message_id = state["message_id"]
            states.pop(user_id, None)
            try:
                await bot.send_message(
                    target,
                    "💬 پاسخ آرمین به پیام ناشناس شما:\n\n" + message.text
                )
                await message.answer("✅ پاسخ ارسال شد.", reply_markup=admin_keyboard())
            except Exception:
                await message.answer(
                    "❌ ارسال پاسخ ممکن نشد. ممکنه کاربر ربات رو مسدود کرده باشه.",
                    reply_markup=admin_keyboard()
                )
            return

        if step == "post_photo":
            if not message.photo:
                await message.answer("لطفاً یک عکس بفرست.")
                return
            state["photo"] = message.photo[-1].file_id
            state["step"] = "post_link"
            await message.answer("🔗 حالا لینک پست رو بفرست.", reply_markup=cancel_keyboard())
            return

        if step == "post_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک درست نیست؛ دوباره بفرست.", reply_markup=cancel_keyboard())
                return
            try:
                await bot.send_photo(
                    chat_id=CHANNEL_ID,
                    photo=state["photo"],
                    caption="✨ پست جدید آرمین عزیزی منتشر شد!\n\nبرای مشاهده پست روی دکمه زیر بزنید.",
                    reply_markup=url_button("📢 مشاهده پست", url),
                )
                states.pop(user_id, None)
                await message.answer("✅ پست با موفقیت در کانال منتشر شد.", reply_markup=admin_keyboard())
            except Exception as exc:
                log.exception("Post publishing failed")
                await message.answer(f"❌ انتشار انجام نشد. تنظیمات کانال را بررسی کن.\n{exc}")
            return

        if step == "live_photo":
            if message.photo:
                state["photo"] = message.photo[-1].file_id
            elif (message.text or "").strip() == "بدون عکس":
                state["photo"] = None
            else:
                await message.answer("یک عکس بفرست یا بنویس «بدون عکس».")
                return
            state["step"] = "live_link"
            await message.answer("🔗 لینک لایو یوتیوب رو بفرست.", reply_markup=cancel_keyboard())
            return

        if step == "live_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک درست نیست؛ دوباره بفرست.", reply_markup=cancel_keyboard())
                return
            caption = "🔴 آرمین عزیزی الان لایوه!\n\nبرای ورود به پخش زنده روی دکمه زیر بزنید."
            try:
                if state.get("photo"):
                    await bot.send_photo(
                        chat_id=CHANNEL_ID,
                        photo=state["photo"],
                        caption=caption,
                        reply_markup=url_button("🔴 ورود به لایو یوتیوب", url),
                    )
                else:
                    await bot.send_message(
                        chat_id=CHANNEL_ID,
                        text=caption,
                        reply_markup=url_button("🔴 ورود به لایو یوتیوب", url),
                    )
                states.pop(user_id, None)
                await message.answer("✅ اطلاعیه لایو در کانال منتشر شد.", reply_markup=admin_keyboard())
            except Exception as exc:
                log.exception("Live publishing failed")
                await message.answer(f"❌ انتشار انجام نشد. تنظیمات کانال را بررسی کن.\n{exc}")
            return

    # Anonymous inbox: users must enter through the anonymous link first.
    if is_admin(user_id):
        return
    if message.text and message.text.startswith("/"):
        return
    if not state or state.get("step") != "anon_message":
        await message.answer("برای فرستادن پیام ناشناس، از لینک چت آرمین وارد شو.")
        return
    if not await user_joined_required_channels(bot, user_id):
        states.pop(user_id, None)
        await message.answer(
            "برای فرستادن پیام، اول عضو هر دو کانال شو 👇",
            reply_markup=join_keyboard()
        )
        return

    if await is_blocked(user_id):
        await message.answer("فعلاً امکان فرستادن پیام از این ربات رو نداری.")
        return

    msg_id = await store_anon(user_id, message.message_id)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="👁 دیدن پیام", callback_data=f"view:{msg_id}")],
        [InlineKeyboardButton(text="💬 جواب دادن", callback_data=f"reply:{msg_id}"),
         InlineKeyboardButton(text="🚫 بلاک", callback_data=f"block:{msg_id}")]
    ])
    sent = False
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                f"📩 یه پیام ناشناس جدید داری\nشماره: #{msg_id}",
                reply_markup=keyboard,
            )
            sent = True
        except Exception as exc:
            log.warning("Notify admin %s failed: %s", admin_id, exc)

    if sent:
        await message.answer("پیامت رسید 💌")
    else:
        await message.answer("الان ارسال نشد؛ یه کم دیگه دوباره امتحان کن.")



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
        await callback.answer("پیام در دسترس نیست.", show_alert=True)
        return
    await bot.copy_message(chat_id=callback.from_user.id,
                           from_chat_id=source_chat_id,
                           message_id=source_message_id)
    await callback.answer("فرستادم.")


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
    await callback.message.answer("این کاربر بلاک شد 🚫")
    await callback.answer("بلاک شد.")


@dp.callback_query(F.data.startswith("reply:"))
async def begin_reply(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer("دسترسی نداری.", show_alert=True)
        return
    message_id = int(callback.data.split(":", 1)[1])
    target = await sender_for(message_id)
    if not target:
        await callback.answer("این پیام پیدا نشد.", show_alert=True)
        return
    states[callback.from_user.id] = {"step": "reply", "target": target, "message_id": message_id}
    await callback.message.answer(f"✍️ پاسخ خودت به پیام #{message_id} رو بفرست.")
    await callback.answer()



async def health(request):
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
        raise RuntimeError("متغیر BOT_TOKEN تنظیم نشده است.")
    if not CHANNEL_ID:
        raise RuntimeError("متغیر CHANNEL_ID تنظیم نشده است.")
    if not ADMIN_IDS:
        raise RuntimeError("متغیر ADMIN_IDS تنظیم نشده است.")

    await init_db()
    bot = Bot(BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    me = await bot.get_me()
    log.info("Bot started as @%s", me.username)
    runner = await start_health_server()
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
