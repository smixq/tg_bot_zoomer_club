import asyncio
import logging
import re
import os
from dotenv import load_dotenv 
import aiosqlite
from aiosqlite import IntegrityError
import datetime
from dateutil import parser


from aiogram.client.default import DefaultBotProperties 
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters.command import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.state import State, StatesGroup

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
DATABASE_NAME = "registred_users.sql"
CHANNEL_USERNAME = "@zoomerclubmsk"

logging.basicConfig(level=logging.INFO)

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode='HTML')) 
dp = Dispatcher(storage=MemoryStorage())
admin_ids_str = os.getenv("ADMIN_IDS", "") 
ADMIN_IDS = [int(id_str.strip()) for id_str in admin_ids_str.split(',') if id_str.strip()]
# ---------------------------- STATES ---------------------------

class EventCreation(StatesGroup):
    title = State()       
    description = State() 
    date = State()

class Registration(StatesGroup):
    name = State() 
    age = State() 
    phone = State()
    event_id = State()

class AddAdmin(StatesGroup):
    telegram_id = State()

class GetAttendees(StatesGroup):
    """Состояния для получения списка зарегистрированных пользователей."""
    waiting_for_event_selection = State()

# ------------------------- START & NAVIGATION ---------------------------

@dp.message(Command("start"))
async def cmd_start_registration(message: types.Message, state: FSMContext):
    await state.clear() 
    
    if message.from_user.id in ADMIN_IDS:
        get_guests = types.InlineKeyboardButton(text="📋 Список всех гостей", callback_data="get_guests_list")
        list_events = types.InlineKeyboardButton(text="👥 Гости по мероприятию", callback_data="get_list_events")

        add_event = types.InlineKeyboardButton(text="➕ Создать мероприятие", callback_data="add_new_event")
        delete_event = types.InlineKeyboardButton(text="🗑 Удалить мероприятие", callback_data="delete_event")
        open_or_close_event = types.InlineKeyboardButton(text="✅/❌ Открыть/Закрыть регистрацию", callback_data="open_or_close_event") 

        add_admin = types.InlineKeyboardButton(text="⚙️👤 Добавить админа", callback_data="add_new_admin")
        delete_admin = types.InlineKeyboardButton(text="🗑👤 Удалить админа", callback_data="delete_admin")

        inline_kb = types.InlineKeyboardMarkup(inline_keyboard=[
            [get_guests], 
            [list_events], 
            [add_event], 
            [delete_event], 
            [open_or_close_event], 
            [add_admin, delete_admin]
        ])

        await message.answer("<b>Вы зашли как администратор.</b> Выберите действие:", reply_markup=inline_kb)
    else:
        await show_events_for_registration(message, state)

@dp.message(Command("cancel"))
@dp.message(F.text.casefold() == "отмена")
async def cmd_cancel(message: types.Message, state: FSMContext):
    """Позволяет выйти из любого состояния FSM."""
    current_state = await state.get_state()
    if current_state is None:
        await message.answer("Вы не в процессе заполнения формы. Нажмите /start.")
        return

    await state.clear()
    await message.answer("Действие отменено. Нажмите /start для начала работы.")

# ------------------------- USER Registration ---------------------------
async def show_events_for_registration(message_or_callback: types.Message | types.CallbackQuery, state: FSMContext):
    message = message_or_callback.message if isinstance(message_or_callback, types.CallbackQuery) else message_or_callback
    
    if not await is_user_subscribed(message.from_user.id):
        subscribe_button = types.InlineKeyboardButton(
            text="📢 Подписаться на канал", 
            url=f"https://t.me/{CHANNEL_USERNAME.replace('@', '')}"
        )
        check_button = types.InlineKeyboardButton(
            text="✅ Я подписался", 
            callback_data="check_subscription"
        )
        
        keyboard = types.InlineKeyboardMarkup(inline_keyboard=[[subscribe_button], [check_button]])
        
        await message.answer(
            "📢 <b>Для регистрации на мероприятия необходимо подписаться на наш канал!</b>\n\n"
            f"Подпишитесь на канал: {CHANNEL_USERNAME}\n"
            "После подписки нажмите кнопку <b>«Я подписался»</b>",
            reply_markup=keyboard
        )
        return
    
    async with aiosqlite.connect(DATABASE_NAME) as conn:
        async with conn.execute("SELECT id, title, date FROM events WHERE is_active = 1 ORDER BY date") as cursor:
            events = await cursor.fetchall()
            
    if not events:
        await message.answer("Извините, сейчас нет <b>активных</b> мероприятий для регистрации.")
        return
        
    keyboard_buttons = []
    for row in events:
        event_id, event_title, event_date = row
        if await is_registration_open(event_id):
            keyboard_buttons.append(types.InlineKeyboardButton(text=f"{event_title}, Дата: {event_date}", callback_data=f"reg_event_{event_id}"))
    
    if not keyboard_buttons:
        await message.answer("На данный момент все мероприятия уже начались или регистрация закрыта.")
        return
        
    inline_kb = types.InlineKeyboardMarkup(inline_keyboard=[[b] for b in keyboard_buttons])
    
    await message.answer("Выберите мероприятие для регистрации:", reply_markup=inline_kb)
    await state.set_state(Registration.event_id)

@dp.callback_query(F.data == "check_subscription")
async def check_subscription(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer()
    
    if await is_user_subscribed(callback.from_user.id):
        await callback.message.edit_text("✅ <b>Отлично! Вы подписаны на канал.</b>")
        await show_events_for_registration(callback, state)
    else:
        subscribe_button = types.InlineKeyboardButton(
            text="📢 Подписаться на канал", 
            url=f"https://t.me/{CHANNEL_USERNAME.replace('@', '')}"
        )
        check_button = types.InlineKeyboardButton(
            text="✅ Я подписался", 
            callback_data="check_subscription"
        )
        
        keyboard = types.InlineKeyboardMarkup(inline_keyboard=[[subscribe_button], [check_button]])
        
        await callback.message.edit_text(
            "❌ <b>Вы еще не подписаны на канал!</b>\n\n"
            f"Подпишитесь на канал: {CHANNEL_USERNAME}\n"
            "После подписки нажмите кнопку <b>«Я подписался»</b>",
            reply_markup=keyboard
        )

@dp.callback_query(F.data.startswith("reg_event_"))
async def process_event(callback: types.CallbackQuery, state: FSMContext):
    if not await is_user_subscribed(callback.from_user.id):
        subscribe_button = types.InlineKeyboardButton(
            text="📢 Подписаться на канал", 
            url=f"https://t.me/{CHANNEL_USERNAME.replace('@', '')}"
        )
        check_button = types.InlineKeyboardButton(
            text="✅ Я подписался", 
            callback_data="check_subscription"
        )
        
        keyboard = types.InlineKeyboardMarkup(inline_keyboard=[[subscribe_button], [check_button]])
        
        await callback.message.edit_text(
            "❌ <b>Для регистрации на мероприятия необходимо подписаться на наш канал!</b>\n\n"
            f"Подпишитесь на канал: {CHANNEL_USERNAME}\n"
            "После подписки нажмите кнопку <b>«Я подписался»</b>",
            reply_markup=keyboard
        )
        return
        
    event_id = int(callback.data.split("_")[-1])
    await callback.answer()

    if await is_user_reg_on_event(callback.from_user.id, event_id):
        await callback.message.edit_text("Вы <b>уже зарегистрировались</b> на это мероприятие.")
        await state.clear() 
        await show_events_for_registration(callback.message, state)
        return

    await state.update_data(selected_event_id=event_id)
    await state.set_state(Registration.name)
    await callback.message.edit_text("Как вас зовут?")


@dp.callback_query(F.data == "cancel_registration")
async def process_cancel_registration(callback: types.CallbackQuery, state: FSMContext):
    await callback.answer("Регистрация отменена.")
    await state.clear()
    await callback.message.edit_text("❌ Регистрация отменена.") 
    await show_events_for_registration(callback.message, state)


async def is_user_reg_on_event(telegram_id, event_id):
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute(
                "SELECT COUNT(*) FROM users WHERE telegram_id = ? AND event_id = ?", 
                (telegram_id, event_id)
            )
            count = await cursor.fetchone()
            return count[0] > 0 
    except Exception as e:
        logging.error(f"Ошибка при проверке регистрации пользователя: {e}")
        return False


@dp.message(Registration.name, F.text)
async def process_name(message: types.Message, state: FSMContext):
    await state.update_data(user_name=message.text.strip())
    await state.set_state(Registration.age)
    await message.answer("Сколько вам лет?")

@dp.message(Registration.age, F.text)
async def process_age(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        await message.answer("Пожалуйста, введите возраст <b>числом</b>.")
        return
    age = int(message.text)
    if age < 16:
        await message.answer("Разрешенный возраст 16+.")
        return
    if age > 100:
        await message.answer("Введите корректный возраст.")
        return
        
    await state.update_data(user_age=age)
    await state.set_state(Registration.phone)
    await message.answer("Введите номер телефона в формате: <code>+79001234567</code> или <code>89001234567</code>.")
    

@dp.message(Registration.phone, F.text)
async def process_phone(message: types.Message, state: FSMContext):
    phone = message.text.strip()
    cleaned_phone = re.sub(r'[^\d\+]', '', phone)
    final_phone = None
    
    if cleaned_phone.startswith('8') and len(cleaned_phone) == 11:
        final_phone = '+7' + cleaned_phone[1:]
    elif cleaned_phone.startswith('7') and len(cleaned_phone) == 11:
        final_phone = '+' + cleaned_phone
    elif cleaned_phone.startswith('+7') and len(cleaned_phone) == 12:
        final_phone = cleaned_phone
    
    if not final_phone or len(final_phone) != 12:
        await message.answer(
            "Пожалуйста, введите номер телефона в корректном формате: <code>+79001234567</code> или <code>89001234567</code>."
        )
        return

    await state.update_data(user_phone=final_phone)
    user_data = await state.get_data()
    selected_event_id = user_data["selected_event_id"]
    
    registration_successful = False
    
    try:
        sql_query = """
        INSERT INTO users (telegram_id, name, age, phone, event_id)
        VALUES(?, ?, ?, ?, ?)
        """
        async with aiosqlite.connect(DATABASE_NAME) as conn: 
            cursor = await conn.execute("SELECT title, description, date FROM events WHERE id = ?", (selected_event_id,))
            event_row = await cursor.fetchone()
            
            if event_row:
                event_title = event_row[0] 
                event_description = event_row[1] 
                event_date = event_row[2]
            await conn.execute(sql_query, (
                message.from_user.id,
                user_data["user_name"],
                user_data["user_age"],
                user_data["user_phone"],
                selected_event_id 
            ))
            await conn.commit()
            
        final_message = (
                f"<b>✅ Вы успешно зарегистрировались на мероприятие '{event_title}'!</b>\n"
                f"Ждём вас в гости <b>{event_date}.</b>\n\n"
                f"Описание: {event_description}\n\n"
                f"Данные регистрации:\n"
                f"Имя: {user_data['user_name']}\n"
                f"Возраст: {user_data['user_age']} лет\n"
                f"Номер телефона: <code>{user_data['user_phone']}</code>\n\n"
                f"✅ Покажите это сообщение на входе, чтобы попасть на мероприятие."
            )
        await message.answer(final_message)
        registration_successful = True
        
    except IntegrityError:
         logging.warning(f"Повторная регистрация на мероприятие {selected_event_id} пользователя: {message.from_user.id}")
         await message.answer("Вы <b>уже зарегистрированы</b> на это мероприятие. Спасибо.")
         registration_successful = True
         
    except Exception as e:
         logging.error(f"❌ Ошибка вставки данных в БД: {e}")
         await message.answer(f"❌ Произошла ошибка при регистрации. Попробуйте еще раз или используйте /cancel. Ошибка: <code>{e}</code>")
    finally:
        await state.clear()
        # if registration_successful:
        #      await show_events_for_registration(message, state)

# ------------------------ ADMIN ADD EVENT ----------------------------
@dp.callback_query(F.data == "add_new_event")
async def start_add_event(callback: types.CallbackQuery, state: FSMContext):
    if (callback.from_user.id not in ADMIN_IDS):
        return
    
    await state.set_state(EventCreation.title)
    await callback.message.edit_text("Введите <b>название</b> нового мероприятия:")
    await callback.answer()

@dp.message(EventCreation.title, F.text)
async def process_event_title(message: types.Message, state: FSMContext):
    await state.update_data(event_title=message.text.strip())
    await state.set_state(EventCreation.description)
    await message.answer("Теперь введите <b>описание</b> мероприятия:")

@dp.message(EventCreation.description, F.text)
async def process_event_description(message: types.Message, state: FSMContext):
    await state.update_data(event_description=message.text.strip())
    await state.set_state(EventCreation.date)
    await message.answer("Введите <b>дату и время</b> мероприятия (например: <code>15.12.2025 19:00</code>):")

@dp.message(EventCreation.date, F.text)
async def process_event_date(message: types.Message, state: FSMContext):
    date_input = message.text.strip()
    
    if not re.match(r'^\d{1,2}\.\d{1,2}\.\d{4} \d{1,2}:\d{2}$', date_input):
        await message.answer(
            "❌ Неверный формат даты!\n\n"
            "Используйте: <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>\n"
            "Например: <code>15.12.2025 19:00</code>"
        )
        return
    
    try:
        date_part, time_part = date_input.split()
        day, month, year = map(int, date_part.split('.'))
        hour, minute = map(int, time_part.split(':'))
        
        if (day < 1 or day > 31 or 
            month < 1 or month > 12 or 
            year < 2024 or 
            hour < 0 or hour > 23 or 
            minute < 0 or minute > 59):
            await message.answer(
                "❌ Неверная дата или время!\n\n"
                "Проверьте:\n"
                "• День: 1-31\n"
                "• Месяц: 1-12\n" 
                "• Год: 2024+\n"
                "• Часы: 0-23\n"
                "• Минуты: 0-59\n\n"
                "Пример: <code>15.12.2025 19:00</code>"
            )
            return
            
    except ValueError:
        await message.answer(
            "❌ Ошибка в формате!\n\n"
            "Используйте: <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>\n"
            "Например: <code>15.12.2025 19:00</code>"
        )
        return
    
    data = await state.get_data()
    title = data["event_title"]
    description = data["event_description"]
    date = date_input
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            await conn.execute(
                "INSERT INTO events (title, description, date, is_active) VALUES (?, ?, ?, 1)",  # is_active = 1
                (title, description, date)
            )
            await conn.commit()
            
            cursor = await conn.execute("SELECT id, title, date, is_active FROM events WHERE title = ?", (title,))
            created_event = await cursor.fetchone()
            
            if created_event:
                event_id, event_title, event_date, is_active = created_event
                logging.info(f"Создано мероприятие: ID={event_id}, Название='{event_title}', Дата='{event_date}', Активно={is_active}")
            
            await message.answer(
                f"✅ <b>Мероприятие создано!</b>\n\n"
                f"<b>Название:</b> {title}\n"
                f"<b>Дата:</b> <code>{date}</code>\n"
                f"<b>Статус:</b> ✅ Регистрация ОТКРЫТА\n\n"
                "Регистрация автоматически закроется в указанное время."
            )
    except IntegrityError:
        await message.answer(f"❌ Мероприятие с названием <b>'{title}'</b> уже существует. Используйте другое название.")
    except Exception as e:
        logging.error(f"❌ Ошибка при создании мероприятия: {e}")
        await message.answer(f"❌ Произошла ошибка при сохранении мероприятия в БД: <code>{e}</code>")
    finally:
        await state.clear()

# ------------------------ ADMIN OPEN OR CLOSE EVENT ----------------------------
@dp.callback_query(F.data == "open_or_close_event")
async def update_event_status(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await callback.answer()
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            async with conn.execute("SELECT id, title, is_active FROM events ORDER BY ID") as cursor:
                events = await cursor.fetchall()
            
            if not events:
                await callback.message.edit_text("В базе данных нет мероприятий.")
                return

        response_text = "Выберите мероприятие, которому хотите <b>обновить статус регистрации</b>:\n\n"
        buttons = []
        
        for event_id, title, is_active in events:
            active_state = "❌ Закрыта"
            if is_active:
                active_state = "✅ Открыта"
                
            buttons.append(
                types.InlineKeyboardButton(text=f"{event_id}. {title} ({active_state})", callback_data=f"update_event_status_{event_id}")
            )
            
        inline_keyboard = [[b] for b in buttons] 
        
        keyboard = types.InlineKeyboardMarkup(inline_keyboard=inline_keyboard)
        
        await callback.message.edit_text(response_text, reply_markup=keyboard)
        
    except Exception as e:
        logging.error(f"Ошибка при получении списка мероприятий для обновления: {e}")
        await callback.message.answer(f"Произошла ошибка при получении списка мероприятий: <code>{e}</code>")

@dp.callback_query(F.data.startswith("update_event_status_"))
async def process_update_event_status(callback: types.CallbackQuery):
    await callback.answer()
    event_id_to_uptade = int(callback.data.split("_")[-1])
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            curr = await conn.execute("SELECT id, title, description, date, is_active FROM events WHERE id = (?)", (event_id_to_uptade,))
            event = await curr.fetchone()
            
        if not event:
            await callback.message.edit_text(f"Мероприятие с ID <code>{event_id_to_uptade}</code> не найдено.")
            return

        event_id, event_title, event_description, event_date, event_is_active = event
        
        response_text = "✅ Открыть регистрацию"
        event_status = "open"
        if event_is_active:
            response_text = "❌ Закрыть регистрацию"
            event_status = "close"

        inline_button = types.InlineKeyboardButton(
            text=response_text, 
            callback_data=f"set_event_status_{event_id_to_uptade}_{event_status}" 
        )
        
        keyboard = types.InlineKeyboardMarkup(inline_keyboard=[
            [inline_button]
        ])
        
        message_text = (
            f"Вы выбрали: <b>{event_title}</b> (ID: <code>{event_id}</code>)\n"
            f"Описание: <i>{event_description}</i>\n"
            f"Дата: <code>{event_date}</code>\n\n"
            f"Текущий статус: {'<b>✅ ОТКРЫТА</b>' if event_is_active else '<b>❌ ЗАКРЫТА</b>'}"
        )
        
        await callback.message.edit_text(
            text=message_text, 
            reply_markup=keyboard
        )
            
    except Exception as e:
        logging.error(f"Ошибка при обращении к мероприятию для обновления: {e}")
        await callback.message.answer(f"Произошла ошибка при обращении к мероприятию: <code>{e}</code>")
    
@dp.callback_query(F.data.startswith("set_event_status_"))
async def set_event_status(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("У вас нет прав.", show_alert=True)
        return
        
    await callback.answer()
    
    parts = callback.data.split("_") 
    event_id = int(parts[3])
    new_status = parts[4] # 'open' или 'close'
    
    new_is_active = 1 if new_status == 'open' else 0
    status_text = "Открыта ✅" if new_is_active else "Закрыта ❌"

    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            await conn.execute(
                "UPDATE events SET is_active = ? WHERE id = ?",
                (new_is_active, event_id)
            )
            await conn.commit()
            
            cursor = await conn.execute("SELECT title FROM events WHERE id = ?", (event_id,))
            event_title = (await cursor.fetchone())[0]

        await callback.message.edit_text(
            f"✅ Регистрация на мероприятие <b>{event_title}</b> (ID: <code>{event_id}</code>) теперь: <b>{status_text}</b>."
        )
        
    except Exception as e:
        logging.error(f"Ошибка при обновлении статуса мероприятия ID {event_id}: {e}")
        await callback.message.edit_text(
            f"❌ Не удалось обновить статус. Ошибка: <code>{e}</code>"
        )
# ------------------------ ADMIN DELETE EVENT ----------------------------
@dp.callback_query(F.data == "delete_event")
async def delete_event(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await callback.answer()
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            async with conn.execute("SELECT id, title FROM events ORDER BY ID") as cursor:
                events = await cursor.fetchall()
            
            if not events:
                await callback.message.answer("В базе данных нет мероприятий, которые можно удалить.")
                return

        response_text = "Выберите мероприятие, которое хотите <b>удалить безвозвратно</b> (будут удалены и все регистрации):"
        buttons = []
        
        for event_id, title in events:
            buttons.append(
                types.InlineKeyboardButton(text=f"🗑 {event_id}. {title}", callback_data=f"confirm_delete_event_{event_id}")
            )
            
        keyboard = types.InlineKeyboardMarkup(
            inline_keyboard=[[b] for b in buttons]
        )
        
        await callback.message.edit_text(response_text, reply_markup=keyboard) 
        
    except Exception as e:
        logging.error(f"Ошибка при получении списка мероприятий для удаления: {e}")
        await callback.message.answer(f"Произошла ошибка при получении списка мероприятий: <code>{e}</code>")
    
@dp.callback_query(F.data.startswith("confirm_delete_event_"))
async def process_delete_event(callback: types.CallbackQuery):
    await callback.answer()
    event_id_to_delete = int(callback.data.split("_")[-1])
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute("SELECT title FROM events WHERE id = ?", (event_id_to_delete,))
            title_row = await cursor.fetchone()
            event_title = title_row[0] if title_row else f"ID {event_id_to_delete}"
            
            await conn.execute("DELETE FROM users WHERE event_id = ?", (event_id_to_delete,))
            await conn.execute("DELETE FROM events WHERE id = ?", (event_id_to_delete,))
            await conn.commit()
            
            await callback.message.edit_text(
                f"✅ Мероприятие <b>'{event_title}'</b> (ID: <code>{event_id_to_delete}</code>) <b>успешно удалено</b>, вместе со всеми регистрациями."
            )
    except Exception as e:
        logging.error(f"Произошла ошибка при удалении мероприятия ID {event_id_to_delete}: {e}")
        await callback.message.edit_text(f"❌ Не удалось удалить мероприятие. Ошибка: <code>{e}</code>")

# ------------------------ ADMIN GET GUESTS ----------------------------
@dp.callback_query(F.data == "get_guests_list")
async def cmd_get_guests(callback_query: types.CallbackQuery):
    if callback_query.from_user.id not in ADMIN_IDS:
        await callback_query.answer("У вас нет прав для просмотра отчета.", show_alert=True)
        return
    
    await callback_query.answer()
    report = "📊 <b>Полный отчет по всем регистрациям (включая дубли):</b>\n"
    
    try: 
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            conn.row_factory = aiosqlite.Row
            
            async with conn.execute("SELECT name, age, phone, event_id FROM users") as cursor:
                rows = await cursor.fetchall()
            
            async with conn.execute("SELECT COUNT(DISTINCT telegram_id) FROM users") as cursor:
                            result = await cursor.fetchone()
                            users_count = result[0] if result else 0

            event_titles = {}
            async with conn.execute("SELECT id, title FROM events") as event_cursor:
                 event_titles = {
                     row[0]: row[1] 
                     for row in await event_cursor.fetchall()
                 }

            if not rows:
                report = "✅ В базе данных нет зарегистрированных пользователей."
            else:
                report += f"В базе данных <b>{users_count}</b> записей о пользователях\n\n"
                for i, row in enumerate(rows):
                    event_id = row['event_id']
                    event_title = event_titles.get(event_id, f"Мероприятие ID {event_id} (удалено)")
                    
                    report += (
                        f"<b>{i+1}.</b>\n" 
                        f"   <b>Мероприятие:</b> {event_title}\n" 
                        f"   Имя: {row['name']}\n" 
                        f"   Возраст: {row['age']}\n"
                        f"   Телефон: <code>{row['phone']}</code>\n"
                        f"----\n"
                    )
    except Exception as e:
        report = f"❌ Ошибка при чтении базы данных: <code>{e}</code>" 
        logging.error(f"Ошибка чтения БД в get_guests_list: {e}")
        
    chunks = [report[i:i + 4096] for i in range(0, len(report), 4096)]
    for i, chunk in enumerate(chunks):
        if i == 0:
            await callback_query.message.edit_text(chunk)
        else:
            await callback_query.message.answer(chunk)
    

# ------------------------ ADMIN GET GUESTS BY EVENT ----------------------------

@dp.callback_query(F.data == "get_list_events")
async def show_events_to_filter(callback: types.CallbackQuery, state: FSMContext):
    """Показывает список мероприятий для выбора, чьих гостей нужно просмотреть."""
    await callback.answer()
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            async with conn.execute("SELECT id, title FROM events ORDER BY ID") as cursor:
                events = await cursor.fetchall()
            
            if not events:
                await callback.message.answer("В базе данных пока нет зарегистрированных мероприятий.")
                return

        response_text = "Выберите мероприятие, чьих зарегистрированных пользователей вы хотите просмотреть:"
        buttons = []
        
        for event_id, title in events:
            buttons.append(
                types.InlineKeyboardButton(text=f"{event_id}. {title}", callback_data=f"select_event_{event_id}")
            )
            
        keyboard = types.InlineKeyboardMarkup(
            inline_keyboard=[[b] for b in buttons]
        )
        
        await callback.message.edit_text(response_text, reply_markup=keyboard) 
        await state.set_state(GetAttendees.waiting_for_event_selection)
        
    except Exception as e:
        await callback.message.answer(f"Произошла ошибка при получении списка мероприятий: <code>{e}</code>")


@dp.callback_query(GetAttendees.waiting_for_event_selection, F.data.startswith("select_event_"))
async def process_event_selection(callback: types.CallbackQuery, state: FSMContext):
    """Получает пользователей, зарегистрированных на выбранное мероприятие."""
    await callback.answer()
    event_id = int(callback.data.split("_")[-1])
    
    try:
        await state.clear()
        
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute(
                "SELECT title FROM events WHERE id = ?", (event_id,)
            )
            event_title_row = await cursor.fetchone()
            event_title = event_title_row[0] if event_title_row else f"ID {event_id} (Удалено)"
            
            async with conn.execute(
                "SELECT name, age, phone, telegram_id FROM users WHERE event_id = ?", (event_id,)
            ) as cursor:
                users = await cursor.fetchall()
            async with conn.execute(
                "SELECT COUNT(DISTINCT telegram_id) FROM users WHERE event_id = ?", (event_id,)
            ) as cursor:
                result = await cursor.fetchone()
                users_count = result[0] if result else 0
            
        
        if not users:
            await callback.message.edit_text(
                f"На мероприятие <b>'{event_title}'</b> пока нет зарегистрированных пользователей."
            )
            return
            
        report_lines = [f"<b>👥 Список зарегистрированных на мероприятие:</b> <u>{event_title}</u>\n"]
        report_lines.append(f"Всего на это мероприятие зарегистрировалось {users_count} пользователей.")
        
        for i, (name, age, phone, tg_id) in enumerate(users, 1):
            report_lines.append(
                f"<b>{i}.</b> Имя: {name}\n"
                f"   Возраст: {age}\n"
                f"   Телефон: <code>{phone}</code>\n"
                f"   Telegram ID: <code>{tg_id}</code>\n"
            )
            
        full_report = "\n---\n".join(report_lines)
        
        for i, chunk in enumerate([full_report[i:i + 4096] for i in range(0, len(full_report), 4096)]):
            if i == 0:
                 await callback.message.edit_text(chunk)
            else:
                 await callback.message.answer(chunk)

    except Exception as e:
        logging.error(f"Ошибка при получении пользователей для админа: {e}")
        await callback.message.edit_text(f"Произошла ошибка при получении пользователей: <code>{e}</code>")
        
    finally:
        await state.clear()

    
# ------------------------ ADMIN ADD NEW ADMIN ----------------------------

@dp.callback_query(F.data == "add_new_admin")
async def add_new_admin(callback: types.CallbackQuery, state: FSMContext):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await callback.answer()
    await state.set_state(AddAdmin.telegram_id)
    await callback.message.edit_text(
        "Введите <b>Telegram ID</b> нового администратора (<i>НЕ имя пользователя, НЕ @durov</i>). "
        "Чтобы узнать Telegram ID используйте @userinfobot. Пример: <code>1041193485</code>"
    )

@dp.message(AddAdmin.telegram_id, F.text)
async def process_telegram_id(message: types.Message, state: FSMContext):
    if (not message.text.isdigit()):
        await message.answer("Id должен быть числом. Пример: <code>1041193485</code>")
        return
        
    new_admin_id = int(message.text)
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            await conn.execute("INSERT INTO admins (telegram_id) VALUES (?)", (new_admin_id,))
            await conn.commit()
            
            ADMIN_IDS.append(new_admin_id)
            
            await message.answer(f"✅ Новый администратор с ID <code>{new_admin_id}</code> успешно добавлен!")
    except IntegrityError:
        await message.answer(f"❌ Пользователь с ID <code>{new_admin_id}</code> уже является администратором.")
    except Exception as e:
        await message.answer(f"❌ Произошла ошибка при добавлении администратора: <code>{e}</code>")
        logging.error(f"Ошибка добавления админа: {e}")
    finally:
        await state.clear()


# ------------------------ ADMIN DELETE ADMIN ----------------------------

@dp.callback_query(F.data == "delete_admin")
async def delete_admin(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return
    await callback.answer()
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute("SELECT id, telegram_id FROM admins ORDER BY id")
            admins = await cursor.fetchall()
    except Exception as e:
        logging.error(f"Ошибка при получении списка админов для удаления: {e}")
        await callback.message.answer(f"❌ Ошибка: Не удалось получить список админов: <code>{e}</code>")
        return
        
    if len(admins) <= 1:
        await callback.message.edit_text("Остался последний администратор, удаление невозможно.") 
        return
        
    buttons = []
    
    for internal_id, telegram_id in admins:
        if telegram_id == callback.from_user.id:
            text = f"🚫 Вы (ID: {telegram_id}) - нельзя удалить себя"
            cb_data = "ignore_self"
        else:
            text = f"🗑 Удалить TG ID: {telegram_id}"
            cb_data = f"delete_admin_confirm_{internal_id}" 
            
        buttons.append(
            types.InlineKeyboardButton(text=text, callback_data=cb_data)
        )
        
    inline_kb = types.InlineKeyboardMarkup(inline_keyboard=[[b] for b in buttons])
    await callback.message.edit_text("Выберите администратора, которого хотите удалить:", reply_markup=inline_kb)


@dp.callback_query(F.data.startswith("delete_admin_confirm_"))
async def process_delete_admin(callback: types.CallbackQuery):
    await callback.answer()
    admin_internal_id_to_delete = int(callback.data.split("_")[-1])
    deleted_telegram_id = None
    
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute("SELECT telegram_id FROM admins WHERE id = ?", (admin_internal_id_to_delete,))
            result = await cursor.fetchone()
            
            if result:
                deleted_telegram_id = result[0]
                
            await conn.execute("DELETE FROM admins WHERE id = ?", (admin_internal_id_to_delete,))
            await conn.commit()
            
            if deleted_telegram_id and deleted_telegram_id in ADMIN_IDS:
                ADMIN_IDS.remove(deleted_telegram_id)
                
    except Exception as e:
        logging.error(f"Произошла ошибка при удалении админа ID {admin_internal_id_to_delete}: {e}")
        await callback.message.edit_text(f"❌ Не удалось удалить администратора. Ошибка: <code>{e}</code>")
        return
        
    await callback.message.edit_text(f"✅ Администратор (TG ID: <code>{deleted_telegram_id}</code>) успешно удален.")

@dp.callback_query(F.data == "ignore_self")
async def ignore_self_delete(callback: types.CallbackQuery):
    await callback.answer("Вы не можете удалить самого себя.", show_alert=True)

#-------------------------- ПРОВЕРКА И ЗАКРЫТИЕ МЕРОПРИЯТИЯ ----------------------------------------
async def is_registration_open(event_id: int) -> bool:
    """Проверяет, открыта ли еще регистрация на мероприятие"""
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute(
                "SELECT date, is_active FROM events WHERE id = ?", 
                (event_id,)
            )
            result = await cursor.fetchone()
            
            if not result:
                return False
                
            event_time_str, is_active = result
            
            if not is_active:
                return False
            
            try:
                event_time = parser.parse(event_time_str, dayfirst=True)
                current_time = datetime.datetime.now()
                
                if current_time >= event_time:
                    return False
                else:
                    return True
                    
            except Exception as e:
                logging.error(f"Ошибка парсинга времени для события {event_id}: {e}")
                return is_active == 1
                
    except Exception as e:
        logging.error(f"Ошибка проверки статуса регистрации: {e}")
        return False

async def check_and_close_expired_events():
    """Проверяет и автоматически закрывает регистрацию на мероприятия, которые уже начались"""
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            cursor = await conn.execute("SELECT id, date, is_active FROM events WHERE is_active = 1")
            events = await cursor.fetchall()
            
            current_time = datetime.datetime.now()
            closed_events = []
            
            logging.info(f"=== ПРОВЕРКА МЕРОПРИЯТИЙ ===")
            logging.info(f"Текущее время: {current_time}")
            
            for event_id, event_time_str, is_active in events:
                try:
                    event_time = parser.parse(event_time_str, dayfirst=True)
                    
                    logging.info(f"Мероприятие {event_id}: введено='{event_time_str}', распарсено={event_time}")
                    logging.info(f"Сравнение: текущее {current_time} >= мероприятия {event_time} = {current_time >= event_time}")
                    
                    if current_time >= event_time:
                        await conn.execute(
                            "UPDATE events SET is_active = 0 WHERE id = ?", 
                            (event_id,)
                        )
                        closed_events.append(event_id)
                        logging.info(f"🚫 ЗАКРЫТО мероприятие {event_id}")
                    else:
                        logging.info(f"✅ ОСТАЕТСЯ ОТКРЫТЫМ мероприятие {event_id}")
                        
                except Exception as e:
                    logging.error(f"Ошибка парсинга времени для события {event_id}: {e}")
            
            if closed_events:
                await conn.commit()
                logging.info(f"Автоматически закрыта регистрация на мероприятия: {closed_events}")
            else:
                logging.info("✅ Нет мероприятий для закрытия")
                
    except Exception as e:
        logging.error(f"Ошибка при автоматическом закрытии регистрации: {e}")


async def scheduled_event_closer():
    """Периодическая проверка и закрытие регистрации на начавшиеся мероприятия"""
    while True:
        try:
            await asyncio.sleep(60)
            await check_and_close_expired_events()
        except Exception as e:
            logging.error(f"Ошибка в scheduled_event_closer: {e}")
            await asyncio.sleep(60)

# ----------------------- ПРОВЕРКА НА ПОДПИСКУ НА КАНАЛ -----------------------------------
async def is_user_subscribed(user_id: int) -> bool:
    """Проверяет, подписан ли пользователь на канал"""
    try:
        chat_member = await bot.get_chat_member(chat_id=CHANNEL_USERNAME, user_id=user_id)
        
        logging.info(f"Проверка подписки: user_id={user_id}, status={chat_member.status}")
        
        return chat_member.status in ['member', 'administrator', 'creator']
        
    except Exception as e:
        logging.error(f"Ошибка при проверке подписки пользователя {user_id}: {e}")
        return True  
# ------------------------ MAIN ----------------------------
async def main():
    try:
        async with aiosqlite.connect(DATABASE_NAME) as conn:
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS users "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "telegram_id INTEGER, " 
                "name TEXT, " 
                "age INTEGER, " 
                "phone TEXT, "
                "event_id INTEGER, "
                "UNIQUE(telegram_id, event_id))"
            )
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS events "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "title TEXT UNIQUE, " 
                "description TEXT, " 
                "date TEXT, " 
                "is_active BOOL DEFAULT 0)"
            )
            await conn.execute(
                "CREATE TABLE IF NOT EXISTS admins "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, "
                "telegram_id INTEGER UNIQUE)"
            )
            
            if ADMIN_IDS and ADMIN_IDS[0]:
                try:
                    await conn.execute("INSERT INTO admins (telegram_id) VALUES (?)", (ADMIN_IDS[0],))
                    logging.info(f"Начальный администратор {ADMIN_IDS[0]} добавлен в БД.")
                except IntegrityError:
                    logging.info(f"Начальный администратор {ADMIN_IDS[0]} уже есть в БД.")
                except Exception as e:
                    logging.error(f"Ошибка при добавлении начального админа: {e}")
            
            
            curr = await conn.execute(
                "SELECT telegram_id FROM admins"
            )
            admins_list = await curr.fetchall()
                
            ADMIN_IDS.clear() 

            for row in admins_list:
                ADMIN_IDS.append(row[0]) 
                
            logging.info(f"Список администраторов успешно загружен из БД: {ADMIN_IDS}")
            await conn.commit()
            
        logging.info("✅ БД подключена и таблицы проверены.")
        # asyncio.create_task(scheduled_event_closer())

    except Exception as e:
        logging.error(f"❌ БД не подключена. Ошибка: {e}")
        return
    
    commands_for_user = [
        types.BotCommand(command="start", description="🚀 Начать/Выбрать мероприятие"),
        types.BotCommand(command="cancel", description="❌ Отменить регистрацию"),
    ]

    try:
        await bot.set_my_commands(commands_for_user)
        logging.info("✅ Меню команд успешно установлено.")
    except Exception as e:
        logging.error(f"❌ Ошибка при установке меню команд: {e}")
    asyncio.create_task(scheduled_event_closer())
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())