import secrets

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import APIKeyHeader, HTTPBasic, HTTPBasicCredentials

from app.container import Container


def get_container(request: Request) -> Container:
    return request.app.state.container


# Declared as a security scheme so /docs shows an Authorize button.
_api_key = APIKeyHeader(name="x-api-key", auto_error=False)


def require_tenant(request: Request, key: str | None = Security(_api_key),
                   c: Container = Depends(get_container)) -> str:
    """The tenant comes only from the API key, never from the URL or body."""
    auth = request.headers.get("authorization", "")
    if not key and auth.lower().startswith("bearer "):
        key = auth[7:].strip()
    if key:
        for known, tenant in c.settings.api_keys.items():
            if secrets.compare_digest(known, key):
                return tenant
    raise HTTPException(401, "missing or invalid API key")


_basic = HTTPBasic()


def require_admin(creds: HTTPBasicCredentials = Depends(_basic),
                  c: Container = Depends(get_container)) -> None:
    s = c.settings
    if not (secrets.compare_digest(creds.username, s.admin_user)
            and secrets.compare_digest(creds.password, s.admin_password)):
        raise HTTPException(401, "bad admin credentials", headers={"WWW-Authenticate": "Basic"})
