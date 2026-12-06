from pydantic import BaseModel, Field


class FeedbackRequest(BaseModel):
    rating: int = Field(description="1 or -1")
    comment: str | None = Field(default=None, max_length=500)
