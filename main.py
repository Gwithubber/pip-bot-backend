from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import OAuth2PasswordBearer
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional
from jose import jwt, JWTError  # Fixed import
import asyncio
import websockets
import json
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="Pip-Bot API", version="1.0.0")

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In production, replace with your frontend domain
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["*"],
)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login", auto_error=False)

# 🔐 Security
SECRET_KEY = "pipbot_2025_mosa_mhlongo_secret_key_very_secure"
ALGORITHM = "HS256"

# 🧑 Users & Bots Storage
users_db = {}
active_bots = {}

# Pydantic models for request validation
class LoginRequest(BaseModel):
    email: str
    password: str = "pass"

class BalanceRequest(BaseModel):
    deriv_token: str

class BotRequest(BaseModel):
    strategy: str
    deriv_token: str

# Helper function to verify token
def verify_token(token: str):
    try:
        if not token:
            raise HTTPException(status_code=401, detail="Token required")
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload["sub"]
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expired")
    except JWTError as e:
        logger.error(f"JWT Error: {e}")
        raise HTTPException(status_code=401, detail="Invalid token")

# 💰 Get Balance Endpoint
@app.post("/get_balance")
async def get_balance(request: BalanceRequest):
    logger.info(f"Balance request for token: {request.deriv_token[:10]}...")
    
    try:
        # Validate Deriv token format
        if not request.deriv_token.startswith("at_"):
            return {"error": "Invalid token format. Must start with 'at_'"}
        
        uri = "wss://ws.binaryws.com/websockets/v3?app_id=96579"
        timeout = 10  # seconds
        
        async with websockets.connect(uri, timeout=timeout) as ws:
            # Send authorization
            auth_message = {"authorize": request.deriv_token}
            await ws.send(json.dumps(auth_message))
            logger.info("Sent authorization request")
            
            # Send balance request
            balance_message = {"balance": 1, "req_id": 1002}
            await ws.send(json.dumps(balance_message))
            logger.info("Sent balance request")
            
            # Wait for responses
            async for message in ws:
                try:
                    data = json.loads(message)
                    logger.info(f"Received: {data}")
                    
                    # Check for authorization response
                    if "authorize" in data:
                        if "error" in data:
                            logger.error(f"Auth error: {data['error']}")
                            return {"error": f"Authorization failed: {data['error'].get('message', 'Unknown error')}"}
                        continue
                    
                    # Check for balance response
                    if data.get("req_id") == 1002:
                        if "error" in data:
                            logger.error(f"Balance error: {data['error']}")
                            return {"error": data["error"].get("message", "Balance request failed")}
                        
                        balance_data = data.get("balance", {})
                        result = {
                            "balance": balance_data.get("balance", 0),
                            "currency": balance_data.get("currency", "USD")
                        }
                        logger.info(f"Balance retrieved: {result}")
                        return result
                        
                except json.JSONDecodeError as e:
                    logger.error(f"JSON decode error: {e}")
                    continue
                    
    except websockets.exceptions.ConnectionClosed:
        logger.error("WebSocket connection closed unexpectedly")
        return {"error": "Connection to Deriv API lost"}
    except asyncio.TimeoutError:
        logger.error("WebSocket connection timeout")
        return {"error": "Connection timeout"}
    except Exception as e:
        logger.error(f"Balance request error: {e}")
        return {"error": f"Failed to get balance: {str(e)}"}

# 🤖 Bot Trading Logic
async def run_bot(user_id: int, strategy: str, deriv_token: str):
    logger.info(f"Starting bot for user {user_id} with strategy {strategy}")
    uri = "wss://ws.binaryws.com/websockets/v3?app_id=96579"
    
    try:
        async with websockets.connect(uri) as ws:
            # Authorize
            await ws.send(json.dumps({"authorize": deriv_token}))
            logger.info(f"[User {user_id}] Authorization sent")
            
            async for message in ws:
                try:
                    data = json.loads(message)
                    
                    # Handle authorization response
                    if "authorize" in data:
                        if "error" in data:
                            logger.error(f"[User {user_id}] Auth error: {data['error']}")
                            break
                        
                        logger.info(f"[User {user_id}] Authorized successfully")
                        # Subscribe to tick data
                        await ws.send(json.dumps({"ticks": "R_50", "subscribe": 1}))
                        continue
                    
                    # Handle tick data
                    if "tick" in data:
                        tick_data = data["tick"]
                        quote = tick_data["quote"]
                        
                        try:
                            # Extract last digit
                            quote_str = str(quote)
                            if '.' in quote_str:
                                digit = int(quote_str.split('.')[-1][0])
                            else:
                                digit = int(quote_str[-1])
                        except (IndexError, ValueError):
                            digit = 0
                        
                        logger.info(f"[User {user_id}] Tick: {quote}, Last digit: {digit}")
                        
                        # Trading strategy
                        if strategy == "over_under":
                            if digit < 5:
                                logger.info(f"[User {user_id}] Executing CALL trade (digit {digit} < 5)")
                                proposal = {
                                    "proposal": 1,
                                    "amount": 0.35,
                                    "contract_type": "CALL",
                                    "symbol": "R_50",
                                    "duration": 1,
                                    "duration_unit": "m",
                                    "basis": "stake",
                                    "currency": "USD",
                                    "req_id": f"call_{user_id}"
                                }
                                await ws.send(json.dumps(proposal))
                                
                            elif digit > 5:
                                logger.info(f"[User {user_id}] Executing PUT trade (digit {digit} > 5)")
                                proposal = {
                                    "proposal": 1,
                                    "amount": 0.35,
                                    "contract_type": "PUT", 
                                    "symbol": "R_50",
                                    "duration": 1,
                                    "duration_unit": "m",
                                    "basis": "stake",
                                    "currency": "USD",
                                    "req_id": f"put_{user_id}"
                                }
                                await ws.send(json.dumps(proposal))
                            else:
                                logger.info(f"[User {user_id}] No trade (digit = 5)")
                        
                        # Add delay between trades
                        await asyncio.sleep(2)
                    
                    # Handle proposal responses
                    if "proposal" in data:
                        if "error" in data:
                            logger.error(f"[User {user_id}] Proposal error: {data['error']}")
                        else:
                            logger.info(f"[User {user_id}] Proposal successful: {data['proposal']}")
                    
                except json.JSONDecodeError:
                    continue
                except Exception as e:
                    logger.error(f"[User {user_id}] Message processing error: {e}")
                    continue
                    
    except Exception as e:
        logger.error(f"[User {user_id}] Bot error: {e}")
    finally:
        # Clean up
        if user_id in active_bots:
            del active_bots[user_id]
        logger.info(f"[User {user_id}] Bot stopped")

# ▶️ Start Bot Endpoint
@app.post("/start_bot")
async def start_bot(
    request: BotRequest,
    token: str = Depends(oauth2_scheme)
):
    try:
        email = verify_token(token)
        user_id = hash(email) % 10000
        
        # Store user info
        users_db[email] = {"id": user_id, "email": email}
        
        # Check if bot is already running
        if user_id in active_bots:
            logger.info(f"Bot already running for user {user_id}")
            return {"status": "already_running"}
        
        # Validate Deriv token
        if not request.deriv_token.startswith("at_"):
            raise HTTPException(status_code=400, detail="Invalid Deriv token format")
        
        # Start the bot
        task = asyncio.create_task(run_bot(user_id, request.strategy, request.deriv_token))
        active_bots[user_id] = task
        
        logger.info(f"Bot started for user {user_id} with strategy {request.strategy}")
        return {"status": "started", "user_id": user_id}
        
    except Exception as e:
        logger.error(f"Start bot error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ⏹️ Stop Bot Endpoint
@app.post("/stop_bot")
async def stop_bot(token: str = Depends(oauth2_scheme)):
    try:
        email = verify_token(token)
        user_id = users_db.get(email, {}).get("id")
        
        if not user_id:
            raise HTTPException(status_code=404, detail="User not found")
        
        if user_id in active_bots:
            active_bots[user_id].cancel()
            del active_bots[user_id]
            logger.info(f"Bot stopped for user {user_id}")
        
        return {"status": "stopped", "user_id": user_id}
        
    except Exception as e:
        logger.error(f"Stop bot error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# 🔐 Login Endpoint
@app.post("/login")
async def login(request: LoginRequest):
    try:
        # Simple email validation
        if "@" not in request.email:
            raise HTTPException(status_code=400, detail="Invalid email format")
        
        user_id = hash(request.email) % 10000
        users_db[request.email] = {"id": user_id, "email": request.email}
        
        # Create JWT token
        token = jwt.encode({"sub": request.email}, SECRET_KEY, algorithm=ALGORITHM)
        
        logger.info(f"User logged in: {request.email} (ID: {user_id})")
        return {"access_token": token, "token_type": "bearer"}
        
    except Exception as e:
        logger.error(f"Login error: {e}")
        raise HTTPException(status_code=500, detail="Login failed")

# 🏠 Root Endpoint
@app.get("/")
async def root():
    return {
        "message": "Pip-Bot API is running! 🤖", 
        "version": "1.0.0",
        "active_bots": len(active_bots)
    }

# 📊 Status Endpoint
@app.get("/status")
async def get_status(token: str = Depends(oauth2_scheme)):
    try:
        email = verify_token(token)
        user_id = users_db.get(email, {}).get("id")
        
        if not user_id:
            return {"status": "user_not_found"}
        
        is_running = user_id in active_bots
        return {
            "status": "running" if is_running else "stopped",
            "user_id": user_id,
            "email": email
        }
        
    except Exception as e:
        logger.error(f"Status check error: {e}")
        raise HTTPException(status_code=401, detail="Invalid token")

# 🔍 Health Check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "active_bots": len(active_bots)}

# Root path handler for Railway
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)