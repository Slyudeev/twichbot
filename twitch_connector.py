import asyncio
import logging
import socket
import re
import aiohttp
from typing import Optional, Callable, Awaitable

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s | %(levelname)s | %(message)s',
    handlers=[logging.StreamHandler()]
)

class TwitchConnector:
    def __init__(self, bot_nick: str, bot_token: str, channels: list, client_id: str):
        self.bot_nick = bot_nick
        self.bot_token = bot_token
        self.channels = channels
        self.client_id = client_id  # Client ID из настроек приложения Twitch
        
        # Настройки таймаутов
        self.CONNECT_TIMEOUT = 30
        self.READ_TIMEOUT = 120
        self.PING_INTERVAL = 60
        self.RECONNECT_DELAY = 10
        
        self._message_handler = None
        self._on_connect = None
        self._reader = None
        self._writer = None
        self._running = False
        self._ping_task = None
        self._reconnect_attempts = 0
        self._http_session = aiohttp.ClientSession()
        self._user_cache = {}

    def set_message_handler(self, handler: Callable[[str, str, str], Awaitable[None]]):
        self._message_handler = handler
        
    def set_on_connect(self, callback: Callable[[], Awaitable[None]]):
        self._on_connect = callback

    async def connect(self):
        """Основной цикл подключения"""
        self._running = True
        while self._running:
            try:
                if self._reconnect_attempts > 0:
                    delay = min(self.RECONNECT_DELAY * 2 ** self._reconnect_attempts, 300)
                    logging.info(f"Переподключение через {delay} сек...")
                    await asyncio.sleep(delay)
                
                self._reconnect_attempts += 1
                self._reader, self._writer = await asyncio.wait_for(
                    asyncio.open_connection("irc.chat.twitch.tv", 6667),
                    timeout=self.CONNECT_TIMEOUT
                )
                
                await self._authenticate()
                await self._join_channels()
                
                # Включаем необходимые capabilities
                await self._send_raw("CAP REQ :twitch.tv/membership twitch.tv/tags twitch.tv/commands")
                
                self._ping_task = asyncio.create_task(self._ping_loop())
                self._reconnect_attempts = 0
                
                if self._on_connect:
                    await self._on_connect()
                
                await self._listen_loop()
                
            except asyncio.TimeoutError:
                logging.error("Таймаут подключения")
            except (ConnectionError, socket.gaierror) as e:
                logging.error(f"Сетевая ошибка: {repr(e)}")
            except Exception as e:
                logging.error(f"Неизвестная ошибка: {repr(e)}")
            finally:
                await self._cleanup()

    async def _cleanup(self):
        """Очистка ресурсов"""
        if self._ping_task:
            self._ping_task.cancel()
            try:
                await self._ping_task
            except asyncio.CancelledError:
                pass
            self._ping_task = None
            
        if self._writer:
            try:
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        self._reader = None
        self._writer = None
        
        # Закрытие HTTP сессии
        if not self._http_session.closed:
            await self._http_session.close()

    async def _ping_loop(self):
        """Фоновый пинг"""
        while self._running:
            try:
                await asyncio.sleep(self.PING_INTERVAL)
                await self._send_raw("PING :keepalive")
            except Exception:
                break

    async def _authenticate(self):
        """Аутентификация"""
        await self._send_raw(f"PASS {self.bot_token}")
        await self._send_raw(f"NICK {self.bot_nick}")

    async def _join_channels(self):
        """Вход в каналы"""
        for channel in self.channels:
            await self._send_raw(f"JOIN #{channel}")
            logging.info(f"Успешно подключен к #{channel}")

    async def _listen_loop(self):
        """Основной цикл чтения сообщений"""
        buffer = ""
        while self._running:
            try:
                data = await asyncio.wait_for(
                    self._reader.read(4096),
                    timeout=self.READ_TIMEOUT
                )
                
                if not data:
                    raise ConnectionError("Соединение закрыто сервером")
                
                buffer += data.decode('utf-8', errors='replace')
                while '\r\n' in buffer:
                    line, buffer = buffer.split('\r\n', 1)
                    if line:
                        await self._process_line(line)
                
            except asyncio.TimeoutError:
                await self._send_raw("PING :timeout_check")
            except (ConnectionResetError, BrokenPipeError):
                break
            except Exception as e:
                logging.error(f"Ошибка чтения: {repr(e)}")
                await asyncio.sleep(1)

    async def _process_line(self, line: str):
        """Обработка одной строки IRC"""
        try:
            # Обработка PING
            if line.startswith("PING"):
                await self._send_raw("PONG :tmi.twitch.tv")
                return
            
            # Обработка WHISPER (личные сообщения)
            if "WHISPER" in line:
                parts = line.split(' ', 3)
                if len(parts) < 4:
                    return
                
                # Извлекаем отправителя
                user = parts[0].split('!')[0][1:]
                # Извлекаем сообщение
                message = parts[3][1:] if parts[3].startswith(':') else parts[3]
                
                if self._message_handler:
                    await self._message_handler(user, "whisper", message)
                return
            
            # Обработка PRIVMSG (сообщения в каналах)
            if "PRIVMSG" in line:
                # Используем регулярное выражение для извлечения данных
                match = re.search(
                    r"@(?P<tags>.*?)\s+"
                    r":(?P<user>[^!]+)!"
                    r".*?\s+"
                    r"PRIVMSG\s+#(?P<channel>\w+)\s+"
                    r":(?P<message>.*)",
                    line
                )
                
                if match:
                    user = match.group('user')
                    channel = match.group('channel')
                    message = match.group('message').strip()
                    
                    # Удаляем невидимые символы
                    clean_message = self._remove_invisible_chars(message)
                    
                    if self._message_handler:
                        await self._message_handler(user, channel, clean_message)
        except Exception as e:
            logging.error(f"Ошибка обработки строки: {line} - {repr(e)}")

    def _remove_invisible_chars(self, text: str) -> str:
        """Удаление невидимых символов"""
        # Удаляем управляющие символы (кроме пробельных)
        cleaned = re.sub(r'[\x00-\x1F\x7F-\x9F]', '', text)
        # Удаляем невидимые Unicode символы
        cleaned = re.sub(r'[\u200B-\u200D\uFEFF]', '', cleaned)
        return cleaned.strip()

    async def _send_raw(self, message: str):
        """Отправка сырой команды"""
        if not self._writer:
            return
            
        try:
            # Удаляем невидимые символы перед отправкой
            clean_message = self._remove_invisible_chars(message)
            self._writer.write(f"{clean_message}\r\n".encode('utf-8'))
            await self._writer.drain()
            logging.debug(f"Отправлено: {clean_message}")
        except Exception as e:
            logging.error(f"Ошибка отправки: {repr(e)}")

    async def send_message(self, channel: str, message: str):
        """Отправка сообщения в чат"""
        clean_msg = self._remove_invisible_chars(message)
        await self._send_raw(f"PRIVMSG #{channel} :{clean_msg}")

    async def _get_user_id(self, username: str) -> str:
        """Получение ID пользователя по никнейму"""
        if username in self._user_cache:
            return self._user_cache[username]
        
        url = f"https://api.twitch.tv/helix/users?login={username}"
        headers = {
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self.bot_token.replace('oauth:', '')}"
        }
        
        try:
            async with self._http_session.get(url, headers=headers) as response:
                data = await response.json()
                if data.get('data') and len(data['data']) > 0:
                    user_id = data['data'][0]['id']
                    self._user_cache[username] = user_id
                    return user_id
        except Exception as e:
            logging.error(f"Ошибка получения ID пользователя: {repr(e)}")
        
        return ""

    async def send_private(self, to_user: str, message: str):
        """Отправка личного сообщения через Helix API"""
        # Получаем ID отправителя (бота) и получателя
        from_id = await self._get_user_id(self.bot_nick)
        to_id = await self._get_user_id(to_user)
        
        if not from_id or not to_id:
            logging.error(f"Не удалось получить ID для отправки личного сообщения")
            return
        
        url = f"https://api.twitch.tv/helix/whispers?from_user_id={from_id}&to_user_id={to_id}"
        headers = {
            "Client-ID": self.client_id,
            "Authorization": f"Bearer {self.bot_token.replace('oauth:', '')}",
            "Content-Type": "application/json"
        }
        payload = {"message": message}
        
        try:
            async with self._http_session.post(url, headers=headers, json=payload) as response:
                if response.status == 204:
                    logging.info(f"Личное сообщение отправлено пользователю {to_user}")
                else:
                    error = await response.text()
                    logging.error(f"Ошибка отправки личного сообщения: {response.status} - {error}")
        except Exception as e:
            logging.error(f"Ошибка при отправке личного сообщения: {repr(e)}")

    async def stop(self):
        """Остановка бота"""
        self._running = False
        await self._cleanup()