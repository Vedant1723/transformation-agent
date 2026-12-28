"""Opening, changing and building transformations for the page. A template is sent whole and comes back whole; nothing is kept between calls."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core import person
from app.core.auth import get_current_user
from app.database.session import get_db
from app.models.user import UserModel
from app.schemas.workbench import ApproveRequest, BuildRequest, ChangeRequest, DraftRequest, LiveRequest, NameRequest, Part, ReplicateRequest, TryRequest
from app.services import replicate as copies
from app.services import naming, presets, same_change, template_tests, template_work

router = APIRouter(prefix='/api/v1/workbench', tags=['Workbench'], dependencies=[Depends(person.required)])


@router.post('/open')
def open_template(request: Part, user: UserModel = Depends(get_current_user)):
    """A template as a table: what fills every field, and what it writes for the sample."""
    return {'success': True, 'data': template_work.open_part(request)}


@router.post('/change')
def change(request: ChangeRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Change one thing and leave everything else as it is. In plain words, or as {target, source}, {target, format}, {target, rule}, {add}, {target, ask}, {check} and so on."""
    return {'success': True, 'data': template_work.change(request, db)}


@router.post('/test')
def test(request: TryRequest, user: UserModel = Depends(get_current_user)):
    """Try a template with inputs of your own. Without inputs, those worth trying are suggested. Nothing is saved."""
    return {'success': True, 'data': template_tests.run(request)}


@router.post('/build')
def build(request: BuildRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Templates from samples of a partner, or from anything pasted: it says what the text is when it is something else."""
    return {'success': True, 'data': template_work.build(request, user, db)}


@router.post('/approve')
def approve(request: ApproveRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """Remember how these templates fill their fields, for the next partner."""
    return {'success': True, 'data': template_work.approve(request, user, db)}


@router.post('/live')
def live(request: LiveRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """A live Sculpt template by its flow name, both sides ready to work on, with what is worth a look in it."""
    return {'success': True, 'data': template_work.open_live(request.opco, request.flow, request.tenant, db)}


@router.post('/name')
def name(request: NameRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """A flow name for a new template: like the live ones of its kind, or from what the document says the API does. A person can always write another one."""
    return {'success': True, 'data': naming.propose(request.partner, request.opco, request.api, request.title, request.about, request.url, request.taken, db, presets.all_presets(user, db))}


@router.post('/draft')
def draft(request: DraftRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """What saving to Sculpt would change, line by line. Nothing is saved; send the answer to /biller-ai/apply for that."""
    return {'success': True, 'data': template_work.draft(request, user, db)}


@router.post('/elsewhere')
def elsewhere(request: DraftRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """The same change in the other countries where this partner is live: a draft for each, or why it does not fit there. Nothing is saved."""
    return {'success': True, 'data': same_change.elsewhere(request, db)}


@router.post('/replicate')
def replicate(request: ReplicateRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    """A live template for other countries: a draft for each, with its name, currency, dialling code and address changed for that country. Nothing is saved."""
    return {'success': True, 'data': copies.replicate(request, db)}
