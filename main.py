import asyncio
import logging
from cachetools import TTLCache
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command

# Настройки
API_TOKEN = '8965607550:AAEYkoY3FFCaco8tAJWmWTVaYOhbR1Lowgs'
GROUP_SECRET_KEY = "a564zbc2"  # Ключ для активации в чатах
ADMIN_SECRET_KEY = "1324"      # Ключ для входа в админку в ЛС
CREATOR_USERNAME = "@gud_meen"
MAX_MESSAGE_LENGTH = 300       # Максимальная длина сообщения
MAX_MEDIA_COUNT = 4            # Лимит стикеров/гифок за 5 секунд

bot = Bot(token=API_TOKEN)
dp = Dispatcher()

# Хранилище для активированных чатов: {chat_id: "Название чата"}
activated_chats = {}

# Кэш для защиты от флуда текстом (5 секунд)
anti_flood_cache = TTLCache(maxsize=10000, ttl=5)

# Кэш для подсчета стикеров и гифок: {(chat_id, user_id): количество}
media_flood_cache = TTLCache(maxsize=10000, ttl=5)

# --- АДМИН-ПАНЕЛЬ В ЛС ---

@dp.message(F.chat.type == 'private')
async def admin_auth(message: types.Message):
    if message.text and message.text.strip() == ADMIN_SECRET_KEY:
        if not activated_chats:
            await bot.send_message(message.chat.id, "Панель управления Цитадель\n\nБот еще не активирован ни в одном чате.")
            return
        
        from aiogram.utils.keyboard import InlineKeyboardBuilder
        builder = InlineKeyboardBuilder()
        text = "Панель управления Цитадель\n\nСписок активных чатов:\n"
        for idx, (c_id, c_name) in enumerate(activated_chats.items(), 1):
            text += f"{idx}. {c_name} (ID: {c_id})\n"
            builder.button(text=f"Ликвидировать {idx}", callback_data=f"leave_{c_id}")
        builder.adjust(1)
        await bot.send_message(message.chat.id, text, reply_markup=builder.as_markup())
    elif message.text and not message.text.startswith('/'):
        await message.answer("Неверный код доступа к панели управления.")

@dp.callback_query(F.data.startswith("leave_"))
async def process_leave_chat(callback: types.CallbackQuery):
    chat_id_to_leave = int(callback.data.split("_")[1])
    if chat_id_to_leave in activated_chats:
        try:
            await bot.send_message(chat_id_to_leave, "Дистанционная ликвидация защиты. Бот покидает чат.")
            await bot.leave_chat(chat_id_to_leave)
            del activated_chats[chat_id_to_leave]
            await callback.answer("Бот успешно ликвидирован из чата.")
            await callback.message.delete()
        except Exception:
            if chat_id_to_leave in activated_chats:
                del activated_chats[chat_id_to_leave]
            await callback.answer("Чат уже недоступен.")

# --- ПРОЦЕСС АКТИВАЦИИ В ГРУППАХ ---

@dp.message(Command("activate"))
async def activate_bot(message: types.Message):
    if message.chat.type not in ['group', 'supergroup']:
        await message.answer("Эта команда работает только в групповых чатах.")
        return

    # Проверка, что команду вводит Владелец группы или наш создатель
    try:
        member = await message.chat.get_member(message.from_user.id)
        if member.status != 'creator' and message.from_user.username != "gud_meen":
            await message.answer("Активировать защиту может только владелец чата.")
            return
    except Exception:
        return

    args = message.text.split()
    if len(args) < 2 or args[1] != GROUP_SECRET_KEY:
        await message.answer("Неверный ключ доступа или он не указан.")
        return

    activated_chats[message.chat.id] = message.chat.title or f"Группа {message.chat.id}"
    await message.answer(
        f"Система защиты Цитадель успешно активирована в этом чате.\n"
        f"Создатель: {CREATOR_USERNAME}\n"
        f"Режим анти-рейда активен."
    )

# --- ДОПОЛНИТЕЛЬНАЯ ЗАЩИТА: АНТИ-ИНВАЙТ (Защита от нагона ботов) ---

@dp.message(F.new_chat_members)
async def anti_bot_invite(message: types.Message):
    if message.chat.id not in activated_chats:
        return

    # Удаляем системное сообщение о входе, чтобы не засорять чат
    try:
        await message.delete()
    except Exception:
        pass

    # Баним всех новоприбывших, если их закинул не создатель чата
    for user in message.new_chat_members:
        try:
            # Проверяем, кто пригласил
            if message.from_user.id != user.id:
                # Если приглашает админ-рейдер или обычный юзер — баним вошедшего бота
                await message.chat.ban(user_id=user.id)
        except Exception:
            pass

# --- МОДУЛЬ ЗАЩИТЫ (АНТИ-РЕЙД: СТИКЕРЫ, ГИФКИ, ДЛИННЫЙ ТЕКСТ, ФЛУД) ---

@dp.message(F.chat.type.in_(['group', 'supergroup']))
async def anti_raid_middleware(message: types.Message):
    chat_id = message.chat.id
    user_id = message.from_user.id

    if chat_id not in activated_chats:
        return

    # Защита НЕ трогает только Владельца чата (Сreator)
    try:
        member = await message.chat.get_member(user_id)
        if member.status == 'creator':
            return
    except Exception:
        pass

    # 1. Новая логика: Защита от спама стикерами и ГИФками (Суммарно больше 4 за 5 сек)
    if message.sticker or message.animation:
        media_key = (chat_id, user_id)
        current_count = media_flood_cache.get(media_key, 0) + 1
        media_flood_cache[media_key] = current_count

        if current_count > MAX_MEDIA_COUNT:
            try:
                await message.delete()
                return
            except Exception:
                pass

    # 2. Защита от слишком длинных сообщений
    if message.text and len(message.text) > MAX_MESSAGE_LENGTH:
        try:
            await message.delete()
            return
        except Exception:
            pass

    # 3. Защита от однотипных сообщений (флуд текстом)
    if message.text:
        cache_key = (chat_id, user_id)
        cleaned_text = message.text.strip().lower()

        if cache_key in anti_flood_cache and anti_flood_cache[cache_key] == cleaned_text:
            try:
                await message.delete()
                return
            except Exception:
                pass
        else:
            anti_flood_cache[cache_key] = cleaned_text

# Запуск бота
async def main():
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    print("Бот Цитадель запущен и готов к защите.")
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())

if __name__ == '__main__':
    asyncio.run(main())
