from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class _BaseStoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_urls: list[str] = Field(
        ..., min_length=1, description="Exact source URLs from the input cluster supporting this item.",
    )
    evidence_span: str = Field(
        ..., min_length=15, description="Short verbatim quote (>=15 chars) from the source text backing key facts.",
    )
    confidence: float = Field(..., ge=0.0, le=1.0, description="Model confidence in extraction accuracy from 0.0 to 1.0.")
    needs_review: bool = Field(default=False, description="True if facts are ambiguous or need human verification.")
    review_reasons: list[str] = Field(default_factory=list, description="Reasons why this item was flagged for review.")

    @field_validator("evidence_span", mode="before")
    @classmethod
    def _strip_evidence_span(cls, value: object) -> object:
        # Strip surrounding whitespace before Pydantic enforces min_length=15.
        return value.strip() if isinstance(value, str) else value

    @field_validator("source_urls")
    @classmethod
    def _check_allowed_urls(cls, urls: list[str], info: ValidationInfo) -> list[str]:
        allowed = (info.context or {}).get("allowed_urls")
        if allowed is not None:
            allowed_set = set(allowed)
            for url in urls:
                if url not in allowed_set:
                    raise ValueError(f"URL not in allowed_urls: {url}")
        return urls


class FundraisingItem(_BaseStoryItem):
    section: Literal["fundraising"] = Field(..., description="Section identifier: always 'fundraising'.")
    company: str = Field(..., description="Name of the company raising funds.")
    round: str | None = Field(default=None, description="Funding stage such as Seed or Series A, if stated.")
    amount: str | None = Field(default=None, description="Exact funding amount as stated in sources, if given.")
    investors: list[str] = Field(default_factory=list, description="Named investors participating in the round.")
    summary: str = Field(..., description="Concise factual summary of the fundraising announcement.")

    @field_validator("investors", mode="before")
    @classmethod
    def _null_investors_to_empty(cls, value: object) -> object:
        return [] if value is None else value


class TalentMoveItem(_BaseStoryItem):
    section: Literal["talent_move"] = Field(..., description="Section identifier: always 'talent_move'.")
    person: str = Field(..., description="Full name of the executive or key hire.")
    previous_role: str | None = Field(default=None, description="Prior title and company, if stated.")
    new_role: str = Field(..., description="New title and company.")
    summary: str = Field(..., description="Concise factual summary of the leadership or talent move.")


class HiringItem(_BaseStoryItem):
    section: Literal["hiring"] = Field(..., description="Section identifier: always 'hiring'.")
    company: str = Field(..., description="Name of the hiring company.")
    stage: str | None = Field(default=None, description="Company funding or growth stage, if mentioned.")
    notable_roles: list[str] = Field(default_factory=list, description="Key open engineering, research, or product roles.")
    apply_or_source_url: str | None = Field(default=None, description="Application or announcement URL.")

    @field_validator("notable_roles", mode="before")
    @classmethod
    def _null_roles_to_empty(cls, value: object) -> object:
        return [] if value is None else value


class SpotlightItem(_BaseStoryItem):
    section: Literal["spotlight"] = Field(..., description="Section identifier: always 'spotlight'.")
    company: str = Field(..., description="Company featured in the story.")
    what_they_do: str = Field(..., description="Clear description of the company's product or technology.")
    why_it_matters: str = Field(..., description="Significance of the news for the tech/startup ecosystem.")


StoryItem = Annotated[
    FundraisingItem | TalentMoveItem | HiringItem | SpotlightItem,
    Field(discriminator="section"),
]


class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relevant: bool = Field(..., description="True if the cluster belongs in one of the four digest sections.")
    reason: str = Field(..., description="Brief explanation for relevance or irrelevance.")
    item: StoryItem | None = Field(default=None, description="Structured story payload when relevant is True, else null.")

    @model_validator(mode="after")
    def _validate_relevant_item_pair(self) -> "ExtractionResult":
        if self.relevant and self.item is None:
            raise ValueError("item must be provided when relevant is True")
        if not self.relevant and self.item is not None:
            raise ValueError("item must be None when relevant is False")
        return self
