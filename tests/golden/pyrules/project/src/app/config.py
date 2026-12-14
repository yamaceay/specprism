import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    url: str
    retries: int = 3
    hosts: list[str] = field(default_factory=list)

    def endpoint(self, path: str) -> str:
        return self.url + path


DEBUG = os.getenv("DEBUG", "0")
TOKEN = os.environ.get("API_TOKEN")
OTHER = os.getenv(DEBUG)
