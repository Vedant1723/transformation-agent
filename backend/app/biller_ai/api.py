"""HTTP endpoints of Biller AI. They share the sign-in and the response envelope of the transformation agent."""
import re
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.biller_ai import ask as agent
from app.biller_ai import config, countries, learning, records, sculpt, service
from app.core import person
from app.core.auth import get_current_user
from app.database.session import get_db
from app.models.user import UserModel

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
    opcos: list[str] = Field(default_factory=list, max_length=4)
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
        if not re.fullmatch(r'id|opco2?|kind|category|routeId|copyId|owner:route|(?:field|value):\d{1,2}', value):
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


class ApplyRequest(DraftRequest):
    fingerprint: str = Field(default='', max_length=64)
    confirmed: Literal[True]


def status():
    return {'connected': bool(config.address()), 'missing': config.missing(), 'writes': config.writes_allowed(), 'simulated': config.simulated(),
            'opcos': [{'code': code, 'name': name, 'currency': currency} for code, (name, currency, _) in countries.OPCOS.items()]}


@router.get('/status')
def get_status(user: UserModel = Depends(get_current_user)):
    return {'success': True, 'data': status()}


@router.post('/ask')
def ask(request: AskRequest, user: UserModel = Depends(get_current_user)):
    """Understand a request in plain words. Changes come back as a draft and are not saved."""
    return {'success': True, 'data': agent.ask(request)}


@router.post('/read')
def read(request: ReadRequest, user: UserModel = Depends(get_current_user)):
    return {'success': True, 'data': agent.run({'action': 'read', 'kind': request.kind, 'id': request.id, 'owner': None, 'opcos': [request.opco], 'changes': [], 'category': '',
                                                'copyId': '', 'routeId': request.routeId, 'tenantId': request.tenantId.upper()})}


@router.post('/new')
def new(request: NewRequest, user: UserModel = Depends(get_current_user)):
    """A complete new record to fill in, starting from a few values."""
    body = {**service.blank(request.kind, request.opco, request.values), **request.values}
    return {'success': True, 'data': service.draft_create(request.kind, request.opco, body)}


@router.post('/draft')
def draft(request: DraftRequest, user: UserModel = Depends(get_current_user)):
    """Check an edited record and show what would change. Nothing is saved."""
    if request.action == 'create':
        return {'success': True, 'data': service.draft_create(request.kind, request.opco, request.body)}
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
