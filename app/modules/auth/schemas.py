from beanie import PydanticObjectId
from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    # Generous limit for existing passwords; the policy applies when one is created.
    password: str = Field(max_length=1024)


class CurrentUser(BaseModel):
    """The authenticated person, as every private endpoint receives it."""

    session_id: PydanticObjectId
    user_id: PydanticObjectId
    company_id: PydanticObjectId


class UserOut(BaseModel):
    id: str
    name: str
    email: str


class CompanyOut(BaseModel):
    id: str
    name: str
    timezone: str


class SessionOut(BaseModel):
    user: UserOut
    company: CompanyOut
