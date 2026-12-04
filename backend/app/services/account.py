"""Akkauntni butunlay o'chirish (Google Play talabi: ilova ichidan va veb-sahifadan).

Foydalanuvchi qatori o'chiriladi — unga bog'liq hamma narsa bazaning o'zida (ON DELETE CASCADE) ketadi:
profil, sessiyalar, guruhlar va a'zoliklar, vazifalar, topshirilgan ishlar, chat, XP, nishonlar,
murojaatlar, tarif va to'lov so'rovlari. Diskdagi fayllar (avatar, kitoblar, vazifa va ish rasmlari)
alohida o'chiriladi. Boshqalarning yozuvlaridagi havola (masalan, "kim sovg'a qilgan") NULL bo'ladi.
"""

import logging
import uuid

from sqlalchemy import delete, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Forbidden
from app.models import Assignment, AssignmentImage, Book, Role, Submission, SubmissionFile, User
from app.services.storage import get_storage

log = logging.getLogger(__name__)


async def _file_keys(db: AsyncSession, user: User) -> list[str]:
    keys: list[str] = [user.avatar_key] if user.avatar_key else []
    own_assignments = select(Assignment.id).where(Assignment.teacher_id == user.id)
    keys += await db.scalars(select(Book.file_key).where(Book.teacher_id == user.id))
    keys += await db.scalars(select(AssignmentImage.file_key).where(AssignmentImage.assignment_id.in_(own_assignments)))
    keys += await db.scalars(
        select(SubmissionFile.file_key)
        .join(Submission, Submission.id == SubmissionFile.submission_id)
        .where(or_(Submission.student_id == user.id, Submission.assignment_id.in_(own_assignments)))
    )
    return [k for k in keys if k]


async def delete_account(db: AsyncSession, user: User) -> None:
    if user.role == Role.ADMIN:
        raise Forbidden("ADMIN_DELETE", "Admin akkaunti ilovadan o'chirilmaydi")
    user_id: uuid.UUID = user.id
    keys = await _file_keys(db, user)

    sqlite = db.bind.dialect.name == "sqlite"
    if sqlite:
        # SQLite (lokal/test) bog'liq qatorlarni faqat shu sozlama yoqilganda o'chiradi.
        # PRAGMA tranzaksiya ichida ishlamaydi — avval ochiq tranzaksiyani yopamiz
        await db.commit()
        await db.execute(text("PRAGMA foreign_keys=ON"))
    try:
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
    finally:
        if sqlite:
            await db.execute(text("PRAGMA foreign_keys=OFF"))
            await db.commit()
    db.expunge_all()

    storage = get_storage()
    for key in keys:
        try:
            await storage.adelete(key)
        except Exception:  # noqa: BLE001 — fayl yo'qligi akkaunt o'chishiga to'sqinlik qilmasin
            log.warning("Fayl o'chmadi: %s", key)
    log.info("Akkaunt o'chirildi: %s (%d ta fayl)", user_id, len(keys))
