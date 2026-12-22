"""Coordinate correction capture and explicit approval; never activate weights."""
from app.core.observability import traced as _log_traced, exception_event as _log_exception
from fastapi import HTTPException
from app.core import activity
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from app.models.user import UserModel
from app.schemas.feedback import Feedback
from app.services import transformation_sessions as sessions


@_log_traced('app.services.feedback.learn_mappings', level=10)
def learn_mappings(request: Feedback, user: UserModel, db: Session):
    """Remember approved mappings for use_learned, only when they reproduce the approved output.

    A hand-edited template may no longer match the mappings in its context, so the
    context is regenerated and rendered before anything is saved.
    """
    from app.services.transformations import apply_learning, confirm_pattern
    from app.services.field_learning import current_model
    from app.transformations.workbench import generate
    from app.transformations.correction_cases import replay_cases
    from app.transformations.scoring import score_case
    skipped = {'saved': False, 'message': 'Feedback is saved, but these mappings do not reproduce the approved output, so they will not be reused.'}
    try:
        context = request.context
        if context.use_learned:
            # Write reused mappings out in full, so this payload shape is remembered on its own.
            context, learned, found = apply_learning(context, user.id, db)
            rows = generate(context, learned, set(learned) if found['match'] == 'similar' else (), current_model(user.id, db), found['from_live'])['mappings']
            controlled = {rule.get('target') for rule in context.conditions}
            context = context.model_copy(update={'mappings': {row['target_field']: row['source_field']
                for row in rows if row['target_field'] not in controlled}})
        context = context.model_copy(update={'use_learned': False})
        evidence = score_case({'id': 'learned-mapping', 'example': {'context': context.model_dump(),
            'template': request.template, 'test': {'output': request.expected_output}}}, 'regenerate')
        if evidence['status'] != 'passed':
            return skipped
        cases = [case.model_dump(exclude_none=True) for case in request.validation_cases]
        if not all(case['passed'] for case in replay_cases(context.model_dump(), evidence['template'], cases)):
            return skipped
        confirm_pattern(context, user, db)
        return {'saved': True, 'message': 'Mappings, checks, conditions and filters will be reused when use_learned is true.'}
    except (HTTPException, SQLAlchemyError, ConnectionError, ValueError, TypeError, KeyError):
        # Approval is already committed; learning must never turn it into a failure.
        _log_exception('app.services.feedback.learn_mappings', handled=True)
        db.rollback()
        return {'saved': False, 'message': 'Feedback is saved, but its mappings could not be stored for reuse.'}


@_log_traced('app.services.feedback.submit_feedback', level=10)
def submit_feedback(request: Feedback, user: UserModel, db: Session):
    session = sessions.create(sessions.NewSession(title='Gateway transformation feedback'), user, db)['data']
    session = sessions.turn(session['id'], sessions.Turn(
        version=session['version'], action='context', context=request.context), user, db)['data']
    session = sessions.turn(session['id'], sessions.Turn(
        version=session['version'], action='template', template=request.template), user, db)['data']
    correction = sessions.submit_correction(session['id'], sessions.Correction(
        version=session['version'], revision=session['state']['current'],
        corrected_template=request.template, expected_output=request.expected_output,
        feedback=request.comment, validation_cases=request.validation_cases), user, db)['data']
    if request.approved and correction['test']['mapping_passed']:
        result = sessions.review_correction(session['id'], correction['revision'],
            sessions.CorrectionReview(version=correction['version'], decision='approved',
                                     sanitized=request.sanitized, feedback=request.comment), user, db)
        learning = result['data']['learning'] = learn_mappings(request, user, db)
        activity.step('learning.saved' if learning['saved'] else 'learning.skipped', 'Template approved. ' + learning['message'])
        from app.services.feedback_retraining import schedule_safely
        result['data']['retraining'] = schedule_safely(user, db)
        return result
    activity.step('feedback.saved', 'Feedback saved without approval' if not request.approved else 'Feedback saved, but the template did not reproduce the expected output, so it was not approved')
    return {'success': True, 'data': correction}
