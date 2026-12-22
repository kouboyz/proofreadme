from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Text = Annotated[str, StringConstraints(pattern=r"\S")]
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]*$")]


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


def require_unique(values: list[str]) -> None:
    if len(set(values)) != len(values):
        raise ValueError("duplicate identifier")


class Case(Record):
    case_id: Identifier
    kind: Literal["api", "batch", "library", "mixed"]
    candidates: list[Identifier] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_candidates(self) -> Self:
        require_unique(self.candidates)
        return self


class Manifest(Record):
    version: Text
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_cases(self) -> Self:
        require_unique([case.case_id for case in self.cases])
        return self


class Command(Record):
    cwd: Text
    argv: list[Text] = Field(min_length=1)


class Fact(Record):
    id: Identifier
    module: Text
    usage: Literal["production", "test", "build", "internal"]
    subject: Text
    relation: Text
    object: Text
    evidence_id: Identifier
    command: Command | None = None

    @model_validator(mode="after")
    def check_command(self) -> Self:
        if (self.relation in {"build", "test"}) != (self.command is not None):
            raise ValueError("only build and test facts require a command")
        return self


class Candidate(Record):
    case_id: Identifier
    candidate_id: Identifier
    facts: list[Fact]


class AllowedFact(Fact):
    feature: Identifier | None = None


class Prohibition(Record):
    id: Identifier
    reason: Identifier
    evidence_id: Identifier


class Reference(Record):
    case_id: Identifier
    required_features: list[Identifier]
    evidence: dict[Identifier, Text]
    facts: list[AllowedFact]
    forbidden: list[Prohibition]

    @model_validator(mode="after")
    def check_references(self) -> Self:
        require_unique(self.required_features)
        claims = [*self.facts, *self.forbidden]
        require_unique([claim.id for claim in claims])
        if any(claim.evidence_id not in self.evidence for claim in claims):
            raise ValueError("undeclared evidence")
        if set(self.required_features) - {fact.feature for fact in self.facts}:
            raise ValueError("required feature without a supporting fact")
        return self


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("duplicate JSON key")
    return data
