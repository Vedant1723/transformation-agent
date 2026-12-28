"""Public contracts for partner documents, standard APIs and one-click onboarding."""
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.transformations.document_reader import MAX_BYTES, MAX_MB

UPLOAD_ID = r'^[a-f0-9]{32}$'
MAX_PARTS = -(-MAX_BYTES // 50_000)  # In parts of 50 KB, the smallest the UI falls back to.


class DocumentRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(default='', max_length=MAX_BYTES * 4 // 3 + 70_000, description=f'The file, base64 encoded. At most {MAX_MB} MB before encoding.')
    # gzip: the browser compressed the file first, so a contract fits under a proxy's request limit. The same limit counts once it is unzipped.
    encoding: Literal['gzip'] | None = None
    # Instead of content: a file already sent in parts (POST /documents/parts), so that no request is over a proxy's limit.
    upload: str | None = Field(default=None, pattern=UPLOAD_ID)
    parts: int | None = Field(default=None, ge=1, le=MAX_PARTS)
    size: int | None = Field(default=None, ge=1, le=MAX_BYTES, description='Bytes of all parts together, to check that everything arrived.')
    background: bool = Field(default=False, description='Answer with a job when reading takes longer than some seconds: GET /documents/jobs/{job} says how far it is, and has the document in the end.')


class DocumentPart(BaseModel):
    model_config = ConfigDict(extra='forbid')
    upload: str = Field(pattern=UPLOAD_ID, description='The same random 32 hex digits for every part of one file.')
    index: int = Field(ge=0, lt=MAX_PARTS)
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
    description: str | None = None
    type: str | None = None
    required: bool | None = None
    length: int | None = None
    min_length: int | None = None
    max_length: int | None = None
    min: float | None = None
    max: float | None = None
    enum: list[str] | None = None
    example: str | None = None
    others: Literal['refused'] | None = Field(default=None, description='The document says that every value it does not name is a failure.')
    values: list[dict[str, Any]] | None = Field(default=None, max_length=60, description='What the document says about its values: [{value, means}], [{from, to, means}] for a range or [{starts, means}] for a family of codes.')

    @field_validator('description')
    @classmethod
    def short(cls, text):
        return text and text[:300]  # As the reader cuts it: what is looked for in it stands at its beginning.


class Parameter(FieldRule):
    """A part of the address that changes: {accountNumber} in its path, or what stands behind the question mark."""
    model_config = ConfigDict(populate_by_name=True)
    where: Literal['path', 'query'] = Field(default='query', alias='in')


class PartnerSide(BaseModel):
    format: Literal['JSON', 'XML', 'ISO'] = 'JSON'
    payload: Any
    built: bool = Field(default=False, description='The document has no sample. This one was made from its field table or its schema, so that 0 and false in it are nobody\'s values.')
    fields: list[FieldRule] = Field(default_factory=list, max_length=3000)
    inAddress: bool = Field(default=False, description='This is no message: all of it goes into the address, as with a GET.')


class OnboardRequest(BaseModel):
    preset: str = Field(min_length=1, max_length=60)
    url: str = Field(default='', max_length=8000, description='The address of the API, with a holder for every part that changes: https://api.partner.com/customers/{accountNumber}.')
    parameters: list[Parameter] = Field(default_factory=list, max_length=200, description='What the document says about these parts. With them, the answer has the address as a template.')
    request: PartnerSide | None = None
    response: PartnerSide | None = None
    errorResponse: PartnerSide | None = None
    use_learned: bool = True
    run_tests: bool = True
    # This operation's part of the document plan. What it is sure of is followed; what it leaves open is matched, and marked where that is not certain.
    plan: dict[str, Any] | None = None
    country: str | None = Field(default=None, pattern=r'^[A-Z]{2}$', description='The country that the template is for, such as UG. Used for the country code of a phone number where the document names none.')


class DocumentChoice(BaseModel):
    """What a person said about an API of a document, to read it that way from then on."""
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(default='', max_length=4000)
    request: PartnerSide | None = None
    response: PartnerSide | None = None
    preset: str | None = Field(default=None, max_length=60, description='The standard API that it is, or null: the partner\'s own request and response are used.')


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
