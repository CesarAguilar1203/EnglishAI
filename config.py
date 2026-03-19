import os


class Settings:
    database_url: str
    lm_studio_url: str
    secret_key: str
    algorithm: str
    access_token_expire_minutes: int
    refresh_token_expire_days: int
    rate_limit_requests: int
    rate_limit_seconds: int

    def __init__(self):
        from dotenv import load_dotenv

        load_dotenv()

        self.database_url = os.getenv("DATABASE_URL", "sqlite:///./english_ai.db")
        self.lm_studio_url = os.getenv("LM_STUDIO_URL", "http://localhost:1234/v1/chat/completions")
        self.secret_key = os.getenv("SECRET_KEY", "CHANGE_ME_TO_SECRET")
        self.algorithm = os.getenv("ALGORITHM", "HS256")
        self.access_token_expire_minutes = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", 60))
        self.refresh_token_expire_days = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", 7))
        self.rate_limit_requests = int(os.getenv("RATE_LIMIT_REQUESTS", 30))
        self.rate_limit_seconds = int(os.getenv("RATE_LIMIT_SECONDS", 60))


settings = Settings()
