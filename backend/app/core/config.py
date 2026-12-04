from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    environment: Literal["development", "production", "test"] = "development"
    database_url: str = "postgresql+asyncpg://mentor:mentor@localhost:5432/mentor_ai"
    db_pool_size: int = 10
    db_max_overflow: int = 10

    jwt_secret: str = "dev-jwt-secret-only-for-local-development-000"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 60
    registration_token_minutes: int = 20

    otp_secret: str = "dev-otp-secret-only-for-local-development-000"
    otp_length: int = 6
    otp_ttl_seconds: int = 180
    otp_resend_seconds: int = 60
    otp_max_attempts: int = 5
    otp_max_per_phone_hour: int = 5
    otp_max_per_ip_hour: int = 20
    otp_dev_echo: bool = False
    # Google Play tekshiruvchisi uchun doimiy kodli akkauntlar: "review@mentorai.uz=482915,+998900000001=482915".
    # Shu manzillarga kod yuborilmaydi, so'rov limiti qo'llanmaydi. Ilova Play'dan o'tgach bo'shatish mumkin
    review_accounts: str = ""
    # Maxfiylik siyosati va akkaunt o'chirish sahifalaridagi aloqa emaili (bo'sh bo'lsa — ilovadagi "Yordam")
    support_email: str = ""

    # disabled: SMS provayder ulanmagan — faqat email orqali kirish ishlaydi
    sms_provider: Literal["console", "eskiz", "disabled"] = "console"
    eskiz_email: str = ""
    eskiz_password: str = ""
    eskiz_from: str = "4546"
    eskiz_base_url: str = "https://notify.eskiz.uz/api"

    # Email orqali kod: console (development) | smtp (Gmail va boshqalar)
    email_provider: Literal["console", "smtp"] = "console"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from_name: str = "Mentor AI"

    # Yangi o'qituvchi uchun bepul sinov muddati
    trial_days: int = 14

    join_max_failed_attempts: int = 5
    join_lock_minutes: int = 15

    public_join_url: str = "https://mentorai.uz/join"

    # Fayllar (PDF kitoblar, vazifa rasmlari, o'quvchi ishlari)
    media_root: str = "media"
    # Imzolangan havolalar shu manzil bilan beriladi (telefon yuklab olishi uchun)
    public_api_url: str = "http://10.0.2.2:8000"
    # Rasm havolasi shu oyna davomida o'zgarmaydi (kesh uchun), 1-2 oyna amal qiladi
    media_url_ttl_seconds: int = 86400
    # Production'da fayllarni nginx beradi (X-Accel-Redirect). Bo'sh bo'lsa — Python o'zi beradi
    media_accel_prefix: str = ""
    # Taqdimot sayti papkasi (lokal ko'rish uchun). Production'da saytni nginx beradi — bo'sh qoldiring
    site_dir: str = ""
    max_image_mb: int = 10
    max_pdf_mb: int = 60
    max_images_per_submission: int = 10

    # AI: "openai" (gpt-6-luna), "gemini" (Google, bepul tarif bor) yoki "fake" (kalitsiz sinash uchun)
    ai_provider: Literal["openai", "gemini", "fake"] = "fake"
    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    # https://aistudio.google.com/apikey dan olinadi
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.6-flash"
    # Asosiy model band bo'lsa navbat bilan sinaladi (vergul bilan)
    # Har bir modelning bepul limiti alohida: biri tugasa keyingisi ishlaydi
    gemini_fallback_models: str = "gemini-3.5-flash,gemini-3.5-flash-lite"
    # Shu ishonchdan past natija o'quvchiga chiqmaydi, avval ustoz ko'radi
    ai_min_confidence: float = 0.7
    # Google orqali kirish: Google Cloud'dagi OAuth client ID'lar (vergul bilan; odatda "Web" client ID —
    # ilova shu ID bilan token oladi). Bo'sh bo'lsa, tugma "hali sozlanmagan" deydi
    google_client_ids: str = ""
    # Tekshiruvda AI fikrlash (thinking) chegarasi. Xarajatning asosiy qismi shu: misollarning to'g'ri
    # javobi ma'lum bo'lsa, AI ularni qaytadan yechmaydi — 4k yetadi. Zich daftarlarda baho sifati
    # tushsa (ai_runs, ustoz tuzatishlari), oshiring
    ai_grade_thinking_budget: int = 4096
    # "Nega?" — o'quvchi so'raganda bitta misolni tushuntirish: arzon model, fikrlashsiz.
    # Band bo'lsa asosiy model va zaxiralar navbat bilan sinaladi
    gemini_explain_model: str = "gemini-3.5-flash-lite"
    # Bitta o'quvchi bir sutkada ko'pi bilan shuncha "Nega?" so'ray oladi (javob saqlanadi, qayta bosish bepul)
    ai_explain_daily_limit: int = 40
    # Bitta ustoz bir kunda (Toshkent vaqti) AI yordamchiga ko'pi bilan shuncha savol bera oladi
    ai_assistant_daily_limit: int = 5
    # AI ga yuborishdan oldin rasmning uzun tomoni shu o'lchamga kichraytiriladi (px; token tejash uchun)
    ai_image_max_side: int = 1600
    # Reyting va progress keshi (soniya). O'zgarish bo'lsa shu jarayonda darhol tozalanadi
    stats_cache_seconds: float = 30
    # O'quvchining vazifalar ro'yxati: eng so'nggi shuncha vazifa (bir chorakdan ko'p)
    student_tasks_limit: int = 60
    # AI bir vazifaga ko'pi bilan shuncha misol yaratadi
    ai_generate_max_items: int = 40
    # AI limiti tugasa fon vazifasi navbatda kutadi: 30s, 1m, 2m ... 10 daqiqagacha, jami ~1.5 soat
    ai_retry_base_seconds: float = 30
    ai_retry_max_delay_seconds: float = 600
    ai_max_attempts: int = 12
    # Bitta AI vazifasini jarayon shu muddatga "egallaydi" (jarayon to'xtab qolsa, boshqasi oladi)
    ai_lease_seconds: int = 600
    # Qotib qolgan AI ishlarini qidirish oralig'i (soniya)
    ai_sweep_seconds: float = 60
    # Kitobdan bir vazifaga olinadigan maksimal sahifalar (xarajat va sifat uchun)
    max_book_pages_per_assignment: int = 15

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def review_codes(self) -> dict[str, str]:
        """{manzil: kod} — manzil kichik harfda (email) yoki "+998..." (telefon)."""
        out: dict[str, str] = {}
        for item in self.review_accounts.split(","):
            target, sep, code = item.strip().partition("=")
            if sep and target.strip() and code.strip():
                out[target.strip().lower()] = code.strip()
        return out

    @model_validator(mode="after")
    def _check_production_secrets(self) -> "Settings":
        if self.is_production:
            if self.jwt_secret.startswith("dev-") or self.otp_secret.startswith("dev-"):
                raise ValueError("JWT_SECRET va OTP_SECRET production uchun o'rnatilishi shart")
            if self.otp_dev_echo:
                raise ValueError("OTP_DEV_ECHO production'da yoqilishi mumkin emas")
            if self.sms_provider == "console":
                raise ValueError("Production'da SMS_PROVIDER=eskiz yoki disabled bo'lishi kerak")
            if self.email_provider == "console":
                raise ValueError("Production'da EMAIL_PROVIDER=smtp bo'lishi kerak")
            if self.ai_provider == "fake":
                raise ValueError("Production'da AI_PROVIDER=openai yoki gemini bo'lishi kerak")
            for code in self.review_codes.values():
                if not (code.isdigit() and len(code) == self.otp_length) or len(set(code)) < 3:
                    raise ValueError(f"REVIEW_ACCOUNTS: kod {self.otp_length} xonali va oson topilmaydigan bo'lsin")
        if self.ai_provider == "openai" and not self.openai_api_key:
            raise ValueError("AI_PROVIDER=openai uchun OPENAI_API_KEY kerak")
        if self.ai_provider == "gemini" and not self.gemini_api_key:
            raise ValueError("AI_PROVIDER=gemini uchun GEMINI_API_KEY kerak (https://aistudio.google.com/apikey)")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
