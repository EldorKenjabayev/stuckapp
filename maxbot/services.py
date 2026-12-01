"""Бизнес-логика MAX-бота поверх общих моделей tgbot: та же база и те же правила сессий.

Отличия от Telegram-бота — намеренные:
- пользователь определяется по max_user_id;
- в списках только активные специалисты с привязанным MAX ID — иным бот не сможет доставить сообщение.
Как и в Telegram-боте, специалист, занятый в веб-чате (webtgbot), считается занятым.

Все функции синхронные (ORM) и вызываются из бота через sync_to_async.
Наружу отдаются только простые dataclass-объекты, чтобы в async-коде не было ленивых запросов к БД.
"""
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from maxbot import texts
from maxbot.updates import MaxUser
from tgbot.models import Client, Specialist, Specialization, TelegramUser
from webtgbot.models import ChatSession

ENDED_BY_CLIENT = 'client'
ENDED_BY_SPECIALIST = 'specialist'
STALE_RELATION_AGE = timedelta(hours=24)  # как в tgbot/logics/order.py


@dataclass(frozen=True)
class SpecialistCard:
    id: int
    name: str
    description: str
    price: str
    rating: str
    photo_token: str | None


@dataclass(frozen=True)
class Profile:
    is_client: bool
    is_specialist: bool
    current_specialist: SpecialistCard | None
    specialist_in_session: bool = False


@dataclass(frozen=True)
class OwnProfile:
    """Профиль специалиста, каким он видит его в /profile."""
    name: str
    description: str
    price: str
    specialization: str
    photo_token: str | None
    is_active: bool


@dataclass(frozen=True)
class Partner:
    """Собеседник в активной сессии; max_user_id=None — он пользуется только Telegram."""
    max_user_id: int | None


@dataclass(frozen=True)
class SessionStart:
    ok: bool
    error: str = ''
    specialist_name: str = ''
    specialist_max_id: int | None = None
    client_name: str = ''


@dataclass(frozen=True)
class SessionEnd:
    ended_by: str
    partner_max_id: int | None
    client_name: str


# ─── Пользователи ─────────────────────────────────────────

def register_user(user: MaxUser) -> Profile:
    """Как create_telegram_user в tgbot: пользователь становится клиентом, если он не специалист."""
    with transaction.atomic():
        telegram_user, created = TelegramUser.objects.get_or_create(
            max_user_id=user.user_id,
            defaults={'first_name': user.first_name, 'last_name': user.last_name, 'username': user.username},
        )
        if not created and telegram_user.telegram_id is None:
            # Имя из MAX обновляем только у MAX-профилей, чтобы не затереть данные Telegram
            _refresh_names(telegram_user, user)
        _ensure_client(telegram_user)
    return get_profile(user.user_id)


def get_profile(max_user_id: int) -> Profile:
    client = (Client.objects.select_related('specialist__telegram_user')
              .filter(telegram_user__max_user_id=max_user_id).first())
    current = _card(client.specialist) if client and client.specialist else None
    specialist = Specialist.objects.filter(telegram_user__max_user_id=max_user_id).first()
    return Profile(
        is_client=client is not None,
        is_specialist=specialist is not None,
        current_specialist=current,
        specialist_in_session=specialist is not None and _specialist_in_session(specialist),
    )


def is_specialist(max_user_id: int) -> bool:
    return Specialist.objects.filter(telegram_user__max_user_id=max_user_id).exists()


def admin_max_ids() -> list[int]:
    return list(TelegramUser.objects.filter(is_admin=True, max_user_id__isnull=False)
                .values_list('max_user_id', flat=True))


# Поля, которые специалист может менять сам; is_active и остальное — только администратор
SELF_EDITABLE_FIELDS = frozenset({'name', 'description', 'price', 'specialization_id', 'max_photo_token'})


def get_own_profile(max_user_id: int) -> OwnProfile | None:
    specialist = (Specialist.objects.select_related('telegram_user', 'specialization')
                  .filter(telegram_user__max_user_id=max_user_id).first())
    if specialist is None:
        return None
    return OwnProfile(
        name=_display_name(specialist.telegram_user, specialist.name),
        description=specialist.description or '',
        price=_format_number(specialist.price),
        specialization=specialist.specialization.name,
        photo_token=specialist.max_photo_token or None,
        is_active=specialist.is_active,
    )


def update_own_profile(max_user_id: int, **fields) -> bool:
    """False — пользователь не специалист. Неразрешённое поле — ошибка программиста (ValueError)."""
    if not fields or not fields.keys() <= SELF_EDITABLE_FIELDS:
        raise ValueError(f'Недопустимые поля профиля: {sorted(fields)}')
    if 'specialization_id' in fields and not Specialization.objects.filter(pk=fields['specialization_id']).exists():
        return False
    updated = Specialist.objects.filter(telegram_user__max_user_id=max_user_id).update(
        **fields, updated_at=timezone.now()
    )
    return updated > 0


def save_specialist_photo(max_user_id: int, photo_token: str) -> bool:
    updated = Specialist.objects.filter(telegram_user__max_user_id=max_user_id).update(
        max_photo_token=photo_token, updated_at=timezone.now()
    )
    return updated > 0


# ─── Каталог специалистов ─────────────────────────────────

def list_specializations() -> list[tuple[int, str]]:
    return list(Specialization.objects.values_list('id', 'name'))


def list_specialists(specialization_id: int) -> list[SpecialistCard]:
    return [_card(specialist) for specialist in _reachable_specialists().filter(specialization_id=specialization_id)]


def random_specialist() -> SpecialistCard | None:
    specialist = _reachable_specialists().order_by('?').first()
    return _card(specialist) if specialist else None


def get_specialist_card(specialist_id: int) -> SpecialistCard | None:
    specialist = _reachable_specialists().filter(pk=specialist_id).first()
    return _card(specialist) if specialist else None


# ─── Сессии клиент ↔ специалист ───────────────────────────

def start_session(client_max_id: int, specialist_id: int) -> SessionStart:
    """Правила create_relation из tgbot: зависшая связь (>24 ч) снимается, занятость в веб-чате учитывается,
    бесплатная сессия — один раз с каждым специалистом (Client.connected_specialists)."""
    with transaction.atomic():
        client = _client_for_session(client_max_id)
        if client is None:
            return SessionStart(ok=False, error=texts.CLIENT_NOT_FOUND)
        specialist = _reachable_specialists().select_related('client').filter(pk=specialist_id).first()
        if specialist is None:
            return SessionStart(ok=False, error=texts.SPECIALIST_NOT_FOUND)
        _release_if_stale(specialist)
        if specialist.client_id is not None or Client.objects.filter(specialist=specialist).exists():
            return SessionStart(ok=False, error=texts.SPECIALIST_BUSY)
        web_busy_minutes = _web_busy_minutes(specialist)
        if web_busy_minutes is not None:
            return SessionStart(ok=False, error=texts.SPECIALIST_BUSY_IN_WEB.format(minutes=web_busy_minutes))
        if client.specialist_id is not None or Specialist.objects.filter(client=client).exists():
            return SessionStart(ok=False, error=texts.CLIENT_HAS_SESSION)
        if client.connected_specialists.filter(pk=specialist.pk).exists():
            return SessionStart(ok=False, error=texts.FREE_SESSION_USED)

        # Атомарный «захват» специалиста: если Telegram-бот успел раньше, обновится 0 строк
        now = timezone.now()
        taken = Specialist.objects.filter(pk=specialist.pk, client__isnull=True).update(client=client, updated_at=now)
        if not taken:
            return SessionStart(ok=False, error=texts.SPECIALIST_BUSY)
        Client.objects.filter(pk=client.pk).update(specialist=specialist, updated_at=now)
        client.connected_specialists.add(specialist)  # с этим специалистом бесплатная сессия использована

    return SessionStart(
        ok=True,
        specialist_name=_display_name(specialist.telegram_user, specialist.name),
        specialist_max_id=specialist.telegram_user.max_user_id,
        client_name=_display_name(client.telegram_user, client.name),
    )


def end_session(max_user_id: int) -> SessionEnd | None:
    """Как end_active_relation в tgbot: разрываем связь и отмечаем, что бесплатная сессия использована."""
    with transaction.atomic():
        client = (Client.objects.select_related('telegram_user', 'specialist__telegram_user')
                  .filter(telegram_user__max_user_id=max_user_id, specialist__isnull=False).first())
        if client is not None:
            specialist = client.specialist
            _unlink(client, specialist)
            return SessionEnd(ENDED_BY_CLIENT, specialist.telegram_user.max_user_id,
                              _display_name(client.telegram_user, client.name))

        specialist = (Specialist.objects.select_related('client__telegram_user')
                      .filter(telegram_user__max_user_id=max_user_id, client__isnull=False).first())
        if specialist is not None:
            client = specialist.client
            _unlink(client, specialist)
            return SessionEnd(ENDED_BY_SPECIALIST, client.telegram_user.max_user_id,
                              _display_name(client.telegram_user, client.name))
    return None


def find_partner(max_user_id: int) -> Partner | None:
    """Собеседник в активной сессии (сначала роль клиента, затем специалиста — как в tgbot)."""
    client = (Client.objects.select_related('specialist__telegram_user')
              .filter(telegram_user__max_user_id=max_user_id, specialist__isnull=False).first())
    if client is not None:
        return Partner(client.specialist.telegram_user.max_user_id)
    specialist = (Specialist.objects.select_related('client__telegram_user')
                  .filter(telegram_user__max_user_id=max_user_id, client__isnull=False).first())
    if specialist is not None:
        return Partner(specialist.client.telegram_user.max_user_id)
    return None


# ─── Внутренние помощники ─────────────────────────────────

def _reachable_specialists():
    return (Specialist.objects.filter(is_active=True, telegram_user__max_user_id__isnull=False)
            .select_related('telegram_user'))


def _web_busy_minutes(specialist: Specialist) -> int | None:
    """Через сколько минут специалист освободится из веб-чата; None — свободен.

    Просроченная веб-сессия сразу завершается (как is_specialist_busy в tgbot).
    """
    session = ChatSession.objects.filter(specialist=specialist, is_active=True).first()
    if session is None:
        return None
    if session.is_expired:
        session.end_session()
        return None
    return max(1, session.remaining_seconds // 60)


def _specialist_in_session(specialist: Specialist) -> bool:
    """Сессия в боте или непросроченная веб-сессия.

    Только проверка: просроченную веб-сессию завершают /stop, первое сообщение специалиста или cleanup_sessions.
    """
    if specialist.client_id is not None:
        return True
    web_session = ChatSession.objects.filter(specialist=specialist, is_active=True).first()
    return web_session is not None and not web_session.is_expired


def _unlink(client: Client, specialist: Specialist) -> None:
    """Учёт бесплатной сессии ведётся в connected_specialists при старте, здесь только разрыв связи."""
    now = timezone.now()
    Specialist.objects.filter(pk=specialist.pk).update(client=None, updated_at=now)
    Client.objects.filter(pk=client.pk).update(specialist=None, updated_at=now)


def _release_if_stale(specialist: Specialist) -> None:
    """Как в tgbot: связь, которой больше 24 часов (по client.updated_at), считается зависшей и снимается."""
    stale_client = specialist.client
    if stale_client is None or stale_client.updated_at >= timezone.now() - STALE_RELATION_AGE:
        return
    _unlink(stale_client, specialist)
    specialist.client = None


def _ensure_client(telegram_user: TelegramUser) -> None:
    """Клиентская запись создаётся всем, кроме специалистов (как в tgbot)."""
    if not Specialist.objects.filter(telegram_user=telegram_user).exists():
        Client.objects.get_or_create(telegram_user=telegram_user)


def _client_for_session(max_user_id: int) -> Client | None:
    """Клиент для новой сессии; если записи нет, но пользователь есть и не специалист — создаём (как в tgbot)."""
    client = Client.objects.select_related('telegram_user').filter(telegram_user__max_user_id=max_user_id).first()
    if client is not None:
        return client
    telegram_user = TelegramUser.objects.filter(max_user_id=max_user_id).first()
    if telegram_user is None:
        return None
    _ensure_client(telegram_user)
    return Client.objects.select_related('telegram_user').filter(telegram_user=telegram_user).first()


def _refresh_names(telegram_user: TelegramUser, user: MaxUser) -> None:
    new_values = {'first_name': user.first_name, 'last_name': user.last_name, 'username': user.username}
    changed = [field for field, value in new_values.items() if getattr(telegram_user, field) != value]
    if not changed:
        return
    for field in changed:
        setattr(telegram_user, field, new_values[field])
    telegram_user.save(update_fields=[*changed, 'updated_at'])


def _card(specialist: Specialist) -> SpecialistCard:
    return SpecialistCard(
        id=specialist.pk,
        name=_display_name(specialist.telegram_user, specialist.name),
        description=specialist.description or '',
        price=_format_number(specialist.price),
        rating=_format_number(specialist.rating),
        photo_token=specialist.max_photo_token or None,
    )


def _display_name(telegram_user: TelegramUser, custom_name: str | None) -> str:
    return custom_name or telegram_user.first_name or 'Без имени'


def _format_number(value: Decimal | None) -> str:
    if value is None:
        return '—'
    return f'{Decimal(value):.2f}'.rstrip('0').rstrip('.')
