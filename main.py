import asyncio
import json
import os
from aiogram import Bot, Dispatcher, F, types
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

from config import BOT_TOKEN, ADMIN_ID

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)

# Файл для хранения активных чатов
CHATS_FILE = "active_chats.json"

# Загрузка активных чатов
def load_chats():
    if os.path.exists(CHATS_FILE):
        with open(CHATS_FILE, "r") as f:
            return json.load(f)
    return {}

def save_chats(chats):
    with open(CHATS_FILE, "w") as f:
        json.dump(chats, f, indent=4)

# Состояние для админа (когда он в диалоге с пользователем)
class AdminChatState(StatesGroup):
    in_chat = State()

# ---------- ХЕЛПЕРЫ ----------
def get_main_admin_keyboard():
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📋 Список покупателей", callback_data="list_users")],
        [InlineKeyboardButton(text="➕ Завершить все чаты", callback_data="close_all")]
    ])
    return kb

def get_user_waiting_keyboard():
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏳ Ожидайте ответа...", callback_data="noop")],
    ])
    return kb

# ---------- СТАРТ ДЛЯ ПОКУПАТЕЛЯ ----------
@dp.message(Command("start"))
async def start_user(message: Message, state: FSMContext):
    user_id = str(message.from_user.id)
    args = message.text.split()
    identifier = args[1] if len(args) > 1 else "unknown"

    chats = load_chats()
    if user_id in chats:
        await message.answer("✅ Вы уже в системе ожидания. Админ свяжется с вами.")
        return

    # Добавляем пользователя в ожидание
    chats[user_id] = {
        "username": message.from_user.username,
        "full_name": message.from_user.full_name,
        "status": "waiting",
        "identifier": identifier
    }
    save_chats(chats)

    await message.answer(
        f"🟢 *Добро пожаловать!*\n\n"
        f"Вы купили товар (идентификатор: `{identifier}`).\n"
        f"Ожидайте, пока администратор выдаст вам аккаунт.\n\n"
        f"➡️ Как только аккаунт будет готов, администратор напишет вам сюда.",
        parse_mode="Markdown"
    )

    # Уведомляем админа
    await bot.send_message(
        ADMIN_ID,
        f"🆕 *Новый покупатель*\n"
        f"ID: `{user_id}`\n"
        f"Имя: {message.from_user.full_name}\n"
        f"Товар: {identifier}",
        parse_mode="Markdown",
        reply_markup=get_main_admin_keyboard()
    )

# ---------- КОМАНДЫ АДМИНА ----------
@dp.message(Command("admin"))
async def admin_panel(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer("🔐 Админ-панель активна", reply_markup=get_main_admin_keyboard())

@dp.callback_query(F.data == "list_users")
async def list_users(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Доступ запрещён", show_alert=True)
        return

    chats = load_chats()
    waiting = {uid: data for uid, data in chats.items() if data["status"] == "waiting"}

    if not waiting:
        await callback.message.edit_text("📭 Нет ожидающих покупателей.", reply_markup=get_main_admin_keyboard())
        await callback.answer()
        return

    text = "📋 *Ожидающие покупатели:*\n\n"
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for uid, data in waiting.items():
        name = data.get("full_name", "Без имени")
        ident = data.get("identifier", "?")
        text += f"• {name} (`{uid}`) – товар {ident}\n"
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(text=f"💬 Чат с {name[:20]}", callback_data=f"start_chat_{uid}")
        ])

    keyboard.inline_keyboard.append([InlineKeyboardButton(text="🔙 Назад", callback_data="back_admin")])

    await callback.message.edit_text(text, parse_mode="Markdown", reply_markup=keyboard)
    await callback.answer()

@dp.callback_query(F.data == "back_admin")
async def back_admin(callback: CallbackQuery):
    await callback.message.edit_text("🔐 Админ-панель", reply_markup=get_main_admin_keyboard())
    await callback.answer()

@dp.callback_query(F.data.startswith("start_chat_"))
async def start_chat_with_user(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Нет прав", show_alert=True)
        return

    user_id = callback.data.split("_")[-1]
    chats = load_chats()

    if user_id not in chats:
        await callback.answer("Пользователь больше не в системе", show_alert=True)
        await callback.message.edit_text("❌ Пользователь не найден.", reply_markup=get_main_admin_keyboard())
        return

    # Меняем статус на "in_chat"
    chats[user_id]["status"] = "in_chat"
    save_chats(chats)

    await state.set_state(AdminChatState.in_chat)
    await state.update_data(current_user=user_id)

    # Клавиатура для закрытия чата
    close_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Завершить чат (выдать аккаунт)", callback_data="close_chat")]
    ])

    await callback.message.edit_text(
        f"💬 *Вы в чате с пользователем*\n"
        f"ID: `{user_id}`\n"
        f"Имя: {chats[user_id]['full_name']}\n\n"
        f"📎 Отправляйте сюда логин/пароль или текст.\n"
        f"▶️ Когда выдадите аккаунт – нажмите кнопку внизу.",
        parse_mode="Markdown",
        reply_markup=close_kb
    )

    # Уведомляем пользователя, что админ начал диалог
    await bot.send_message(
        int(user_id),
        "🔔 *Администратор начал диалог с вами!*\n"
        "Ожидайте, скоро вам выдадут аккаунт.",
        parse_mode="Markdown"
    )

    await callback.answer()

@dp.callback_query(F.data == "close_chat")
async def close_chat(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Нет прав", show_alert=True)
        return

    data = await state.get_data()
    user_id = data.get("current_user")
    if not user_id:
        await callback.answer("Нет активного чата")
        return

    chats = load_chats()
    if user_id in chats:
        del chats[user_id]  # полностью удаляем пользователя (аккаунт выдан)
        save_chats(chats)

    await state.clear()
    await callback.message.edit_text(
        "✅ Чат завершён. Аккаунт выдан, пользователь удалён из очереди.",
        reply_markup=get_main_admin_keyboard()
    )

    await bot.send_message(
        int(user_id),
        "✅ *Аккаунт выдан!*\n\n"
        "Администратор завершил чат. Если возникнут вопросы – обратитесь за новой поддержкой через стартовую ссылку.\n"
        "Спасибо за покупку! 🎉",
        parse_mode="Markdown"
    )

@dp.callback_query(F.data == "close_all")
async def close_all_chats(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Нет прав")
        return

    chats = load_chats()
    for uid in list(chats.keys()):
        await bot.send_message(
            int(uid),
            "⚠️ *Сеанс поддержки закрыт администратором.*\n"
            "Если вы ещё не получили аккаунт – запустите бота заново.",
            parse_mode="Markdown"
        )
    save_chats({})
    await callback.message.edit_text("🧹 Все чаты закрыты, очередь очищена.", reply_markup=get_main_admin_keyboard())
    await callback.answer()

# ---------- ПЕРЕСЫЛКА СООБЩЕНИЙ МЕЖДУ АДМИНОМ И ПОЛЬЗОВАТЕЛЕМ ----------
@dp.message(AdminChatState.in_chat)
async def forward_admin_to_user(message: Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return

    data = await state.get_data()
    user_id = data.get("current_user")
    if not user_id:
        await message.answer("❌ Чат не активен. Начните заново через /admin")
        await state.clear()
        return

    try:
        if message.text:
            await bot.send_message(int(user_id), f"👤 *Администратор:*\n{message.text}", parse_mode="Markdown")
        elif message.photo:
            await bot.send_photo(int(user_id), message.photo[-1].file_id, caption="📸 *Администратор:*" + (message.caption or ""))
        elif message.document:
            await bot.send_document(int(user_id), message.document.file_id, caption="📎 *Администратор:*" + (message.caption or ""))
        else:
            await message.answer("⚠️ Пока поддерживаются только текст, фото и документы.")
            return
        await message.answer("✅ Сообщение отправлено покупателю.")
    except Exception as e:
        await message.answer(f"❌ Ошибка: пользователь заблокировал бота или удалён. Чат будет закрыт.\n{str(e)}")
        # Автоматически закрываем чат
        await close_chat_auto(user_id, state)

async def close_chat_auto(user_id: str, state: FSMContext):
    chats = load_chats()
    if user_id in chats:
        del chats[user_id]
        save_chats(chats)
    await state.clear()
    await bot.send_message(ADMIN_ID, f"⚡ Чат с {user_id} автоматически закрыт.")

# ---------- ОБРАБОТКА СООБЩЕНИЙ ОТ ПОЛЬЗОВАТЕЛЯ ----------
@dp.message()
async def user_to_admin(message: Message):
    user_id = str(message.from_user.id)
    chats = load_chats()

    if user_id not in chats:
        await message.answer("⚠️ Вы не в активной сессии. Запустите бота командой /start (со ссылкой от продавца).")
        return

    status = chats[user_id]["status"]
    if status != "in_chat":
        await message.answer("⏳ Вы в очереди. Администратор свяжется с вами, когда освободится.")
        return

    # Пересылаем админу
    try:
        if message.text:
            await bot.send_message(ADMIN_ID, f"📩 *От {chats[user_id]['full_name']}:*\n{message.text}")
        elif message.photo:
            await bot.send_photo(ADMIN_ID, message.photo[-1].file_id, caption=f"📸 *От {chats[user_id]['full_name']}:*")
        elif message.document:
            await bot.send_document(ADMIN_ID, message.document.file_id, caption=f"📎 *От {chats[user_id]['full_name']}:*")
        else:
            await message.answer("Пока поддерживаются только текст, фото и документы.")
        await message.answer("✉️ Сообщение отправлено администратору.")
    except:
        await message.answer("❌ Ошибка отправки.")

# ---------- ЗАПУСК ----------
async def main():
    print("🤖 Бот-поддержка запущен")
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())