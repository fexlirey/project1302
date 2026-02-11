from datetime import datetime
from database import get_db
from auth import get_password_hash, verify_password

class User:
    """Модель пользователя"""
    
    @staticmethod
    async def create(conn, username: str, password: str, is_admin: bool = False):
        """Создание нового пользователя"""
        hashed_password = get_password_hash(password)
        user_id = await conn.fetchval(
            """INSERT INTO users (username, password_hash, is_admin, created_at) 
               VALUES ($1, $2, $3, $4) RETURNING id""",
            username, hashed_password, is_admin, datetime.utcnow()
        )
        return user_id
    
    @staticmethod
    async def authenticate(conn, username: str, password: str):
        """Аутентификация пользователя"""
        user = await conn.fetchrow(
            "SELECT * FROM users WHERE username = $1", username
        )
        if user and verify_password(password, user["password_hash"]):
            return dict(user)
        return None

class Game:
    """Модель игры"""
    
    @staticmethod
    async def create(conn, name: str, created_by: int):
        """Создание новой игры"""
        game_id = await conn.fetchval(
            """INSERT INTO games (name, created_by, status, created_at) 
               VALUES ($1, $2, 'draft', $3) RETURNING id""",
            name, created_by, datetime.utcnow()
        )
        return game_id

class Question:
    """Модель вопроса"""
    
    @staticmethod
    async def create(conn, game_id: int, audio_url: str, correct_answer: str):
        """Добавление вопроса в игру"""
        question_id = await conn.fetchval(
            """INSERT INTO questions (game_id, audio_url, correct_answer) 
               VALUES ($1, $2, $3) RETURNING id""",
            game_id, audio_url, correct_answer
        )
        return question_id

class Answer:
    """Модель ответа игрока"""
    
    @staticmethod
    async def create(conn, game_id: int, question_id: int, 
                    user_id: int, answer_text: str, is_correct: bool):
        """Сохранение ответа"""
        answer_id = await conn.fetchval(
            """INSERT INTO answers (game_id, question_id, user_id, answer_text, 
               is_correct, answered_at) VALUES ($1, $2, $3, $4, $5, $6) RETURNING id""",
            game_id, question_id, user_id, answer_text, is_correct, datetime.utcnow()
        )
        return answer_id