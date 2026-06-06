import os
from dotenv import load_dotenv

# Load key pairs out of the secure .env storage layer
load_dotenv()

API_KEY = os.getenv("ALPACA_API_KEY")
SECRET_KEY = os.getenv("ALPACA_SECRET_KEY")

if not API_KEY or not SECRET_KEY:
    raise ValueError("[CRITICAL] Missing Alpaca API Credentials! Verify your local .env configuration.")

# Optional Portfolio Mode feature switch (False = absolute autopilot)
APPROVAL_REQUIRED = False