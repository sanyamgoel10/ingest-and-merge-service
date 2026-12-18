from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import Connection, Engine

from app.persistence.tables import metadata, tenant_state


def normalize_url(url: str) -> str:
    """Render supplies postgres:// or postgresql://; force the psycopg3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


class Database:
    def __init__(self, url: str) -> None:
        self.engine: Engine = create_engine(normalize_url(url), pool_pre_ping=True)

    @property
    def is_postgres(self) -> bool:
        return self.engine.dialect.name == "postgresql"

    def create_schema(self) -> None:
        metadata.create_all(self.engine)

    def ping(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def tenants(self) -> list[str]:
        """Cross-tenant listing, used only by the admin status view."""
        with self.engine.connect() as conn:
            return sorted(r.tenant for r in conn.execute(select(tenant_state.c.tenant)))

    def lock_tenant(self, conn: Connection, tenant: str) -> None:
        """Serialize writers for one tenant across processes (Postgres only)."""
        if self.is_postgres:
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:t))"), {"t": tenant})
