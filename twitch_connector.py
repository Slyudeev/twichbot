import asyncio
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)s | %(message)s',
    handlers=[logging.StreamHandler()]
)

class TwitchConnector:
    def __init__(self, bot_nick: str, bot_token: str, channels: list):
        self.bot_nick = bot_nick
        self.bot_token = bot_token
        self.channels = channels
        
        self.CONNECT_TIMEOUT = 10
        self.READ_TIMEOUT = 60
        self.game_handler = None
        self.reader = None
        self.writer = None

    def set_game_handler(self, handler):
        self.game_handler = handler

    async def connect(self):
        """Основной цикл подключения"""
        while True:
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection("irc.chat.twitch.tv", 6667),
                    timeout=self.CONNECT_TIMEOUT
                )
                self.reader = reader
                self.writer = writer
                
                await self._authenticate()
                await self._join_channels()
                await self._listen_for_messages()
                
            except asyncio.TimeoutError:
                logging.error("Connection timeout. Retrying...")
            except ConnectionError as e:
                logging.error(f"Connection error: {e}")
            except Exception as e:
                logging.error(f"Unexpected error: {e}")
            
            await asyncio.sleep(5)

    async def _authenticate(self):
        await self._send_command(f"PASS {self.bot_token}")
        await self._send_command(f"NICK {self.bot_nick}")

    async def _join_channels(self):
        for channel in self.channels:
            await self._send_command(f"JOIN #{channel}")

    async def _send_command(self, command: str):
        try:
            self.writer.write(f"{command}\r\n".encode())
            await asyncio.wait_for(
                self.writer.drain(),
                timeout=self.CONNECT_TIMEOUT
            )
        except Exception as e:
            logging.error(f"Send error: {e}")
            raise

    async def send_message(self, channel: str, message: str):
        await self._send_command(f"PRIVMSG #{channel} :{message}")

    async def send_private(self, user: str, message: str):
        await self._send_command(f"PRIVMSG #jtv :/w {user} {message}")

    async def _listen_for_messages(self):
        while True:
            try:
                data = await asyncio.wait_for(
                    self.reader.read(4096),
                    timeout=self.READ_TIMEOUT
                )
                
                if not data:
                    raise ConnectionError("Connection closed")
                
                await self._process_message(data.decode().strip())
                
            except asyncio.TimeoutError:
                await self._send_command("PING :keepalive")
            except ConnectionError:
                raise
            except Exception as e:
                logging.error(f"Read error: {e}")

    async def _process_message(self, message: str):
        if "PING" in message:
            await self._send_command("PONG :tmi.twitch.tv")
            return
            
        if "PRIVMSG" in message:
            parts = message.split("PRIVMSG #")
            if len(parts) < 2:
                return
                
            channel = parts[1].split(" :")[0].strip()
            user = message.split("!")[0][1:]
            text = parts[1].split(" :")[1].strip()
            
            if self.game_handler:
                await self.game_handler(user, channel, text)