import asyncio
from twitch_connector import TwitchConnector

async def test_send():
    connector = TwitchConnector("croocooboot", "oauth:", ["Zhrun1"], "")
    await connector.send_private("Zhrun1", "Тестовое сообщение")
    await connector.stop()

asyncio.run(test_send())