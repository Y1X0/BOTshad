import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "report_lab.db")
ADMIN_IDS = {
    int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}

# --- أمر البلاغ الحقيقي (للمالك فقط) ---------------------------------------
# جلسة حساب المالك، تُولَّد محلياً بـ gen_session.py على جهاز المالك ثم تُوضع هنا.
# البوت لا يطلب رقماً أو كوداً من أحد؛ هذه الجلسة الوحيدة التي يبلّغ منها.
API_ID = int(os.getenv("API_ID", "0") or "0")
API_HASH = os.getenv("API_HASH", "").strip()
REPORT_SESSION = os.getenv("REPORT_SESSION", "").strip()


def report_ready() -> bool:
    """البلاغ الحقيقي متاح فقط إذا اكتملت جلسة المالك ومفاتيحه."""
    return bool(API_ID and API_HASH and REPORT_SESSION and ADMIN_IDS)
