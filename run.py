"""Start ExamGuard:  python run.py   (http://127.0.0.1:5000)"""
import os
from backend.app import create_app

app = create_app()

if __name__ == "__main__":
    # threaded=True: several students stream concurrently. Keep a single process (monitor state is in memory).
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), threaded=True, debug=False)
