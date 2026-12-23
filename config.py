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
    admin_ids: frozenset = frozenset()
    openrouter_key: str = ''
    ai_model: str = 'auto'
    keep_awake: bool = True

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
        try:
            admins = frozenset(int(x) for x in re.split(r'[,\s]+', os.getenv('ADMIN_IDS', '').strip()) if x)
        except ValueError:
            raise RuntimeError('ADMIN_IDS must be a comma-separated list of Telegram user ids')
        return cls(required('BOT_TOKEN'), required('DATABASE_URL'), url, secret, mode, int(os.getenv('PORT','10000')), admins,
                   os.getenv('OPENROUTER_API_KEY','').strip(), os.getenv('AI_MODEL','').strip() or 'auto',
                   os.getenv('KEEP_AWAKE','1').strip().lower() not in ('0','off','false','no'))
