"""Application settings. Read once from the environment at the composition root;
nothing else in the codebase reads os.environ."""
import os
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

DEFAULT_SEED_DIR = str(Path(__file__).resolve().parents[2] / "data")
DEV_API_KEYS = "dev-sunfield-key:sunfield,dev-other-key:other-plan"


def parse_api_keys(raw: str) -> dict[str, str]:
    """"key1:tenant1,key2:tenant2" -> {key: tenant}."""
    out = {}
    for pair in raw.split(","):
        if ":" in pair:
            key, tenant = pair.split(":", 1)
            if key.strip() and tenant.strip():
                out[key.strip()] = tenant.strip()
    return out


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./local.db"
    api_keys: dict[str, str] = field(default_factory=lambda: parse_api_keys(DEV_API_KEYS))
    admin_user: str = "admin"
    admin_password: str = "dev-admin"
    as_of: date = date(2026, 12, 15)
    seed_on_startup: bool = False
    seed_tenant: str = "sunfield"
    seed_dir: str = DEFAULT_SEED_DIR
    member_v2_enabled: bool = True  # rollback switch for the Corvana v2 feed

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        return cls(
            database_url=env.get("DATABASE_URL", cls.database_url),
            api_keys=parse_api_keys(env.get("API_KEYS", DEV_API_KEYS)),
            admin_user=env.get("ADMIN_USER", cls.admin_user),
            admin_password=env.get("ADMIN_PASSWORD", cls.admin_password),
            as_of=date.fromisoformat(env.get("AS_OF_DATE", cls.as_of.isoformat())),
            seed_on_startup=env.get("SEED_ON_STARTUP", "true").lower() == "true",
            seed_tenant=env.get("SEED_TENANT", cls.seed_tenant),
            seed_dir=env.get("SEED_DIR", DEFAULT_SEED_DIR),
            member_v2_enabled=env.get("MEMBER_V2_ENABLED", "true").lower() == "true",
        )
