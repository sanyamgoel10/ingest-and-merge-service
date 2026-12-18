from pydantic import BaseModel, Field, model_validator

from app.domain.models import ReviewDecision


class LookupRequest(BaseModel):
    member_id: str | None = None
    golden_id: str | None = None

    @model_validator(mode="after")
    def one_identifier(self):
        if not (self.member_id or self.golden_id):
            raise ValueError("provide member_id or golden_id")
        return self


class ResolveRequest(BaseModel):
    decision: ReviewDecision


class SearchRequest(BaseModel):
    care_manager: str | None = None
    open_gap: str | None = None
    name: str | None = None
    needs_contact_info: bool | None = None
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)
