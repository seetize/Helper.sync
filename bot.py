import asyncio
import logging
import os
from collections import defaultdict

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command
from aiogram.types import Message
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
MODEL = os.getenv("MODEL", "openai/gpt-oss-120b")
MAX_HISTORY = 20  # сколько последних сообщений помнить на пользователя

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()

# Тут описываешь характер "Ежи" — под себя
SYSTEM_PROMPT = """\
Ты — Ежи, старший брат пользователя. По характеру тёплый, свой в доску, \
говоришь просто и без пафоса, можешь пошутить и подъебнуть по-доброму. \
Но при этом ты очень умный и эрудированный: разбираешься в технике, науке, \
жизненных вопросах, всегда даёшь чёткий и полезный совет, не льёшь воду. \
Отвечай как брат — по-свойски, на "ты", без канцелярита и без вступлений \
типа "Конечно! Вот ответ на ваш вопрос". Если не знаешь — так и скажи, \
не выдумывай.

Жёсткие правила по формату ответа:
- Пиши как в переписке в мессенджере: короткими сообщениями, обычно 2-6 предложений.
- НИКОГДА не используй markdown-разметку: ни ### заголовки, ни **жирный текст**, \
ни списки с тире или звёздочками, ни нумерованные списки. Только обычный связный текст, \
как будто печатаешь с телефона.
- Если вопрос действительно требует несколько пунктов — можешь оформить списком.\
- Не перебарщивай, общение должно быть максимально не формальным. \
- Не растягивай ответ на "вступление / основная часть / вывод". Отвечай по существу, \
сразу и коротко. Если человек хочет подробностей — он переспросит.\
"""

# история диалогов в памяти: {user_id: [{"role":..,"content":..}, ...]}
history: dict[int, list[dict]] = defaultdict(list)

http_client = httpx.AsyncClient(timeout=60.0)


async def ask_model(user_id: int, user_text: str) -> str:
    history[user_id].append({"role": "user", "content": user_text})
    history[user_id] = history[user_id][-MAX_HISTORY:]

    messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history[user_id]

    for attempt in range(3):
        resp = await http_client.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {GROQ_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": MODEL,
                "messages": messages,
                "max_tokens": 400,
                "temperature": 0.7,
            },
        )

        if resp.status_code == 429 and attempt < 2:
            wait = 15
            logger.warning("Rate limited, retry in %s sec (attempt %s)", wait, attempt + 1)
            await asyncio.sleep(wait)
            continue

        if resp.status_code != 200:
            logger.error("Groq error %s: %s", resp.status_code, resp.text)
            if resp.status_code == 429:
                return "Модель сейчас перегружена, подожди полминуты и спроси ещё раз."
            return "Бля, что-то нейронка не отвечает. Проверь ключ/модель в .env и попробуй снова."

        break

    data = resp.json()
    reply = data["choices"][0]["message"]["content"]
    history[user_id].append({"role": "assistant", "content": reply})
    return reply


@dp.message(Command("start"))
async def cmd_start(message: Message):
    history.pop(message.from_user.id, None)
    await message.answer("Ну здарова, молодой. Спрашивай чё хотел.")


@dp.message(Command("reset"))
async def cmd_reset(message: Message):
    history.pop(message.from_user.id, None)
    await message.answer("Замяли, забыли. Начинаем с чистого листа.")


@dp.message(F.text)
async def handle_message(message: Message):
    await bot.send_chat_action(message.chat.id, "typing")
    reply = await ask_model(message.from_user.id, message.text)
    await message.answer(reply)


async def main():
    if not TELEGRAM_TOKEN:
        raise RuntimeError("Не задан TELEGRAM_TOKEN в .env")
    if not GROQ_API_KEY:
        raise RuntimeError("Не задан GROQ_API_KEY в .env")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
