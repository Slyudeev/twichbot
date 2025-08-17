import logging
from collections import defaultdict
from typing import Optional, List, Dict

class WordGame:
    def __init__(self, connector, admin: str):
        self.connector = connector
        self.admin = admin.lower()
        
        # Состояние игры
        self.game_active = False
        self.current_round = 0
        self.max_rounds = 3
        self.words_per_round = 5
        self.current_pair = 0
        
        # Данные игроков
        self.scores = defaultdict(int)
        self.words: Dict[str, List[str]] = {channel: [] for channel in connector.channels}
        self.hints: Dict[str, List[Optional[str]]] = {channel: [] for channel in connector.channels}
        self.word_status: Dict[str, List[bool]] = {channel: [] for channel in connector.channels}
        
        # Текущие игроки
        self.streamer1, self.streamer2 = connector.channels

    async def __call__(self, user: str, channel: str, text: str):
        """Основной обработчик сообщений"""
        try:
            if not text.startswith("!"):
                if self.game_active and user.lower() not in [s.lower() for s in [self.streamer1, self.streamer2]]:
                    await self._check_guess(user, channel, text)
                return

            command = text[1:].split()[0].lower()
            args = text.split()[1:]

            if user.lower() == self.admin.lower():
                await self._handle_admin_command(command, args, channel)
            elif user.lower() in [self.streamer1.lower(), self.streamer2.lower()]:
                await self._handle_streamer_command(user, command, args, channel)
            elif command == "счёт":
                await self._show_scores()
                
        except Exception as e:
            logging.error(f"Ошибка обработки команды: {e}")

    async def _handle_admin_command(self, command: str, args: List[str], channel: str):
        """Обработка команд администратора"""
        if command == "старт":
            await self._start_game()
        elif command == "стоп":
            await self._stop_game()
        elif command == "штраф" and args:
            await self._adjust_score(args[0], -1, channel)
        elif command == "бонус" and args:
            await self._adjust_score(args[0], 1, channel)
        elif command == "отмена":
            await self._reset_current_pair()

    async def _handle_streamer_command(self, user: str, command: str, args: List[str], channel: str):
        """Обработка команд стримеров"""
        opponent = self.streamer2 if user.lower() == self.streamer1.lower() else self.streamer1
        
        if command == "загадать" and args:
            await self._add_words(user, " ".join(args), opponent)
        elif command == "исправить" and args and self.game_active:
            await self._correct_word(user, " ".join(args))
        elif command == "подсказка" and args and self.game_active:
            await self._add_hint(user, " ".join(args))
        elif command == "отмена" and self.game_active:
            await self._cancel_word(user, opponent)
        elif command == "счёт":
            await self._show_scores()

    async def _start_game(self):
        """Начало новой игры"""
        if self.game_active:
            return
            
        self.game_active = True
        self.current_round = 1
        self.current_pair = 0
        self.scores.clear()
        self.words = {channel: [] for channel in [self.streamer1, self.streamer2]}
        self.hints = {channel: [] for channel in [self.streamer1, self.streamer2]}
        self.word_status = {channel: [] for channel in [self.streamer1, self.streamer2]}
        
        for channel in [self.streamer1, self.streamer2]:
            await self.connector.send_message(
                channel,
                f"Игра началась! Раунд {self.current_round}. Загадайте слова командой !загадать"
            )
        
        logging.info("Игра начата")

    async def _stop_game(self):
        """Окончание игры"""
        if not self.game_active:
            return
            
        self.game_active = False
        for channel in [self.streamer1, self.streamer2]:
            await self.connector.send_message(
                channel,
                f"Игра окончена! Финальный счёт: {self._format_scores()}"
            )
        
        logging.info("Игра остановлена")

    async def _add_words(self, streamer: str, words: str, opponent: str):
        """Добавление слов стримером"""
        if not self.game_active:
            return
            
        word_list = words.split(maxsplit=3)[:3]
        self.words[streamer].extend(word_list)
        self.word_status[streamer].extend([False] * len(word_list))
        self.hints[streamer].extend([None] * len(word_list))
        
        await self.connector.send_private_message(
            opponent,
            f"Стример {streamer} загадал {len(word_list)} слов(а). Вы можете добавить подсказку командой !подсказка"
        )
        
        await self._check_words_ready()

    async def _check_words_ready(self):
        """Проверка готовности слов от обоих стримеров"""
        if all(len(self.words[channel]) > self.current_pair for channel in [self.streamer1, self.streamer2]):
            await self._announce_words()

    async def _announce_words(self):
        """Объявление загаданных слов"""
        for channel in [self.streamer1, self.streamer2]:
            opponent = self.streamer2 if channel == self.streamer1 else self.streamer1
            word = self.words[opponent][self.current_pair]
            hint = self.hints[opponent][self.current_pair] if len(self.hints[opponent]) > self.current_pair else None
            
            hint_text = f" (Подсказка: {hint})" if hint else ""
            await self.connector.send_message(
                channel,
                f"Загадано слово из {len(word.replace(' ', ''))} букв{hint_text}. Попробуйте угадать!"
            )

    async def _check_guess(self, user: str, channel: str, guess: str):
        """Проверка угаданного слова"""
        opponent = self.streamer2 if channel.lower() == self.streamer1.lower() else self.streamer1
        target_word = self.words[opponent][self.current_pair].lower()
        
        if guess.lower() == target_word.lower():
            self.scores[channel] += 1
            self.word_status[opponent][self.current_pair] = True
            
            await self.connector.send_message(
                channel,
                f"@{user} угадал слово! {channel} получает очко. Текущий счёт: {self._format_scores()}"
            )
            
            await self._next_pair()

    async def _next_pair(self):
        """Переход к следующей паре слов"""
        self.current_pair += 1
        
        if self.current_pair >= self.words_per_round:
            self.current_round += 1
            self.current_pair = 0
            
            if self.current_round > self.max_rounds:
                await self._stop_game()
                return
            
            for channel in [self.streamer1, self.streamer2]:
                await self.connector.send_message(
                    channel,
                    f"Начинаем раунд {self.current_round}! Загадайте новые слова."
                )
        else:
            await self._announce_words()

    async def _adjust_score(self, streamer: str, delta: int, channel: str):
        """Изменение счёта стримера"""
        if streamer.lower() not in [self.streamer1.lower(), self.streamer2.lower()]:
            await self.connector.send_message(channel, "Ошибка: стример не найден")
            return
            
        self.scores[streamer] += delta
        await self.connector.send_message(
            channel,
            f"Счёт {streamer} изменён на {delta}. Текущий счёт: {self._format_scores()}"
        )

    async def _reset_current_pair(self):
        """Сброс текущей пары слов"""
        for channel in [self.streamer1, self.streamer2]:
            if len(self.words[channel]) > self.current_pair:
                self.words[channel].pop(self.current_pair)
            if len(self.hints[channel]) > self.current_pair:
                self.hints[channel].pop(self.current_pair)
            if len(self.word_status[channel]) > self.current_pair:
                self.word_status[channel].pop(self.current_pair)
        
        for channel in [self.streamer1, self.streamer2]:
            await self.connector.send_message(
                channel,
                "Текущая пара слов сброшена. Загадайте новые слова."
            )

    async def _correct_word(self, streamer: str, new_word: str):
        """Исправление загаданного слова"""
        if len(self.words[streamer]) > self.current_pair:
            self.words[streamer][self.current_pair] = new_word
            await self.connector.send_private_message(streamer, "Слово успешно исправлено")
            await self._announce_words()

    async def _add_hint(self, streamer: str, hint: str):
        """Добавление подсказки к слову"""
        if len(self.hints[streamer]) <= self.current_pair:
            self.hints[streamer].append(hint)
        else:
            self.hints[streamer][self.current_pair] = hint
        
        await self.connector.send_private_message(streamer, "Подсказка добавлена")
        await self._announce_words()

    async def _cancel_word(self, streamer: str, opponent: str):
        """Отмена загаданного слова"""
        if len(self.words[streamer]) > self.current_pair:
            self.words[streamer].pop(self.current_pair)
            if len(self.hints[streamer]) > self.current_pair:
                self.hints[streamer].pop(self.current_pair)
            if len(self.word_status[streamer]) > self.current_pair:
                self.word_status[streamer].pop(self.current_pair)
            
            await self.connector.send_private_message(
                opponent,
                f"Стример {streamer} отменил загаданное слово. Пожалуйста, загадайте новое."
            )
            await self.connector.send_private_message(
                streamer,
                "Вы отменили загаданное слово. Теперь можете загадать новое."
            )

    async def _show_scores(self):
        """Отображение текущего счёта"""
        for channel in [self.streamer1, self.streamer2]:
            await self.connector.send_message(
                channel,
                f"Текущий счёт: {self._format_scores()}"
            )

    def _format_scores(self) -> str:
        """Форматирование счёта для отображения"""
        return f"{self.streamer1}: {self.scores.get(self.streamer1, 0)}, {self.streamer2}: {self.scores.get(self.streamer2, 0)}"