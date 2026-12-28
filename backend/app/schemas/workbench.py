"""What the page sends to open, change and build a transformation. A template is always sent whole: it is the only truth about itself."""
import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

MAX_TEXT = 1_000_000


class Part(BaseModel):
    """One side of a transformation: its template and the samples that go with it."""
    direction: Literal['REQUEST', 'RESPONSE'] = 'REQUEST'
    source_format: Literal['JSON', 'XML', 'ISO'] = 'JSON'
    target_format: Literal['JSON', 'XML', 'ISO'] = 'JSON'
    template: str = Field(max_length=300_000)
    source: str = Field(default='', max_length=MAX_TEXT, description='An input sample as text. Without one, it is made from the fields the template reads.')
    headers: dict[str, Any] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)
    made: bool | None = Field(default=None, description='The input was made up, because the template has none. It is shown and not saved.')
    target: str = Field(default='', max_length=MAX_TEXT, description="A sample of the other side's payload. It shows how values are written.")
    url: str = Field(default='', max_length=8000, description='The address that a request goes to. Sculpt fills it from the same input, so it can hold FreeMarker: …/customers/${body.request.orderDetails.accountNumber}.')
    names: list[Annotated[str, Field(max_length=80)]] = Field(default_factory=list, max_length=40, description='What the partner calls the parts of the path that change, in their order. The address itself does not say it.')
    auto: bool = Field(default=False, description='Add the conditions that the document says, which the notes bring along.')
    notes: dict[str, dict[str, Any]] = Field(default_factory=dict, max_length=600, description='What generation said about each field, sent back so that it stays in the table.')

    @field_validator('source', 'target', mode='before')
    @classmethod
    def as_text(cls, value):
        import json
        return '' if value is None else value.lstrip('\ufeff') if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


class ChangeRequest(BaseModel):
    part: Part
    changes: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    text: str = Field(default='', max_length=2000, description='The same in plain words, such as “send the date as 22/12/2026”.')

    @model_validator(mode='after')
    def something(self):
        if not self.changes and not self.text.strip():
            raise ValueError('Say what to change.')
        return self


class BuildRequest(BaseModel):
    """Samples of a partner, or anything pasted. What is left out is worked out."""
    text: str = Field(default='', max_length=2_000_000, description='Anything pasted: JSON, XML, ISO lines, cURL, a template, or text with samples in it.')
    request: str = Field(default='', max_length=MAX_TEXT)
    response: str = Field(default='', max_length=MAX_TEXT)
    failure: str = Field(default='', max_length=MAX_TEXT)
    preset: str = Field(default='', max_length=80, description='The standard API on our side. Empty: the one that fits best.')
    ours: dict[Literal['request', 'response'], Annotated[str, Field(max_length=MAX_TEXT)]] = Field(default_factory=dict, description='Our own samples, request and response, instead of a standard API.')
    country: str = Field(default='', max_length=2)
    url: str = Field(default='', max_length=8000, description='The address of the partner, with a holder for every part that changes. A GET sends its request in it.')
    method: str = Field(default='', max_length=10)
    mappings: dict[str, dict[str, str]] = Field(default_factory=dict, description='Decisions to keep, by side.')
    learn: bool = True

    @field_validator('ours', mode='before')
    @classmethod
    def as_texts(cls, value):
        import json
        return {side: '' if said is None else said if isinstance(said, str) else json.dumps(said, ensure_ascii=False) for side, said in value.items()} if isinstance(value, dict) else value


class TestInput(BaseModel):
    """One input to try a template with, and what should come of it."""
    __test__ = False  # No test of pytest.
    id: str = Field(default='', max_length=40)
    name: str = Field(default='', max_length=300)
    source: str = Field(default='', max_length=MAX_TEXT)
    headers: dict[str, Any] = Field(default_factory=dict)
    properties: dict[str, Any] = Field(default_factory=dict)
    expect: dict[str, Any] = Field(default_factory=dict, description='As it was suggested. Empty for an input of your own. {"kind": "failure", "field": "status", "good": "SUCCESS"}: a reply of the partner that says no, so status has to be another one.')
    required: bool = Field(default=False, description='The template is not ready to be saved while this one goes wrong.')

    @field_validator('source')
    @classmethod
    def without_mark(cls, value):
        return value.lstrip('\ufeff')  # What Windows puts at the start of some files.


class TryRequest(BaseModel):
    part: Part
    inputs: list[TestInput] = Field(default_factory=list, max_length=40, description='None: inputs worth trying are suggested.')
    opco: str = Field(default='', max_length=2, description='Whose values a sample gets that has to be made up.')


class NameRequest(BaseModel):
    """What is known of a new template, for a flow name that says what it is."""
    partner: str = Field(default='', max_length=120)
    opco: str = Field(max_length=2)
    api: str = Field(default='', max_length=80, description='The standard API that it is, such as ProcessTxn.')
    title: str = Field(default='', max_length=300, description='What the document calls the API: WALLET TO BANK TRANSFER.')
    about: str = Field(default='', max_length=2000, description='What the document says it does.')
    url: str = Field(default='', max_length=8000)
    taken: list[Annotated[str, Field(max_length=200)]] = Field(default_factory=list, max_length=300, description='Names that other new templates have here.')
    _opco = field_validator('opco')(lambda value: _country(value))


class ApproveRequest(BaseModel):
    parts: list[Part] = Field(min_length=1, max_length=2)


def _country(value):
    from app.biller_ai.countries import OPCOS
    if value.upper() not in OPCOS:
        raise ValueError('Unknown country code.')
    return value.upper()


class LiveRequest(BaseModel):
    opco: str = Field(max_length=2)
    flow: str = Field(min_length=1, max_length=200)
    tenant: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9_\-]*$')
    _opco = field_validator('opco')(_country)


class Target(BaseModel):
    opco: str = Field(max_length=2)
    name: str = Field(default='', max_length=120, pattern=r'^[\w.\- ]*$', description='Its flow name there. Empty: the name it has here, with the other country in it.')
    tenant: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9_\-]*$')
    texts: dict[str, str] = Field(default_factory=dict, max_length=20, description='Texts of its output that are written differently there, such as {"Kenya Power bill": "Uganda Power bill"}.')
    _opco = field_validator('opco')(_country)

    @field_validator('texts')
    @classmethod
    def plain(cls, value):
        for before, after in value.items():
            if not before.strip() or len(before) > 300 or len(after) > 300 or re.search(r'[\n"\'<>{}$\\]', after):
                raise ValueError('A text can have up to 300 characters, and no quotes, brackets, $ or backslash.')
        return value


class ReplicateRequest(BaseModel):
    opco: str = Field(max_length=2)
    params: dict[str, str] = Field(description='The live template to copy, as it was opened: id and tenantId.')
    parts: list[Part] = Field(default_factory=list, max_length=2, description='The template as it is on the page, when it was changed there. Empty: as it is live.')
    values: dict[str, Any] = Field(default_factory=dict, description='Other fields of the record that were changed on the page and are not saved yet.')
    to: list[Target] = Field(default_factory=list, max_length=14, description='Where to. Empty: only say where the template and the partner are live already.')
    _opco = field_validator('opco')(_country)

    @field_validator('params')
    @classmethod
    def which(cls, value):
        if not value.get('id'):
            raise ValueError('Say which template to copy.')
        return value


class DraftRequest(BaseModel):
    opco: str = Field(max_length=2)
    parts: list[Part] = Field(max_length=2, description='The templates. None when only other values of a live template change.')
    params: dict[str, str] = Field(default_factory=dict, description='The live template to change, as it was opened. Empty: a new one.')
    name: str = Field(default='', max_length=120, description='The flow name of a new template. Without one, it is made from the partner, the way live templates are named.')
    partner: str = Field(default='', max_length=120, description='Who a new template is for, such as Kilima Power.')
    api: str = Field(default='', max_length=80, description='The standard API of a new template, such as ProcessTxn.')
    values: dict[str, Any] = Field(default_factory=dict, description='Other values of the record, such as url and httpMethod.')
    complete: bool = Field(default=False, description='Also write the braces around references that are live without them, such as $body.x.')
    was: dict[Literal['request', 'response', 'url'], Annotated[str, Field(max_length=300_000)]] = Field(default_factory=dict, description='The live templates as they were when they were opened. Then the answer says when somebody else changed one of them since.')
    _opco = field_validator('opco')(_country)

    @model_validator(mode='after')
    def something(self):
        if not self.parts and not self.params.get('id'):
            raise ValueError('A new template needs a request or a response template.')
        return self
