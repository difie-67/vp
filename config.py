import os
import re
from dataclasses import dataclass
from dotenv import load_dotenv

@dataclass(frozen=True)
class Config:
    token: str
    database_url: str
    public_url: str
    webhook_secret: str
    post_mode: str
    port: int

    @classmethod
    def load(cls):
        load_dotenv()
        def required(name):
            value = os.getenv(name, '').strip()
            if not value:
                raise RuntimeError(f'Missing {name}')
            return value
        url = required('PUBLIC_URL').rstrip('/')
        secret = required('WEBHOOK_SECRET')
        mode = os.getenv('POST_MODE', 'forward')
        if not url.startswith('https://') or not re.fullmatch(r'[A-Za-z0-9_-]{16,256}', secret):
            raise RuntimeError('PUBLIC_URL must be HTTPS; WEBHOOK_SECRET must be 16–256 safe characters')
        if mode not in ('forward', 'copy'):
            raise RuntimeError('POST_MODE must be forward or copy')
        return cls(required('BOT_TOKEN'), required('DATABASE_URL'), url, secret, mode, int(os.getenv('PORT','10000')))
