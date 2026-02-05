from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import httpx
import os
import uuid
import hashlib
from datetime import datetime

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

API_KEY = os.environ.get("API_KEY")
API_URL = os.environ.get("API_URL")
JSONBIN_KEY = os.environ.get("JSONBIN_KEY")
JSONBIN_ID = os.environ.get("JSONBIN_ID")

AI_PLAYERS = {
    "claude": {
        "name": "Claude",
        "model": "[第三方逆1] claude-sonnet-4.5 [输出只有3~4k]"
    },
    "gemini": {
        "name": "Gemini",
        "model": "[gcli] gemini-2.5-flash"
    },
    "qwen": {
        "name": "通义千问",
        "model": "qwen3-coder-plus"
    }
}

# ========== JSONBin 操作 ==========

async def get_db():
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}/latest",
            headers={"X-Master-Key": JSONBIN_KEY}
        )
        return response.json()["record"]

async def save_db(data):
    async with httpx.AsyncClient() as client:
        await client.put(
            f"https://api.jsonbin.io/v3/b/{JSONBIN_ID}",
            headers={
                "X-Master-Key": JSONBIN_KEY,
                "Content-Type": "application/json"
            },
            json=data
        )

# ========== 用户系统 ==========

class UserRegister(BaseModel):
    username: str
    password: str

class UserLogin(BaseModel):
    username: str
    password: str

def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()

@app.post("/register")
async def register(user: UserRegister):
    db = await get_db()
    
    for u in db["users"]:
        if u["username"] == user.username:
            raise HTTPException(400, "用户名已存在")
    
    new_user = {
        "id": str(uuid.uuid4()),
        "username": user.username,
        "password_hash": hash_password(user.password),
        "created_at": datetime.now().isoformat()
    }
    db["users"].append(new_user)
    await save_db(db)
    
    return {"success": True, "user_id": new_user["id"], "username": user.username}

@app.post("/login")
async def login(user: UserLogin):
    db = await get_db()
    
    for u in db["users"]:
        if u["username"] == user.username:
            if hash_password(user.password) == u["password_hash"]:
                return {"success": True, "user_id": u["id"], "username": u["username"]}
            else:
                raise HTTPException(401, "密码错误")
    
    raise HTTPException(404, "用户不存在")

# ========== AI 决策 ==========

class GameState(BaseModel):
    ai_type: str
    dice_value: int
    my_pieces: list
    all_pieces: dict
    movable_indices: list

@app.post("/ai-move")
async def ai_move(state: GameState):
    ai = AI_PLAYERS[state.ai_type]
    
    prompt = f"""你是飞行棋AI玩家"{ai['name']}"。

骰子点数：{state.dice_value}
你的棋子位置：{state.my_pieces}
所有玩家位置：{state.all_pieces}
你可移动的棋子编号：{state.movable_indices}

规则：
- 位置-1表示在机场，掷6才能起飞到位置0
- 位置0-51是主跑道
- 撞到其他玩家可送对方回机场
- 4人游戏，先把4个棋子送到终点者获胜

选择移动哪个棋子，只返回一个数字（0-3）"""

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            API_URL,
            headers={
                "Authorization": f"Bearer {API_KEY}",
                "Content-Type": "application/json"
            },
            json={
                "model": ai["model"],
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 10
            }
        )
    
    data = response.json()
    choice = data["choices"][0]["message"]["content"].strip()
    
    for char in choice:
        if char in "0123" and int(char) in state.movable_indices:
            return {"choice": int(char)}
    
    return {"choice": state.movable_indices[0]}

# ========== 对局记录 ==========

class GameRecord(BaseModel):
    user_id: str
    result: dict
    total_rounds: int

@app.post("/save-game")
async def save_game(record: GameRecord):
    db = await get_db()
    
    new_game = {
        "id": str(uuid.uuid4()),
        "user_id": record.user_id,
        "result": record.result,
        "total_rounds": record.total_rounds,
        "played_at": datetime.now().isoformat()
    }
    db["games"].append(new_game)
    await save_db(db)
    
    return {"success": True}

@app.get("/history/{user_id}")
async def get_history(user_id: str):
    db = await get_db()
    
    user_games = [g for g in db["games"] if g["user_id"] == user_id]
    return {"games": user_games}

@app.get("/")
def root():
    return {"status": "飞行棋4人大乱斗后端 🎲"}
