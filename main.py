import asyncio
import re
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from config import BOT_TOKEN, ADMIN_IDS
from database import init_db, save_simulation, get_user_count
from keyboards import (
    main_menu, back_menu, type_menu, template_menu,
    route_menu, count_menu, confirm_menu, kb
)
from templates import REPORT_TYPES, TEMPLATES

dp = Dispatcher()

class SimFlow(StatesGroup):
    target = State()
    message = State()

def valid_url(value: str) -> bool:
    return bool(re.match(r"^https?://\S+$", value.strip(), re.I))

def user_label(user):
    name = " ".join(x for x in [user.first_name, user.last_name] if x)
    return name or "طالب"

@dp.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    u = message.from_user
    await message.answer(
        f"أهلاً {user_label(u)} 👋\n\n"
        "أهلاً بك في <b>Telegram Report Lab</b>، مختبر تعليمي لمحاكاة "
        "تصنيف البلاغات وتوثيقها.\n\n"
        "تم التعرف على هويتك من حساب تيليجرام الذي فتح البوت؛ "
        "لن نطلب رقم هاتفك أو رمز تسجيل الدخول.",
        reply_markup=main_menu()
    )

@dp.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("تم إلغاء الخطوة الحالية.", reply_markup=main_menu())

@dp.callback_query(F.data == "home")
async def home(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("القائمة الرئيسية — اختر ما تريد:", reply_markup=main_menu())
    await call.answer()

@dp.callback_query(F.data == "about")
async def about(call: CallbackQuery):
    await call.message.edit_text(
        "🧪 <b>عن المختبر</b>\n"
        "هذا المشروع للتعليم والمحاكاة فقط. لا يرسل بلاغات حقيقية ولا ينشئ جلسات "
        "دخول لحسابات الطلاب. الروابط المدخلة لا تُفتح آلياً.",
        reply_markup=back_menu()
    )
    await call.answer()

@dp.callback_query(F.data == "profile")
async def profile(call: CallbackQuery):
    u = call.from_user
    await call.message.edit_text(
        "👤 <b>ملف الطالب</b>\n"
        f"الاسم: {user_label(u)}\n"
        f"Telegram ID: <code>{u.id}</code>\n"
        f"Username: @{u.username if u.username else 'غير متاح'}\n"
        "حالة التعريف: تم التعرف تلقائياً عبر Telegram Bot API.",
        reply_markup=back_menu()
    )
    await call.answer()

@dp.callback_query(F.data == "types")
async def types(call: CallbackQuery):
    await call.message.edit_text("📚 <b>تصنيفات المختبر</b>\nاختر تصنيفاً لقراءة شرحه:", reply_markup=type_menu())
    await call.answer()

@dp.callback_query(F.data == "routes")
async def routes(call: CallbackQuery):
    await call.message.edit_text(
        "🧩 <b>مسارات المعالجة داخل المشروع</b>\n"
        "Internal: معالجة محلية داخل المختبر.\n"
        "External: تكامل افتراضي مع خدمة خارجية؛ لا يوجد اتصال فعلي أو إرسال بلاغات.",
        reply_markup=route_menu()
    )
    await call.answer()

@dp.callback_query(F.data == "new_sim")
async def new_sim(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await state.set_state(SimFlow.target)
    await call.message.edit_text(
        "الخطوة 1/6 — أرسل رابط مجموعة/قناة تجريبية (https://...).\n"
        "لن يتم فتح الرابط أو التواصل مع المجموعة.",
        reply_markup=kb([[("إلغاء", "home")]])
    )
    await call.answer()

@dp.message(SimFlow.target)
async def get_target(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not valid_url(value):
        await message.answer("أرسل رابطاً يبدأ بـ https:// أو http://، أو /cancel للإلغاء.")
        return
    await state.update_data(target_url=value)
    await state.set_state(SimFlow.message)
    await message.answer("الخطوة 2/6 — أرسل رابط الرسالة التجريبية.")

@dp.message(SimFlow.message)
async def get_message(message: Message, state: FSMContext):
    value = (message.text or "").strip()
    if not valid_url(value):
        await message.answer("صيغة الرابط غير صحيحة. أرسل رابطاً يبدأ بـ https:// أو http://.")
        return
    await state.update_data(message_url=value)
    await state.set_state(None)
    await message.answer("الخطوة 3/6 — اختر نوع البلاغ التعليمي:", reply_markup=type_menu())

@dp.callback_query(F.data.startswith("type:"))
async def choose_type(call: CallbackQuery, state: FSMContext):
    kind = call.data.split(":", 1)[1]
    await state.update_data(report_type=kind)
    await call.message.edit_text(
        f"📌 <b>{kind}</b>\n{REPORT_TYPES[kind]}\n\n"
        "الخطوة 4/6 — اختر قالباً تعليمياً:",
        reply_markup=template_menu()
    )
    await call.answer()

@dp.callback_query(F.data.startswith("template:"))
async def choose_template(call: CallbackQuery, state: FSMContext):
    name = call.data.split(":", 1)[1]
    await state.update_data(template_name=name)
    await call.message.edit_text(
        f"📝 <b>قالب {name}</b>\n<pre>{TEMPLATES[name]}</pre>\n"
        "الخطوة 5/6 — اختر مسار المحاكاة:",
        reply_markup=route_menu()
    )
    await call.answer()

@dp.callback_query(F.data.startswith("route:"))
async def choose_route(call: CallbackQuery, state: FSMContext):
    route = call.data.split(":", 1)[1]
    await state.update_data(route=route)
    await call.message.edit_text(
        f"المسار المختار: <b>{route}</b>\n"
        "الخطوة 6/6 — كم حالة تعليمية تريد تضمينها في التقرير؟",
        reply_markup=count_menu()
    )
    await call.answer()

@dp.callback_query(F.data.startswith("count:"))
async def choose_count(call: CallbackQuery, state: FSMContext):
    count = int(call.data.split(":", 1)[1])
    await state.update_data(sample_count=count)
    data = await state.get_data()
    await call.message.edit_text(
        "راجع إعدادات المحاكاة:\n"
        f"• التصنيف: {data.get('report_type')}\n"
        f"• القالب: {data.get('template_name')}\n"
        f"• المسار: {data.get('route')}\n"
        f"• عدد الحالات: {count}\n\n"
        "<b>لن يتم إرسال أي بلاغ حقيقي.</b>",
        reply_markup=confirm_menu()
    )
    await call.answer()

@dp.callback_query(F.data == "run_sim")
async def run_sim(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not all(k in data for k in (
        "target_url", "message_url", "report_type", "template_name", "route", "sample_count"
    )):
        await call.answer("فيه خطوة ناقصة. ابدأ من جديد.", show_alert=True)
        return
    u = call.from_user
    sim_id = await save_simulation(
        u.id, u.username, data["target_url"], data["message_url"],
        data["report_type"], data["template_name"], data["route"], data["sample_count"]
    )
    await state.clear()
    await call.message.edit_text(
        "✅ <b>اكتملت المحاكاة</b>\n\n"
        f"رقم التجربة: <code>#{sim_id}</code>\n"
        f"التصنيف: {data['report_type']}\n"
        f"مسار المعالجة: {data['route']}\n"
        f"الحالات التعليمية: {data['sample_count']}\n"
        "حالة الإرسال: <b>لم يتم إرسال بلاغات</b>\n"
        "النتيجة: تم إنشاء سجل تعليمي بنجاح.",
        reply_markup=main_menu()
    )
    await call.answer("تم حفظ تقرير المحاكاة")

@dp.message(Command("stats"))
async def stats(message: Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("هذا الأمر مخصص للمشرف.")
        return
    count = await get_user_count()
    await message.answer(f"عدد الطلاب الذين لديهم تجارب محفوظة: {count}")

async def main():
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_YOUR_TELEGRAM_BOT_TOKEN_HERE":
        raise RuntimeError("ضع BOT_TOKEN داخل ملف .env أولاً.")
    await init_db()
    bot = Bot(BOT_TOKEN)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
