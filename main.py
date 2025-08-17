from twitch_connector import TwitchConnector
from word_game import WordGame
import asyncio

async def main():
    # Конфигурация (вынесена в точку входа)
    config = {
        "bot_nick": "YourBotName",
        "bot_token": "oauth:your_token_here",
        "channels": ["channel1", "channel2"],
        "admin": "your_admin_nick"
    }

    # Инициализация
    connector = TwitchConnector(
        bot_nick=config["bot_nick"],
        bot_token=config["bot_token"],
        channels=config["channels"]
    )
    
    game = WordGame(connector, config["admin"])
    connector.set_game_handler(game)

    try:
        await connector.connect()
    except KeyboardInterrupt:
        print("Bot stopped")

if __name__ == "__main__":
    asyncio.run(main())