"""
reporter.py — بلاغ واحد مشروع على قناة واحدة، من جلسة المالك فقط.
================================================================

مبني على منطق السكربت الذي راجعناه، بنفس قيوده:
- بلاغ واحد لكل قناة، مع قفل يمنع التكرار.
- أدلة (روابط منشورات) تُتحقق أنها تخصّ القناة المستهدفة وأنها موجودة فعلاً
  في الجلسة، وتُقارن أوقاتها بتاريخ الرسالة الحقيقي.
- جلسة واحدة ثابتة يصنعها المالك بنفسه (gen_session.py) وتُمرَّر عبر
  REPORT_SESSION. لا جمع أرقام أو أكواد من أحد.

ReportPeerRequest يبلّغ عن القناة بنص الرسالة؛ أرقام الرسائل تُدرج داخل النص
ولا تُرفع صور إلى Telegram.
"""

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from telethon import TelegramClient, functions
from telethon.sessions import StringSession
from telethon.errors import (
    ChannelPrivateError,
    ChatAdminRequiredError,
    FloodWaitError,
    RPCError,
    UserNotParticipantError,
    UsernameInvalidError,
    UsernameNotOccupiedError,
)
from telethon.tl import types

STATE_FILE = os.getenv("REPORT_STATE_FILE", "reported_channels.json")
EVIDENCE_DIR = os.getenv("REPORT_EVIDENCE_DIR", "report_evidence")
ALLOWED_TG_HOSTS = {
    "t.me", "www.t.me", "telegram.me", "www.telegram.me",
    "telegram.dog", "www.telegram.dog",
}
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_]{5,32}$")
RESERVED_NON_CHANNEL_SLUGS = {"c", "s", "joinchat"}


class ExecutionOutcome(str, Enum):
    AUTH_REQUIRED = "AUTH_REQUIRED"
    TELEGRAM_ERROR = "TELEGRAM_ERROR"
    TRUE = "True"
    FALSE = "False"
    UNKNOWN = "UNKNOWN"
    SKIPPED = "SKIPPED"


@dataclass
class EvidenceItem:
    post_url: str
    published_at: str
    summary: str
    message_id: int | None = None
    target_username: str | None = None
    target_raw_channel_id: int | None = None
    matches_target_channel: bool = False
    verified_in_session: bool | None = None
    published_at_verified_by_api: bool = False
    session_verification_note: str = "Pending session check"
    validation_note: str = ""


@dataclass
class ParsedChannelTarget:
    raw_input: str
    lookup_ref: str | types.PeerChannel
    normalized_key: str
    is_private_link: bool = False
    raw_channel_id: int | None = None


@dataclass
class ReportInput:
    """المدخلات المنظّمة لبلاغ واحد."""
    channel: str
    category: str = "Other"
    title: str = "Target Channel"
    description: str = "Policy violation reported."
    harm: str = "Potential harm and policy impact."
    # كل عنصر: (post_url, published_at, summary)
    posts: list[tuple[str, str, str]] = field(default_factory=list)
    strict_evidence: bool = True
    verify_posts: bool = True


# ----------------------------- تحليل الروابط -----------------------------

def normalize_username(raw_user: str) -> str:
    s = raw_user.strip()
    if s.startswith("@@"):
        raise ValueError(f"صيغة اسم مستخدم غير صالحة (تكرار @): {raw_user}")
    if s.startswith("@"):
        s = s[1:]
    if s.lower() in RESERVED_NON_CHANNEL_SLUGS or s.startswith("+"):
        raise ValueError(f"المدخل ليس اسم مستخدم قناة صالحاً: {raw_user}")
    if not USERNAME_REGEX.fullmatch(s):
        raise ValueError(
            f"اسم المستخدم غير صالح (5-32 حرفاً/رقماً/شرطة سفلية): {raw_user}"
        )
    return f"@{s.lower()}"


def _parse_tg_url(url: str) -> list[str] | None:
    raw = url.strip()
    if not raw or any(ch.isspace() for ch in raw):
        return None
    candidate = raw if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw) else f"https://{raw}"
    parsed = urlparse(candidate)
    if parsed.scheme.lower() not in {"http", "https"}:
        return None
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_TG_HOSTS:
        return None
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        return None
    return [seg for seg in parsed.path.split("/") if seg]


def parse_raw_private_channel_id(token: str) -> int:
    if not token.isdigit():
        raise ValueError(f"معرف القناة في /c/ يجب أن يكون رقماً موجباً: {token}")
    num = int(token)
    if num <= 0:
        raise ValueError("معرف القناة في /c/ يجب أن يكون أكبر من صفر.")
    return num


def parse_channel_target(raw_ref: str) -> ParsedChannelTarget:
    ref = raw_ref.strip()
    if not ref:
        raise ValueError("رابط أو معرف القناة فارغ.")

    segments = _parse_tg_url(ref)
    if segments is not None:
        if segments and segments[0] == "c":
            if len(segments) not in {2, 3}:
                raise ValueError(f"مسار /c/ غير صالح أو فيه أجزاء زائدة: {ref}")
            if len(segments) == 3 and not segments[2].isdigit():
                raise ValueError(f"معرف الرسالة في /c/ غير رقمي: {ref}")
            raw_num = parse_raw_private_channel_id(segments[1])
            return ParsedChannelTarget(
                raw_input=ref,
                lookup_ref=types.PeerChannel(raw_num),
                normalized_key=f"priv_c:{raw_num}",
                is_private_link=True,
                raw_channel_id=raw_num,
            )
        if len(segments) == 1:
            uname = normalize_username(segments[0])
            return ParsedChannelTarget(ref, uname, f"user:{uname}")
        if len(segments) == 2 and segments[0] == "s":
            uname = normalize_username(segments[1])
            return ParsedChannelTarget(ref, uname, f"user:{uname}")
        raise ValueError(f"مسار رابط Telegram غير مدعوم (روابط الدعوة +hash/joinchat): {ref}")

    uname = normalize_username(ref)
    return ParsedChannelTarget(ref, uname, f"user:{uname}")


def inspect_post_url_and_match(url: str, target: ParsedChannelTarget) -> dict[str, Any]:
    segments = _parse_tg_url(url)
    base = {
        "target_username": None, "target_raw_channel_id": None,
        "message_id": None, "matches_target_channel": False,
    }
    if not segments:
        return {**base, "validation_note": "Invalid or unsupported URL"}

    if segments[0] == "c":
        if len(segments) != 3 or not segments[1].isdigit() or not segments[2].isdigit():
            return {**base, "validation_note": "Invalid /c/ post URL (must be /c/<id>/<msg_id>)"}
        raw_ch = parse_raw_private_channel_id(segments[1])
        msg_id = int(segments[2])
        if msg_id <= 0:
            return {**base, "target_raw_channel_id": raw_ch,
                    "validation_note": "Message ID must be positive"}
        matches = target.is_private_link and (target.raw_channel_id == raw_ch)
        return {
            "target_username": None, "target_raw_channel_id": raw_ch,
            "message_id": msg_id, "matches_target_channel": matches,
            "validation_note": ("Matches target private channel" if matches
                                else f"MISMATCH: {raw_ch} != {target.raw_channel_id}"),
        }

    user_tok = msg_tok = None
    if len(segments) == 2 and segments[0] not in RESERVED_NON_CHANNEL_SLUGS and segments[1].isdigit():
        user_tok, msg_tok = segments[0], segments[1]
    elif (len(segments) == 3 and segments[0] == "s"
          and segments[1] not in RESERVED_NON_CHANNEL_SLUGS and segments[2].isdigit()):
        user_tok, msg_tok = segments[1], segments[2]

    if user_tok is not None and msg_tok is not None:
        try:
            post_user = normalize_username(user_tok)
        except ValueError as err:
            return {**base, "validation_note": f"Invalid username in post URL: {err}"}
        msg_id = int(msg_tok)
        if msg_id <= 0:
            return {**base, "target_username": post_user,
                    "validation_note": "Message ID must be positive"}
        matches = (not target.is_private_link) and (target.lookup_ref == post_user)
        return {
            "target_username": post_user, "target_raw_channel_id": None,
            "message_id": msg_id, "matches_target_channel": matches,
            "validation_note": ("Matches target public channel" if matches
                                else f"MISMATCH: {post_user} != {target.lookup_ref}"),
        }

    return {**base, "validation_note": "URL does not match a supported post URL"}


# ----------------------------- التصنيف والنتيجة -----------------------------

def resolve_reason_type(category: str):
    normalized = category.strip().lower()
    mapping: dict[str, Any] = {
        "personal data": getattr(types, "InputReportReasonPersonalDetails", None),
        "personal details": getattr(types, "InputReportReasonPersonalDetails", None),
        "violence": getattr(types, "InputReportReasonViolence", None),
        "child abuse": getattr(types, "InputReportReasonChildAbuse", None),
        "copyright": getattr(types, "InputReportReasonCopyright", None),
        "spam": getattr(types, "InputReportReasonSpam", None),
        "fake": getattr(types, "InputReportReasonFake", None),
        "pornography": getattr(types, "InputReportReasonPornography", None),
        "illegal drugs": getattr(types, "InputReportReasonIllegalDrugs", None),
        "geo irrelevant": getattr(types, "InputReportReasonGeoIrrelevant", None),
        "illegal content": getattr(types, "InputReportReasonOther", None),
        "other": getattr(types, "InputReportReasonOther", None),
    }
    chosen = mapping.get(normalized)
    if chosen is None:
        fallback = getattr(types, "InputReportReasonOther", None)
        if fallback is None:
            raise RuntimeError("تعذر العثور على InputReportReason في إصدار Telethon المثبت.")
        return fallback()
    return chosen()


def classify_api_response(result: Any) -> tuple[ExecutionOutcome, str]:
    if isinstance(result, bool):
        return (ExecutionOutcome.TRUE if result else ExecutionOutcome.FALSE), f"bool={result}"
    return ExecutionOutcome.UNKNOWN, f"unverified_response_type={type(result).__name__}"


def _parse_user_published_at(raw_ts: str) -> datetime | None:
    s = raw_ts.strip()
    if not s or s.lower() == "unknown time":
        return None
    normalized = re.sub(r"\s*utc\s*$", "", s, flags=re.I).strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# ----------------------------- التحقق عبر الجلسة -----------------------------

async def verify_channel_entity_and_access(client, target: ParsedChannelTarget):
    dialogs_refreshed = False
    try:
        input_entity = await client.get_input_entity(target.lookup_ref)
    except ValueError:
        if not target.is_private_link:
            raise
        await client.get_dialogs()
        dialogs_refreshed = True
        input_entity = await client.get_input_entity(target.lookup_ref)

    resolved = await client.get_entity(input_entity)
    is_channel = isinstance(resolved, types.Channel)
    meta = {
        "resolved_entity_type": type(resolved).__name__,
        "is_channel": is_channel,
        "is_broadcast_channel": bool(getattr(resolved, "broadcast", False)),
        "dialogs_refreshed_for_private": dialogs_refreshed,
    }
    if not is_channel:
        raise ValueError(f"الكيان من نوع {type(resolved).__name__} وليس قناة.")
    return input_entity, meta


async def verify_evidence_in_session(client, entity, evidence: list[EvidenceItem],
                                     strict: bool, tolerance_seconds: int = 120) -> None:
    for item in evidence:
        item.published_at_verified_by_api = False
        if item.message_id is None:
            item.verified_in_session = False
            item.session_verification_note = "Missing numeric message_id"
            if strict:
                raise ValueError(f"معرف الرسالة غير صالح: {item.post_url}")
            continue

        msg = await client.get_messages(entity, ids=item.message_id)
        if msg is None:
            item.verified_in_session = False
            item.session_verification_note = f"Message {item.message_id} not found in session"
            if strict:
                raise ValueError(f"تعذر العثور على الرسالة {item.message_id}: {item.post_url}")
            continue

        item.verified_in_session = True
        parsed = _parse_user_published_at(item.published_at)
        if parsed is None:
            item.session_verification_note = f"published_at '{item.published_at}' could not be parsed"
            if strict:
                raise ValueError(f"تعذر تحليل تاريخ النشر '{item.published_at}' للرسالة {item.message_id}.")
            continue

        msg_dt = getattr(msg, "date", None)
        if isinstance(msg_dt, datetime):
            msg_utc = msg_dt.astimezone(timezone.utc) if msg_dt.tzinfo else msg_dt.replace(tzinfo=timezone.utc)
            diff = abs((msg_utc - parsed).total_seconds())
            if diff <= tolerance_seconds:
                item.published_at_verified_by_api = True
                item.session_verification_note = f"verified; date matches (diff={int(diff)}s)"
            else:
                item.session_verification_note = (
                    f"date mismatch (msg={msg_utc.isoformat()}, user={parsed.isoformat()})"
                )
                if strict:
                    raise ValueError(f"تاريخ النشر للرسالة {item.message_id} لا يطابق تاريخ Telegram.")
        else:
            item.session_verification_note = "msg.date unavailable"
            if strict:
                raise ValueError(f"تعذر التحقق من تاريخ الرسالة {item.message_id}.")


# ----------------------------- بناء النص والحالة -----------------------------

def build_report_message(data: ReportInput, evidence: list[EvidenceItem],
                         channel_meta: dict | None = None) -> str:
    lines = []
    for idx, item in enumerate(evidence, start=1):
        lines.append(
            f"{idx}. {item.post_url} | At: {item.published_at} | "
            f"DateVerified: {item.published_at_verified_by_api} | {item.summary} | "
            f"Match: {item.matches_target_channel} | InSession: {item.verified_in_session}"
        )
    block = "\n".join(lines) if lines else "No post URLs provided."
    entity_note = ""
    if channel_meta:
        entity_note = (f"Resolved: {channel_meta.get('resolved_entity_type')} "
                       f"(broadcast={channel_meta.get('is_broadcast_channel')})\n")
    return (
        f"Subject: Policy Violation Report - {data.title} ({data.channel})\n\n"
        f"Channel: {data.title} ({data.channel})\n{entity_note}"
        f"Category: {data.category}\n\n"
        f"Description:\n{data.description}\n\n"
        f"Referenced Posts & Evidence:\n{block}\n\n"
        f"Harm / Impact:\n{data.harm}\n\n"
        f"Please review the channel and referenced content and take appropriate action."
    )


def _atomic_write_json(path: str, data: dict) -> str:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        raise
    return path


def load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {}
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state: dict) -> None:
    _atomic_write_json(STATE_FILE, state)


def save_evidence_bundle(data: ReportInput, target: ParsedChannelTarget,
                         evidence: list[EvidenceItem], report_text: str,
                         channel_meta: dict | None = None) -> str:
    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", target.normalized_key)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = os.path.join(EVIDENCE_DIR, f"evidence_{safe}_{ts}.json")
    channel_dict = asdict(target)
    channel_dict["lookup_ref"] = str(target.lookup_ref)
    bundle = {
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
        "note": "ReportPeerRequest reports the peer with message text; no images uploaded.",
        "channel": channel_dict,
        "channel_session_meta": channel_meta,
        "category": data.category,
        "description": data.description,
        "harm": data.harm,
        "evidence": [asdict(e) for e in evidence],
        "report_text": report_text,
    }
    return _atomic_write_json(path, bundle)


# ----------------------------- نقطة الدخول -----------------------------

async def execute_report(data: ReportInput, session_string: str,
                         api_id: int, api_hash: str) -> str:
    """ينفّذ بلاغاً واحداً على قناة واحدة من جلسة المالك، مع قفل ضد التكرار."""
    target = parse_channel_target(data.channel)

    evidence: list[EvidenceItem] = []
    for post_url, published_at, summary in data.posts:
        info = inspect_post_url_and_match(post_url, target)
        if data.strict_evidence and not info["matches_target_channel"]:
            raise ValueError(
                f"رابط الدليل لا يطابق القناة ({target.raw_input}): "
                f"{post_url} -> {info['validation_note']}"
            )
        evidence.append(EvidenceItem(
            post_url=post_url,
            published_at=published_at or "Unknown time",
            summary=summary or "Referenced post",
            message_id=info["message_id"],
            target_username=info["target_username"],
            target_raw_channel_id=info["target_raw_channel_id"],
            matches_target_channel=info["matches_target_channel"],
            validation_note=info["validation_note"],
        ))

    if not evidence:
        raise ValueError("لا بلاغ بدون دليل: أضف رابط منشور واحداً على الأقل.")

    state = load_state()
    key = target.normalized_key
    prev = state.get(key)
    if prev and prev.get("locked_against_repeat") is True:
        return (f"[SKIPPED] القناة ({target.raw_input}) مقفلة ضد التكرار "
                f"(الحالة: {prev.get('outcome')}).")

    reason_obj = resolve_reason_type(data.category)
    invoke_started = False
    client = TelegramClient(StringSession(session_string), api_id, api_hash)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            state[key] = {"raw_input": target.raw_input, "outcome": ExecutionOutcome.AUTH_REQUIRED.value,
                          "locked_against_repeat": False,
                          "attempted_at_utc": datetime.now(timezone.utc).isoformat()}
            save_state(state)
            return "Execution outcome: AUTH_REQUIRED\nالجلسة غير مصادق عليها — أعد توليد REPORT_SESSION."

        try:
            entity, channel_meta = await verify_channel_entity_and_access(client, target)
            if data.verify_posts:
                await verify_evidence_in_session(client, entity, evidence, data.strict_evidence)
        except FloodWaitError as e:
            wait = getattr(e, "seconds", None)
            state[key] = {"raw_input": target.raw_input, "outcome": ExecutionOutcome.TELEGRAM_ERROR.value,
                          "flood_wait_seconds": wait, "locked_against_repeat": False}
            save_state(state)
            return f"Execution outcome: TELEGRAM_ERROR\nFLOOD_WAIT {wait}s"
        except (ChannelPrivateError, UserNotParticipantError, ChatAdminRequiredError,
                UsernameNotOccupiedError, UsernameInvalidError) as e:
            state[key] = {"raw_input": target.raw_input, "outcome": ExecutionOutcome.TELEGRAM_ERROR.value,
                          "api_details": f"{type(e).__name__}", "locked_against_repeat": False}
            save_state(state)
            return f"Execution outcome: TELEGRAM_ERROR\n{type(e).__name__}: {e}"
        except ValueError as e:
            state[key] = {"raw_input": target.raw_input, "outcome": ExecutionOutcome.UNKNOWN.value,
                          "api_details": repr(e), "locked_against_repeat": False}
            save_state(state)
            return f"Execution outcome: UNKNOWN\nفشل التحقق: {e}"

        report_text = build_report_message(data, evidence, channel_meta)
        evidence_path = save_evidence_bundle(data, target, evidence, report_text, channel_meta)

        state[key] = {"raw_input": target.raw_input, "in_flight": True,
                      "attempted_at_utc": datetime.now(timezone.utc).isoformat(),
                      "locked_against_repeat": False, "outcome": None,
                      "evidence_bundle": evidence_path}
        save_state(state)

        invoke_started = True
        result = await client(functions.account.ReportPeerRequest(
            peer=entity, reason=reason_obj, message=report_text,
        ))
        outcome, details = classify_api_response(result)
        lock = outcome in {ExecutionOutcome.TRUE, ExecutionOutcome.FALSE, ExecutionOutcome.UNKNOWN}
        state[key].update({
            "in_flight": False, "outcome": outcome.value, "api_details": details,
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "locked_against_repeat": lock,
        })
        save_state(state)
        return (f"Execution outcome: {outcome.value}\nAPI details: {details}\n"
                f"Evidence bundle: {evidence_path}\n"
                f"ملاحظة: استجابة الخادم تسجيل فقط، ولا تثبت مراجعة أو قراراً من Telegram.")

    except FloodWaitError as e:
        wait = getattr(e, "seconds", None)
        state.setdefault(key, {"raw_input": target.raw_input}).update(
            {"in_flight": False, "outcome": ExecutionOutcome.TELEGRAM_ERROR.value,
             "flood_wait_seconds": wait, "locked_against_repeat": invoke_started})
        save_state(state)
        return f"Execution outcome: TELEGRAM_ERROR\nFLOOD_WAIT {wait}s"
    except RPCError as e:
        state.setdefault(key, {"raw_input": target.raw_input}).update(
            {"in_flight": False, "outcome": ExecutionOutcome.TELEGRAM_ERROR.value,
             "api_details": f"{type(e).__name__}: {e}", "locked_against_repeat": invoke_started})
        save_state(state)
        return f"Execution outcome: TELEGRAM_ERROR\n{type(e).__name__}: {e}"
    except Exception as e:
        state.setdefault(key, {"raw_input": target.raw_input}).update(
            {"in_flight": False, "outcome": ExecutionOutcome.UNKNOWN.value,
             "api_details": repr(e), "locked_against_repeat": invoke_started})
        save_state(state)
        return f"Execution outcome: UNKNOWN\n{type(e).__name__}: {e} (invoke_started={invoke_started})"
    finally:
        if client.is_connected():
            await client.disconnect()
