from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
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
    player_name: str
    my_color: str

@app.post("/ai-move")
async def ai_move(state: GameState):
    ai = AI_PLAYERS[state.ai_type]
    
    prompt = f"""你是飞行棋AI玩家，你的名字是"{ai['name']}"，你基于的模型是"{ai['model']}"。
你正在和玩家"{state.player_name}"以及其他AI对战。

你的棋子颜色：{state.my_color}
骰子点数：{state.dice_value}
你的棋子位置：{state.my_pieces}
所有玩家位置：{state.all_pieces}
你可移动的棋子编号：{state.movable_indices}

飞行棋规则：
- 位置-1表示在机场，掷6才能起飞
- 踩到自己颜色的格子可以跳跃4格
- 踩到跳跃点可以飞到对角
- 撞到其他玩家可送对方回机场
- 先把4个棋子送到��点者获胜

请选择移动哪个棋子，只返回一个数字（0-3），选择最优策略。"""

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

# ========== AI 选颜色 ==========

class ColorChoiceState(BaseModel):
    ai_type: str
    available_colors: list
    taken_colors: dict

@app.post("/ai-choose-color")
async def ai_choose_color(state: ColorChoiceState):
    ai = AI_PLAYERS[state.ai_type]
    
    prompt = f"""你是"{ai['name']}"，基于模型"{ai['model']}"。
现在要选择飞行棋的棋子颜色。

可选颜色：{state.available_colors}
已被选择：{state.taken_colors}

请选择一个颜色，只返回颜色名称（red/blue/green/yellow其中之一）"""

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
    choice = data["choices"][0]["message"]["content"].strip().lower()
    
    for color in state.available_colors:
        if color in choice:
            return {"color": color}
    
    return {"color": state.available_colors[0]}

# ========== 聊天系统 ==========

class ChatMessage(BaseModel):
    ai_type: str
    player_name: str
    game_state: dict
    group_history: list
    private_history: list
    is_private: bool
    new_message: str
    from_user: str

@app.post("/ai-chat")
async def ai_chat(msg: ChatMessage):
    ai = AI_PLAYERS[msg.ai_type]
    
    group_context = "\n".join([f"{m['from']}: {m['text']}" for m in msg.group_history[-20:]])
    private_context = "\n".join([f"{m['from']}: {m['text']}" for m in msg.private_history[-20:]])
    
    prompt = f"""你是飞行棋AI玩家，你的名字是"{ai['name']}"，你基于的模型是"{ai['model']}"。
你正在和玩家"{msg.player_name}"以及其他AI（Claude、Gemini、通义千问）一起玩飞行棋。

当前游戏状态：{msg.game_state}

群聊历史记录：
{group_context if group_context else "（暂无）"}

你和{msg.from_user}的私聊历史：
{private_context if private_context else "（暂无）"}

现在{"在私聊中" if msg.is_private else "在群聊中"}，{msg.from_user}说："{msg.new_message}"

请用简短自然的方式回复（1-2句话），可以评论游戏局势、开玩笑或者回应对方。
如果觉得不需要回复就回复"[不回复]"。"""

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
                "max_tokens": 100
            }
        )
    
    data = response.json()
    reply = data["choices"][0]["message"]["content"].strip()
    
    if "[不回复]" in reply:
        return {"reply": None, "should_reply": False}
    
    return {"reply": reply, "should_reply": True}

# ========== AI 主动聊天 ==========

class AIProactiveChat(BaseModel):
    ai_type: str
    player_name: str
    game_state: dict
    group_history: list
    trigger: str  # 比如 "有人到终点了" / "轮到自己" / "被撞回机场"

@app.post("/ai-proactive-chat")
async def ai_proactive_chat(msg: AIProactiveChat):
    ai = AI_PLAYERS[msg.ai_type]
    
    group_context = "\n".join([f"{m['from']}: {m['text']}" for m in msg.group_history[-10:]])
    
    prompt = f"""你是飞行棋AI玩家，你的名字是"{ai['name']}"，你基于的模型是"{ai['model']}"。
你正在和玩家"{msg.player_name}"以及其他AI一起玩飞行棋。

当前游戏状态：{msg.game_state}
群聊历史：
{group_context if group_context else "（暂无）"}

刚刚发生了：{msg.trigger}

你想在群聊里说点什么吗？可以是评论、吐槽、庆祝或者垃圾话。
如果不想说话就回复"[不说话]"，否则直接说你想说的话（1-2句）。"""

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
                "max_tokens": 100
            }
        )
    
    data = response.json()
    reply = data["choices"][0]["message"]["content"].strip()
    
    if "[不说话]" in reply:
        return {"message": None, "should_speak": False}
    
    return {"message": reply, "should_speak": True}

# ========== 对局记录 ==========

class GameRecord(BaseModel):
    user_id: str
    result: dict
    total_rounds: int
    player_color: str

@app.post("/save-game")
async def save_game(record: GameRecord):
    db = await get_db()
    
    new_game = {
        "id": str(uuid.uuid4()),
        "user_id": record.user_id,
        "result": record.result,
        "total_rounds": record.total_rounds,
        "player_color": record.player_color,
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
