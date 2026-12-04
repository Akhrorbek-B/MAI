"""Google Play talablari: akkauntni o'chirish, shikoyat, bloklash, tekshiruvchi akkaunti, huquqiy sahifalar."""

from datetime import timedelta
import uuid

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db import session as db_session
from app.models import Conversation, GroupMember, OtpCode, StudentProfile, SupportMessage, User
from app.services.storage import get_storage
from tests.conftest import make_student, make_teacher
from tests.test_chat import _setup


async def _count(model, *where) -> int:
    async with db_session.get_sessionmaker()() as db:
        return await db.scalar(select(func.count()).select_from(model).where(*where))


async def _rewind_otp() -> None:
    """Qayta yuborish oralig'i (60 s) testni kuttirmasin: kodlar vaqtini orqaga suramiz."""
    async with db_session.get_sessionmaker()() as db:
        for otp in await db.scalars(select(OtpCode)):
            otp.created_at = otp.created_at - timedelta(minutes=2)
        await db.commit()


async def test_student_deletes_account_in_app(client, tmp_path):
    t, s, g, t_id, s_id = await _setup(client)
    # Avatar diskda bor — o'chirilgach fayl ham yo'qolishi kerak
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
    r = await client.post("/api/v1/me/avatar", files={"file": ("a.png", png, "image/png")}, headers=s)
    assert r.status_code == 200, r.text
    async with db_session.get_sessionmaker()() as db:
        avatar_key = (await db.get(User, uuid.UUID(s_id))).avatar_key
    assert get_storage().path_of(avatar_key).is_file()
    conv = (await client.post(f"/api/v1/chats/with/{s_id}", headers=t)).json()
    await client.post(f"/api/v1/chats/{conv['id']}/messages", json={"text": "Salom"}, headers=t)

    r = await client.delete("/api/v1/me", headers=s)
    assert r.status_code == 200, r.text

    assert await _count(User, User.id == uuid.UUID(s_id)) == 0
    assert await _count(StudentProfile) == 0
    assert await _count(GroupMember) == 0
    assert await _count(Conversation) == 0
    assert not get_storage()._path(avatar_key).is_file()
    # Eski token endi ishlamaydi
    assert (await client.get("/api/v1/me", headers=s)).status_code == 401
    # Ustoz va guruh joyida
    assert (await client.get("/api/v1/me", headers=t)).status_code == 200
    assert (await client.get(f"/api/v1/groups/{g['id']}/members", headers=t)).json() == []


async def test_teacher_deletion_removes_groups(client):
    t, s, g, t_id, s_id = await _setup(client)
    assert (await client.delete("/api/v1/me", headers=t)).status_code == 200
    assert await _count(User, User.role == "teacher") == 0
    assert await _count(GroupMember) == 0
    # O'quvchi akkaunti qoladi
    assert (await client.get("/api/v1/me", headers=s)).status_code == 200


async def test_delete_account_from_web_with_email_code(client):
    email = "webdelete@example.com"
    r = await client.post("/api/v1/auth/email/request", json={"email": email})
    v = (await client.post("/api/v1/auth/email/verify", json={"email": email, "code": r.json()["dev_code"]})).json()
    r = await client.post("/api/v1/auth/register/student", json={
        "registration_token": v["registration_token"], "first_name": "Ali", "last_name": "Valiyev",
        "birth_date": "2012-05-14"})
    assert r.status_code == 201, r.text
    assert await _count(User, User.email == email) == 1

    await _rewind_otp()
    code = (await client.post("/api/v1/auth/email/request", json={"email": email})).json()["dev_code"]
    # Noto'g'ri kod bilan o'chmaydi
    bad = "000000" if code != "000000" else "111111"
    assert (await client.post("/api/v1/auth/delete-account", json={"email": email, "code": bad})).status_code == 400
    r = await client.post("/api/v1/auth/delete-account", json={"email": email, "code": code})
    assert r.status_code == 200, r.text
    assert await _count(User, User.email == email) == 0


async def test_delete_account_requires_target(client):
    r = await client.post("/api/v1/auth/delete-account", json={"code": "123456"})
    assert r.status_code == 422


async def test_review_account_uses_fixed_code_without_delivery(client, monkeypatch):
    sent: list[str] = []

    class Mailer:
        async def send(self, to, subject, text, html):
            sent.append(to)

    monkeypatch.setattr("app.api.routes.auth.get_mailer", lambda: Mailer())
    monkeypatch.setattr(get_settings(), "review_accounts", "Review@MentorAI.uz=482915")
    for _ in range(3):  # bir necha tekshiruvchi — manzil limiti qo'llanmaydi
        r = await client.post("/api/v1/auth/email/request", json={"email": "review@mentorai.uz"})
        assert r.status_code == 200, r.text
        r = await client.post("/api/v1/auth/email/verify", json={"email": "review@mentorai.uz", "code": "482915"})
        assert r.status_code == 200, r.text
        await _rewind_otp()
    assert sent == []
    # Oddiy manzilga kod yuboriladi
    await client.post("/api/v1/auth/email/request", json={"email": "someone@example.com"})
    assert sent == ["someone@example.com"]


async def test_block_and_unblock_chat(client):
    t, s, _, t_id, s_id = await _setup(client)
    conv = (await client.post(f"/api/v1/chats/with/{t_id}", headers=s)).json()
    cid = conv["id"]

    r = await client.post(f"/api/v1/chats/{cid}/block", headers=s)
    assert r.status_code == 200 and r.json()["blocked"] and r.json()["blocked_by_me"] and not r.json()["can_send"]
    # Ustoz ham yoza olmaydi va blokni ocholmaydi
    t_view = (await client.get(f"/api/v1/chats/{cid}", headers=t)).json()
    assert t_view["blocked"] and not t_view["blocked_by_me"] and not t_view["can_send"]
    r = await client.post(f"/api/v1/chats/{cid}/messages", json={"text": "Salom"}, headers=t)
    assert r.status_code == 403 and r.json()["error"]["code"] == "CHAT_BLOCKED"
    assert (await client.post(f"/api/v1/chats/{cid}/unblock", headers=t)).status_code == 403

    r = await client.post(f"/api/v1/chats/{cid}/unblock", headers=s)
    assert r.status_code == 200 and not r.json()["blocked"] and r.json()["can_send"]
    assert (await client.post(f"/api/v1/chats/{cid}/messages", json={"text": "Salom"}, headers=t)).status_code == 201


async def test_report_chat_message_uses_server_text(client):
    t, s, _, t_id, s_id = await _setup(client)
    conv = (await client.post(f"/api/v1/chats/with/{s_id}", headers=t)).json()
    msg = (await client.post(f"/api/v1/chats/{conv['id']}/messages", json={"text": "Asl xabar"}, headers=t)).json()

    r = await client.post("/api/v1/reports", json={
        "kind": "chat", "reason": "offensive", "comment": "Yoqmadi", "conversation_id": conv["id"],
        "message_id": msg["id"], "content": "Soxta matn"}, headers=s)
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "report_chat"
    assert "Asl xabar" in r.json()["text"] and "Soxta matn" not in r.json()["text"] and "Yoqmadi" in r.json()["text"]
    # O'z xabarini "boshqaning xabari" deb shikoyat qilib bo'lmaydi
    r = await client.post("/api/v1/reports", json={
        "kind": "chat", "reason": "spam", "conversation_id": conv["id"], "message_id": msg["id"]}, headers=t)
    assert r.status_code == 404
    # Begona suhbat ustidan shikoyat — topilmaydi
    other = await make_student(client, "Bek", "Karimov")
    r = await client.post("/api/v1/reports", json={"kind": "chat", "reason": "spam", "conversation_id": conv["id"]},
                          headers=other)
    assert r.status_code == 404


async def test_report_ai_answer_goes_to_admin_inbox(client):
    t = await make_teacher(client)
    r = await client.post("/api/v1/reports", json={
        "kind": "ai", "reason": "wrong", "source": "assistant", "content": "AI javobi matni"}, headers=t)
    assert r.status_code == 201, r.text
    assert await _count(SupportMessage, SupportMessage.kind == "report_ai") == 1
    assert "AI javobi matni" in r.json()["text"] and "AI yordamchi" in r.json()["text"]


async def test_legal_pages_are_public(client):
    for path, needle in (("/privacy", "Maxfiylik siyosati"), ("/terms", "Foydalanish shartlari"),
                         ("/delete-account", "/auth/delete-account")):
        r = await client.get(path)
        assert r.status_code == 200 and needle in r.text
        assert "{{" not in r.text
