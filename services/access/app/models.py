from pydantic import BaseModel


class OrgMember(BaseModel):
    id: int
    login: str
    type: str


class Team(BaseModel):
    id: int
    slug: str
    name: str


class Collaborator(BaseModel):
    id: int
    login: str
    permission: str
