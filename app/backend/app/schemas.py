import uuid
from datetime import datetime

from pydantic import BaseModel, Field


# --- Auth ---


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: uuid.UUID
    name: str
    username: str
    role: str
    created_at: datetime

    model_config = {"from_attributes": True}


# --- Admin: Candidates ---


class CandidateCreate(BaseModel):
    name: str = Field(max_length=120)
    password: str


class CandidateListItem(BaseModel):
    id: uuid.UUID
    name: str
    username: str
    created_at: datetime
    session_id: uuid.UUID | None = None
    session_status: str | None = None
    session_phase: int | None = None
    completed_sets: int = 0
    generation_status: str = "idle"
    generation_error: str | None = None
    generation_kind: str | None = None
    generation_posting_id: uuid.UUID | None = None
    generation_session_id: uuid.UUID | None = None

    model_config = {"from_attributes": True}


# --- Chat ---


class MessageSend(BaseModel):
    content: str = Field(max_length=8000)
    session_id: uuid.UUID | None = None
    client_message_id: uuid.UUID | None = None


class NewSessionRequest(BaseModel):
    replaces_session_id: uuid.UUID | None = None


class MessageResponse(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    phase: int
    status: str = "ok"
    client_message_id: uuid.UUID | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class JobDescriptionUpdate(BaseModel):
    job_description: str = Field(max_length=20000)
    session_id: uuid.UUID | None = None  # the interview the client is editing


class SessionResponse(BaseModel):
    id: uuid.UUID
    phase: int
    experience_level: str | None
    profile_slug: str | None
    job_description: str | None
    resume_text: str | None
    status: str
    version: int = 0
    turn_state: str = "idle"
    created_at: datetime

    model_config = {"from_attributes": True}


class ChatStatusResponse(BaseModel):
    phase: int
    experience_level: str | None
    profile_slug: str | None
    job_description: str | None
    resume_text: str | None
    status: str


# --- Deliverables ---


class DeliverableResponse(BaseModel):
    id: uuid.UUID
    type: str
    filename: str
    created_at: datetime

    model_config = {"from_attributes": True}


class DeliverableWithContext(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    type: str
    filename: str
    created_at: datetime
    candidate_name: str
    target_role: str


# --- Targeting ---


class TargetRequest(BaseModel):
    session_id: uuid.UUID
    company: str = Field(max_length=200)
    role: str = Field(max_length=200)
    posting_text: str = Field(max_length=20000)
    include_cover_letter: bool = False


# --- Profiles ---


class ProfileItem(BaseModel):
    slug: str
    name: str
    industry: str = ""
    target_roles: str = ""


class ProfileGenerateRequest(BaseModel):
    role_name: str
    industry: str = ""
    must_have_tools: str = ""


class ProfileSelect(BaseModel):
    profile_slug: str
    session_id: uuid.UUID | None = None
