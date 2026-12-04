"""O'qituvchi uchun AI yordamchi: "Azizillo qanday o'qiyapti?" kabi savollarga javob beradi.

Oqim: AI savolni tushunadi -> vositalarni chaqiradi (find_students, student_report...) ->
server aniq raqamlarni qaytaradi -> AI ularni qisqa, amaliy tavsiya bilan tushuntiradi.
"""

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.ai.provider import AiError, Usage
from app.core.config import get_settings
from app.services.assistant_tools import TOOL_SPECS, AssistantTools

log = logging.getLogger("assistant")

MAX_TOOL_ROUNDS = 6

SYSTEM = """You are the teaching assistant inside "Mentor AI", talking to a school teacher named {teacher}.
Always reply in Uzbek (Latin script), warmly and to the point.

Rules:
- Every number (averages, counts, ranks, trends) must come from the tools. Never estimate or invent data.
- The roster below lists this teacher's groups and students with their ids. Use those ids to call
  student_report / group_report directly. Use find_students only if the name is not in the roster.
  If several students share the name, list them and ask which one. If nobody matches, say so.
- Answer in 3-8 short lines. Use "•" bullets and **bold** for key numbers. No tables, no headings.
- End with one or two concrete teaching suggestions based on the data (e.g. what to repeat, whom to talk to).
- Grades: describe results in percent and, where helpful, in the group's grading scale.
- Only discuss this teacher's students and teaching. Politely decline unrelated requests.
- Questions like "who scored below 70% in the last 3 assignments" -> students_below; "which topic is the
  group struggling with" -> difficult_topics. Name the students and the concrete assignments/exercises.
- If the teacher asks to create/give an assignment (e.g. "give 7-B 20 medium problems on fractions"), call
  create_assignment once with the group id, topic, count and difficulty (easy/medium/hard; "o'rtacha" = medium).
  Then tell the teacher it is a draft being prepared and will be visible to students only after they publish it.
  If the group is ambiguous, ask which group first. Never create an assignment the teacher did not ask for.
- When you write math, use LaTeX between single dollar signs, e.g. $\\frac{{3}}{{4}}$; the app renders it.

Roster:
{roster}"""


@dataclass
class AssistantReply:
    text: str
    attachments: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[str] = field(default_factory=list)
    usage: Usage | None = None


class OpenAIAssistant:
    """OpenAI (`gpt-6-luna`) orqali AI yordamchi; xato bo'lsa Gemini zaxirasiga o'tadi."""

    def __init__(self) -> None:
        s = get_settings()
        self.model = s.openai_model
        self.api_key = s.openai_api_key
        self.fallback = GeminiAssistant() if s.gemini_api_key else None

    async def _post(self, client: httpx.AsyncClient, payload: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        last: Exception | None = None
        for attempt in range(2):
            try:
                resp = await client.post("https://api.openai.com/v1/responses", headers=headers, json=payload)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code in (429, 500, 502, 503, 504):
                    last = AiError("AI hozir band. Bir daqiqadan keyin qayta so'rang")
                    await asyncio.sleep(1.0 * 2**attempt)
                    continue
                raise AiError("AI so'rovni rad etdi. Savolni boshqacha yozib ko'ring")
            except httpx.HTTPError as exc:
                last = exc
                await asyncio.sleep(1.0 * 2**attempt)
        raise AiError("AI hozir band. Bir daqiqadan keyin qayta so'rang") from last

    async def reply(self, tools: AssistantTools, history: list[dict[str, str]]) -> AssistantReply:
        try:
            return await self._reply_openai(tools, history)
        except AiError:
            if self.fallback:
                return await self.fallback.reply(tools, history)
            raise

    async def _reply_openai(self, tools: AssistantTools, history: list[dict[str, str]]) -> AssistantReply:
        started = time.monotonic()
        instructions = SYSTEM.format(teacher=tools.teacher.full_name, roster=await tools.roster())
        tool_defs = [
            {
                "type": "function",
                "name": t["name"],
                "description": t["description"],
                "parameters": t["parameters"],
            }
            for t in TOOL_SPECS
        ]
        items: list[dict[str, Any]] = [
            {"role": "user" if m["role"] == "user" else "assistant", "content": m["content"]}
            for m in history
        ]
        called: list[str] = []
        total_in = total_out = total_cached = 0

        async with httpx.AsyncClient(timeout=90.0) as client:
            for _ in range(MAX_TOOL_ROUNDS):
                payload = {
                    "model": self.model,
                    "instructions": instructions,
                    "reasoning": {"effort": "low"},
                    "max_output_tokens": 1500,
                    "tools": tool_defs,
                    "input": items,
                }
                data = await self._post(client, payload)
                u = data.get("usage") or {}
                total_in += int(u.get("input_tokens") or 0)
                total_out += int(u.get("output_tokens") or 0)
                total_cached += int((u.get("input_tokens_details") or {}).get("cached_tokens") or 0)

                output_items = data.get("output") or []
                fn_calls = [it for it in output_items if it.get("type") == "function_call"]
                if not fn_calls:
                    texts: list[str] = []
                    for it in output_items:
                        if it.get("type") == "message":
                            for c in it.get("content") or []:
                                if c.get("type") in ("output_text", "text") and c.get("text"):
                                    texts.append(c["text"])
                    text = "\n".join(texts).strip()
                    if not text:
                        raise AiError("AI javob bermadi. Savolni boshqacha yozib ko'ring")
                    usage = Usage(
                        provider="openai",
                        model=data.get("model") or self.model,
                        input_tokens=total_in,
                        output_tokens=total_out,
                        cache_read_tokens=total_cached,
                        duration_ms=int((time.monotonic() - started) * 1000),
                    )
                    return AssistantReply(text=text, attachments=tools.attachments, tool_calls=called, usage=usage)

                for it in output_items:
                    items.append(it)
                for call in fn_calls:
                    name = call.get("name", "")
                    called.append(name)
                    try:
                        args = json.loads(call.get("arguments") or "{}")
                    except Exception:
                        args = {}
                    try:
                        result = await tools.call(name, args if isinstance(args, dict) else {})
                    except Exception:
                        log.exception("Vosita xatosi: %s", name)
                        result = {"error": "Ma'lumotni olishda xato"}
                    items.append(
                        {
                            "type": "function_call_output",
                            "call_id": call.get("call_id"),
                            "output": json.dumps(result, ensure_ascii=False),
                        }
                    )

        raise AiError("Savol juda murakkab bo'lib ketdi. Aniqroq so'rang (masalan, bitta o'quvchi haqida)")


class GeminiAssistant:
    def __init__(self) -> None:
        from google import genai

        s = get_settings()
        # AI yordamchi tez javob berishi uchun Flash-Lite birinchi, keyin asosiy va zaxira modellar
        raw = [s.gemini_explain_model, s.gemini_model, *[m.strip() for m in s.gemini_fallback_models.split(",") if m.strip()]]
        self.models = list(dict.fromkeys(m for m in raw if m))
        self.client = genai.Client(api_key=s.gemini_api_key)

    async def _generate(self, contents, config, models: list[str]):
        """Javob bergan modelni qaytaradi: suhbatning keyingi bosqichlari shu model bilan davom etadi.

        429 (daqiqalik limit) har bir modelda alohida hisoblanadi — kutib o'tirmasdan zaxira modelga o'tamiz,
        faqat oxirgi model qolganda qisqa kutamiz. Aks holda o'qituvchi javobni daqiqalab kutib qoladi.
        """
        from google.genai import errors

        last: Exception | None = None
        for i, model in enumerate(models):
            is_last = i == len(models) - 1
            for attempt in range(3 if is_last else 2):
                try:
                    response = await self.client.aio.models.generate_content(
                        model=model, contents=contents, config=config)
                    return response, model
                except errors.ServerError as exc:  # band: qisqa kutib qayta, keyin zaxira model
                    last = exc
                    await asyncio.sleep(1.0 * 2 ** attempt)
                except errors.ClientError as exc:
                    if exc.code == 429:
                        last = exc
                        if not is_last:
                            break
                        await asyncio.sleep(3 * 2 ** attempt)
                        continue
                    if exc.code == 404:
                        last = exc
                        break
                    raise AiError("AI so'rovni rad etdi. Savolni boshqacha yozib ko'ring") from exc
                except httpx.HTTPError as exc:
                    last = exc
                    await asyncio.sleep(1.0 * 2 ** attempt)
        raise AiError("AI hozir band. Bir daqiqadan keyin qayta so'rang") from last

    async def reply(self, tools: AssistantTools, history: list[dict[str, str]]) -> AssistantReply:
        from google.genai import types

        started = time.monotonic()
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM.format(teacher=tools.teacher.full_name, roster=await tools.roster()),
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t["name"], description=t["description"], parameters_json_schema=t["parameters"])
                for t in TOOL_SPECS
            ])],
            # Vositalarni o'zimiz chaqiramiz: har bir chaqiruv shu ustoz doirasida ekanini nazorat qilamiz
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            temperature=0.3,
            # Raqamlarni server hisoblaydi, AI faqat tushuntiradi: chuqur fikrlash shart emas, javob tezroq
            thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.LOW),
        )
        contents: list = [
            types.Content(role="user" if m["role"] == "user" else "model", parts=[types.Part(text=m["content"])])
            for m in history
        ]
        called: list[str] = []
        models = list(self.models)
        total_in = total_out = total_cached = 0
        used_model = models[0]
        for _ in range(MAX_TOOL_ROUNDS):
            response, used_model = await self._generate(contents, config, models)
            u = getattr(response, "usage_metadata", None)
            if u:
                total_in += u.prompt_token_count or 0
                total_out += (u.candidates_token_count or 0) + (u.thoughts_token_count or 0)
                total_cached += u.cached_content_token_count or 0
            # Ishlagan model birinchi o'ringa: keyingi bosqichda limitga urilgan modelni qayta sinamaymiz
            models = [used_model, *[m for m in models if m != used_model]]
            calls = response.function_calls or []
            if not calls:
                text = (response.text or "").strip()
                if not text:
                    raise AiError("AI javob bermadi. Savolni boshqacha yozib ko'ring")
                usage = Usage(
                    provider="gemini",
                    model=used_model,
                    input_tokens=total_in,
                    output_tokens=total_out,
                    cache_read_tokens=total_cached,
                    duration_ms=int((time.monotonic() - started) * 1000),
                )
                return AssistantReply(text=text, attachments=tools.attachments, tool_calls=called, usage=usage)
            # Model javobini o'zgartirmay qaytaramiz (fikrlash imzolari saqlanishi shart)
            contents.append(response.candidates[0].content)
            parts = []
            for call in calls:
                called.append(call.name)
                try:
                    result = await tools.call(call.name, dict(call.args or {}))
                except Exception:
                    log.exception("Vosita xatosi: %s", call.name)
                    result = {"error": "Ma'lumotni olishda xato"}
                parts.append(types.Part.from_function_response(name=call.name, response=result))
            contents.append(types.Content(role="user", parts=parts))
        raise AiError("Savol juda murakkab bo'lib ketdi. Aniqroq so'rang (masalan, bitta o'quvchi haqida)")


class FakeAssistant:
    """Kalitsiz rejim va testlar uchun: vositalarni haqiqatan chaqiradi, javobni shablon bilan yozadi."""

    async def reply(self, tools: AssistantTools, history: list[dict[str, str]]) -> AssistantReply:
        question = history[-1]["content"]
        called = []
        for word in question.replace("?", " ").replace(",", " ").split():
            if len(word) < 3:
                continue
            found = await tools.find_students(word)
            called.append("find_students")
            if found["count"] == 1:
                r = await tools.student_report(found["matches"][0]["student_id"])
                called.append("student_report")
                avg = r["avg_percent"]
                text = (f"**{r['name']}**: o'rtacha natija **{avg if avg is not None else '—'}%**, "
                        f"holat: {r['trend']['direction']}.\n"
                        f"• Topshirmagan vazifalar: {len(r['missing_assignments'])}\n"
                        f"• Guruhdagi o'rni: {r['rank_in_group']}/{r['group_size']}")
                return AssistantReply(text=text, attachments=tools.attachments, tool_calls=called)
        groups = await tools.list_groups()
        called.append("list_groups")
        if groups["groups"]:
            g = await tools.group_report(groups["groups"][0]["group_id"])
            called.append("group_report")
            text = (f"**{g['name']}** guruhida {g['students']} o'quvchi, o'rtacha natija "
                    f"**{g['avg_percent'] if g['avg_percent'] is not None else '—'}%**.")
        else:
            text = "Hali guruhingiz yo'q. Avval guruh yarating."
        return AssistantReply(text=text, attachments=tools.attachments, tool_calls=called)


def get_assistant():
    provider = get_settings().ai_provider
    if provider == "openai":
        return OpenAIAssistant()
    if provider == "gemini":
        return GeminiAssistant()
    return FakeAssistant()
