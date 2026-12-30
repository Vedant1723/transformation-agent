"""HTTP endpoints of Biller AI. They share the sign-in and the response envelope of the transformation agent."""
import re
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.biller_ai import ask as agent
from app.biller_ai import config, countries, finder, knowledge, learning, onboarding, room, sculpt, service
from app.core import person
from app.core.auth import get_current_user
from app.database.session import get_db
from app.models.user import UserModel
from app.schemas.workbench import Part
from app.services import live_index, presets, template_review

router = APIRouter(prefix='/api/v1/biller-ai', tags=['Biller AI'], dependencies=[Depends(person.required)])
Kind = Literal['biller', 'route', 'passthrough', 'template']


def known(value):
    if value and value.upper() not in countries.OPCOS:
        raise ValueError('Unknown country code.')
    return value.upper() if value else value


class Context(BaseModel):
    tenantId: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9_\-]*$')
    kind: Kind
    opco: str = Field(max_length=2)
    id: str = Field(max_length=200)
    routeId: str = Field(default='', max_length=200)
    _opco = field_validator('opco')(known)


class Intent(BaseModel):
    action: Literal['read', 'list', 'search', 'create', 'update', 'enable', 'disable', 'compare', 'copy']
    kind: Literal['biller', 'route', 'passthrough', 'template', 'category'] | None = None
    id: str = Field(default='', max_length=200)
    owner: str | None = None
    opcos: list[str] = Field(default_factory=list, max_length=len(countries.OPCOS))
    changes: list[list[str]] = Field(default_factory=list, max_length=30)
    category: str = Field(default='', max_length=100)
    copyId: str = Field(default='', max_length=200)
    routeId: str = Field(default='', max_length=200)
    tenantId: str = Field(default='', max_length=20)

    @field_validator('opcos')
    @classmethod
    def opcos_known(cls, value):
        return [known(v) for v in value]

    @field_validator('changes')
    @classmethod
    def pairs(cls, value):
        if any(len(pair) != 2 for pair in value):
            raise ValueError('Each change needs a field and a value.')
        return value


class Pending(BaseModel):
    need: str = Field(max_length=40)
    intent: Intent

    @field_validator('need')
    @classmethod
    def need_known(cls, value):
        if not re.fullmatch(r'id|pick|opco2?|kind|category|routeId|copyId|owner:route|(?:field|value):\d{1,2}', value):
            raise ValueError('Unknown question.')
        return value


class AskRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)
    opco: str = Field(default='', max_length=2)
    context: Context | None = None
    pending: Pending | None = None
    _opco = field_validator('opco')(known)


class ReadRequest(BaseModel):
    tenantId: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9_\-]*$')
    kind: Kind
    opco: str = Field(max_length=2)
    id: str = Field(min_length=1, max_length=200)
    routeId: str = Field(default='', max_length=200)
    _opco = field_validator('opco')(known)


class NewRequest(BaseModel):
    kind: Kind
    opco: str = Field(max_length=2)
    values: dict[str, Any] = Field(default_factory=dict)
    _opco = field_validator('opco')(known)


class DraftRequest(BaseModel):
    action: Literal['create', 'update']
    kind: Kind
    opco: str = Field(max_length=2)
    params: dict[str, str] = Field(default_factory=dict)
    body: dict[str, Any]
    _opco = field_validator('opco')(known)


class Origin(BaseModel):
    opco: str = Field(max_length=2)
    id: str = Field(min_length=1, max_length=200)
    tenantId: str = Field(default='', max_length=20, pattern=r'^[A-Za-z0-9_\-]*$')
    _opco = field_validator('opco')(known)


class ApplyRequest(DraftRequest):
    fingerprint: str = Field(default='', max_length=64)
    confirmed: Literal[True]
    source: Origin | None = Field(default=None, description='The template that a new one was copied from. Hidden values come from there.')
    keys: Origin | None = Field(default=None, description='Another template whose hidden headers are used first.')


def status():
    return {'connected': bool(config.address()), 'missing': config.missing(), 'writes': config.writes_allowed(), 'simulated': config.simulated(),
            'opcos': [{'code': code, 'name': name, 'currency': currency} for code, (name, currency, _) in countries.OPCOS.items()]}


@router.get('/status')
def get_status(user: UserModel = Depends(get_current_user)):
    return {'success': True, 'data': status()}


@router.post('/ask')
def ask(request: AskRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Understand a request in plain words. Changes come back as a draft and are not saved."""
    return {'success': True, 'data': agent.ask(request, db)}


@router.post('/read')
def read(request: ReadRequest, user: UserModel = Depends(get_current_user)):
    return {'success': True, 'data': agent.run({'action': 'read', 'kind': request.kind, 'id': request.id, 'owner': None, 'opcos': [request.opco], 'changes': [], 'category': '',
                                                'copyId': '', 'routeId': request.routeId, 'tenantId': request.tenantId.upper()})}


@router.post('/new')
def new(request: NewRequest, user: UserModel = Depends(get_current_user)):
    """A complete new record to fill in, starting from a few values."""
    body = {**service.blank(request.kind, request.opco, request.values), **request.values}
    return {'success': True, 'data': service.draft_create(request.kind, request.opco, body, request.values)}


class ContractApi(BaseModel):
    """An API of a contract, as reading it gives it. What is not named here is not used."""
    id: str | None = Field(default=None, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    method: str | None = Field(default=None, max_length=10)
    url: str | None = Field(default=None, max_length=8000)
    templateUrl: str | None = Field(default=None, max_length=8000)
    preset: str | None = Field(default=None, max_length=60)
    parameters: list[dict[str, Any]] | None = Field(default=None, max_length=200)
    headers: list[dict[str, Any]] | None = Field(default=None, max_length=200)
    request: dict[str, Any] | None = None
    response: dict[str, Any] | None = None
    errorResponse: dict[str, Any] | None = None
    plan: dict[str, Any] | None = None
    skipped: dict[str, Any] | None = None
    standard: dict[str, Any] | None = None


class Contract(BaseModel):
    partner: str | None = Field(default=None, max_length=300)
    settings: dict[str, str | dict[str, str]] | None = Field(default=None, max_length=1000)
    operations: list[ContractApi] = Field(max_length=200)
    questions: list[dict[str, Any]] | None = Field(default=None, max_length=1000)


class Templates(BaseModel):
    """The templates of an API as a person verified them."""
    request: Part | None = None
    response: Part | None = None
    settings: dict[str, Any] | None = Field(default=None, max_length=100, description='The other fields of the flow template that a person changed, by their name in Sculpt.')


class ByHand(BaseModel):
    path: list[Annotated[str, Field(max_length=200)]] = Field(min_length=1, max_length=20, description='Where it stands in the record. An item of a list goes by its name or its place: apis, LookupDetails, formMapping, form, fields, customerReferenceNo, label.')
    value: Any = None


class OnboardingRequest(BaseModel):
    opco: str = Field(max_length=2)
    document: Contract = Field(description='What POST /transformations/documents gave for the contract: partner, settings, operations.')
    answers: dict[str, Any] = Field(default_factory=dict, max_length=120, description='What a person says: a field of the biller, or api:<name in the contract> with the name that the platform uses, null to leave it out.')
    environment: Literal['UAT', 'PROD'] = 'UAT'
    templates: dict[str, Templates] = Field(default_factory=dict, max_length=200, description='By the id or the name of the API in the contract. Without them, they are generated.')
    changes: list[ByHand] = Field(default_factory=list, max_length=2000, description='What a person changed in the record by hand. It counts more than everything else.')
    _opco = field_validator('opco')(known)


@router.post('/onboarding')
def biller_onboarding(request: OnboardingRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """The complete onboarding record of a biller from its contract, with what is missing. Nothing is saved."""
    return {'success': True, 'data': onboarding.build(request.document.model_dump(), request.opco, user, db, request.answers, request.environment,
                                                      {key: {'request': one.request, 'response': one.response, 'settings': one.settings} for key, one in request.templates.items()}, [one.model_dump() for one in request.changes])}


@router.get('/onboarding/rules')
def onboarding_rules(user: UserModel = Depends(get_current_user)):
    """What every value of an onboarding record is and where it comes from."""
    return {'success': True, 'data': onboarding.rules()}


@router.post('/draft')
def draft(request: DraftRequest, user: UserModel = Depends(get_current_user)):
    """Check an edited record and show what would change. Nothing is saved."""
    if request.action == 'create':
        return {'success': True, 'data': service.draft_create(request.kind, request.opco, request.body, request.body)}
    return {'success': True, 'data': service.draft_update(request.kind, request.opco, request.params, request.body)}


@router.post('/apply')
def apply(request: ApplyRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db), auuid: str = Depends(person.required)):
    """Save a draft that a person confirmed."""
    return {'success': True, 'data': service.apply(request, user, db, auuid)}


class TemplateTestRequest(BaseModel):
    body: dict[str, Any]


@router.post('/template-test')
def template_test(request: TemplateTestRequest, user: UserModel = Depends(get_current_user)):
    """Render each side of a template, as it is being edited, with its own samples. Nothing is saved."""
    return {'success': True, 'data': {'tests': sculpt.test(request.body)}}


class TemplateSearch(BaseModel):
    opco: str
    query: str = Field(default='', max_length=120)
    page: int = Field(default=0, ge=0, le=10000)
    size: int = Field(default=10, ge=1, le=50)
    _opco = field_validator('opco')(known)


@router.post('/templates')
def templates(request: TemplateSearch, user: UserModel = Depends(get_current_user)):
    """Find templates by part of their flow name, a page at a time."""
    return {'success': True, 'data': service.search_templates(request.opco, request.query, request.page, request.size)}


class FindRequest(BaseModel):
    query: str = Field(default='', max_length=200)
    opco: str = Field(default='', max_length=2)
    kind: Literal['', 'template', 'partner', 'biller', 'route', 'passthrough'] = Field(default='', description='What to look for. Only this is searched, so no other API is called.')
    deep: bool = Field(default=True, description='A template that is not known yet may be looked up in Sculpt. That is one call, so not with every letter.')
    most: int = Field(default=12, ge=1, le=100, description='How many are listed. total says how many there are.')
    _opco = field_validator('opco')(known)


@router.post('/find')
def find(request: FindRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Templates, partners, billers, routes or pass-throughs whose name has these words. A country can be one of the words."""
    return {'success': True, 'data': finder.find(db, request.query, request.opco, request.kind, request.most, request.deep)}


class ListRequest(BaseModel):
    opco: str = Field(max_length=2)
    _opco = field_validator('opco')(known)


@router.post('/billers')
def list_billers(request: ListRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Read the list of billers of one country again. The search uses a list that is up to 12 hours old."""
    rows, _, loading, problem, read_at = finder.billers(db, request.opco, wait=20, again=True)
    return {'success': True, 'data': {'count': len(rows), 'loading': loading, 'problem': problem, 'read_at': read_at}}


@router.post('/choices')
def choices(request: ListRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """What a form for a new biller, route or pass-through offers in this country."""
    return {'success': True, 'data': finder.choices(db, request.opco)}


class PartnerRequest(BaseModel):
    id: str = Field(min_length=1, max_length=120)


@router.post('/partner')
def partner(request: PartnerRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything that is live of one partner: its templates by API and country, and its billers. From what is known, without a call."""
    return {'success': True, 'data': finder.partner(db, request.id, presets.all_presets(user, db))}


@router.get('/room')
def control_room(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Every partner in every country at a glance, what needs a look, and what was changed last. From what is known, without a call."""
    return {'success': True, 'data': room.overview(db, user, presets.built_in())}


class ReviewRequest(BaseModel):
    opco: str = Field(default='', max_length=2)
    _opco = field_validator('opco')(known)


@router.post('/review')
def review(request: ReviewRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """What is worth a look in the live templates, as it was found when they were last read. Names only."""
    return {'success': True, 'data': {**template_review.listing(db, request.opco), 'running': learning.busy(db), 'live': live_index.size(db, request.opco)}}


@router.get('/knowledge')
def known_names(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """The names partners use for each of our fields, as live templates taught them."""
    return {'success': True, 'data': knowledge.overview(db, user)}


class TryRequest(BaseModel):
    name: str = Field(default='', max_length=120)
    side: Literal['request', 'response'] = 'request'
    text: str = Field(default='', max_length=600, description='What the document of the partner says about the field.')


@router.post('/knowledge/try')
def try_name(request: TryRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """What a partner's field would be filled with, by its name or by what a document says about it, and why."""
    if not request.name.strip() and not request.text.strip():
        raise HTTPException(422, 'Enter the name of a field, or what the document says about it.')
    return {'success': True, 'data': knowledge.attempt(db, user, request.name, request.side, request.text)}


@router.post('/template-open')
def template_open(request: TemplateTestRequest, user: UserModel = Depends(get_current_user)):
    """A template as transformations: samples, what it maps, and how it tests."""
    return {'success': True, 'data': {'sides': sculpt.workbench(request.body)}}


class LearnRequest(BaseModel):
    opcos: list[str] = Field(default_factory=list, max_length=len(countries.OPCOS), description='Country codes. None means every country.')
    again: bool = Field(default=False, description='Read every template again, also those that did not change.')

    @field_validator('opcos')
    @classmethod
    def opcos_known(cls, value):
        return list(dict.fromkeys(known(v) for v in value if v))


@router.get('/learning')
def learning_status(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """How far each country is, and what was learned from all of them."""
    return {'success': True, 'data': learning.status(db)}


@router.post('/learning', status_code=202)
def learn(request: LearnRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db), auuid: str = Depends(person.required)):
    """Read the live templates of these countries and learn from them. It runs in the background; GET shows how far it is."""
    return {'success': True, 'data': learning.start(db, request.opcos, request.again, auuid)}


@router.post('/learning/stop')
def stop_learning(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return {'success': True, 'data': learning.stop(db)}


@router.get('/history')
def history(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db), auuid: str = Depends(person.required)):
    return {'success': True, 'data': {'changes': service.history(user, db, auuid)}}


@router.post('/changes')
def changes(request: ReadRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Every change of one record that was saved from here, whoever made it."""
    return {'success': True, 'data': {'changes': service.changes_of(user, db, request.kind, request.opco, {'id': request.id, 'tenantId': request.tenantId})}}


class BackRequest(BaseModel):
    change: int = Field(ge=1, description='The id of a change, as in /changes or /history.')


@router.post('/back')
def back(request: BackRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """The record as it was before a change. Nothing is sent: it is looked at and saved like any other change."""
    return {'success': True, 'data': service.as_it_was(user, db, request.change)}
