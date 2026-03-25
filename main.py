from flask import Flask, render_template, request, redirect, session, jsonify
import yfinance as yf
import hashlib
import os
import json

try:
    from groq import Groq
    groq_client = Groq(api_key=os.environ.get("GROQ_API_KEY"))
except:
    groq_client = None

app = Flask(__name__)
app.secret_key = "finio_secret_key_2024"

DB_FILE = "db.json"

def load_db():
    if not os.path.exists(DB_FILE):
        return {"users": {}, "watchlists": {}}
    with open(DB_FILE, "r") as f:
        return json.load(f)

def save_db(db):
    with open(DB_FILE, "w") as f:
        json.dump(db, f)

def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()

def get_stock_data(ticker):
    try:
        stock = yf.Ticker(ticker)
        hist = stock.history(period="90d")
        if hist.empty:
            return None
        current_price = round(hist["Close"].iloc[-1], 2)
        prices = [round(p, 2) for p in hist["Close"].tolist()]
        dates = [str(d.date()) for d in hist.index]
        delta = hist["Close"].diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss
        rsi = round(100 - (100 / (1 + rs.iloc[-1])), 1)
        ema12 = hist["Close"].ewm(span=12).mean()
        ema26 = hist["Close"].ewm(span=26).mean()
        macd = round((ema12 - ema26).iloc[-1], 3)
        info = stock.info
        name = info.get("shortName", ticker)
        change = round(((prices[-1] - prices[-2]) / prices[-2]) * 100, 2) if len(prices) > 1 else 0
        return {
            "ticker": ticker.upper(),
            "name": name,
            "price": current_price,
            "change": change,
            "prices": prices,
            "dates": dates,
            "rsi": rsi,
            "macd": macd
        }
    except Exception as e:
        return None

def get_ai_signal(ticker, price, rsi, macd):
    if not groq_client:
        return {"signal": "HOLD", "confidence": "Low", "reason": "AI unavailable — add GROQ_API_KEY to Secrets."}
    try:
        prompt = f"""You are a stock analysis AI. Analyze this stock and give a signal.

Stock: {ticker}
Current Price: ${price}
RSI (14): {rsi}
MACD: {macd}

Rules:
- RSI below 30 = oversold (bullish), above 70 = overbought (bearish)
- Positive MACD = bullish momentum, negative = bearish

Respond in this exact JSON format only, no other text:
{{"signal": "BUY or HOLD or SELL", "confidence": "Low or Medium or High", "reason": "2-3 sentence plain English explanation"}}"""

        response = groq_client.chat.completions.create(
            model="llama3-70b-8192",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3
        )
        text = response.choices[0].message.content.strip()
        return json.loads(text)
    except Exception as e:
        return {"signal": "HOLD", "confidence": "Low", "reason": "Could not get AI signal at this time."}

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not email or not password:
            return render_template("signup.html", error="Please fill in all fields")
        db = load_db()
        if email in db["users"]:
            return render_template("signup.html", error="Account already exists")
        db["users"][email] = hash_password(password)
        db["watchlists"][email] = []
        save_db(db)
        session["user"] = email
        return redirect("/dashboard")
    return render_template("signup.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        db = load_db()
        if email not in db["users"] or db["users"][email] != hash_password(password):
            return render_template("login.html", error="Invalid email or password")
        session["user"] = email
        return redirect("/dashboard")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")

@app.route("/dashboard")
def dashboard():
    if "user" not in session:
        return redirect("/login")
    return render_template("dashboard.html", user=session["user"])

@app.route("/api/watchlist", methods=["GET"])
def get_watchlist():
    if "user" not in session:
        return jsonify([])
    db = load_db()
    return jsonify(db["watchlists"].get(session["user"], []))

@app.route("/api/watchlist/add", methods=["POST"])
def add_to_watchlist():
    if "user" not in session:
        return jsonify({"error": "Not logged in"})
    ticker = request.json.get("ticker", "").upper().strip()
    if not ticker:
        return jsonify({"error": "No ticker"})
    db = load_db()
    watchlist = db["watchlists"].get(session["user"], [])
    if ticker not in watchlist:
        watchlist.append(ticker)
        db["watchlists"][session["user"]] = watchlist
        save_db(db)
    return jsonify({"success": True})

@app.route("/api/watchlist/remove", methods=["POST"])
def remove_from_watchlist():
    if "user" not in session:
        return jsonify({"error": "Not logged in"})
    ticker = request.json.get("ticker", "").upper().strip()
    db = load_db()
    watchlist = db["watchlists"].get(session["user"], [])
    if ticker in watchlist:
        watchlist.remove(ticker)
        db["watchlists"][session["user"]] = watchlist
        save_db(db)
    return jsonify({"success": True})

@app.route("/api/stock/<ticker>")
def stock_data(ticker):
    if "user" not in session:
        return jsonify({"error": "Not logged in"})
    data = get_stock_data(ticker.upper())
    if not data:
        return jsonify({"error": "Invalid ticker"})
    signal = get_ai_signal(data["ticker"], data["price"], data["rsi"], data["macd"])
    data["signal"] = signal["signal"]
    data["confidence"] = signal["confidence"]
    data["reason"] = signal["reason"]
    return jsonify(data)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
