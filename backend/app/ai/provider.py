"""AI provayderlari.

- OpenAIProvider: OpenAI (`gpt-6-luna`). `AI_PROVIDER=openai` va OPENAI_API_KEY bo'lganda.
- GeminiProvider: Google Gemini. `AI_PROVIDER=gemini` va GEMINI_API_KEY bo'lganda (bepul tarif bor).
- FakeProvider: kalitsiz ishlab chiqish va testlar uchun. Natijalari barqaror (tasodifiy emas).

Hammasi bir xil interfeysga ega, shuning uchun qolgan kod qaysi biri ishlayotganini bilmaydi.
"""

import asyncio
import base64
import io
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx

from app.ai import prompts
from app.ai.schemas import (
    Explanation,
    ExtractedItem,
    ExtractedItems,
    GeneratedItem,
    GeneratedSet,
    GradedItem,
    GradeResult,
    Rubric,
    RubricCriterion,
)
from app.core.config import get_settings


class AiError(Exception):
    """AI javob bera olmadi (tarmoq, limit, rad etish). Xabar ustozga ko'rsatiladi.

    retryable=True — vaqtinchalik muammo (limit, band, tarmoq): fon vazifasi keyinroq qayta uriniladi.
    """

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class Usage:
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    duration_ms: int = 0


@dataclass
class Image:
    data: bytes
    mime: str


@dataclass
class GradingContext:
    """Bitta vazifa uchun hamma o'quvchilarga bir xil: kesh (prompt caching) shu qismga qo'yiladi."""

    teacher_context: str
    subject: str
    grading_scale: str
    title: str
    instructions: str | None
    items: list[dict] = field(default_factory=list)
    rubric: list[dict] = field(default_factory=list)
    feedback_language: str = "uz"


class AiProvider(Protocol):
    async def extract_from_pdf(self, pdf: bytes, subject: str, problems_hint: str | None) -> tuple[ExtractedItems, Usage]: ...

    async def extract_from_images(self, images: list[Image], subject: str) -> tuple[ExtractedItems, Usage]: ...

    async def build_rubric(self, title: str, instructions: str, subject: str) -> tuple[Rubric, Usage]: ...

    async def generate_problems(
        self, topic: str, count: int, difficulty: str, subject: str, wishes: str | None, teacher_context: str
    ) -> tuple[GeneratedSet, Usage]: ...

    async def grade(
        self, ctx: GradingContext, work: list[Image], text_answer: str | None
    ) -> tuple[GradeResult, Usage]: ...

    async def explain(self, request: str) -> tuple[Explanation, Usage]: ...


def _prepare_image_for_ai(img: Image) -> Image:
    """AI ga yuborishdan oldin katta telefon rasmlarini kichraytiradi (uzun tomoni <= ai_image_max_side).

    Qo'lyozma 1600 px da ham aniq o'qiladi, lekin kirish tokeni va javob vaqti sezilarli kamayadi.
    Buzilgan yoki kichik rasmlar o'z holicha qoldiriladi.
    """
    max_side = get_settings().ai_image_max_side
    if max_side <= 0 or len(img.data) < 40_000:
        return img
    try:
        from PIL import Image as PilImage, ImageOps

        im = PilImage.open(io.BytesIO(img.data))
        im = ImageOps.exif_transpose(im)
        w, h = im.size
        resized = max(w, h) > max_side
        if not resized and img.mime == "image/jpeg" and len(img.data) <= 600_000:
            return img
        if resized:
            im.thumbnail((max_side, max_side), PilImage.LANCZOS)
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=85, optimize=True)
        out = buf.getvalue()
        if resized or len(out) < len(img.data):
            return Image(data=out, mime="image/jpeg")
    except Exception:
        pass
    return img


def _strict_json_schema(model_cls) -> dict:
    """OpenAI Structured Outputs (`strict: True`) uchun sxemadagi har bir obektga
    `additionalProperties: False` va to'liq `required` ro'yxatini qo'shadi."""
    schema = model_cls.model_json_schema()

    def _fix(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                node["additionalProperties"] = False
                if "properties" in node:
                    node["required"] = list(node["properties"].keys())
            for v in node.values():
                _fix(v)
        elif isinstance(node, list):
            for v in node:
                _fix(v)

    _fix(schema)
    return schema


class OpenAIProvider:
    """OpenAI Responses API (`/v1/responses`) orqali `gpt-6-luna` (va zaxirada Gemini) bilan ishlaydi."""

    def __init__(self) -> None:
        s = get_settings()
        self.model = s.openai_model
        self.api_key = s.openai_api_key
        self.retry_base_seconds = 2.0
        self.fallback = GeminiProvider() if s.gemini_api_key else None

    async def _generate(self, *, system: str, content: list[dict], schema, effort: str = "low", max_output_tokens: int = 4096):
        started = time.monotonic()
        payload = {
            "model": self.model,
            "instructions": system,
            "reasoning": {"effort": effort},
            "max_output_tokens": max_output_tokens,
            "input": [{"role": "user", "content": content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema.__name__,
                    "strict": True,
                    "schema": _strict_json_schema(schema),
                }
            },
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last: Exception | None = None
        data: dict | None = None

        async with httpx.AsyncClient(timeout=180.0) as client:
            for attempt in range(3):
                try:
                    resp = await client.post("https://api.openai.com/v1/responses", headers=headers, json=payload)
                    if resp.status_code == 200:
                        data = resp.json()
                        break
                    if resp.status_code == 429:
                        last = AiError("AI limiti tugadi. Birozdan keyin qayta urinib ko'ring", retryable=True)
                        if attempt < 2:
                            await asyncio.sleep(self.retry_base_seconds * 2**attempt)
                            continue
                        break
                    if resp.status_code >= 500:
                        last = AiError(f"AI hozir band ({resp.status_code}). Keyinroq qayta urinib ko'ring", retryable=True)
                        if attempt < 2:
                            await asyncio.sleep(self.retry_base_seconds * 2**attempt)
                            continue
                        break
                    if resp.status_code in (401, 403):
                        last = AiError("OpenAI API kaliti noto'g'ri yoki faol emas")
                        break
                    last = AiError(f"AI so'rovi rad etildi ({resp.status_code})")
                    break
                except httpx.HTTPError as exc:
                    last = AiError("AI xizmatiga ulanib bo'lmadi", retryable=True)
                    if attempt < 2:
                        await asyncio.sleep(self.retry_base_seconds * 2**attempt)
                        continue

        if data is None:
            raise last or AiError("AI javob bera olmadi", retryable=True)

        u = data.get("usage") or {}
        in_details = u.get("input_tokens_details") or {}
        usage = Usage(
            provider="openai",
            model=data.get("model") or self.model,
            input_tokens=int(u.get("input_tokens") or 0),
            output_tokens=int(u.get("output_tokens") or 0),
            cache_read_tokens=int(in_details.get("cached_tokens") or 0),
            cache_write_tokens=int(in_details.get("cache_write_tokens") or 0),
            duration_ms=int((time.monotonic() - started) * 1000),
        )

        text_out: str | None = None
        for item in data.get("output") or []:
            if item.get("type") == "message":
                for c in item.get("content") or []:
                    if c.get("type") == "refusal":
                        raise AiError("AI bu materialni qayta ishlashdan bosh tortdi. Ustoz qo'lda tekshiradi")
                    if c.get("type") in ("output_text", "text") and c.get("text"):
                        text_out = c["text"]
                        break

        if not text_out:
            raise AiError("AI javobi to'liq kelmadi")
        try:
            parsed = schema.model_validate_json(text_out)
        except Exception as exc:
            raise AiError("AI javobini o'qib bo'lmadi") from exc
        return _repair_latex(parsed), usage

    @staticmethod
    def _image(img: Image) -> dict:
        img = _prepare_image_for_ai(img)
        b64 = base64.standard_b64encode(img.data).decode()
        return {"type": "input_image", "image_url": f"data:{img.mime};base64,{b64}"}

    async def extract_from_pdf(self, pdf, subject, problems_hint):
        b64 = base64.standard_b64encode(pdf).decode()
        content = [
            {"type": "input_file", "filename": "pages.pdf", "file_data": f"data:application/pdf;base64,{b64}"},
            {"type": "input_text", "text": prompts.extract_request(subject, problems_hint)},
        ]
        try:
            return await self._generate(system=prompts.EXTRACT_SYSTEM, content=content, schema=ExtractedItems, effort="medium", max_output_tokens=8192)
        except AiError:
            if self.fallback:
                return await self.fallback.extract_from_pdf(pdf, subject, problems_hint)
            raise

    async def extract_from_images(self, images, subject):
        content = [*(self._image(i) for i in images), {"type": "input_text", "text": prompts.extract_request(subject, None)}]
        try:
            return await self._generate(system=prompts.EXTRACT_SYSTEM, content=content, schema=ExtractedItems, effort="medium", max_output_tokens=8192)
        except AiError:
            if self.fallback:
                return await self.fallback.extract_from_images(images, subject)
            raise

    async def generate_problems(self, topic, count, difficulty, subject, wishes, teacher_context):
        content = [{"type": "input_text", "text": prompts.generate_request(topic, count, difficulty, subject, wishes, teacher_context)}]
        try:
            return await self._generate(system=prompts.GENERATE_SYSTEM, content=content, schema=GeneratedSet, effort="medium", max_output_tokens=8192)
        except AiError:
            if self.fallback:
                return await self.fallback.generate_problems(topic, count, difficulty, subject, wishes, teacher_context)
            raise

    async def build_rubric(self, title, instructions, subject):
        content = [{"type": "input_text", "text": prompts.rubric_request(title, instructions, subject)}]
        try:
            return await self._generate(system=prompts.RUBRIC_SYSTEM, content=content, schema=Rubric, effort="none", max_output_tokens=1500)
        except AiError:
            if self.fallback:
                return await self.fallback.build_rubric(title, instructions, subject)
            raise

    async def grade(self, ctx, work, text_answer):
        system = prompts.GRADE_SYSTEM + "\n\n" + prompts.grading_context(ctx)
        content = [*(self._image(i) for i in work), {"type": "input_text", "text": prompts.grade_request(text_answer, len(work))}]
        try:
            return await self._generate(system=system, content=content, schema=GradeResult, effort="low", max_output_tokens=4096)
        except AiError:
            if self.fallback:
                return await self.fallback.grade(ctx, work, text_answer)
            raise

    async def explain(self, request):
        content = [{"type": "input_text", "text": request}]
        try:
            return await self._generate(system=prompts.EXPLAIN_SYSTEM, content=content, schema=Explanation, effort="none", max_output_tokens=512)
        except AiError:
            if self.fallback:
                return await self.fallback.explain(request)
            raise


THINKING_BUDGET = 24576

# Model LaTeX'ni JSON ichida bitta "\" bilan yozib yuborsa, "\frac" -> form feed + "rac",
# "\times" -> tab + "imes" bo'lib qoladi. Boshqaruv belgilarini buyruqqa qaytaramiz.
_LATEX_CTRL = {"\f": "\\f", "\b": "\\b", "\t": "\\t", "\r": "\\r", "\v": "\\v", "\a": "\\a"}
_LATEX_NL = re.compile(r"\n(?=(?:eq|eg|abla|ot|ewline|leq|geq|mid|parallel|subseteq|exists)[^a-z]?)")


def _repair_latex_text(text: str) -> str:
    if "$" not in text and "\\" not in text:
        return text
    for ch, cmd in _LATEX_CTRL.items():
        if ch in text:
            text = re.sub(re.escape(ch) + r"(?=[a-zA-Z])", lambda _m, c=cmd: c, text)
    return _LATEX_NL.sub(lambda _m: "\\n", text)


def _repair_latex(value):
    """AI javobidagi barcha matnlarda buzilgan LaTeX buyruqlarini tiklaydi."""
    if isinstance(value, str):
        return _repair_latex_text(value)
    if isinstance(value, list):
        return [_repair_latex(v) for v in value]
    if hasattr(value, "model_fields"):
        return value.model_copy(update={k: _repair_latex(getattr(value, k)) for k in type(value).model_fields})
    return value
EXPLAIN_THINKING = 512


def _budget(thinking: bool | int) -> int:
    """True — standart chegara, False — fikrlashsiz, son — aniq chegara."""
    if thinking is True:
        return THINKING_BUDGET
    if thinking is False:
        return 0
    return max(0, int(thinking))


class GeminiProvider:
    """Google Gemini (google-genai SDK). AI Studio kaliti bilan bepul tarifda ham ishlaydi.

    Gemini takrorlanuvchi prefiksni o'zi keshlaydi (implicit caching), shuning uchun o'zgarmas qism
    (ko'rsatma + vazifa konteksti) system_instruction'da, o'quvchi ishi esa oxirida turadi.
    """

    def __init__(self) -> None:
        from google import genai  # faqat gemini tanlanganda yuklanadi

        s = get_settings()
        self.model = s.gemini_model
        self.fallback_models = [m.strip() for m in s.gemini_fallback_models.split(",") if m.strip()]
        self.retry_base_seconds = 2.0
        self.client = genai.Client(api_key=s.gemini_api_key)

    async def _generate(self, *, system: str, parts: list, schema, thinking: bool | int = True,
                        models: list[str] | None = None):
        from google.genai import types

        started = time.monotonic()
        config = types.GenerateContentConfig(
            system_instruction=system,
            response_mime_type="application/json",
            response_schema=schema,
            temperature=0.2,  # baholash barqaror bo'lishi uchun
            # Chegara — faqat yuqori chegara (haq ishlatilgan token uchun olinadi). Zich daftarda (10+ misol,
            # ikki sahifa) fikrlash 16k dan oshib, javob kesilib qolgan edi
            max_output_tokens=65536,
            # Fikrlash aniqlikni oshiradi, lekin chegaralanadi — javobga doim joy qolsin
            thinking_config=types.ThinkingConfig(thinking_budget=_budget(thinking)),
        )
        response, model_used = await self._call_with_retry(parts, config, models)

        u = response.usage_metadata
        usage = Usage(
            provider="gemini",
            model=model_used,
            input_tokens=(u.prompt_token_count or 0) if u else 0,
            output_tokens=((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) if u else 0,
            cache_read_tokens=(u.cached_content_token_count or 0) if u else 0,
            duration_ms=int((time.monotonic() - started) * 1000),
        )
        if response.prompt_feedback and response.prompt_feedback.block_reason:
            raise AiError("AI bu materialni qayta ishlashdan bosh tortdi. Ustoz qo'lda tekshiradi")
        finish = response.candidates[0].finish_reason if response.candidates else None
        if finish is not None and finish.name == "MAX_TOKENS":
            raise AiError("AI javobi to'liq kelmadi")
        if finish is not None and finish.name not in ("STOP", "FINISH_REASON_UNSPECIFIED"):
            raise AiError("AI bu materialni qayta ishlashdan bosh tortdi. Ustoz qo'lda tekshiradi")
        parsed = response.parsed
        if not isinstance(parsed, schema):
            raise AiError("AI javobini o'qib bo'lmadi")
        return _repair_latex(parsed), usage

    async def _call_with_retry(self, parts: list, config, models: list[str] | None = None):
        """Band (503/500) yoki vaqtinchalik limit (429) bo'lsa kutib qayta urinadi, keyin zaxira modelga o'tadi.

        Bepul tarifda model tez-tez "band" bo'ladi: bir urinishda taslim bo'lsak, ish ustozga qo'lda
        tekshirish uchun tushib qolardi.
        """
        from google.genai import errors

        last: Exception | None = None
        models = models or [self.model, *self.fallback_models]
        for i, model in enumerate(models):
            is_last = i == len(models) - 1
            for attempt in range(4):
                try:
                    response = await self.client.aio.models.generate_content(model=model, contents=parts, config=config)
                    return response, model  # qaysi model javob bergani xarajat hisobiga yoziladi
                except errors.ClientError as exc:
                    last = exc
                    if exc.code == 429:
                        # Limit har bir modelga alohida: kutmasdan zaxira modelga o'tamiz,
                        # faqat oxirgi model qolganda qisqa kutib qayta urinamiz
                        if not is_last:
                            break
                        if attempt < 2:
                            await asyncio.sleep(self.retry_base_seconds * 2 ** (attempt + 1))
                            continue
                        raise AiError("AI limiti tugadi (daqiqa/kunlik). Birozdan keyin qayta urinib ko'ring",
                                      retryable=True) from exc
                    if exc.code == 404:  # model nomi eskirgan: keyingisiga o'tamiz
                        break
                    if exc.code in (400, 403) and "API key" in str(exc):
                        raise AiError("Gemini API kaliti noto'g'ri yoki faol emas") from exc
                    raise AiError(f"AI so'rovi rad etildi ({exc.code})") from exc
                except errors.ServerError as exc:
                    last = exc
                    if attempt < 3:
                        await asyncio.sleep(self.retry_base_seconds * 2 ** attempt)
                        continue
                    break  # bu model band: zaxira modelga o'tamiz
                except errors.APIError as exc:
                    raise AiError(f"AI xizmati xatosi ({exc.code})") from exc
                except httpx.HTTPError as exc:
                    last = exc
                    if attempt < 3:
                        await asyncio.sleep(self.retry_base_seconds * 2 ** attempt)
                        continue
                    raise AiError("AI xizmatiga ulanib bo'lmadi", retryable=True) from exc
        code = getattr(last, "code", None)
        if code == 429:
            raise AiError("AI limiti tugadi (daqiqa/kunlik). Birozdan keyin qayta urinib ko'ring", retryable=True) from last
        raise AiError(f"AI hozir band ({code}). Keyinroq qayta urinib ko'ring", retryable=True) from last

    @staticmethod
    def _image(img: Image):
        from google.genai import types

        img = _prepare_image_for_ai(img)
        return types.Part.from_bytes(data=img.data, mime_type=img.mime)

    async def extract_from_pdf(self, pdf, subject, problems_hint):
        from google.genai import types

        parts = [types.Part.from_bytes(data=pdf, mime_type="application/pdf"), prompts.extract_request(subject, problems_hint)]
        return await self._generate(system=prompts.EXTRACT_SYSTEM, parts=parts, schema=ExtractedItems)

    async def extract_from_images(self, images, subject):
        parts = [*(self._image(i) for i in images), prompts.extract_request(subject, None)]
        return await self._generate(system=prompts.EXTRACT_SYSTEM, parts=parts, schema=ExtractedItems)

    async def generate_problems(self, topic, count, difficulty, subject, wishes, teacher_context):
        # Javoblar to'g'riligi uchun fikrlash yoqilgan (vazifa yaratish kam bo'ladi, xarajati kichik)
        return await self._generate(
            system=prompts.GENERATE_SYSTEM,
            parts=[prompts.generate_request(topic, count, difficulty, subject, wishes, teacher_context)],
            schema=GeneratedSet,
        )

    async def build_rubric(self, title, instructions, subject):
        return await self._generate(
            system=prompts.RUBRIC_SYSTEM,
            parts=[prompts.rubric_request(title, instructions, subject)],
            schema=Rubric,
            thinking=False,
        )

    async def grade(self, ctx, work, text_answer):
        system = prompts.GRADE_SYSTEM + "\n\n" + prompts.grading_context(ctx)
        parts = [*(self._image(i) for i in work), prompts.grade_request(text_answer, len(work))]
        # Fikrlash xarajatning asosiy qismi: tekshiruvda cheklangan (sozlamada)
        return await self._generate(
            system=system, parts=parts, schema=GradeResult, thinking=get_settings().ai_grade_thinking_budget
        )

    async def explain(self, request):
        # Matnli kichik so'rov: arzon model, fikrlashsiz. Band bo'lsa — asosiy model va zaxiralar
        explain_model = get_settings().gemini_explain_model
        models = [explain_model, *(m for m in [self.model, *self.fallback_models] if m != explain_model)]
        # Flash-Lite thinking_budget=0 ni rad etadi (400): kichik chegara beramiz, oddiy so'rovda u fikrlamaydi
        return await self._generate(
            system=prompts.EXPLAIN_SYSTEM, parts=[request], schema=Explanation, thinking=EXPLAIN_THINKING, models=models
        )


class FakeProvider:
    """Kalitsiz rejim: interfeys va oqimni sinash uchun. Hech qachon haqiqiy baho sifatida ishlatilmaydi."""

    def _usage(self) -> Usage:
        return Usage(provider="fake", model="fake", input_tokens=1000, output_tokens=200, duration_ms=5)

    async def extract_from_pdf(self, pdf, subject, problems_hint):
        numbers = _expand_hint(problems_hint) or ["1", "2", "3"]
        items = [ExtractedItem(number=n, text=f"{n}-misol sharti (namuna)", answer=None) for n in numbers[:30]]
        return ExtractedItems(items=items, notes="Namuna rejimi: haqiqiy AI ulanmagan"), self._usage()

    async def generate_problems(self, topic, count, difficulty, subject, wishes, teacher_context):
        items = [GeneratedItem(number=str(i), text=f"Hisoblang: $\\frac{{{i}}}{{2}} + \\frac{{1}}{{4}}$",
                               answer=f"$\\frac{{{2 * i + 1}}}{{4}}$") for i in range(1, count + 1)]
        return GeneratedSet(items=items, notes=None), self._usage()

    async def extract_from_images(self, images, subject):
        items = [ExtractedItem(number=str(i + 1), text=f"Rasmdagi {i + 1}-misol (namuna)", answer=None) for i in range(3)]
        return ExtractedItems(items=items, notes="Namuna rejimi: haqiqiy AI ulanmagan"), self._usage()

    async def build_rubric(self, title, instructions, subject):
        return Rubric(
            criteria=[
                RubricCriterion(name="Vazifaga mosligi", weight=40, description="Topshiriq talablari bajarilgan"),
                RubricCriterion(name="To'g'riligi", weight=40, description="Mazmun va javoblar to'g'ri"),
                RubricCriterion(name="Rasmiylashtirish", weight=20, description="Toza va tartibli"),
            ]
        ), self._usage()

    async def grade(self, ctx, work, text_answer):
        numbers = [str(i.get("number")) for i in ctx.items] or [c["name"] for c in ctx.rubric] or ["1"]
        graded = [
            GradedItem(number=n, verdict="correct" if k % 4 else "partial", student_answer=str(k),
                       comment="" if k % 4 else "Hisobda kichik xato")
            for k, n in enumerate(numbers, start=1)
        ]
        return GradeResult(
            matches_assignment=True,
            items=graded,
            score_percent=85,
            feedback_student="Yaxshi harakat, shunday davom eting!",
            note_teacher="Umuman yaxshi, hisoblashda shoshilyapti.",
            confidence=0.9,
        ), self._usage()

    async def explain(self, request):
        text = "Javobingizda hisoblashda xato bor. Har bir qadamni qayta tekshirib chiqing."
        return Explanation(text=text), self._usage()


def _expand_hint(hint: str | None) -> list[str]:
    """"56-60, 63" -> ["56","57","58","59","60","63"] (faqat fake rejim uchun)."""
    if not hint:
        return []
    out: list[str] = []
    for part in hint.replace(" ", "").split(","):
        if "-" in part:
            a, _, b = part.partition("-")
            if a.isdigit() and b.isdigit() and int(b) >= int(a):
                out += [str(n) for n in range(int(a), min(int(b), int(a) + 50) + 1)]
        elif part:
            out.append(part)
    return out


_provider: AiProvider | None = None


def get_provider() -> AiProvider:
    global _provider
    if _provider is None:
        name = get_settings().ai_provider
        _provider = {"openai": OpenAIProvider, "gemini": GeminiProvider}.get(name, FakeProvider)()
    return _provider
