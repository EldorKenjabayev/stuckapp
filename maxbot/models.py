"""Proxy-модели для раздела «MAX бот» в админке.

Новых таблиц нет: это те же записи tgbot, отфильтрованные по наличию MAX ID (см. maxbot/admin.py).
"""
from tgbot.models import Client, Specialist, Specialization, TelegramUser


class MaxBotUser(TelegramUser):
    class Meta:
        proxy = True
        verbose_name = 'Пользователь MAX'
        verbose_name_plural = 'Пользователи MAX'


class MaxBotClient(Client):
    class Meta:
        proxy = True
        verbose_name = 'Клиент MAX'
        verbose_name_plural = 'Клиенты MAX'


class MaxBotSpecialist(Specialist):
    class Meta:
        proxy = True
        verbose_name = 'Специалист MAX'
        verbose_name_plural = 'Специалисты MAX'


class MaxBotSpecialization(Specialization):
    class Meta:
        proxy = True
        verbose_name = 'Специализация'
        verbose_name_plural = 'Специализации (общие с Telegram)'
