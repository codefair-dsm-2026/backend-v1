import os


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "",
)

REDIS_URL = os.getenv(
    "REDIS_URL",
    "",
)

EMAIL_VERIFY_BASE_URL = os.getenv(
    "EMAIL_VERIFY_BASE_URL",
    "http://127.0.0.1:8000/auth/verify-email",
)

EMAIL_VERIFY_TTL_SECONDS = int(os.getenv("EMAIL_VERIFY_TTL_SECONDS", "86400"))
SESSION_TTL_SECONDS = int(os.getenv("SESSION_TTL_SECONDS", "604800"))
SESSION_COOKIE_NAME = os.getenv("SESSION_COOKIE_NAME", "session_id")
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
TESSERACT_CMD = os.getenv("TESSERACT_CMD", "C:\\Program Files\\Tesseract-OCR\\tesseract.exe")
OCR_LANGUAGE = os.getenv("OCR_LANGUAGE", "kor+eng")
PDF_FONT_PATH = os.getenv("PDF_FONT_PATH", "C:\\Users\\USER\\AppData\\Local\\Microsoft\\Windows\\Fonts\\Hancom Gothic Regular.ttf")
UPLOAD_MAX_BYTES = int(os.getenv("UPLOAD_MAX_BYTES", str(10 * 1024 * 1024)))
