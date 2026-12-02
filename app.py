import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.middleware.sessions import SessionMiddleware
from google_auth_oauthlib.flow import Flow
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

APP_BASE_URL = os.getenv("APP_BASE_URL", "").rstrip("/")
CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID")
CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET")
SESSION_SECRET = os.getenv("SESSION_SECRET")
TOKEN_DB_PATH = os.getenv("TOKEN_DB_PATH", "tokens.sqlite3")
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
REDIRECT_URI = f"{APP_BASE_URL}/oauth2callback" if APP_BASE_URL else ""

app = FastAPI(title="DTube Auto Shorts")
app.add_middleware(SessionMiddleware, secret_key=SESSION_SECRET or "local-dev-only-change-me", https_only=bool(APP_BASE_URL))


def db():
    Path(TOKEN_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(TOKEN_DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS oauth_tokens (id INTEGER PRIMARY KEY CHECK(id=1), token TEXT NOT NULL)")
    return conn


def oauth_ready():
    return bool(CLIENT_ID and CLIENT_SECRET and APP_BASE_URL and SESSION_SECRET)


def make_flow(state: Optional[str] = None):
    if not oauth_ready():
        raise HTTPException(503, "OAuth is not configured. Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, APP_BASE_URL and SESSION_SECRET in Render.")
    config = {
        "web": {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [REDIRECT_URI],
        }
    }
    return Flow.from_client_config(config, scopes=SCOPES, state=state, redirect_uri=REDIRECT_URI)


def get_credentials():
    conn = db()
    row = conn.execute("SELECT token FROM oauth_tokens WHERE id=1").fetchone()
    conn.close()
    if not row:
        return None
    import json
    info = json.loads(row[0])
    return Credentials.from_authorized_user_info(info, SCOPES)


@app.get("/", response_class=HTMLResponse)
def home():
    configured = oauth_ready()
    creds = get_credentials() if configured else None
    connected = bool(creds and creds.valid)
    return f"""
    <html><head><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>DTube Auto Shorts</title></head>
    <body style="font-family:Arial;max-width:680px;margin:40px auto;padding:0 18px;background:#101114;color:#f5f5f5">
    <h1>DTube Auto Shorts</h1>
    <p>Private YouTube upload backend for authorized footage.</p>
    <p>OAuth configured: <b>{'Yes' if configured else 'No'}</b></p>
    <p>YouTube connected: <b>{'Yes' if connected else 'No'}</b></p>
    <p><a style="color:#8ab4ff" href="/auth">Connect YouTube</a></p>
    <p><a style="color:#8ab4ff" href="/upload">Open upload form</a></p>
    <small>Do not upload footage unless you own it or have permission to reuse it.</small>
    </body></html>
    """


@app.get("/auth")
def auth(request: Request):
    flow = make_flow()
    authorization_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    request.session["oauth_state"] = state
    return RedirectResponse(authorization_url)


@app.get("/oauth2callback")
def oauth_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error:
        raise HTTPException(400, f"Google authorization failed: {error}")
    expected = request.session.get("oauth_state")
    if not expected or state != expected:
        raise HTTPException(400, "OAuth state mismatch. Start again at /auth.")
    flow = make_flow(state=state)
    flow.fetch_token(code=code)
    creds = flow.credentials
    conn = db()
    import json
    conn.execute(
        "INSERT INTO oauth_tokens(id, token) VALUES(1, ?) ON CONFLICT(id) DO UPDATE SET token=excluded.token",
        (creds.to_json(),),
    )
    conn.commit()
    conn.close()
    request.session.clear()
    return RedirectResponse("/")


@app.get("/upload", response_class=HTMLResponse)
def upload_form():
    return """
    <html><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
    <body style="font-family:Arial;max-width:680px;margin:30px auto;padding:0 16px">
    <h2>Upload an authorized Short</h2>
    <form action="/upload" method="post" enctype="multipart/form-data">
      <p>Video file: <input type="file" name="video" accept="video/*" required></p>
      <p>Title: <input name="title" maxlength="100" required></p>
      <p>Description: <textarea name="description" maxlength="5000"></textarea></p>
      <p>Tags (comma-separated): <input name="tags"></p>
      <p>Visibility: <select name="privacy"><option value="private">Private</option><option value="unlisted">Unlisted</option><option value="public">Public</option></select></p>
      <button type="submit">Upload to YouTube</button>
    </form>
    <p>New uploads default to private. Review them in YouTube Studio before making public.</p>
    </body></html>
    """


@app.post("/upload", response_class=HTMLResponse)
async def upload_video(
    video: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
    privacy: str = Form("private"),
):
    creds = get_credentials()
    if not creds or not creds.valid:
        raise HTTPException(401, "YouTube is not connected. Visit /auth first.")
    if privacy not in {"private", "unlisted", "public"}:
        raise HTTPException(400, "Invalid privacy setting.")
    suffix = Path(video.filename or "upload.mp4").suffix or ".mp4"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            temp_path = tmp.name
            while chunk := await video.read(1024 * 1024):
                tmp.write(chunk)
        youtube = build("youtube", "v3", credentials=creds)
        body = {
            "snippet": {
                "title": title[:100],
                "description": description[:5000],
                "tags": [t.strip() for t in tags.split(",") if t.strip()][:500],
                "categoryId": "20",
            },
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        }
        request = youtube.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(temp_path, chunksize=8 * 1024 * 1024, resumable=True),
        )
        response = None
        while response is None:
            _, response = request.next_chunk()
        return HTMLResponse(
            f"<h2>Upload complete</h2><p>Video ID: {response.get('id','')}</p>"
            f"<p><a href='https://studio.youtube.com/video/{response.get('id','')}/edit'>Open in YouTube Studio</a></p>"
        )
    except Exception as exc:
        raise HTTPException(500, f"Upload failed: {str(exc)[:500]}")
    finally:
        if temp_path and os.path.exists(temp_path):
            os.remove(temp_path)
