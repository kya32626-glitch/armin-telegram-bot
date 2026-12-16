# ربات تلگرام آرمین عزیزی

## امکانات
- پیام ناشناس برای آرمین و پاسخ مدیر به فرستنده
- انتشار پست جدید با عکس و دکمه لینک
- اعلام شروع لایو با کاور اختیاری
- پنل محدود به دو مدیر
- جوین اجباری در دو کانال:
  - https://t.me/tec_show
  - https://t.me/Vasetearminazizi
- HTTP health endpoint روی `/health` برای بررسی سلامت سرویس

## فایل‌ها را در ریشه Repository بگذار
`main.py`, `requirements.txt`, `render.yaml`, `.env.example`, `.gitignore`, `README.md`

## تنظیمات Web Service در Render
- Runtime: Python 3
- Build Command: `pip install -r requirements.txt`
- Start Command: `python main.py`
- Plan: Free برای تست
- Environment Variables:
  - `BOT_TOKEN`: توکن BotFather (محرمانه)
  - `ADMIN_IDS`: `185081165,8608989031`
  - `CHANNEL_ID`: `@tec_show`
  - `DB_PATH`: `data/bot.db`

## جوین اجباری
ربات باید در هر دو کانال `@tec_show` و `@Vasetearminazizi` ادمین باشد تا عضویت کاربران را بررسی کند.
در کانال `@tec_show` همچنین باید اجازه ارسال پیام/عکس داشته باشد.

## راه‌اندازی
1. ربات را در GitHub به‌روز کن.
2. در Render از New > Web Service مخزن را انتخاب کن.
3. Build Command را `pip install -r requirements.txt` و Start Command را `python main.py` بگذار.
4. Environment Variables بالا را وارد و Deploy کن.
5. پس از Deploy، آدرس `https://YOUR-SERVICE.onrender.com/health` باید JSON با status=ok نشان دهد.

## نکته‌های مهم
- Render Free Web Service بعد از 15 دقیقه بدون ترافیک ورودی می‌خوابد. درخواست HTTP دوره‌ای می‌تواند این زمان را تمدید کند، اما روشن‌ماندن دائمی تضمین نیست و محدودیت 750 ساعت رایگان ماهانه برای کل Workspace وجود دارد.
- اگر این سرویس با درخواست‌های دوره‌ای 24 ساعته روشن بماند، حدود 720 تا 744 ساعت در ماه مصرف می‌کند. سرویس‌های رایگان دیگر در همان Workspace هم از همین سهمیه استفاده می‌کنند.
- فایل‌سیستم Web Service رایگان موقتی است؛ دیتابیس SQLite ممکن است با restart/redeploy یا spin-down از دست برود. برای اطلاعات ماندگار باید دیتابیس پایدار مثل Postgres تنظیم شود.
- توکن را در GitHub یا چت عمومی قرار نده.

مدیران: `185081165`, `8608989031`


## صندوق پیام ناشناس
- لینک: https://t.me/Arminazizibot?start=anon
- بعد از ورود از لینک، ربات می‌گوید: «پیام ناشناست رو برام بفرست 💌»
- برای هر پیام، ادمین‌ها دکمه‌های «دیدن پیام»، «جواب دادن» و «بلاک» می‌بینند.
- بلاک‌شده‌ها دیگر نمی‌توانند پیام ناشناس بفرستند.

## دکمه‌ها
منوها به Inline Keyboard تبدیل شده‌اند. Bot API تلگرام اجازه تعیین رنگ پس‌زمینه دلخواه برای دکمه‌ها را نمی‌دهد؛ رنگ ظاهری را خود تلگرام/تم کاربر تعیین می‌کند. برای تفکیک از ایموجی‌های رنگی استفاده شده است.
