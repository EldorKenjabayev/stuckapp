"""Раздел «MAX бот» в админке: только пользователи с MAX ID.

Настройки списков взяты из раздела Telegram (tgbot/admin.py) и отличаются фильтром записей,
колонками и тем, что обязательно поле MAX ID.
"""
from django.contrib import admin

from maxbot.models import MaxBotClient, MaxBotSpecialist, MaxBotSpecialization, MaxBotUser
from tgbot.admin import (
    ClientAdmin, SpecialistAdmin, SpecializationAdmin, TelegramUserAdmin, TelegramUserAdminForm,
)


class PresenceFilter(admin.SimpleListFilter):
    """Фильтр «Да / Нет» по тому, заполнено ли поле."""
    field_path = ''

    def lookups(self, request, model_admin):
        return [('yes', 'Да'), ('no', 'Нет')]

    def queryset(self, request, queryset):
        if self.value() not in ('yes', 'no'):
            return queryset
        return queryset.filter(**{f'{self.field_path}__isnull': self.value() == 'no'})


class UserInTelegramFilter(PresenceFilter):
    title = 'Есть в Telegram'
    parameter_name = 'in_telegram'
    field_path = 'telegram_id'


class RelatedUserInTelegramFilter(UserInTelegramFilter):
    field_path = 'telegram_user__telegram_id'


class MaxSectionUserForm(TelegramUserAdminForm):
    """В разделе MAX без MAX ID пользователь пропал бы из списка — поле обязательно."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['max_id'].required = True
        self.fields['telegram_id'].label = 'Telegram ID (если есть)'


class MaxUserColumnMixin:
    """В разделе MAX пользователь подписан как «Пользователь MAX» — и в форме, и в списке."""
    user_field_label = 'Пользователь MAX'

    @admin.display(description='Пользователь MAX', ordering='telegram_user__first_name')
    def max_user(self, obj):
        return obj.telegram_user


@admin.register(MaxBotUser)
class MaxBotUserAdmin(TelegramUserAdmin):
    section_user_field = 'max_user_id'
    form = MaxSectionUserForm
    list_display = ('max_user_id', 'first_name', 'last_name', 'username', 'in_telegram', 'created_at')
    search_fields = ('max_user_id', 'first_name', 'last_name', 'username')
    list_filter = (UserInTelegramFilter, 'created_at', 'updated_at')

    @admin.display(description='Есть в Telegram', boolean=True)
    def in_telegram(self, obj):
        return obj.telegram_id is not None


@admin.register(MaxBotClient)
class MaxBotClientAdmin(MaxUserColumnMixin, ClientAdmin):
    section_user_field = 'max_user_id'
    list_display = ('max_user', 'max_id', 'in_telegram', 'phone_number', 'created_at')
    search_fields = ('telegram_user__first_name', 'telegram_user__last_name', 'telegram_user__max_user_id',
                     'phone_number')
    list_filter = (RelatedUserInTelegramFilter, 'created_at', 'updated_at')

    @admin.display(description='MAX ID', ordering='telegram_user__max_user_id')
    def max_id(self, obj):
        return obj.telegram_user.max_user_id

    @admin.display(description='Есть в Telegram', boolean=True)
    def in_telegram(self, obj):
        return obj.telegram_user.telegram_id is not None


@admin.register(MaxBotSpecialist)
class MaxBotSpecialistAdmin(MaxUserColumnMixin, SpecialistAdmin):
    section_user_field = 'max_user_id'
    list_display = ('max_user', 'specialization', 'price', 'rating', 'is_active', 'has_max_photo',
                    'in_telegram', 'created_at')
    search_fields = ('telegram_user__first_name', 'telegram_user__last_name', 'telegram_user__max_user_id',
                     'specialization__name')
    list_filter = (RelatedUserInTelegramFilter, 'is_active', 'created_at', 'updated_at')

    @admin.display(description='Фото в MAX', boolean=True)
    def has_max_photo(self, obj):
        return bool(obj.max_photo_token)

    @admin.display(description='Есть в Telegram', boolean=True)
    def in_telegram(self, obj):
        return obj.telegram_user.telegram_id is not None


@admin.register(MaxBotSpecialization)
class MaxBotSpecializationAdmin(SpecializationAdmin):
    """Те же специализации, что и в Telegram: изменения видны в обоих ботах."""
