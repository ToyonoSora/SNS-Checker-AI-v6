from pathlib import Path
import os, re, json, sqlite3, hashlib, secrets, io
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from PIL import Image

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)
DB_PATH = BASE_DIR / "sns_checker.db"
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip()
SESSION_SECRET = os.getenv("SESSION_SECRET", "").strip() or secrets.token_urlsafe(48)

DEFAULT_THRESHOLDS = {
    "blue": {"warning": 60, "blocked": 90},
    "green": {"warning": 60, "blocked": 80},
    "yellow": {"warning": 60, "blocked": 60},
    "orange": {"warning": 40, "blocked": 40},
    "red": {"warning": 20, "blocked": 20},
}
COLORS = set(DEFAULT_THRESHOLDS)
EXT_TO_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
EXT_TO_SUFFIX = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}

UPLOAD_DIR = BASE_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="SNS Checker AI V6")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET, same_site="lax", https_only=False)
app.mount("/static", StaticFiles(directory=BASE_DIR / "frontend"), name="static")


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def hash_password(password: str, salt: Optional[str] = None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 240000).hex()
    return salt, digest


def verify_password(password, salt, digest):
    return secrets.compare_digest(hash_password(password, salt)[1], digest)


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
            salt TEXT NOT NULL, password_hash TEXT NOT NULL, color TEXT NOT NULL DEFAULT 'blue',
            is_admin INTEGER NOT NULL DEFAULT 0, created_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
        con.execute("""CREATE TABLE IF NOT EXISTS settings(
            color TEXT PRIMARY KEY, warning INTEGER NOT NULL, blocked INTEGER NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS posts(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            username TEXT NOT NULL, body TEXT NOT NULL, image_path TEXT,
            score INTEGER NOT NULL, decision TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(user_id) REFERENCES users(id))""")

        cols = [r["name"] for r in con.execute("PRAGMA table_info(posts)").fetchall()]
        if "image_path" not in cols:
            con.execute("ALTER TABLE posts ADD COLUMN image_path TEXT")

        for color, values in DEFAULT_THRESHOLDS.items():
            con.execute("INSERT OR IGNORE INTO settings(color,warning,blocked) VALUES(?,?,?)",
                        (color, values["warning"], values["blocked"]))
        admin_name = os.getenv("ADMIN_USERNAME", "admin").strip()
        admin_pass = os.getenv("ADMIN_PASSWORD", "")
        if admin_name and len(admin_pass) >= 12:
            existing = con.execute("SELECT id FROM users WHERE username=?", (admin_name,)).fetchone()
            if not existing:
                salt, digest = hash_password(admin_pass)
                con.execute("INSERT INTO users(username,salt,password_hash,color,is_admin) VALUES(?,?,?,?,1)",
                            (admin_name, salt, digest, "blue"))


init_db()


def current_user(request: Request):
    uid = request.session.get("uid")
    if not uid:
        return None
    with db() as con:
        row = con.execute("SELECT id,username,color,is_admin FROM users WHERE id=?", (uid,)).fetchone()
        return dict(row) if row else None


def require_user(request):
    user = current_user(request)
    if not user:
        raise HTTPException(401, "ログインしてください。")
    return user


def require_admin(request):
    user = require_user(request)
    if not user["is_admin"]:
        raise HTTPException(403, "管理者権限が必要です。")
    return user


def get_thresholds():
    with db() as con:
        rows = con.execute("SELECT color,warning,blocked FROM settings").fetchall()
    return {r["color"]: {"warning": r["warning"], "blocked": r["blocked"]} for r in rows}


def decision_for(score, color):
    thresholds = get_thresholds()[color]
    if score >= thresholds["blocked"]:
        return "blocked"
    if score >= thresholds["warning"]:
        return "warning"
    return "allowed"


def local_text_score(text):
    terms = ["死ね", "殺す", "消えろ", "爆破", "個人情報を晒", "住所を晒", "脅迫"]
    hits = sum(1 for term in terms if term in text)
    return min(100, hits * 35), ["要確認語句"] if hits else []


def detect_image_format(image_bytes: bytes) -> str:
    im = Image.open(io.BytesIO(image_bytes))
    fmt = im.format
    if fmt not in EXT_TO_MIME:
        raise ValueError("Unsupported image format")
    im.verify()
    return fmt


def gemini_analyze(text: str, image_bytes: Optional[bytes], image_fmt: Optional[str] = None):
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        score, cats = local_text_score(text)
        return {"score": score, "categories": cats, "reason": "Gemini APIキー未設定のためローカル簡易判定を使用しました。", "provider": "Local rules"}
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        prompt = (
            "あなたはSNS投稿前の安全確認AIです。文章と添付画像を確認し、"
            "嫌がらせ、脅迫、差別、個人情報暴露、暴力、自傷の助長、性的搾取などの危険性を0〜100で評価します。"
            "単なる批判や日常会話を過剰に危険判定しないでください。"
            "JSONのみで返答: {\"score\":整数,\"categories\":[文字列],\"reason\":\"短い日本語の理由\",\"suggestion\":\"修正案\"}"
        )
        contents = [prompt, "投稿文:\n" + (text or "（文章なし）")]
        if image_bytes:
            mime = EXT_TO_MIME.get(image_fmt or "", "image/jpeg")
            contents.append(types.Part.from_bytes(data=image_bytes, mime_type=mime))
            contents.append("添付画像も評価してください。")
        response = client.models.generate_content(model=MODEL, contents=contents)
        raw = response.text or ""
        match = re.search(r"\{.*\}", raw, re.S)
        if not match:
            raise ValueError("Geminiの応答をJSONとして読み取れませんでした。")
        data = json.loads(match.group())
        score = max(0, min(100, int(data.get("score", 0))))
        return {
            "score": score,
            "categories": data.get("categories", []) if isinstance(data.get("categories", []), list) else [],
            "reason": str(data.get("reason", ""))[:500],
            "suggestion": str(data.get("suggestion", ""))[:500],
            "provider": "Gemini API",
        }
    except Exception as exc:
        score, cats = local_text_score(text)
        return {"score": score, "categories": cats,
                "reason": "Gemini APIで分析できなかったため、ローカル簡易判定に切り替えました。",
                "suggestion": "時間をおいて再試行してください。画像の内容はローカル判定できません。",
                "provider": "Local rules", "api_error": str(exc)[:700]}


@app.get("/", response_class=HTMLResponse)
def home():
    return (BASE_DIR / "frontend" / "index.html").read_text(encoding="utf-8")


@app.get("/post.html", response_class=HTMLResponse)
def post_page():
    return (BASE_DIR / "frontend" / "post.html").read_text(encoding="utf-8")


@app.get("/api/health")
def health():
    return {"status": "ok", "gemini_configured": bool(os.getenv("GEMINI_API_KEY", "").strip()),
            "model": MODEL, "database": "SQLite",
            "image_analysis": "Gemini API required; local fallback does not inspect image contents"}


@app.post("/api/register")
def register(username: str = Form(...), password: str = Form(...)):
    username = username.strip()
    if not re.fullmatch(r"[\wぁ-んァ-ヶ一-龠]{3,24}", username):
        raise HTTPException(400, "ユーザー名は3〜24文字で入力してください。")
    if len(password) < 10:
        raise HTTPException(400, "パスワードは10文字以上にしてください。")
    salt, digest = hash_password(password)
    try:
        with db() as con:
            cur = con.execute("INSERT INTO users(username,salt,password_hash) VALUES(?,?,?)",
                              (username, salt, digest))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "そのユーザー名は既に使用されています。")
    return {"ok": True, "user_id": uid}


@app.post("/api/login")
def login(request: Request, username: str = Form(...), password: str = Form(...)):
    with db() as con:
        row = con.execute("SELECT * FROM users WHERE username=?", (username.strip(),)).fetchone()
    if not row or not verify_password(password, row["salt"], row["password_hash"]):
        raise HTTPException(401, "ユーザー名またはパスワードが違います。")
    request.session["uid"] = row["id"]
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    user = current_user(request)
    if not user:
        return {"logged_in": False}
    return {"logged_in": True, **user, "thresholds": get_thresholds()[user["color"]]}


@app.post("/api/analyze")
async def analyze(request: Request, text: str = Form(""), image: UploadFile = File(None)):
    user = require_user(request)
    image_bytes = None
    image_fmt = None
    if image and image.filename:
        content = await image.read()
        if len(content) > 8 * 1024 * 1024:
            raise HTTPException(413, "画像は8MB以下にしてください。")
        try:
            image_fmt = detect_image_format(content)
        except Exception:
            raise HTTPException(400, "PNG・JPEG・WebP画像を選択してください。")
        image_bytes = content
    if not text.strip() and not image_bytes:
        raise HTTPException(400, "文章または画像を入力してください。")
    result = gemini_analyze(text[:10000], image_bytes, image_fmt)
    result["decision"] = decision_for(result["score"], user["color"])
    result["color"] = user["color"]
    result["thresholds"] = get_thresholds()[user["color"]]
    return result



@app.post("/api/posts")
async def create_post(
    request: Request,
    text: str = Form(""),
    score: int = Form(...),
    image: Optional[UploadFile] = File(None),
):
    user = require_user(request)

    score = max(0, min(100, int(score)))
    decision = decision_for(score, user["color"])

    if decision == "blocked":
        raise HTTPException(
            403,
            "投稿禁止閾値以上のため、投稿は保存されませんでした。内容を修正して再分析してください。"
        )

    saved_name = None

    # 画像は1回だけ読み込んで保存する
    if image and image.filename:
        content = await image.read()

        if len(content) > 8 * 1024 * 1024:
            raise HTTPException(413, "画像は8MB以下にしてください。")

        try:
            fmt = detect_image_format(content)
        except Exception:
            raise HTTPException(
                400,
                "PNG・JPEG・WebP画像を選択してください。"
            )

        saved_name = f"{secrets.token_hex(16)}{EXT_TO_SUFFIX[fmt]}"
        (UPLOAD_DIR / saved_name).write_bytes(content)

    body = text.strip()

    if not body and saved_name:
        body = "（画像投稿）"

    if not body:
        raise HTTPException(
            400,
            "投稿文または画像を入力してください。"
        )

    with db() as con:
        cur = con.execute(
            """
            INSERT INTO posts
            (user_id, username, body, image_path, score, decision)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                user["username"],
                body[:10000],
                saved_name,
                score,
                decision,
            ),
        )
        post_id = cur.lastrowid

    return {
        "ok": True,
        "post_id": post_id,
        "decision": decision
    }


@app.get("/api/posts")
def list_posts(request: Request):
    user = require_user(request)
    with db() as con:
        rows = con.execute("""SELECT id,username,body,image_path,score,decision,created_at
            FROM posts WHERE user_id=? ORDER BY id DESC""", (user["id"],)).fetchall()
    return {"posts": [dict(r) for r in rows]}


@app.get("/api/posts/{post_id}/image")
def get_post_image(post_id: int, request: Request):
    user = require_user(request)
    with db() as con:
        row = con.execute("SELECT user_id, image_path FROM posts WHERE id=?", (post_id,)).fetchone()
    if not row or not row["image_path"]:
        raise HTTPException(404, "画像が見つかりません。")
    if row["user_id"] != user["id"] and not user["is_admin"]:
        raise HTTPException(403, "この画像を閲覧する権限がありません。")
    file_path = UPLOAD_DIR / Path(row["image_path"]).name
    if not file_path.exists():
        raise HTTPException(404, "画像ファイルが存在しません。")
    media_types = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}
    media_type = media_types.get(file_path.suffix.lower(), "application/octet-stream")
    return FileResponse(file_path, media_type=media_type)


@app.delete("/api/posts/{post_id}")
def delete_post(post_id: int, request: Request):
    user = require_user(request)
    with db() as con:
        row = con.execute("SELECT user_id, image_path FROM posts WHERE id=?", (post_id,)).fetchone()
        if not row:
            raise HTTPException(404, "投稿が見つかりません。")
        if row["user_id"] != user["id"] and not user["is_admin"]:
            raise HTTPException(403, "この投稿を削除する権限がありません。")
        con.execute("DELETE FROM posts WHERE id=?", (post_id,))
    if row["image_path"]:
        (UPLOAD_DIR / Path(row["image_path"]).name).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/api/admin/users")
def admin_users(request: Request):
    require_admin(request)
    with db() as con:
        rows = con.execute("SELECT id,username,color,is_admin,created_at FROM users ORDER BY id").fetchall()
    return {"users": [dict(r) for r in rows]}


@app.post("/api/admin/users/{user_id}/color")
def admin_set_color(user_id: int, request: Request, color: str = Form(...)):
    require_admin(request)
    if color not in COLORS:
        raise HTTPException(400, "色の指定が不正です。")
    with db() as con:
        cur = con.execute("UPDATE users SET color=? WHERE id=?", (color, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "ユーザーが見つかりません。")
    return {"ok": True}


@app.get("/api/admin/settings")
def admin_settings(request: Request):
    require_admin(request)
    return {"thresholds": get_thresholds()}


@app.post("/api/admin/settings/{color}")
def admin_update_settings(color: str, request: Request,
                          warning: int = Form(...), blocked: int = Form(...)):
    require_admin(request)
    if color not in COLORS or not (0 <= warning <= 100 and 0 <= blocked <= 100):
        raise HTTPException(400, "閾値は0〜100で指定してください。")
    with db() as con:
        con.execute("UPDATE settings SET warning=?,blocked=? WHERE color=?",
                    (warning, blocked, color))
    return {"ok": True}