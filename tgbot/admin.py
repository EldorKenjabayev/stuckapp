"""Раздел «Telegram бот» в админке: только пользователи, у которых есть Telegram ID.

Пользователи MAX показываются в отдельном разделе «MAX бот» (maxbot/admin.py).
Записи в базе общие: специалист, привязанный к обоим ботам, виден в обоих разделах.
"""
from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q


from .models import TelegramUser, TelegramBotToken, Specialization, Client, Specialist


# ─── Общие помощники для разделов Telegram и MAX ─────────────

# Поле формы → путь от выбираемой модели до полей TelegramUser
SECTION_RELATED_FIELDS = {'telegram_user': '', 'client': 'telegram_user__', 'specialist': 'telegram_user__'}


class SectionQuerysetMixin:
    """Раздел показывает только записи своей платформы — в списке, карточках и выпадающих списках формы."""
    section_user_field = 'telegram_id'  # в разделе MAX — 'max_user_id'
    user_path = 'telegram_user__'       # путь от модели раздела до TelegramUser ('' для самого TelegramUser)
    user_field_label = None             # подпись поля telegram_user в форме (в разделе MAX — «Пользователь MAX»)

    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            **{f'{self.user_path}{self.section_user_field}__isnull': False}
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        path = SECTION_RELATED_FIELDS.get(db_field.name)
        if path is not None:
            allowed = Q(**{f'{path}{self.section_user_field}__isnull': False})
            current_id = self._current_related_id(request, db_field)
            if current_id is not None:
                allowed |= Q(pk=current_id)  # уже выбранное значение оставляем, иначе форму не сохранить
            kwargs['queryset'] = db_field.remote_field.model._default_manager.filter(allowed)
        if db_field.name == 'telegram_user' and self.user_field_label:
            kwargs['label'] = self.user_field_label
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def _current_related_id(self, request, db_field):
        match = getattr(request, 'resolver_match', None)
        object_id = match.kwargs.get('object_id') if match else None
        if object_id is None:
            return None
        try:
            return (self.model._default_manager.filter(pk=object_id)
                    .values_list(db_field.attname, flat=True).first())
        except (ValueError, ValidationError):
            return None


class ClientAdminForm(forms.ModelForm):
    """Понятная ошибка вместо падения Client.save(), если пользователь уже специалист."""

    class Meta:
        model = Client
        fields = '__all__'

    def clean_telegram_user(self):
        user = self.cleaned_data.get('telegram_user')
        if user is not None and Specialist.objects.filter(telegram_user=user).exists():
            raise forms.ValidationError('Этот пользователь — специалист и не может быть клиентом.')
        return user


class SpecialistAdminForm(forms.ModelForm):
    """Понятная ошибка вместо падения Specialist.save(), если пользователь ещё числится клиентом."""

    class Meta:
        model = Specialist
        fields = '__all__'

    def clean_telegram_user(self):
        user = self.cleaned_data.get('telegram_user')
        if user is not None and Client.objects.filter(telegram_user=user).exists():
            raise forms.ValidationError(
                'Этот пользователь сейчас клиент. Сначала удалите его клиентскую запись '
                '(раздел «Клиенты» или «Клиенты MAX»), затем назначьте специалистом.'
            )
        return user


class TelegramUserAdminForm(forms.ModelForm):
    """Привязка MAX ID к существующему профилю.

    Когда человек впервые пишет MAX-боту, бот сам создаёт ему отдельный «пустой» профиль.
    Если этот MAX ID привязать к основному профилю (например, специалиста из Telegram),
    «пустой» профиль отвязывается от MAX ID — данные не удаляются.
    """
    max_id = forms.IntegerField(
        label='MAX ID', required=False,
        help_text='Пользователь получает его командой /id в MAX-боте. Пустое значение — отвязать MAX.',
    )

    class Meta:
        model = TelegramUser
        exclude = ('max_user_id',)  # уникальность проверяется в clean_max_id с учётом «пустого» профиля

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['max_id'].initial = self.instance.max_user_id
        self.max_stub_to_release = None

    def clean_max_id(self):
        max_id = self.cleaned_data.get('max_id')
        if max_id is None:
            return None
        owner = TelegramUser.objects.filter(max_user_id=max_id).exclude(pk=self.instance.pk).first()
        if owner is not None and not owner.is_max_only_stub():
            raise forms.ValidationError(
                f'Этот MAX ID уже привязан к пользователю «{owner}» (id={owner.pk}). '
                'Отвязать автоматически нельзя: это Telegram-профиль, специалист или клиент в активной сессии.'
            )
        self.max_stub_to_release = owner
        return max_id


class TelegramSectionUserForm(TelegramUserAdminForm):
    """В разделе Telegram без Telegram ID пользователь пропал бы из списка — поле обязательно."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['telegram_id'].required = True


# ─── Раздел «Telegram бот» ───────────────────────────────────

@admin.register(TelegramUser)
class TelegramUserAdmin(SectionQuerysetMixin, admin.ModelAdmin):
    user_path = ''
    form = TelegramSectionUserForm
    list_display = ('telegram_id', 'first_name', 'last_name', 'username', 'created_at')
    search_fields = ('telegram_id', 'first_name', 'last_name', 'username')
    readonly_fields = ('created_at', 'updated_at')
    list_filter = ('created_at', 'updated_at')

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            stub = form.max_stub_to_release
            if stub is not None:
                stub.max_user_id = None
                stub.save(update_fields=['max_user_id', 'updated_at'])
            obj.max_user_id = form.cleaned_data.get('max_id')
            super().save_model(request, obj, form, change)


@admin.register(TelegramBotToken)
class TelegramBotTokenAdmin(admin.ModelAdmin):
    list_display = ('token',)
    search_fields = ('token',)


@admin.register(Specialization)
class SpecializationAdmin(admin.ModelAdmin):
    list_display = ('name',)
    search_fields = ('name',)


@admin.register(Client)
class ClientAdmin(SectionQuerysetMixin, admin.ModelAdmin):
    form = ClientAdminForm
    list_display = ('telegram_user', 'phone_number', 'created_at')
    search_fields = ('telegram_user__first_name', 'telegram_user__last_name', 'phone_number')
   #search_fields = ('telegram_user__first_name', 'telegram_user__last_name', 'specialization__name', 'phone_number')
    readonly_fields = ('created_at', 'updated_at')
    list_filter = ('created_at', 'updated_at')
    list_select_related = ('telegram_user',)


@admin.register(Specialist)
class SpecialistAdmin(SectionQuerysetMixin, admin.ModelAdmin):
    form = SpecialistAdminForm
    list_display = ('telegram_user', 'specialization', 'price', 'rating', 'is_active', 'created_at')
    search_fields = ('telegram_user__first_name', 'telegram_user__last_name',
                     'specialization__name', 'price', 'rating')
    readonly_fields = ('created_at', 'updated_at')
    list_filter = ('created_at', 'updated_at', 'is_active')
    list_select_related = ('telegram_user', 'specialization')


# @admin.register(ClientSpecialistRelation)
# class ClientSpecialistRelationAdmin(admin.ModelAdmin):
#     list_display = ('client', 'specialist')
#     search_fields = ('client__telegram_user__first_name', 'client__telegram_user__last_name',
#                      'specialist__telegram_user__first_name', 'specialist__telegram_user__last_name')
#     list_filter = ('client', 'specialist')
