from pydantic import BaseModel


class Workflow(BaseModel):
    id: int
    name: str
    path: str
    state: str


class WorkflowRun(BaseModel):
    id: int
    name: str
    status: str
    conclusion: str | None
    created_at: str
    actor_login: str
