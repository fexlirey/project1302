import aiosqlite
import asyncio

async def check_db():
    async with aiosqlite.connect("melody_game.db") as db:
        db.row_factory = aiosqlite.Row
        
        # Смотрим все игры
        cursor = await db.execute("SELECT * FROM games")
        games = await cursor.fetchall()
        
        print("\n=== ВСЕ ИГРЫ В БАЗЕ ===")
        for game in games:
            print(f"ID: {game['id']}, Name: {game['name']}, Status: {game['status']}, Created_by: {game['created_by']}")
        
        # Смотрим пользователей
        cursor = await db.execute("SELECT * FROM users")
        users = await cursor.fetchall()
        
        print("\n=== ВСЕ ПОЛЬЗОВАТЕЛИ ===")
        for user in users:
            print(f"ID: {user['id']}, Username: {user['username']}, is_admin: {user['is_admin']}")

asyncio.run(check_db())