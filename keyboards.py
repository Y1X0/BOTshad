from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

def kb(rows):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=label, callback_data=data) for label, data in row]
        for row in rows
    ])

def main_menu():
    return kb([
        [("🧪 ابدأ محاكاة جديدة", "new_sim")],
        [("📚 أنواع البلاغات", "types"), ("🧩 Internal / External", "routes")],
        [("👤 حسابي", "profile"), ("ℹ️ عن المختبر", "about")],
    ])

def back_menu():
    return kb([[("⬅️ القائمة الرئيسية", "home")]])

def type_menu():
    return kb([
        [("Spam", "type:Spam"), ("Violence", "type:Violence")],
        [("Pornography", "type:Pornography"), ("Child Abuse", "type:Child Abuse")],
        [("Copyright", "type:Copyright"), ("Fake / Impersonation", "type:Fake")],
        [("Illegal Drugs", "type:Illegal Drugs"), ("Personal Details", "type:Personal Details")],
        [("Geo Irrelevant", "type:Geo Irrelevant"), ("Other", "type:Other")],
        [("⬅️ رجوع", "home")],
    ])

def template_menu():
    return kb([
        [("قالب مختصر", "template:مختصر")],
        [("قالب تفصيلي", "template:تفصيلي")],
        [("قالب قائم على الأدلة", "template:قائم على الأدلة")],
        [("⬅️ رجوع", "types")],
    ])

def route_menu():
    return kb([
        [("Internal — معالجة داخل المختبر", "route:Internal")],
        [("External — تكامل خارجي افتراضي", "route:External")],
        [("⬅️ رجوع", "home")],
    ])

def count_menu():
    return kb([
        [("5 حالات", "count:5"), ("10 حالات", "count:10")],
        [("20 حالة", "count:20"), ("50 حالة", "count:50")],
        [("⬅️ رجوع", "home")],
    ])

def confirm_menu():
    return kb([
        [("▶️ إنشاء تقرير المحاكاة", "run_sim")],
        [("إلغاء", "home")],
    ])
