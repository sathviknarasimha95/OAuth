from pydantic import BaseModel


class Principal(BaseModel):
    sub: str
    roles: list[str]
    scopes: list[str]
    session_id: str
    request_id: str
