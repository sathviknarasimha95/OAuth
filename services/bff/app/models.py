from datetime import datetime

from pydantic import BaseModel


class GithubTokens(BaseModel):
    access_token: str
    refresh_token: str | None = None
    expires_at: datetime
    refresh_token_expires_at: datetime | None = None


class SessionData(BaseModel):
    user_login: str
    user_id: int
    roles: list[str]
    scopes: list[str]
    tokens: GithubTokens
    created_at: datetime
    expires_at: datetime


class Me(BaseModel):
    login: str
    roles: list[str]
    scopes: list[str]
