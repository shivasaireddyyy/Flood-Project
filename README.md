# FloodShield

## Run locally
Mac:      python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt && python3 -m uvicorn server:app --reload
Windows:  python -m venv venv && venv\Scripts\activate && pip install -r requirements.txt && python -m uvicorn server:app --reload
Open http://127.0.0.1:8000 (use 127.0.0.1, not localhost)

## Deploy + APK
1. Push this folder to a new GitHub repo (branch main).
2. Render: New > Blueprint > pick the repo. Copy the https://....onrender.com URL.
3. Put that URL in static/config.js, commit and push.
4. GitHub > Actions > Build APK > download the floodshield-apk artifact.
