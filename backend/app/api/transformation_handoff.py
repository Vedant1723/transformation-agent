"""Public controllers: validate, resolve identity/session, delegate to services."""
from app.core.observability import traced as _log_traced, exception_event as _log_exception
from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session
from app.core.auth import get_current_user
from app.database.session import get_db
from app.models.user import UserModel
from app.schemas.feedback import Feedback
from app.schemas.transformations import TransformationChatRequest, TransformationTestRequest, TemplateToolsRequest, MappingDiscoveryRequest
from app.schemas.onboarding import UPLOAD_ID, AppendRequest, ClassifyRequest, DocumentChoice, DocumentPart, DocumentRequest, FieldPresetRequest, OnboardRequest, PlanRequest, PresetRequest
from app.services import contract_presets, document_choices, onboarding, presets, readings, transformations, uploads
from app.services.feedback import submit_feedback
from app.transformations import local_model

router = APIRouter(prefix='/api/v1/transformations', tags=['Transformations'])


@router.post('/mapping-fields')
@_log_traced('app.api.transformation_handoff.mapping_fields', level=10)
def mapping_fields(request: MappingDiscoveryRequest, user: UserModel = Depends(get_current_user)):
    from app.services.mapping_discovery import discover
    try:
        return {'success':True, 'data':discover(request)}
    except (ValueError, TypeError, RecursionError) as exc:
        raise HTTPException(422, str(exc) if not isinstance(exc,RecursionError) else 'Payload nesting exceeds supported limits.') from exc


@router.post('/generate')
@_log_traced('app.api.transformation_handoff.generate', level=10)
def generate(request: TransformationChatRequest, user: UserModel = Depends(get_current_user),
             db: Session = Depends(get_db)):
    return transformations.transformation_chat(request, user, db)


@router.post('/test')
@_log_traced('app.api.transformation_handoff.test', level=10)
def test(request: TransformationTestRequest, user: UserModel = Depends(get_current_user),
         db: Session = Depends(get_db)):
    return transformations.test_template(request, user, db)


@router.post('/tools')
@_log_traced('app.api.transformation_handoff.tools', level=10)
def tools(request: TemplateToolsRequest, user: UserModel = Depends(get_current_user),
          db: Session = Depends(get_db)):
    return transformations.existing_template_tools(request, user, db)


@router.post('/feedback', status_code=201)
@_log_traced('app.api.transformation_handoff.feedback', level=10)
def feedback(request: Feedback, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return submit_feedback(request, user, db)


@router.get('/model')
@_log_traced('app.api.transformation_handoff.model_status', level=10)
def model_status(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.services.feedback_retraining import status
    from app.services.field_learning import status as field_model_status
    return {'success': True, 'data': {**local_model.status(), 'retraining': status(user, db),
                                      'field_model': field_model_status(user.id, db)}}


@router.post('/documents')
@_log_traced('app.api.transformation_handoff.documents', level=10)
def documents(request: DocumentRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return onboarding.read_document(request, user, db)


@router.get('/documents/jobs/{job}')
@_log_traced('app.api.transformation_handoff.document_job', level=10)
def document_job(job: str = Path(pattern=UPLOAD_ID), user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return readings.look(job, user, db)


@router.post('/documents/parts')
@_log_traced('app.api.transformation_handoff.document_part', level=10)
def document_part(request: DocumentPart, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return uploads.save_part(request, user, db)


@router.post('/documents/plan')
@_log_traced('app.api.transformation_handoff.plan_document', level=10)
def plan_document(request: PlanRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return onboarding.plan_document(request, user, db)


@router.post('/documents/choice')
@_log_traced('app.api.transformation_handoff.document_choice', level=10)
def document_choice(request: DocumentChoice, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return document_choices.save(request, user, db)


@router.get('/presets')
@_log_traced('app.api.transformation_handoff.list_presets', level=10)
def list_presets(user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return presets.listing(user, db)


@router.post('/presets')
@_log_traced('app.api.transformation_handoff.save_preset', level=10)
def save_preset(request: PresetRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return presets.save(request, user, db)


@router.post('/contracts/classify')
@_log_traced('app.api.transformation_handoff.classify_contracts', level=10)
def classify_contracts(request: ClassifyRequest, user: UserModel = Depends(get_current_user)):
    return contract_presets.classify(request)


@router.get('/contracts/presets')
@_log_traced('app.api.transformation_handoff.field_presets', level=10)
def field_presets(kind: str | None = None, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return contract_presets.listing(user, db, kind if kind in ('lookup', 'payment') else None)


@router.post('/contracts/presets')
@_log_traced('app.api.transformation_handoff.save_field_preset', level=10)
def save_field_preset(request: FieldPresetRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return contract_presets.save(request, user, db)


@router.post('/contracts/append')
@_log_traced('app.api.transformation_handoff.append_preset', level=10)
def append_preset(request: AppendRequest, user: UserModel = Depends(get_current_user)):
    return contract_presets.append(request)


@router.post('/onboard')
@_log_traced('app.api.transformation_handoff.onboard', level=10)
def onboard(request: OnboardRequest, user: UserModel = Depends(get_current_user), db: Session = Depends(get_db)):
    return onboarding.onboard(request, user, db)
