import json
from pathlib import Path

from app.services.ingestion import IngestionService, IngestResult


class Seeder:
    """Loads the provided export files through the normal ingest path, so
    seeding on every restart is safe (idempotent)."""

    def __init__(self, ingestion: IngestionService) -> None:
        self.ingestion = ingestion

    def seed(self, tenant: str, folder: str) -> list[IngestResult]:
        root = Path(folder)
        member_files = sorted(root.glob("members_page_*.json")) + \
            sorted(root.glob("v2/members_v2*.json"))
        results = [self._load(tenant, "members", p) for p in member_files]
        claims = root / "recent_claims.json"
        if claims.exists():
            results.append(self._load(tenant, "claims", claims))
        return results

    def _load(self, tenant: str, kind: str, path: Path) -> IngestResult:
        with path.open(encoding="utf-8") as f:
            return self.ingestion.ingest(tenant, kind, json.load(f))
