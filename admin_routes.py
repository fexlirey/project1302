from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
import shutil
import os
from datetime import datetime

from auth import verify_token
from database import get_db

router = APIRouter(prefix="/admin", tags=["admin"])
templates = Jinja2Templates(directory="templates")

UPLOAD_DIR = "static/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

# ========== ИСПРАВЛЕННАЯ ФУНКЦИЯ ==========
@router.get("/", response_class=HTMLResponse)
async def admin_panel(request: Request):
    """Страница администратора"""
    
    token = None
    
    # 1. Пробуем получить токен из заголовка
    auth_header = request.headers.get('authorization')
    if auth_header and auth_header.startswith('Bearer '):
        token = auth_header.replace('Bearer ', '')
    
    # 2. Если нет в заголовке - берем из URL параметра
    if not token:
        token = request.query_params.get('token')
    
    # 3. Если нет токена - редирект на главную
    if not token:
        return HTMLResponse(
            content='<html><body><script>window.location.href="/";</script></body></html>',
            status_code=401
        )
    
    # Проверяем токен
    payload = verify_token(token)
    if not payload:
        return HTMLResponse(
            content='<html><body><script>window.location.href="/";</script></body></html>',
            status_code=401
        )
    
    # Проверяем что это админ
    if not payload.get("is_admin"):
        return HTMLResponse(
            content='''
            <!DOCTYPE html>
            <html>
            <head>
                <title>Доступ запрещен</title>
                <meta charset="utf-8">
                <style>
                    body {
                        font-family: Arial, sans-serif;
                        background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                        height: 100vh;
                        display: flex;
                        justify-content: center;
                        align-items: center;
                        margin: 0;
                    }
                    .error-card {
                        background: white;
                        padding: 40px;
                        border-radius: 20px;
                        box-shadow: 0 20px 60px rgba(0,0,0,0.3);
                        text-align: center;
                        max-width: 400px;
                    }
                    h1 { color: #e53e3e; margin-bottom: 20px; }
                    p { color: #666; margin-bottom: 30px; }
                    button {
                        background: #667eea;
                        color: white;
                        border: none;
                        padding: 12px 30px;
                        border-radius: 8px;
                        font-size: 16px;
                        cursor: pointer;
                    }
                    button:hover { background: #5a67d8; }
                </style>
            </head>
            <body>
                <div class="error-card">
                    <h1>Доступ запрещен</h1>
                    <p>У вас нет прав администратора</p>
                    <button onclick="window.location.href='/'">Вернуться на главную</button>
                </div>
            </body>
            </html>
            ''',
            status_code=403
        )
    # ==========================================
    
    # Админ авторизован - показываем панель
    async with get_db() as db:
        try:
            admin_id = int(payload["sub"])
            games_list = []
            
            cursor = await db.execute(
                """SELECT g.*, 
                          (SELECT COUNT(*) FROM questions WHERE game_id = g.id) as questions_count 
                   FROM games g 
                   WHERE g.created_by = ? 
                   ORDER BY g.created_at DESC""",
                (admin_id,)
            )
            games = await cursor.fetchall()
            
            for game in games:
                games_list.append({
                    "id": game["id"],
                    "name": game["name"],
                    "status": game["status"],
                    "questions_count": game["questions_count"],
                    "created_at": game["created_at"]
                })
            
        except Exception as e:
            print(f"[ERROR] Failed to load games: {e}")
            games_list = []
    
    return templates.TemplateResponse(
        "admin.html",
        {"request": request, "games": games_list}
    )

@router.get("/api/games")
async def get_admin_games(request: Request):
    """API для получения списка игр админа в формате JSON"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    async with get_db() as db:
        try:
            admin_id = int(payload["sub"])
            
            cursor = await db.execute(
                """SELECT g.*, 
                          (SELECT COUNT(*) FROM questions WHERE game_id = g.id) as questions_count 
                   FROM games g 
                   WHERE g.created_by = ? 
                   ORDER BY g.created_at DESC""",
                (admin_id,)
            )
            games = await cursor.fetchall()
            
            games_list = []
            for game in games:
                games_list.append({
                    "id": game["id"],
                    "name": game["name"],
                    "status": game["status"],
                    "questions_count": game["questions_count"],
                    "created_at": game["created_at"]
                })
            
            return games_list
            
        except Exception as e:
            print(f"[ERROR] Failed to load games: {e}")
            raise HTTPException(status_code=500, detail="Failed to load games")

@router.get("/games/{game_id}/questions")
async def get_questions(game_id: int, request: Request):
    """Получение списка вопросов"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    async with get_db() as db:
        cursor = await db.execute(
            """SELECT id, audio_path, correct_answer, order_num 
               FROM questions 
               WHERE game_id = ? 
               ORDER BY order_num""",
            (game_id,)
        )
        questions = await cursor.fetchall()
        
        return {"questions": [
            {
                "id": q["id"],
                "audio_url": q["audio_path"],
                "correct_answer": q["correct_answer"],
                "order": q["order_num"]
            } for q in questions
        ]}

@router.post("/games/create")
async def create_game(request: Request):
    """Создание новой игры"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    form = await request.form()
    name = form.get('name')
    
    if not name:
        raise HTTPException(status_code=400, detail="Name is required")
    
    async with get_db() as db:
        try:
            admin_id = int(payload["sub"])
            
            cursor = await db.execute(
                "INSERT INTO games (name, created_by, status) VALUES (?, ?, 'draft')",
                (name, admin_id)
            )
            await db.commit()
            
            cursor = await db.execute("SELECT last_insert_rowid()")
            row = await cursor.fetchone()
            game_id = row[0] if row else None
            
            print(f"[OK] Game created: ID={game_id}, Name={name}, Admin={admin_id}")
            
            return {"success": True, "game_id": game_id, "name": name}
            
        except Exception as e:
            print(f"[ERROR] Create game failed: {e}")
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Error creating game: {str(e)}")

@router.post("/games/{game_id}/add_question")
async def add_question(game_id: int, request: Request):
    """Добавление вопроса"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    form = await request.form()
    audio = form.get('audio')
    correct_answer = form.get('correct_answer')
    
    if not audio or not correct_answer:
        raise HTTPException(status_code=400, detail="Audio and correct answer are required")
    
    async with get_db() as db:
        try:
            cursor = await db.execute(
                "SELECT created_by FROM games WHERE id = ?",
                (game_id,)
            )
            game = await cursor.fetchone()
            
            if not game:
                raise HTTPException(status_code=404, detail="Game not found")
            
            if game["created_by"] != int(payload["sub"]):
                raise HTTPException(status_code=403, detail="You are not the creator of this game")
            
            filename = f"game_{game_id}_{datetime.now().timestamp()}.mp3"
            file_path = os.path.join(UPLOAD_DIR, filename)
            
            content = await audio.read()
            with open(file_path, "wb") as buffer:
                buffer.write(content)
            
            cursor = await db.execute(
                "SELECT COUNT(*) as count FROM questions WHERE game_id = ?",
                (game_id,)
            )
            count_row = await cursor.fetchone()
            order_num = count_row[0] if count_row else 0
            
            cursor = await db.execute(
                """INSERT INTO questions (game_id, audio_path, correct_answer, order_num) 
                   VALUES (?, ?, ?, ?)""",
                (game_id, f"/static/uploads/{filename}", correct_answer, order_num)
            )
            await db.commit()
            
            cursor = await db.execute("SELECT last_insert_rowid()")
            row = await cursor.fetchone()
            question_id = row[0] if row else None
            
            print(f"[OK] Question added: ID={question_id}, Game={game_id}")
            
            return {
                "success": True,
                "question_id": question_id,
                "audio_url": f"/static/uploads/{filename}"
            }
            
        except Exception as e:
            print(f"[ERROR] Add question failed: {e}")
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Error adding question: {str(e)}")

@router.post("/games/{game_id}/publish")
async def publish_game(game_id: int, request: Request):
    """Публикация игры"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    async with get_db() as db:
        try:
            cursor = await db.execute(
                "SELECT COUNT(*) as count FROM questions WHERE game_id = ?",
                (game_id,)
            )
            count_row = await cursor.fetchone()
            
            if count_row[0] == 0:
                raise HTTPException(status_code=400, detail="Cannot publish game without questions")
            
            await db.execute(
                "UPDATE games SET status = 'active' WHERE id = ?",
                (game_id,)
            )
            await db.commit()
            
            print(f"[OK] Game published: ID={game_id}")
            
            return {"success": True, "status": "active"}
            
        except Exception as e:
            print(f"[ERROR] Publish game failed: {e}")
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Error publishing game: {str(e)}")

@router.delete("/games/{game_id}")
async def delete_game(game_id: int, request: Request):
    """Удаление игры"""
    
    auth_header = request.headers.get('authorization')
    if not auth_header or not auth_header.startswith('Bearer '):
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    token = auth_header.replace('Bearer ', '')
    payload = verify_token(token)
    
    if not payload or not payload.get("is_admin"):
        raise HTTPException(status_code=403, detail="Not authorized")
    
    async with get_db() as db:
        try:
            cursor = await db.execute(
                "SELECT audio_path FROM questions WHERE game_id = ?",
                (game_id,)
            )
            questions = await cursor.fetchall()
            
            for q in questions:
                file_path = q["audio_path"].replace("/static/", "static/")
                if os.path.exists(file_path):
                    os.remove(file_path)
                    print(f"[DEL] File deleted: {file_path}")
            
            await db.execute("DELETE FROM games WHERE id = ?", (game_id,))
            await db.commit()
            
            print(f"[OK] Game deleted: ID={game_id}")
            
            return {"success": True}
            
        except Exception as e:
            print(f"[ERROR] Delete game failed: {e}")
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Error deleting game: {str(e)}")