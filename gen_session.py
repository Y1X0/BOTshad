"""
مولّد جلسة المالك — يُشغَّل مرة واحدة على جهاز المالك فقط.
=========================================================

هذا السكربت لتسجيل دخول حسابك أنت (المالك) محلياً على جهازك، وإنتاج
StringSession تضعها في متغيّر البيئة REPORT_SESSION للبوت.

لماذا هنا وليس داخل البوت؟
- البوت لا يطلب رقم هاتف ولا كود تسجيل دخول من أحد، ولا ينشئ جلسات لأي
  شخص. الجلسة يصنعها المالك بنفسه على جهازه، ثم يسلّمها للبوت كنص جاهز.
- استخدم حسابك الشخصي فقط. لا تُدخل هنا رقم أو كود حساب شخص آخر.

التشغيل:
    pip install telethon
    export TG_API_ID=...        # من my.telegram.org
    export TG_API_HASH=...
    python gen_session.py

انسخ السطر الطويل الذي يُطبع وضعه في .env باسم REPORT_SESSION،
مع API_ID و API_HASH نفسهما.
"""

import os

from telethon.sync import TelegramClient
from telethon.sessions import StringSession


def main() -> None:
    api_id = os.getenv("TG_API_ID", "").strip()
    api_hash = os.getenv("TG_API_HASH", "").strip()

    if not api_id.isdigit() or not api_hash:
        raise SystemExit(
            "ضع TG_API_ID (رقم) و TG_API_HASH في متغيّرات البيئة أولاً "
            "(من my.telegram.org)."
        )

    print("سيُطلب منك رقم هاتفك ثم الكود الذي يصلك داخل Telegram.")
    print("استخدم حسابك أنت فقط. لا تُدخل بيانات حساب شخص آخر.\n")

    with TelegramClient(StringSession(), int(api_id), api_hash) as client:
        me = client.get_me()
        session_str = client.session.save()
        name = getattr(me, "first_name", "") or ""
        username = getattr(me, "username", None)

        print("\n================= تم تسجيل الدخول =================")
        print(f"الحساب: {name}" + (f" (@{username})" if username else ""))
        print("\nضع هذا في .env باسم REPORT_SESSION (سطر واحد):\n")
        print(session_str)
        print("\n==================================================")
        print("احتفظ به سراً تماماً — من يملكه يملك وصولاً كاملاً لحسابك.")


if __name__ == "__main__":
    main()
