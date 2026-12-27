import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))

BASE = os.getenv(
    "TMS_BASE_URL",
    "https://em6eedf3kv.ap-south-1.awsapprunner.com"
).rstrip("/")

DEFAULT_KEY = os.getenv("TMS_API_KEY", "")
OPS_PASSWORD = os.getenv("OPS_PASSWORD", "")

ENABLE_EVAL = os.getenv(
    "ENABLE_EVAL", "false"
).lower() in {"true", "1"}

# AI provider configuration
AI_PROVIDER = os.getenv("AI_PROVIDER", "openai").strip().lower()

if AI_PROVIDER == "gemini":
    MODEL_KEY = os.getenv("GEMINI_API_KEY", "").strip()
    MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    MODEL_ENDPOINT = (
        "https://generativelanguage.googleapis.com"
        "/v1beta/openai/chat/completions"
    )

elif AI_PROVIDER == "openai":
    MODEL_KEY = os.getenv("OPENAI_API_KEY", "").strip()
    MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    MODEL_ENDPOINT = "https://api.openai.com/v1/chat/completions"

else:
    MODEL_KEY = ""
    MODEL = ""
    MODEL_ENDPOINT = ""

REMINDER = int(os.getenv("REMINDER_MINUTES", "30")) * 60
ESCALATE = int(os.getenv("ESCALATE_AFTER_MINUTES", "60")) * 60
POLL = int(os.getenv("POLL_MINUTES", "5")) * 60

BRAND_CONFIG = os.getenv("BRAND_CONFIG_JSON", "")