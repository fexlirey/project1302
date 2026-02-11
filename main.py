from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, Request, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from contextlib import asynccontextmanager
import json

from database import init_db, get_db
from auth import create_access_token, verify_token, get_current_user
from game_manager import GameRoomManager
from admin_routes import router as admin_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    print("[OK] Server ready")
    yield
    print("[STOP] Server stopped")

app = FastAPI(title="Melody Game", lifespan=lifespan)

# Монтируем статику
app.mount("/static", StaticFiles(directory="static"), name="static")

# ИСПРАВЛЕННЫЙ favicon
@app.get("/favicon.ico")
async def favicon():
    return JSONResponse(content=None, status_code=204)

templates = Jinja2Templates(directory="templates")

app.include_router(admin_router)

game_manager = GameRoomManager()

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.get("/game/{room_id}", response_class=HTMLResponse)
async def game_room(request: Request, room_id: str):
    return templates.TemplateResponse(
        "game.html", 
        {"request": request, "room_id": room_id}
    )

@app.post("/api/auth/register")
async def register(username: str, password: str):
    async with get_db() as db:
        cursor = await db.execute(
            "SELECT id FROM users WHERE username = ?", (username,)
        )
        existing = await cursor.fetchone()
        if existing:
            raise HTTPException(400, "User already exists")
        
        from auth import get_password_hash
        cursor = await db.execute(
            "INSERT INTO users (username, password_hash) VALUES (?, ?) RETURNING id",
            (username, get_password_hash(password))
        )
        row = await cursor.fetchone()
        await db.commit()
        user_id = row[0] if row else None
        
        token = create_access_token({"sub": str(user_id), "username": username, "is_admin": False})
        return {"access_token": token, "token_type": "bearer"}

@app.post("/api/auth/login")
async def login(username: str, password: str):
    async with get_db() as db:
        from auth import verify_password
        cursor = await db.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        )
        user = await cursor.fetchone()
        
        if not user or not verify_password(password, user["password_hash"]):
            raise HTTPException(401, "Invalid credentials")
        
        token = create_access_token({
            "sub": str(user["id"]),
            "username": user["username"],
            "is_admin": bool(user["is_admin"])
        })
        return {"access_token": token, "token_type": "bearer"}

@app.get("/api/games/active")
async def get_active_games():
    async with get_db() as db:
        cursor = await db.execute(
            """SELECT g.id, g.name, u.username as creator,
                      COUNT(q.id) as questions_count
               FROM games g
               JOIN users u ON g.created_by = u.id
               LEFT JOIN questions q ON g.id = q.game_id
               WHERE g.status = 'active'
               GROUP BY g.id
               ORDER BY g.created_at DESC
               LIMIT 10"""
        )
        games = await cursor.fetchall()
        
        return [
            {
                "id": g["id"],
                "name": g["name"],
                "creator": g["creator"],
                "questions": g["questions_count"]
            }
            for g in games
        ]

@app.get("/api/games/{game_id}")
async def get_game_info(game_id: int):
    async with get_db() as db:
        cursor = await db.execute(
            """SELECT g.*, u.username as creator_name 
               FROM games g 
               JOIN users u ON g.created_by = u.id 
               WHERE g.id = ?""",
            (game_id,)
        )
        game = await cursor.fetchone()
        
        if not game:
            raise HTTPException(404, "Game not found")
        
        if game["status"] != "active":
            raise HTTPException(400, "Game not published or already finished")
        
        cursor = await db.execute(
            "SELECT COUNT(*) as count FROM questions WHERE game_id = ?",
            (game_id,)
        )
        count_row = await cursor.fetchone()
        
        return {
            "id": game["id"],
            "name": game["name"],
            "creator": game["creator_name"],
            "status": game["status"],
            "questions_count": count_row[0] if count_row else 0
        }

@app.websocket("/ws/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
    await websocket.accept()
    
    try:
        data = await websocket.receive_text()
        auth_data = json.loads(data)
        token = auth_data.get("token")
        payload = verify_token(token)
        
        if not payload:
            await websocket.send_json({"error": "Invalid token"})
            await websocket.close()
            return
        
        user_id = payload.get("sub")
        username = payload.get("username")
        is_admin = payload.get("is_admin", False)
        
        await game_manager.connect(room_id, websocket, user_id, username, is_admin)
        
        try:
            game_id = int(room_id)
            async with get_db() as db:
                cursor = await db.execute(
                    "SELECT status FROM games WHERE id = ?", (game_id,)
                )
                game = await cursor.fetchone()
                if game and game["status"] == "active":
                    if room_id in game_manager.rooms:
                        game_manager.rooms[room_id].game_id = game_id
        except:
            pass
        
        while True:
            message = await websocket.receive_text()
            data = json.loads(message)
            
            if data["type"] == "start_game":
                room = game_manager.rooms.get(room_id)
                game_id = room.game_id if room else None
                await game_manager.start_game(room_id, user_id, game_id)
                
            elif data["type"] == "next_question":
                # Только админ может переключать вопросы!
                room = game_manager.rooms.get(room_id)
                if room and room.admin_id == user_id:
                    await game_manager.next_question(room_id, user_id)
                else:
                    await websocket.send_json({"error": "Only admin can do this"})
                
            elif data["type"] == "answer":
                await game_manager.submit_answer(
                    room_id, user_id, username, data["answer"]
                )
                
            elif data["type"] == "accept_answer":
                await game_manager.accept_answer(
                    room_id, user_id, data["player_id"]
                )
                
            elif data["type"] == "reject_answer":
                await game_manager.reject_answer(
                    room_id, user_id, data["player_id"]
                )
                
            elif data["type"] == "chat":
                await game_manager.broadcast_to_room(
                    room_id,
                    "chat",
                    {
                        "user": username,
                        "message": data["message"],
                        "timestamp": data.get("timestamp")
                    }
                )
                
    except WebSocketDisconnect:
        game_manager.disconnect(room_id, websocket)
    except Exception as e:
        print(f"WebSocket error: {e}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)