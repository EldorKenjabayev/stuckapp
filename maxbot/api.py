"""Тонкий асинхронный клиент MAX Bot API (https://dev.max.ru/docs-api).

Используются только методы, которые нужны боту: /me, /me/commands, /updates, /messages, /answers, /uploads.
"""
import asyncio
import json
import logging
import os
import ssl

import aiohttp

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = 'https://platform-api2.max.ru'
ATTACHMENT_NOT_READY = 'attachment.not.ready'
NOT_READY_RETRY_DELAYS = (1, 2, 4)  # секунды; вложение может ещё обрабатываться на стороне MAX
RATE_LIMIT_RETRY_DELAYS = (1, 3)    # секунды; ответ 429 — превышен лимит запросов
REQUEST_TIMEOUT_SECONDS = 15
TRANSFER_TIMEOUT_SECONDS = 120      # загрузка и скачивание файлов
DOWNLOAD_CHUNK_BYTES = 64 * 1024


class MaxApiError(Exception):
    """Ошибка, которую вернул MAX API (HTTP-статус и код из тела ответа)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f'MAX API {status} {code}: {message}')
        self.status = status
        self.code = code
        self.message = message


def build_ssl_context(ca_bundle: str = '') -> ssl.SSLContext:
    """Проверка сертификата всегда включена; ca_bundle добавляет корневой сертификат (например, Минцифры)."""
    context = ssl.create_default_context()
    if ca_bundle:
        context.load_verify_locations(cafile=ca_bundle)
    return context


class MaxApi:
    """Использовать как `async with MaxApi(token) as api: ...` — так сессия закрывается корректно."""

    def __init__(self, token: str, base_url: str = DEFAULT_BASE_URL, ca_bundle: str = ''):
        if not token:
            raise ValueError('MAX bot token is required')
        self._token = token
        self._base_url = base_url.rstrip('/')
        self._ssl_context = build_ssl_context(ca_bundle)
        self._session: aiohttp.ClientSession | None = None
        # Отдельная сессия без токена: для URL загрузки и ссылок на файлы (токен уходит только в API)
        self._plain_session: aiohttp.ClientSession | None = None

    async def __aenter__(self) -> 'MaxApi':
        self._session = aiohttp.ClientSession(
            headers={'Authorization': self._token},
            connector=aiohttp.TCPConnector(ssl=self._ssl_context),
        )
        self._plain_session = aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=self._ssl_context))
        return self

    async def __aexit__(self, *exc_info) -> None:
        for session in (self._session, self._plain_session):
            if session is not None and not session.closed:
                await session.close()

    # ─── Методы API ──────────────────────────────────────────

    async def get_me(self) -> dict:
        return await self._request('GET', '/me')

    async def set_commands(self, commands: list[tuple[str, str]]) -> dict:
        payload = {'commands': [{'name': name, 'description': description} for name, description in commands]}
        return await self._request('PATCH', '/me/commands', payload=payload)

    async def get_updates(self, marker: int | None, timeout: int = 30, types: list[str] | None = None) -> dict:
        """Long polling. Возвращает {'updates': [...], 'marker': int | None}."""
        params = {'marker': marker, 'timeout': timeout, 'types': ','.join(types) if types else None}
        return await self._request('GET', '/updates', params=params, timeout=timeout + 10)

    async def send_message(
        self,
        *,
        user_id: int | None = None,
        chat_id: int | None = None,
        text: str | None = None,
        attachments: list[dict] | None = None,
        text_format: str | None = None,
    ) -> dict:
        """Отправить сообщение пользователю (user_id) или в групповой чат (chat_id)."""
        if (user_id is None) == (chat_id is None):
            raise ValueError('Нужно указать ровно один получатель: user_id или chat_id')
        body = {'text': text, 'attachments': attachments, 'format': text_format}
        body = {key: value for key, value in body.items() if value}
        params = {'user_id': user_id, 'chat_id': chat_id}

        for attempt, delay in enumerate((*NOT_READY_RETRY_DELAYS, None)):
            try:
                return await self._request('POST', '/messages', params=params, payload=body)
            except MaxApiError as error:
                if error.code != ATTACHMENT_NOT_READY or delay is None:
                    raise
                logger.info('Вложение ещё не готово, повтор #%s через %s с', attempt + 1, delay)
                await asyncio.sleep(delay)
        raise AssertionError('unreachable')

    async def answer_callback(self, callback_id: str, notification: str) -> dict:
        """Показать пользователю одноразовое уведомление в ответ на нажатие кнопки."""
        return await self._request(
            'POST', '/answers', params={'callback_id': callback_id}, payload={'notification': notification}
        )

    async def upload(self, path: str, upload_type: str) -> dict:
        """Загрузить файл в MAX; возвращает payload для вложения типа upload_type (image/video/audio/file).

        Шаги как в официальных клиентах: POST /uploads с токеном → multipart-поле "data" на выданный URL без токена.
        """
        endpoint = await self._request('POST', '/uploads', params={'type': upload_type})
        upload_url = endpoint.get('url')
        if not upload_url:
            raise MaxApiError(200, 'invalid.response', 'MAX не вернул URL для загрузки')

        with open(path, 'rb') as file_obj:
            form = aiohttp.FormData()
            form.add_field('data', file_obj, filename=os.path.basename(path))
            async with self._transfer_session().post(
                upload_url, data=form, timeout=aiohttp.ClientTimeout(total=TRANSFER_TIMEOUT_SECONDS)
            ) as response:
                body = await response.text()
                if response.status >= 400:
                    raise MaxApiError(response.status, 'upload.failed', body[:200])
        return upload_payload(endpoint, body)

    async def download(self, url: str, destination: str, max_bytes: int) -> str:
        """Скачать вложение по ссылке из MAX (без токена) в файл; возвращает Content-Type ответа."""
        if not url.startswith('https://'):
            raise MaxApiError(0, 'invalid.url', 'Ожидается https-ссылка на файл')
        async with self._transfer_session().get(
            url, timeout=aiohttp.ClientTimeout(total=TRANSFER_TIMEOUT_SECONDS)
        ) as response:
            if response.status >= 400:
                raise MaxApiError(response.status, 'download.failed', response.reason or '')
            if response.content_length and response.content_length > max_bytes:
                raise MaxApiError(413, 'file.too.large', 'Файл превышает допустимый размер')
            received = 0
            with open(destination, 'wb') as file_obj:
                async for chunk in response.content.iter_chunked(DOWNLOAD_CHUNK_BYTES):
                    received += len(chunk)
                    if received > max_bytes:
                        raise MaxApiError(413, 'file.too.large', 'Файл превышает допустимый размер')
                    file_obj.write(chunk)
            return response.content_type

    def _transfer_session(self) -> aiohttp.ClientSession:
        if self._plain_session is None:
            raise RuntimeError('MaxApi нужно использовать через "async with"')
        return self._plain_session

    # ─── HTTP ────────────────────────────────────────────────

    async def _request(
        self, method: str, path: str, *, params: dict | None = None, payload: dict | None = None,
        timeout: int = REQUEST_TIMEOUT_SECONDS,
    ) -> dict:
        if self._session is None:
            raise RuntimeError('MaxApi нужно использовать через "async with"')
        query = {key: value for key, value in (params or {}).items() if value is not None}
        url = f'{self._base_url}{path}'

        for delay in (*RATE_LIMIT_RETRY_DELAYS, None):
            async with self._session.request(
                method, url, params=query, json=payload, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                if response.status == 429 and delay is not None:
                    logger.warning('MAX API: лимит запросов (429), повтор через %s с', delay)
                    await asyncio.sleep(delay)
                    continue
                return await self._parse_response(response)
        raise AssertionError('unreachable')

    @staticmethod
    async def _parse_response(response: aiohttp.ClientResponse) -> dict:
        try:
            data = await response.json(content_type=None)
        except (aiohttp.ContentTypeError, ValueError):
            data = None

        if response.status >= 400:
            details = data if isinstance(data, dict) else {}
            raise MaxApiError(response.status, details.get('code', 'http.error'),
                              details.get('message', response.reason or ''))
        if not isinstance(data, dict):
            raise MaxApiError(response.status, 'invalid.response', 'Ответ MAX API не является JSON-объектом')
        # Часть методов сообщает об ошибке через HTTP 200 и {"success": false}
        if data.get('success') is False:
            raise MaxApiError(response.status, data.get('code') or 'unknown', data.get('message') or '')
        return data


def upload_payload(endpoint: dict, upload_response_text: str) -> dict:
    """Payload вложения после загрузки.

    Аудио и видео: токен приходит в ответе /uploads. Файл: {"token"} в ответе загрузки.
    Фото: {"photos": {...}} в ответе загрузки — MAX принимает этот объект в payload как есть.
    """
    if endpoint.get('token'):
        return {'token': endpoint['token']}
    try:
        data = json.loads(upload_response_text)
    except ValueError:
        data = None
    if isinstance(data, dict):
        if data.get('token'):
            return {'token': data['token']}
        photos = data.get('photos')
        if isinstance(photos, dict) and photos:
            return {'photos': photos}
    raise MaxApiError(200, 'invalid.response', 'MAX не вернул токен загруженного файла')
