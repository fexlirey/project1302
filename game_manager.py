from typing import Dict, List, Optional
from fastapi import WebSocket
from datetime import datetime
import asyncio
import json
import difflib

class GameRoom:
    def __init__(self, room_id: str):
        self.room_id = room_id
        self.connections: List[WebSocket] = []
        self.players: Dict[str, dict] = {}
        self.admin_id: Optional[str] = None
        
        # Состояние игры
        self.game_id: Optional[int] = None
        self.current_question_index = -1
        self.questions: List[dict] = []
        self.is_active = False
        self.answering_allowed = False
        self.current_answerer: Optional[str] = None
        self.current_question_id: Optional[int] = None
        self.correct_answer: Optional[str] = None
        
        # Кто уже отвечал на этот вопрос
        self.answered_players: set = set()
        
    async def broadcast(self, message_type: str, data: dict, exclude=None):
        """Отправить сообщение всем в комнате"""
        for ws in self.connections:
            if exclude and ws == exclude:
                continue
            try:
                await ws.send_json({
                    "type": message_type,
                    **data,
                    "timestamp": datetime.now().isoformat()
                })
            except:
                pass


class GameRoomManager:
    def __init__(self):
        self.rooms: Dict[str, GameRoom] = {}
        from database import get_db
        self.get_db = get_db
        
    async def connect(self, room_id: str, websocket: WebSocket, 
                     user_id: str, username: str, is_admin: bool):
        if room_id not in self.rooms:
            self.rooms[room_id] = GameRoom(room_id)
        
        room = self.rooms[room_id]
        room.connections.append(websocket)
        
        # Сохраняем или обновляем игрока
        if user_id not in room.players:
            room.players[user_id] = {
                "username": username,
                "score": 0,
                "websocket": websocket,
                "is_admin": is_admin,
                "joined_at": datetime.now().isoformat()
            }
        else:
            room.players[user_id]["websocket"] = websocket
            room.players[user_id]["username"] = username
        
        if is_admin and room.admin_id is None:
            room.admin_id = user_id
            try:
                room.game_id = int(room_id)
                print(f"[DEBUG] Admin connected to game {room.game_id}")
            except:
                pass
        
        # Отправляем текущее состояние
        await self.send_current_state(websocket, room)
        
        await room.broadcast(
            "player_joined",
            {
                "players": [
                    {"id": uid, "name": p["username"], "score": p["score"], 
                     "is_admin": p.get("is_admin", False)}
                    for uid, p in room.players.items()
                ]
            }
        )
    
    async def send_current_state(self, websocket: WebSocket, room: GameRoom):
        """Отправить текущее состояние игры новому подключению"""
        try:
            if room.is_active:
                await websocket.send_json({
                    "type": "game_started",
                    "total_questions": len(room.questions),
                    "players": [
                        {"id": uid, "name": p["username"], "score": p["score"], "is_admin": p.get("is_admin", False)}
                        for uid, p in room.players.items()
                    ]
                })
                
                if room.current_question_index >= 0 and room.current_question_index < len(room.questions):
                    question = room.questions[room.current_question_index]
                    await websocket.send_json({
                        "type": "new_question",
                        "question_id": room.current_question_index,
                        "audio_url": question["audio_url"],
                        "time": datetime.now().isoformat()
                    })
        except:
            pass
    
    def disconnect(self, room_id: str, websocket: WebSocket):
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        if websocket in room.connections:
            room.connections.remove(websocket)
    
    async def start_game(self, room_id: str, admin_id: str, game_id: int = None):
        """Начать игру"""
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        if room.admin_id != admin_id:
            print(f"[DEBUG] Not admin: {admin_id} != {room.admin_id}")
            return
        
        # Если game_id не передан, берем из комнаты
        if not game_id:
            game_id = room.game_id
        
        if not game_id:
            await room.broadcast("error", {"message": "ID игры не найден"})
            return
        
        print(f"[DEBUG] Starting game {game_id} with admin {admin_id}")
        
        # Загружаем вопросы из БД
        async with self.get_db() as db:
            cursor = await db.execute(
                """SELECT id, audio_path, correct_answer 
                   FROM questions 
                   WHERE game_id = ? 
                   ORDER BY order_num""",
                (game_id,)
            )
            questions = await cursor.fetchall()
            
            room.questions = [
                {
                    "id": q["id"],
                    "audio_url": q["audio_path"],
                    "correct_answer": q["correct_answer"]
                }
                for q in questions
            ]
            room.game_id = game_id
        
        if not room.questions:
            await room.broadcast("error", {"message": "Нет вопросов для игры"})
            return
        
        # Сбрасываем очки
        for player in room.players.values():
            player["score"] = 0
            
        room.current_question_index = -1
        room.is_active = True
        room.answered_players = set()  # Сбрасываем ответивших
        
        await room.broadcast(
            "game_started",
            {
                "total_questions": len(room.questions),
                "players": [
                    {"id": uid, "name": p["username"], "score": p["score"], "is_admin": p.get("is_admin", False)}
                    for uid, p in room.players.items()
                ]
            }
        )
        
        # Запускаем первый вопрос
        await self.next_question(room_id, admin_id)
    
    def normalize_answer(self, text: str) -> str:
        text = text.lower().strip()
        text = ' '.join(text.split())
        import string
        text = text.translate(str.maketrans('', '', string.punctuation))
        return text
    
    def check_answer_similarity(self, user_answer: str, correct_answer: str) -> bool:
        norm_user = self.normalize_answer(user_answer)
        norm_correct = self.normalize_answer(correct_answer)
        
        if norm_user == norm_correct:
            return True
        
        if len(norm_correct) > 3:
            similarity = difflib.SequenceMatcher(None, norm_user, norm_correct).ratio()
            return similarity > 0.85
        
        return False
    
    async def submit_answer(self, room_id: str, user_id: str, 
                          username: str, answer: str):
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        if not room.is_active or not room.answering_allowed:
            await room.players[user_id]["websocket"].send_json({
                "type": "answer_rejected",
                "reason": "Сейчас нельзя отвечать"
            })
            return
        
        if user_id in room.answered_players:
            await room.players[user_id]["websocket"].send_json({
                "type": "answer_rejected",
                "reason": "Вы уже отвечали на этот вопрос"
            })
            return
        
        if room.current_answerer is not None:
            await room.players[user_id]["websocket"].send_json({
                "type": "answer_rejected",
                "reason": f"Отвечает {room.players[room.current_answerer]['username']}"
            })
            return
        
        is_correct = False
        if room.correct_answer:
            is_correct = self.check_answer_similarity(answer, room.correct_answer)
        
        room.current_answerer = user_id
        
        try:
            async with self.get_db() as db:
                await db.execute(
                    """INSERT INTO answers (game_id, question_id, user_id, answer_text, is_correct, points_earned) 
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (room.game_id, room.current_question_id, int(user_id), 
                     answer, 1 if is_correct else 0, 10 if is_correct else 0)
                )
                await db.commit()
        except:
            pass
        
        if is_correct:
            room.players[user_id]["score"] += 10
            room.answering_allowed = False
            room.current_answerer = None
            room.answered_players.add(user_id)
            
            await room.broadcast(
                "answer_accepted",
                {
                    "player_id": user_id,
                    "player_name": username,
                    "answer": answer,
                    "is_correct": True,
                    "new_scores": [
                        {"id": uid, "score": p["score"], "name": p["username"], "is_admin": p.get("is_admin", False)}
                        for uid, p in room.players.items()
                    ]
                }
            )
            
            async def auto_next():
                await asyncio.sleep(3)
                if room_id in self.rooms:
                    await self.next_question(room_id, room.admin_id)
            
            asyncio.create_task(auto_next())
        else:
            room.current_answerer = None
            room.answered_players.add(user_id)
            
            await room.broadcast(
                "answer_rejected_by_admin",
                {
                    "player_id": user_id,
                    "player_name": username,
                    "answer": answer,
                    "is_correct": False,
                    "new_scores": [
                        {"id": uid, "score": p["score"], "name": p["username"], "is_admin": p.get("is_admin", False)}
                        for uid, p in room.players.items()
                    ]
                }
            )
    
    async def next_question(self, room_id: str, admin_id: str):
        """Переход к следующему вопросу - ТОЛЬКО ДЛЯ АДМИНА!"""
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        # Проверяем, что это админ
        if room.admin_id != admin_id:
            print(f"[DEBUG] Only admin can do this: {admin_id} != {room.admin_id}")
            return
        
        print(f"[DEBUG] Admin {admin_id} is moving to next question")
        print(f"[DEBUG] Current index: {room.current_question_index}, Total: {len(room.questions)}")
        
        # УВЕЛИЧИВАЕМ ИНДЕКС
        room.current_question_index += 1
        print(f"[DEBUG] New index: {room.current_question_index}")
        
        # Проверяем, не закончились ли вопросы
        if room.current_question_index >= len(room.questions):
            print("[DEBUG] No more questions, ending game")
            await self.end_game(room_id, admin_id)
            return
        
        # Загружаем следующий вопрос
        question = room.questions[room.current_question_index]
        room.current_question_id = question["id"]
        room.correct_answer = question["correct_answer"]
        room.current_answerer = None
        room.answering_allowed = True
        room.answered_players = set()  # 👈 КРИТИЧЕСКИ ВАЖНО! СБРАСЫВАЕМ ДЛЯ КАЖДОГО НОВОГО ВОПРОСА!
        
        print(f"[DEBUG] Loading question {room.current_question_index}: {question['audio_url']}")
        print(f"[DEBUG] Answered players reset for new question")
        
        await room.broadcast(
            "new_question",
            {
                "question_id": room.current_question_index,
                "audio_url": question["audio_url"],
                "time": datetime.now().isoformat()
            }
        )
        
        # Авто-завершение через 30 секунд
        async def auto_disable():
            await asyncio.sleep(30)
            if room_id in self.rooms and room.answering_allowed:
                room.answering_allowed = False
                await room.broadcast(
                    "answer_timeout",
                    {"question_id": room.current_question_index}
                )
                
        asyncio.create_task(auto_disable())
    
    async def accept_answer(self, room_id: str, admin_id: str, player_id: str):
        """Админ принимает ответ"""
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        if room.admin_id != admin_id:
            return
        
        if player_id in room.answered_players:
            return
            
        if player_id in room.players:
            room.players[player_id]["score"] += 10
            
        room.answering_allowed = False
        room.current_answerer = None
        room.answered_players.add(player_id)
        
        await room.broadcast(
            "answer_accepted",
            {
                "player_id": player_id,
                "new_scores": [
                    {"id": uid, "score": p["score"], "name": p["username"], "is_admin": p.get("is_admin", False)}
                    for uid, p in room.players.items()
                ]
            }
        )
        
        async def auto_next():
            await asyncio.sleep(3)
            if room_id in self.rooms:
                await self.next_question(room_id, admin_id)
                
        asyncio.create_task(auto_next())
    
    async def reject_answer(self, room_id: str, admin_id: str, player_id: str):
        """Админ отклоняет ответ"""
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        if room.admin_id != admin_id:
            return
            
        room.current_answerer = None
        room.answered_players.add(player_id)
        room.answering_allowed = True
        
        await room.broadcast(
            "answer_rejected_by_admin",
            {
                "player_id": player_id,
                "new_scores": [
                    {"id": uid, "score": p["score"], "name": p["username"], "is_admin": p.get("is_admin", False)}
                    for uid, p in room.players.items()
                ]
            }
        )
    
    async def end_game(self, room_id: str, admin_id: str):
        """Завершение игры"""
        if room_id not in self.rooms:
            return
            
        room = self.rooms[room_id]
        
        if room.admin_id != admin_id:
            return
            
        room.is_active = False
        room.answering_allowed = False
        
        # Определяем победителя
        winner = None
        max_score = -1
        for uid, player in room.players.items():
            if player["score"] > max_score:
                max_score = player["score"]
                winner = {"id": uid, "name": player["username"], "score": max_score}
        
        try:
            async with self.get_db() as db:
                await db.execute(
                    "UPDATE games SET status = 'finished' WHERE id = ?",
                    (room.game_id,)
                )
                await db.commit()
        except:
            pass
        
        await room.broadcast(
            "game_ended",
            {
                "winner": winner,
                "final_scores": [
                    {"id": uid, "name": p["username"], "score": p["score"], "is_admin": p.get("is_admin", False)}
                    for uid, p in room.players.items()
                ]
            }
        )
    
    async def broadcast_to_room(self, room_id: str, message_type: str, data: dict):
        """Отправить сообщение всем в комнате"""
        if room_id in self.rooms:
            await self.rooms[room_id].broadcast(message_type, data)