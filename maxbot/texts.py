"""Тексты бота — перенесены из Telegram-бота (tgbot) без изменения смысла."""

BOT_COMMANDS = [
    ('start', 'Запуск бота'),
    ('list', 'Список специализаций'),
    ('tinder', 'Тиндер специалистов'),
    ('groups', 'Группы поддержки'),
    ('request', 'Оставить запрос'),
    ('stop', 'Закончить диалог'),
    ('profile', 'Мой профиль (для специалистов)'),
    ('help', 'Список команд'),
    ('id', 'Получить свой MAX ID'),
]

HELP = (
    'Список команд:\n'
    '/list - список специализаций\n'
    '/stop - завершить активную сессию общения\n'
    '/help - список команд\n'
    '/start - начать общение с ботом\n'
    '/id - получить свой MAX ID\n'
    '/tinder - Тиндер специалистов\n'
    '/groups - Группы поддержки\n'
    '/request - Оставить запрос\n'
    '/profile - мой профиль (для специалистов)'
)

# Ссылки те же, что в Telegram-боте. Если появятся группы в MAX — замените url здесь.
SUPPORT_GROUPS = [
    ('🍷Алкоголь, наркотики, игромания', 'https://t.me/+0hjTIrkfoRc0OGVi'),
    ('❤️Любовь, отношения и расстования', 'https://t.me/+Hyh5Y9TIfQ45YzEy'),
    ('⭐Мотивация, поиск себя, начало своего дела', 'https://t.me/+oaUvMaQg40tmNWQy'),
    ('🍓Секс и всё что с ним связано', 'https://t.me/+7skdrfpJnaY4OGM6'),
    ('👪Семья, брак и развод', 'https://t.me/+n5e6wC-FS_YwOWY6'),
    ('👻Дети - воспитание, беременность, рождение', 'https://t.me/+UcpQtFnspnNkOGNi'),
    ('💪Повышение самооценки, саморазвитие', 'https://t.me/+tghbGamn4PVmMzY6'),
    ('😣Депрессия, одиночество, не хочу жить', 'https://t.me/+KMz4ghK8n44xMTRi'),
    ('😬Приступы страха и тревоги / Панические атаки', 'https://t.me/+PE6xNzsisixjMmIy'),
    ('🤗А может просто поговорить?', 'https://t.me/+CdLyUsqrBEA2ZTYy'),
]

# Как описание бота в Telegram («Что умеет этот бот?»); ссылки — на канал и админа в MAX
WELCOME_CARD = (
    '🌿Я твой помощник в поиске поддержки в трудные минуты. I\'m STUCK — Я застрял - Это не оборот речи, '
    'это состояние людей вокруг нас. Они застревают в депрессии, в зависимостях, в тяжелых отношениях '
    'или их отсутствии.\n\n'
    '👉Этот бот и канал помогает всем, кто нуждается в помощи, совете или просто внимании. '
    'Бесплатно и без лишних вопросов за 30 мин.🔞\n\n'
    'Кото - канал - https://max.ru/channel_stuck\n'
    'Кот - админ - +79397260520\n\n'
    '👇К ВЫБОРУ СОБЕСЕДНИКА👇'
)

BUTTON_STOP_SESSION = '⛔ Завершить сессию'
BUTTON_MAIN_MENU = '🏠 Главное меню'

MENU_SPECIALIZATIONS = '📄Список специальностей'
MENU_TINDER = '🤳Тиндер специалистов'
MENU_GROUPS = '🙋‍♂️Группы поддержки'
MENU_REQUEST = '❓Оставить запрос '

GREETING_CLIENT = 'Привет, {name}! Я бот-помощник. Чем могу помочь?'
# В MAX нет кнопки меню, как в Telegram, поэтому тексты ведут к кнопке, а /stop остаётся запасным вариантом
STOP_HINT = 'нажмите кнопку «' + BUTTON_STOP_SESSION + '» ниже или отправьте /stop'

GREETING_CURRENT_SPECIALIST = '\n\n🥸 Ваш текущий специалист: {specialist}\nЧтобы завершить сессию общения, ' + STOP_HINT
GREETING_SPECIALIST = (
    'Привет, {name}! Вы вошли как специалист. Можете скинуть сюда свою фотографию и я вам ее сменю'
)
GREETING_SPECIALIST_IN_SESSION = '\n\n💬 Сейчас у вас идёт сессия общения. Чтобы завершить её, ' + STOP_HINT
GREETING_UNKNOWN = 'Привет, {name}! Я не смог определить вашу роль. Пожалуйста, зарегистрируйтесь.'

CHOOSE_SPECIALIZATION = 'Выберите специализацию'
CHOOSE_SPECIALIST = 'Выберите специалиста:'
CHOOSE_SPECIALIST_CONTINUED = 'Выберите специалиста (продолжение):'
NO_SPECIALISTS = 'В этой специализации пока нет специалистов, доступных в MAX.'
NO_SPECIALISTS_AT_ALL = 'Сейчас нет специалистов, доступных в MAX.'
SUPPORT_GROUPS_TITLE = 'Список груп поддержки:'
SPECIALIST_NOT_FOUND = 'Информация о специалисте не найдена.'
SPECIALIST_CARD = 'Специалист: {name}\nОписание: {description}\nСеанс: {price} руб.\nРейтинг: {rating}'
BUTTON_CHAT = '💬Чат | 30 мин бесплатно'
BUTTON_NEXT = '➡️Дальше'

CLIENT_NOT_FOUND = 'Пользователь не найден. Пожалуйста, используйте /start для регистрации.'
SPECIALIST_BUSY = 'Специалист сейчас занят с другим пользователем.'
CLIENT_HAS_SESSION = 'У вас уже есть активная сессия.'
SESSION_STARTED = (
    'Начато общение со специалистом 🧑‍🔬 {specialist}\n'
    'Напишите - привет! . Чтобы специалист получил уведомление\n\n'
    '⛔️Чтобы завершить общение или перейти к другому специалисту, ' + STOP_HINT
)
SPECIALIST_NOTIFY_SESSION = (
    '🔔 <b>Начато общение в MAX!</b>\n\n'
    '👤 Клиент: {client}\n'
    '📱 Платформа: MAX бот\n\n'
    '💬 Сообщения будут пересылаться в бот'
)

SESSION_ENDED_SELF = 'Ваша сессия общения была успешно завершена. Спасибо за общение! 🙏🏻'
SESSION_ENDED_BY_SPECIALIST = 'Специалист завершил сессию. Спасибо за общение! 🙏🏻'
SPECIALIST_NOTIFY_SESSION_ENDED = '✅ <b>Сессия завершена</b>\n\n👤 Клиент: {client}\n\n💡 Спасибо за общение!'
NO_ACTIVE_SESSIONS = 'Сейчас у вас нет активных сессий общения.'
SPECIALIST_NO_ACTIVE_SESSIONS = 'У вас нет активных сессий общения.'

PARTNER_IN_TELEGRAM = 'Собеседник общается через Telegram — ответьте ему в Telegram-боте.'
FORWARD_FAILED = 'Произошла ошибка при отправке сообщения.'
FORWARD_UNSUPPORTED = 'Этот тип сообщения нельзя переслать.'
PHOTO_SAVED = '✅ Фото успешно сохранено для специалиста'

REQUEST_ASK_NAME = 'Напишите ваше имя:'
REQUEST_ASK_PROBLEM = 'Опишите вашу проблему:'
REQUEST_SENT = 'Заявка отправлена!\n\nВ ближайшее время с вами свяжется наш специалист'
REQUEST_FAILED = 'Не удалось отправить заявку. Попробуйте позже.'
REQUEST_FOR_STAFF = (
    '🆕 Новая заявка из MAX!\n\n'
    '👤 Имя: {name}\n'
    '📱 MAX: {user} (ID {user_id})\n'
    '📝 Проблема: {problem}'
)

SPECIALIST_BUSY_IN_WEB = 'Специалист занят в веб-чате. Освободится примерно через {minutes} мин.'
WEB_SESSION_STARTED = (
    '🔔 <b>Новая веб-сессия!</b>\n\n'
    '👤 Клиент: {client}\n'
    '💻 Платформа: Веб-чат\n\n'
    '💬 Вы можете писать ответы прямо здесь 👇'
)
WEB_SESSION_EXPIRED = 'Время веб-сессии истекло.'
WEB_SESSION_STOPPED = '✅ Веб-сессия с клиентом <b>{client}</b> завершена. Спасибо за работу! 🙏'
WEB_STOPPED_BY_SPECIALIST = 'Специалист завершил сессию. Спасибо за общение! 🙏'
WEB_FILE_TOO_LARGE = 'Файл слишком большой для веб-чата (максимум 20 МБ).'
WEB_DELIVERY_FAILED = 'Не удалось отправить сообщение в веб-чат. Попробуйте ещё раз.'

BUTTON_MY_PROFILE = '⚙️ Мой профиль'
PROFILE_ONLY_SPECIALISTS = 'Эта команда доступна только специалистам.'
PROFILE_CARD = (
    '⚙️ Ваш профиль специалиста\n\n'
    'Имя: {name}\n'
    'Специализация: {specialization}\n'
    'Цена сеанса: {price} руб.\n'
    'Описание: {description}\n'
    'Фото: {photo}\n'
    'В каталоге: {visible}\n\n'
    'Что хотите изменить?'
)
PROFILE_PHOTO_YES = 'есть'
PROFILE_PHOTO_NO = 'нет'
PROFILE_VISIBLE = 'показывается'
PROFILE_HIDDEN = 'скрыт администратором'
PROFILE_BUTTON_NAME = '✏️ Имя'
PROFILE_BUTTON_PRICE = '💰 Цена'
PROFILE_BUTTON_DESCRIPTION = '📝 Описание'
PROFILE_BUTTON_SPECIALIZATION = '📂 Специализация'
PROFILE_BUTTON_PHOTO = '🖼 Фото'
PROFILE_BUTTON_CANCEL = '✖️ Отмена'
PROFILE_ASK_NAME = 'Отправьте новое имя (от 2 до 100 символов).'
PROFILE_ASK_DESCRIPTION = 'Отправьте новое описание (до 2000 символов).'
PROFILE_ASK_PRICE = 'Отправьте цену сеанса в рублях числом, например: 1500'
PROFILE_ASK_PHOTO = 'Отправьте одну фотографию — она появится в вашей карточке.'
PROFILE_CHOOSE_SPECIALIZATION = 'Выберите специализацию:'
PROFILE_BAD_NAME = 'Имя должно быть от 2 до 100 символов. Попробуйте ещё раз или нажмите «Отмена».'
PROFILE_BAD_DESCRIPTION = 'Описание слишком длинное (максимум 2000 символов). Попробуйте ещё раз.'
PROFILE_BAD_PRICE = 'Не понял цену. Отправьте число, например: 1500 или 1500.50'
PROFILE_NEED_TEXT = 'Отправьте текстом или нажмите «Отмена».'
PROFILE_NEED_PHOTO = 'Нужна фотография. Отправьте фото или нажмите «Отмена».'
PROFILE_SAVED = '✅ Сохранено.'
PROFILE_CANCELLED = 'Изменение отменено.'

YOUR_ID = 'Ваш MAX ID: {user_id}'
BOT_STARTED_FOR_ADMIN = 'MAX-бот был успешно запущен! 🚀 /start'
