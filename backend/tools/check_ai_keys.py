"""AI kalitlari va modellarini tekshirish (kalitning o'zi ekranga chiqmaydi).

Serverda:
    cd /home/root/mentorAI/backend
    sudo -u mentorai .venv/bin/python -m tools.check_ai_keys

Har bir modelga juda kichik so'rov yuboriladi (bir necha token).
"""

import asyncio

import httpx

from app.core.config import get_settings


def _mask(key: str) -> str:
    return f"...{key[-4:]}" if len(key) > 8 else "(qisqa)"


async def check_openai(s) -> None:
    print("\n== OpenAI ==")
    if not s.openai_api_key:
        print("  kalit yo'q (OPENAI_API_KEY bo'sh)")
        return
    print(f"  kalit: {_mask(s.openai_api_key)}")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.openai.com/v1/responses",
                headers={"Authorization": f"Bearer {s.openai_api_key}"},
                json={"model": s.openai_model, "input": "Faqat OK deb javob ber"},
            )
        if resp.status_code == 200:
            print(f"  OK       {s.openai_model}")
        elif resp.status_code == 429:
            print(f"  LIMIT    {s.openai_model}: limit tugagan (429)")
        elif resp.status_code == 404:
            print(f"  YO'Q     {s.openai_model}: bunday model topilmadi (404)")
        elif resp.status_code in (401, 403):
            print(f"  KALIT    {s.openai_model}: kalit noto'g'ri yoki faol emas ({resp.status_code})")
        else:
            print(f"  XATO     {s.openai_model}: {resp.status_code} {resp.text[:200]}")
    except Exception as exc:
        print(f"  XATO     {s.openai_model}: {type(exc).__name__}: {exc}")


async def check_gemini(s) -> None:
    print("\n== Gemini ==")
    if not s.gemini_api_key:
        print("  kalit yo'q (GEMINI_API_KEY bo'sh)")
        return
    print(f"  kalit: {_mask(s.gemini_api_key)}")
    from google import genai
    from google.genai import errors

    client = genai.Client(api_key=s.gemini_api_key)
    models = [s.gemini_model, *[m.strip() for m in s.gemini_fallback_models.split(",") if m.strip()]]
    models.append(s.gemini_explain_model)
    for model in dict.fromkeys(models):  # takrorlarsiz, tartib saqlanadi
        try:
            await client.aio.models.generate_content(model=model, contents="Faqat OK deb javob ber")
            print(f"  OK       {model}")
        except errors.ClientError as exc:
            if exc.code == 429:
                print(f"  LIMIT    {model}: limit tugagan (429) — kalit ishlaydi, lekin hozir kvota yo'q")
            elif exc.code == 404:
                print(f"  YO'Q     {model}: bunday model topilmadi (404) — nomini almashtiring")
            elif exc.code in (400, 401, 403):
                print(f"  KALIT    {model}: kalit noto'g'ri yoki faol emas ({exc.code})")
            else:
                print(f"  XATO     {model}: {exc.code} {exc.message}")
        except errors.ServerError as exc:
            print(f"  BAND     {model}: Google tomonida band ({exc.code}) — keyinroq qayta tekshiring")
        except Exception as exc:  # tarmoq va boshqalar
            print(f"  XATO     {model}: {type(exc).__name__}: {exc}")


async def main() -> None:
    s = get_settings()
    print(f"Faol provayder (AI_PROVIDER): {s.ai_provider}")
    await check_openai(s)
    await check_gemini(s)


if __name__ == "__main__":
    asyncio.run(main())
