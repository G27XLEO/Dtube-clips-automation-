# DTube Auto Shorts

A private backend starter for authorized YouTube Shorts publishing to the channel connected through Google OAuth.

## Current capabilities
- Google OAuth web flow with the minimum `youtube.upload` scope.
- Stores OAuth tokens in a local SQLite database (use a persistent disk in production).
- Uploads a user-supplied video file to the authorized YouTube channel.
- Accepts title, description, tags, and privacy status.

## Not yet included
Automatic discovery of viral moments, video editing, transcription/caption burn-in, AI copy generation, and recurring scheduling are not implemented in this starter. Add those only for footage you own or are licensed to reuse. This app does not download or extract clips from third-party YouTube videos.

## Render deployment
Create a Render Web Service from this repository:
- Runtime: Python
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- Region: Singapore (or closest available)

Set environment variables in Render:
- `GOOGLE_CLIENT_ID`: OAuth client ID from Google Cloud
- `GOOGLE_CLIENT_SECRET`: OAuth client secret from Google Cloud
- `APP_BASE_URL`: the deployed Render URL, e.g. `https://your-service.onrender.com`
- `SESSION_SECRET`: a long random secret
- `TOKEN_DB_PATH`: `/var/data/tokens.sqlite3` when using a persistent disk

Attach a persistent disk mounted at `/var/data` before using OAuth in production. Without it, tokens may be lost on redeploy.

## Google Cloud configuration
1. Enable YouTube Data API v3 in the same project as the OAuth client.
2. Configure the OAuth consent screen and add your Google account as a test user while the app is in Testing.
3. Add this exact Authorized redirect URI to the Web OAuth client:
   `https://YOUR-RENDER-SERVICE.onrender.com/oauth2callback`
4. Add the scope `https://www.googleapis.com/auth/youtube.upload` to the consent configuration.

The OAuth client secret must be stored only as a Render environment variable. Never commit the downloaded OAuth JSON or secrets to GitHub.

## Use
Open `/` for status, then `/auth` to connect YouTube. After authorization, use the protected upload form at `/upload`. The upload endpoint requires a valid OAuth session.
