import os
from dataclasses import dataclass


@dataclass
class Settings:
    database: str = os.getenv("P2A_DATABASE", "/tmp/p2a-d01/state.sqlite")
    origin: str = os.getenv("P2A_ORIGIN", "http://localhost:8101")
    secure_cookie: bool = os.getenv("P2A_SECURE_COOKIE", "1") == "1"
    temporal_address: str = os.getenv("P2A_TEMPORAL_ADDRESS", "localhost:7233")
    namespace: str = os.getenv("P2A_NAMESPACE", "default")
    queue: str = os.getenv("P2A_QUEUE", "p2a-d01")
    dispatch: bool = True
