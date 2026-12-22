"""Public contracts for partner documents, standard APIs and one-click onboarding."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class DocumentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(default='', max_length=13_400_000, description='The file, base64 encoded. At most 10 MB before encoding.')
    # gzip: the browser compressed the file first, so a contract fits under a proxy's request limit. At most 10 MB once unzipped.
    encoding: Literal['gzip'] | None = None
    # Sent in parts instead (POST /documents/parts), so each request stays under a proxy's 1 MB limit: the upload and how many parts.
    upload: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    parts: int | None = Field(default=None, ge=1, le=20)

    @model_validator(mode='after')
    def _one_way(self):
        if bool(self.content) == bool(self.upload and self.parts):
            raise ValueError('Send the file as content, or as an upload with its number of parts.')
        return self


class DocumentPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    upload: str = Field(pattern=r'^[a-f0-9]{32}$')
    index: int = Field(ge=0, lt=20)
    content: str = Field(min_length=1, max_length=1_000_000, description='One part of the file, base64 encoded.')


class PlanRequest(DocumentRequest):
    # A plan written elsewhere, for instance by a model from prompts/document_plan.md, to put through the final check.
    plan: dict[str, Any] | None = None
    include_prompt: bool = False


class StatusValues(BaseModel):
    field: str = Field(default='', max_length=200)
    success: str | int | float | bool = 'SUCCESS'
    failure: str | int | float | bool = 'FAILED'


class PresetRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['save', 'delete'] = 'save'
    id: str | None = Field(default=None, max_length=60)
    name: str = Field(default='', max_length=80)
    keywords: str | None = Field(default=None, max_length=500)
    request: Any = None
    response: Any = None
    status: StatusValues | None = None


class FieldRule(BaseModel):
    path: str | None = None
    name: str = ''
    type: str | None = None
    required: bool | None = None
    length: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    min: float | None = None
    max: float | None = None
    enum: list[str] | None = None


class PartnerSide(BaseModel):
    format: Literal['JSON', 'XML'] = 'JSON'
    payload: Any
    fields: list[FieldRule] = Field(default_factory=list, max_length=300)


class OnboardRequest(BaseModel):
    preset: str = Field(min_length=1, max_length=60)
    request: PartnerSide | None = None
    response: PartnerSide | None = None
    errorResponse: PartnerSide | None = None
    use_learned: bool = True
    run_tests: bool = True
    # This operation's part of the document plan. When given, it is followed: nothing else is matched or guessed.
    plan: dict[str, Any] | None = None


ContractKind = Literal['lookup', 'payment']


class ClassifyItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str = Field(default='', max_length=80)
    payload: Any
    format: Literal['JSON', 'XML', 'ISO'] | None = None


class ClassifyRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    items: list[ClassifyItem] = Field(min_length=1, max_length=100)


class FieldPresetRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['save', 'delete'] = 'save'
    id: str | None = Field(default=None, max_length=80)
    name: str = Field(default='', max_length=60)
    kind: ContractKind = 'lookup'
    fields: Any = None


class AppendRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    payload: str = Field(min_length=1, max_length=500_000)
    format: Literal['JSON', 'XML'] = 'JSON'
    kind: ContractKind
    bag: str | None = Field(default=None, max_length=80, pattern=r'^[A-Za-z_][\w-]*$')
    fields: dict[str, Any] = Field(min_length=1, max_length=50)
