import logging
from collections import defaultdict
from typing import List, Dict, Optional

class WordGame:
    def __init__(self, connector, admin: str):
        self.connector = connector
        self.admin = admin.lower()
        
        # Game state
        self.game_active = False
        self.current_round = 0
        self.max_rounds = 3
        self.phrases_per_round = 5
        self.current_pair = 0
        
        # Player data
        self.scores = defaultdict(int)
        self.phrases: Dict[str, List[str]] = {}
        self.hints: Dict[str, List[Optional[str]]] = {}
        self.phrase_status: Dict[str, List[bool]] = {}
        
        # Game channels
        self.streamers = connector.channels
        self.streamer1, self.streamer2 = self.streamers

    async def __call__(self, user: str, source: str, text: str):
        """Main message handler"""
        try:
            user_lower = user.lower()
            is_admin = user_lower == self.admin
            is_streamer = user_lower in [s.lower() for s in self.streamers]
            
            # Admin commands (whisper only)
            if source == "whisper" and is_admin and text.startswith("!"):
                await self._handle_admin_command(text)
                return
            
            # Streamer commands (whisper only, not admin)
            if source == "whisper" and is_streamer and not is_admin and text.startswith("!"):
                await self._handle_streamer_command(user, text)
                return
                
            # Chat messages
            if self.game_active and source in self.streamers:
                if text.strip().lower() == "!счёт":
                    await self._show_scores(source)
                    return
                    
                await self._check_guess(user, source, text)
                
        except Exception as e:
            logging.error(f"Command processing error: {e}")

    async def _handle_admin_command(self, text: str):
        """Handle admin commands"""
        command = text[1:].split()[0].lower()
        args = text.split()[1:]
        
        if command == "старт":
            await self._start_game()
        elif command == "стоп":
            await self._stop_game()
        elif command == "штраф" and args:
            await self._adjust_score(args[0], -1)
        elif command == "бонус" and args:
            await self._adjust_score(args[0], 1)
        elif command == "сброс":
            await self._reset_current_pair()

    async def _handle_streamer_command(self, streamer: str, text: str):
        """Handle streamer commands"""
        command = text[1:].split()[0].lower()
        args = text.split()[1:]
        opponent = self.streamer2 if streamer.lower() == self.streamer1.lower() else self.streamer1
        
        if command == "загадать" and args:
            await self._add_phrase(streamer, " ".join(args), opponent)
        elif command == "исправить" and args and self.game_active:
            await self._correct_phrase(streamer, " ".join(args), opponent)
        elif command == "подсказка" and args and self.game_active:
            await self._add_hint(streamer, " ".join(args), opponent)
        elif command == "отмена" and self.game_active:
            await self._cancel_phrase(streamer, opponent, False)
        elif command == "счёт":
            await self._show_scores("whisper")

    async def _add_phrase(self, streamer: str, phrase: str, opponent: str):
        """Add a phrase from streamer"""
        if not self.game_active:
            await self.connector.send_private(streamer, "Игра не активна!")
            return
            
        words = phrase.split()
        if len(words) > 3:
            await self.connector.send_private(
                streamer,
                "Фраза должна содержать от 1 до 3 слов. Пожалуйста, введите более короткую фразу."
            )
            return
            
        self.phrases[streamer].append(phrase)
        self.phrase_status[streamer].append(False)
        self.hints[streamer].append(None)
        
        # Notify streamer
        await self.connector.send_private(
            streamer,
            f"Вы загадали фразу: '{phrase}'"
        )
        
        # Notify opponent
        letter_count = len(phrase.replace(" ", ""))
        await self.connector.send_private(
            opponent,
            f"Стример {streamer} загадал фразу из {letter_count} букв: '{phrase}'"
        )
        
        await self._check_phrases_ready()

    async def _check_phrases_ready(self):
        """Check if both streamers have submitted phrases"""
        if all(len(self.phrases[streamer]) > self.current_pair for streamer in self.streamers):
            await self._announce_phrases()

    async def _announce_phrases(self):
        """Announce phrases in chat"""
        for streamer in self.streamers:
            opponent = self.streamer2 if streamer == self.streamer1 else self.streamer1
            phrase = self.phrases[opponent][self.current_pair]
            hint = self.hints[opponent][self.current_pair] if len(self.hints[opponent]) > self.current_pair else None
            
            hint_text = f" (Подсказка: {hint})" if hint else ""
            letter_count = len(phrase.replace(" ", ""))
            
            await self.connector.send_message(
                streamer,
                f"Загадана фраза из {letter_count} букв{hint_text}. Попробуйте угадать!"
            )

    async def _check_guess(self, user: str, channel: str, guess: str):
        """Check guessed phrase"""
        opponent = self.streamer2 if channel.lower() == self.streamer1.lower() else self.streamer1
        target_phrase = self.phrases[opponent][self.current_pair].lower()
        
        if guess.lower() == target_phrase.lower():
            self.scores[channel] += 1
            self.phrase_status[opponent][self.current_pair] = True
            
            await self.connector.send_message(
                channel,
                f"@{user} угадал фразу! {channel} получает очко. Текущий счёт: {self._format_scores()}"
            )
            
            for streamer in self.streamers:
                await self.connector.send_private(
                    streamer,
                    f"Фраза отгадана! Текущий счёт: {self._format_scores()}"
                )
            
            await self._next_pair()

    async def _next_pair(self):
        """Move to next phrase pair"""
        self.current_pair += 1
        
        if self.current_pair >= self.phrases_per_round:
            self.current_round += 1
            self.current_pair = 0
            
            if self.current_round > self.max_rounds:
                await self._stop_game()
                return
            
            for streamer in self.streamers:
                await self.connector.send_private(
                    streamer,
                    f"Начинаем раунд {self.current_round}! Загадайте новую фразу."
                )
                
                await self.connector.send_message(
                    streamer,
                    f"Начинаем раунд {self.current_round}! Зрители, готовьтесь угадывать!"
                )
        else:
            await self._announce_phrases()

    async def _correct_phrase(self, streamer: str, new_phrase: str, opponent: str):
        """Correct a submitted phrase"""
        if len(self.phrases[streamer]) > self.current_pair:
            old_phrase = self.phrases[streamer][self.current_pair]
            self.phrases[streamer][self.current_pair] = new_phrase
            
            await self.connector.send_private(
                streamer,
                f"Фраза успешно исправлена: было '{old_phrase}', стало '{new_phrase}'"
            )
            
            letter_count = len(new_phrase.replace(" ", ""))
            await self.connector.send_private(
                opponent,
                f"Стример {streamer} исправил загаданную фразу. Новая фраза из {letter_count} букв: '{new_phrase}'"
            )
            
            await self._announce_phrases()

    async def _add_hint(self, streamer: str, hint: str, opponent: str):
        """Add hint to phrase"""
        if len(self.hints[streamer]) <= self.current_pair:
            self.hints[streamer].append(hint)
        else:
            self.hints[streamer][self.current_pair] = hint
        
        current_phrase = self.phrases[streamer][self.current_pair] if len(self.phrases[streamer]) > self.current_pair else "???"
        
        await self.connector.send_private(
            streamer,
            f"Вы добавили подсказку к фразе '{current_phrase}': {hint}"
        )
        
        await self.connector.send_private(
            opponent,
            f"Стример {streamer} добавил подсказку к своей фразе"
        )
        
        await self._announce_phrases()

    async def _cancel_phrase(self, streamer: str, opponent: str, is_admin: bool):
        """Cancel submitted phrase"""
        if len(self.phrases[streamer]) > self.current_pair:
            canceled_phrase = self.phrases[streamer][self.current_pair]
            self.phrases[streamer].pop(self.current_pair)
            if len(self.hints[streamer]) > self.current_pair:
                self.hints[streamer].pop(self.current_pair)
            if len(self.phrase_status[streamer]) > self.current_pair:
                self.phrase_status[streamer].pop(self.current_pair)
            
            if is_admin:
                await self.connector.send_private(
                    streamer,
                    f"Вы отменили загаданную фразу (как администратор): '{canceled_phrase}'. Теперь можете загадать новую."
                )
            else:
                await self.connector.send_private(
                    opponent,
                    f"Стример {streamer} отменил загаданную фразу. Пожалуйста, загадайте новую."
                )
                
                await self.connector.send_private(
                    streamer,
                    f"Вы отменили загаданную фразу: '{canceled_phrase}'. Теперь можете загадать новую."
                )

    async def _start_game(self):
        """Start new game"""
        if self.game_active:
            await self.connector.send_private(self.admin, "Игра уже запущена!")
            return
            
        self.game_active = True
        self.current_round = 1
        self.current_pair = 0
        self.scores.clear()
        
        self.phrases = {streamer: [] for streamer in self.streamers}
        self.hints = {streamer: [] for streamer in self.streamers}
        self.phrase_status = {streamer: [] for streamer in self.streamers}
        
        for streamer in self.streamers:
            await self.connector.send_private(
                streamer,
                f"Игра началась! Раунд {self.current_round}. Загадайте фразу (1-3 слова) командой !загадать"
            )
        
        await self.connector.send_private(self.admin, "Игра успешно запущена!")
        logging.info("Game started")

    async def _stop_game(self):
        """Stop the game"""
        if not self.game_active:
            await self.connector.send_private(self.admin, "Игра не активна!")
            return
            
        self.game_active = False
        
        for streamer in self.streamers:
            await self.connector.send_private(
                streamer,
                f"Игра окончена! Финальный счёт: {self._format_scores()}"
            )
        
        for channel in self.streamers:
            await self.connector.send_message(
                channel,
                f"Игра завершена! Финальный счёт: {self._format_scores()}"
            )
        
        await self.connector.send_private(self.admin, "Игра остановлена")
        logging.info("Game stopped")

    async def _adjust_score(self, streamer: str, delta: int):
        """Adjust streamer's score"""
        if streamer.lower() not in [s.lower() for s in self.streamers]:
            await self.connector.send_private(self.admin, "Ошибка: стример не найден")
            return
            
        self.scores[streamer] += delta
        await self.connector.send_private(
            self.admin,
            f"Счёт {streamer} изменён на {delta}. Текущий счёт: {self._format_scores()}"
        )
        
        for s in self.streamers:
            await self.connector.send_private(
                s,
                f"Администратор изменил счёт. Текущий счёт: {self._format_scores()}"
            )

    async def _reset_current_pair(self):
        """Reset current phrase pair"""
        if not self.game_active:
            await self.connector.send_private(self.admin, "Игра не активна!")
            return
            
        for streamer in self.streamers:
            if len(self.phrases[streamer]) > self.current_pair:
                self.phrases[streamer].pop(self.current_pair)
            if len(self.hints[streamer]) > self.current_pair:
                self.hints[streamer].pop(self.current_pair)
            if len(self.phrase_status[streamer]) > self.current_pair:
                self.phrase_status[streamer].pop(self.current_pair)
        
        for streamer in self.streamers:
            await self.connector.send_private(
                streamer,
                "Текущая пара фраз сброшена администратором. Загадайте новые фразы."
            )
            
            await self.connector.send_message(
                streamer,
                "Текущая пара фраз сброшена. Ожидаем новые фразы от стримеров."
            )

    async def _show_scores(self, source: str):
        """Show current scores"""
        score_text = self._format_scores()
        
        if source == "whisper":
            await self.connector.send_private(self.admin if self.admin else self.streamers[0], f"Текущий счёт: {score_text}")
        else:
            await self.connector.send_message(source, f"Текущий счёт: {score_text}")

    def _format_scores(self) -> str:
        """Format scores for display"""
        return f"{self.streamer1}: {self.scores.get(self.streamer1, 0)} - {self.streamer2}: {self.scores.get(self.streamer2, 0)}"