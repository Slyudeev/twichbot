import asyncio
import logging
import os
from twitch_connector import TwitchConnector

logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s | %(levelname)s | %(message)s',
    handlers=[logging.StreamHandler()]
)

class TestBot:
    def __init__(self, connector):
        self.connector = connector
        self.test_user = "Zhrun1"
        self.test_channel = "Zhrun1"
        self.connected = asyncio.Event()
        self.received_whisper = asyncio.Event()

    async def __call__(self, user: str, source: str, text: str):
        """Обработчик всех входящих сообщений"""
        # Для логов используем только печатные символы
        clean_text = ''.join(c for c in text if c.isprintable())
        
        if source == "whisper":
            logging.info(f"ЛИЧНОЕ СООБЩЕНИЕ от {user}: {clean_text}")
            self.received_whisper.set()
        else:
            logging.info(f"[#{source}] {user}: {clean_text}")
            
            # Ответ только на чистую команду без лишних символов
            if clean_text == "!привет":
                await self.connector.send_message(source, f"Привет, {user}!")

    async def wait_for_connection(self):
        """Ожидание успешного подключения"""
        await self.connected.wait()

    async def run_tests(self):
        """Запуск тестовых операций"""
        await self.wait_for_connection()
        logging.info("Запуск тестов...")
        
        # Тест 1: Отправка сообщения в чат
        await self.connector.send_message(self.test_channel, "Тест: сообщение в чат")
        logging.info("Отправлено сообщение в чат")
        await asyncio.sleep(1)
        
        # Тест 2: Отправка личного сообщения
        logging.info("Отправка личного сообщения...")
        await self.connector.send_private(self.test_user, "Тест: личное сообщение")
        logging.info("Отправлено личное сообщение")
        
        # Тест 3: Проверка получения личного сообщения
        logging.info("Ожидание подтверждения получения личного сообщения...")
        try:
            await asyncio.wait_for(self.received_whisper.wait(), timeout=30)
            logging.info("Личное сообщение получено!")
        except asyncio.TimeoutError:
            logging.error("Личное сообщение не было получено")
        
        # Тест 4: Отправка команды в чат
        await self.connector.send_message(self.test_channel, "!привет")
        logging.info("Отправлена команда !привет")
        
        # Тест 5: Ожидание входящих сообщений
        logging.info("Ожидание входящих сообщений...")
        logging.info("Отправьте сообщение в чат или лично боту")
        await asyncio.sleep(3600)

    async def on_connect(self):
        """Вызывается при подключении"""
        self.connected.set()
        logging.info("Бот подключен к Twitch!")

async def main():
    config = {
        "bot_nick": "croocooboot",
        "bot_token": "oauth:",
        "channels": ["Zhrun1"],
        "test_user": "Zhrun1",
        "client_id": ""  # Client ID из настроек приложения Twitch
    }

    connector = TwitchConnector(
        bot_nick=config["bot_nick"],
        bot_token=config["bot_token"],
        channels=config["channels"],
        client_id=config["client_id"]
    )
    
    tester = TestBot(connector)
    tester.test_user = config["test_user"]
    tester.test_channel = config["channels"][0]
    
    connector.set_message_handler(tester)
    connector.set_on_connect(tester.on_connect)
    
    test_task = asyncio.create_task(tester.run_tests())
    
    try:
        await connector.connect()
    except KeyboardInterrupt:
        logging.info("Тест остановлен")
    finally:
        test_task.cancel()
        await connector.stop()

if __name__ == "__main__":
    import sys
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    asyncio.run(main())