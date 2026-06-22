from pydantic import BaseModel


class RepoSummary(BaseModel):
    id: int
    name: str
    full_name: str
    private: bool
    default_branch: str
    archived: bool


class CreateRepoRequest(BaseModel):
    name: str
    description: str | None = None
    private: bool = True


class RepoDetail(RepoSummary):
    description: str | None = None
    html_url: str
