import asyncio
import logging
import os
import re
from pathlib import Path
from typing import Optional

import aiosqlite
from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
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
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📩 پیام‌های ناشناس"), KeyboardButton(text="📝 ثبت پست جدید")],
            [KeyboardButton(text="🔴 اعلام شروع لایو"), KeyboardButton(text="ℹ️ راهنما")],
            [KeyboardButton(text="❌ لغو عملیات")],
        ],
        resize_keyboard=True,
    )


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
    await db.commit()


async def store_anon(sender_id: int) -> int:
    cur = await db.execute(
        "INSERT INTO anon_messages(sender_id, sender_chat_id) VALUES (?, ?)",
        (sender_id, sender_id),
    )
    await db.commit()
    return cur.lastrowid


async def sender_for(message_id: int):
    cur = await db.execute(
        "SELECT sender_id FROM anon_messages WHERE id = ?", (message_id,)
    )
    row = await cur.fetchone()
    return row[0] if row else None


async def send_admin_notice(bot: Bot, text: str, reply_markup=None):
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception as exc:
            log.warning("Could not message admin %s: %s", admin_id, exc)


@dp.message(CommandStart())
async def start(message: Message, bot: Bot):
    payload = (message.text or "").partition(" ")[2].strip()
    if is_admin(message.from_user.id):
        await message.answer(
            "سلام! به پنل مدیریت ربات آرمین عزیزی خوش آمدی.\n"
            "از دکمه‌های زیر برای مدیریت پیام‌ها، پست‌ها و لایو استفاده کن.",
            reply_markup=admin_keyboard(),
        )
        return

    if payload == "anon":
        await message.answer(
            "✉️ پیام ناشناست رو همین‌جا بفرست.\n"
            "می‌تونی متن، عکس، ویدیو یا ویس ارسال کنی. "
            "نام و آیدی تلگرامت در اعلان مدیران نمایش داده نمی‌شه."
        )
    else:
        await message.answer(
            "سلام! 👋\n"
            "برای فرستادن پیام ناشناس به آرمین، از لینک اختصاصی چت ناشناس وارد شو."
        )


@dp.message(Command("panel"))
async def panel(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer("پنل مدیریت:", reply_markup=admin_keyboard())


@dp.message(F.text == "ℹ️ راهنما")
async def help_admin(message: Message):
    if not is_admin(message.from_user.id):
        return
    await message.answer(
        "راهنمای پنل:\n"
        "• پیام‌های ناشناس: نمایش تعداد پیام‌های دریافتی\n"
        "• ثبت پست جدید: دریافت عکس کاور و لینک پست، سپس انتشار در کانال\n"
        "• اعلام شروع لایو: دریافت لینک و کاور اختیاری، سپس انتشار در کانال\n"
        "• برای لغو هر فرایند، دکمه «لغو عملیات» را بزن."
    )


@dp.message(F.text == "❌ لغو عملیات")
async def cancel_state(message: Message):
    if is_admin(message.from_user.id):
        states.pop(message.from_user.id, None)
        await message.answer("عملیات لغو شد.", reply_markup=admin_keyboard())


@dp.message(F.text == "📩 پیام‌های ناشناس")
async def anon_count(message: Message):
    if not is_admin(message.from_user.id):
        return
    cur = await db.execute("SELECT COUNT(*) FROM anon_messages")
    count = (await cur.fetchone())[0]
    await message.answer(f"📩 تعداد پیام‌های ناشناس ثبت‌شده: {count}")


@dp.message(F.text == "📝 ثبت پست جدید")
async def new_post(message: Message):
    if not is_admin(message.from_user.id):
        return
    states[message.from_user.id] = {"step": "post_photo"}
    await message.answer("🖼 عکس کاور یا تامبنیل پست رو بفرست.")


@dp.message(F.text == "🔴 اعلام شروع لایو")
async def new_live(message: Message):
    if not is_admin(message.from_user.id):
        return
    states[message.from_user.id] = {"step": "live_photo"}
    await message.answer(
        "🖼 اول عکس کاور لایو رو بفرست.\n"
        "اگر کاور نداری، عبارت «بدون عکس» رو بفرست."
    )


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
                    "💬 پاسخ آرمین به پیام ناشناس شما:\\n\\n" + message.text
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
            await message.answer("🔗 حالا لینک پست رو بفرست (باید با https:// شروع بشه).")
            return

        if step == "post_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک معتبر نیست. لطفاً لینک کامل با https:// بفرست.")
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
            await message.answer("🔗 لینک لایو یوتیوب رو بفرست.")
            return

        if step == "live_link":
            url = (message.text or "").strip()
            if not valid_url(url):
                await message.answer("لینک معتبر نیست. لطفاً لینک کامل با https:// بفرست.")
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

    # Anonymous inbox: ignore commands and admin messages not in a workflow
    if is_admin(user_id):
        return
    if message.text and message.text.startswith("/"):
        return

    msg_id = await store_anon(user_id)
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="↩️ پاسخ به این پیام", callback_data=f"reply:{msg_id}")]
    ])
    sent = False
    for admin_id in ADMIN_IDS:
        try:
            await bot.send_message(
                admin_id,
                f"📩 پیام ناشناس جدید\nکد پیام: #{msg_id}\n\n"
                "هویت فرستنده در این اعلان نمایش داده نمی‌شود.",
                reply_markup=keyboard,
            )
            await bot.copy_message(
                chat_id=admin_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
            sent = True
        except Exception as exc:
            log.warning("Forward to admin %s failed: %s", admin_id, exc)

    if sent:
        await message.answer("✅ پیامت به‌صورت ناشناس ارسال شد.")
    else:
        await message.answer("فعلاً امکان ارسال پیام وجود نداره. کمی بعد دوباره امتحان کن.")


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


# Reply is handled separately before anonymous-message processing.
@dp.message(F.text, lambda m: m.from_user and m.from_user.id in states and states[m.from_user.id].get("step") == "reply")
async def send_reply(message: Message, bot: Bot):
    if not is_admin(message.from_user.id):
        return
    state = states.pop(message.from_user.id)
    try:
        await bot.send_message(
            state["target"],
            "💬 پاسخ آرمین به پیام ناشناس شما:\n\n" + message.text
        )
        await message.answer("✅ پاسخ ارسال شد.", reply_markup=admin_keyboard())
    except Exception:
        await message.answer("❌ ارسال پاسخ ممکن نشد. ممکنه کاربر ربات رو مسدود کرده باشه.")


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
    try:
        await dp.start_polling(bot)
    finally:
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
