"""What the agents can do. Reads run at once; every change is a draft that a person confirms."""
import contextvars
import re
from concurrent.futures import ThreadPoolExecutor

from fastapi import HTTPException

from app.biller_ai import checks, config, countries, records, sculpt
from app.biller_ai.client import NotFound, call
from app.control_room.postgres_repository import PostgresControlRoomRepository
from app.control_room.service import ControlRoomService
from app.core import activity
from app.core.observability import exception_event
from app.transformations.address_template import is_code

AGENTS = {'biller': 'Biller agent', 'route': 'Route agent', 'passthrough': 'Pass-through agent', 'template': 'Sculpt agent'}
NOUN = {'biller': 'biller', 'route': 'route', 'passthrough': 'pass-through', 'template': 'template'}
KEY = {'biller': 'code', 'route': 'routeId', 'passthrough': 'id', 'template': 'flowName'}
MAX_TEMPLATES = 12
# The update API spells these differently from the record it returns.
PASSTHROUGH_UPDATE = {'apiUrl': 'api_url', 'requestUrl': 'request_url', 'appVersion': 'app-version', 'serviceId': 'service_id', 'useRewritePathAsApiUrl': 'use_rewrite_path_as_api_url'}


def missing(kind, ident, opco, tenant=''):
    where = f' with tenant {tenant}' if tenant and tenant != opco else ''
    return HTTPException(404, f'There is no {NOUN[kind]} “{ident}”{where} in {countries.name(opco)}.')


def listing(kind, opco, params):
    """Billers in a category, categories, or the pass-throughs on a route."""
    try:
        if kind == 'category':
            return records.rows(call('biller.categories', opco, params={'channel': params.get('channel') or 'Selfcare'}))
        if kind == 'biller':
            return records.rows(call('biller.list', opco, params={'categoryCode': params['category']}))
        return records.rows(call('passthrough.get', opco, params={'routeId': params['routeId']}))
    except NotFound:
        return []


def search_templates(opco, query, page=0, size=10):
    """Templates whose flow name or name contains the words, a page at a time, newest contract first as Sculpt returns them."""
    query = ' '.join(str(query or '').split())[:120]
    try:
        # The listing API also takes the country in an “opco” header, as in its contract.
        data = call('template.list', opco, params={'name': query, 'flowName': query, 'paged': 'true', 'page': page, 'size': size, 'sort': ''}, extra={'opco': opco})
    except NotFound:
        data = {}
    page_of = data if isinstance(data, dict) else {}
    rows = [row for row in (page_of['content'] if isinstance(page_of.get('content'), list) else records.rows(data)) if isinstance(row, dict)]
    _notice(opco, rows)
    items = [sculpt.summary_of(row) for row in rows]
    return {'items': items, 'total': int(page_of.get('totalElements') or len(items)), 'page': int(page_of.get('number') or page),
            'pages': int(page_of.get('totalPages') or 1), 'last': bool(page_of.get('last', True)), 'query': query}


def fetch(kind, opco, params):
    """One live record, with nothing hidden. Only for use inside the backend."""
    ident = params.get('id', '')
    try:
        if kind == 'biller':
            data = call('biller.get', opco, ids={'code': ident})
        elif kind == 'route':
            data = call('route.get', opco, params={'routeId': ident})
        elif kind == 'passthrough':
            data = call('passthrough.get', opco, params={'routeId': params.get('routeId') or ident})
            found = records.find(data, 'id', ident) or records.find(data, 'name', ident)
            if found is None:
                raise NotFound()
            return found
        else:
            data = call('template.get', opco, params={'flowName': ident, 'tenantId': params.get('tenantId') or opco})
    except NotFound:
        raise missing(kind, ident, opco, params.get('tenantId', '')) from None
    found = records.find(data, KEY[kind], ident)
    if found is None and isinstance(data, dict) and data and KEY[kind] not in data:
        raise HTTPException(502, f'The {countries.name(opco)} API answered, but not with a {NOUN[kind]}.')
    if found is None:
        raise missing(kind, ident, opco, params.get('tenantId', ''))
    if kind == 'template':
        _notice(opco, [found])
    return found


def _notice(opco, rows):
    """What is read for a person is learned from as well."""
    from app.biller_ai import learning
    learning.noticed(opco, rows)


def trace(opco, code):
    """A biller with its route, pass-throughs and templates, read side by side."""
    biller = fetch('biller', opco, {'id': code})
    route_id = biller.get('routeId')
    mappings = [m for m in biller.get('apiMappings') or [] if isinstance(m, dict)]
    flows = list(dict.fromkeys(m['partnerFlowName'] for m in mappings if m.get('partnerFlowName')))
    problems = []
    def attempt(label, work):
        try:
            return work()
        except HTTPException as exc:
            if exc.status_code != 404:
                problems.append(f'{label}: {exc.detail}')
                return Ellipsis
            return None
    jobs = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        start = lambda label, work: pool.submit(contextvars.copy_context().run, attempt, label, work)
        if route_id:
            jobs['route'] = start('Route', lambda: fetch('route', opco, {'id': route_id}))
            jobs['passthroughs'] = start('Pass-throughs', lambda: listing('passthrough', opco, {'routeId': route_id}))
        found = {flow: start(f'Template {flow}', lambda flow=flow: fetch('template', opco, {'id': flow})) for flow in flows[:MAX_TEMPLATES]}
        route = jobs['route'].result() if route_id else None
        passthroughs = jobs['passthroughs'].result() if route_id else []
        templates = {flow: job.result() for flow, job in found.items()}
    if len(flows) > MAX_TEMPLATES:
        problems.append(f'Only the first {MAX_TEMPLATES} of {len(flows)} templates were read.')
    read = {flow: t for flow, t in templates.items() if t is not Ellipsis}
    findings = checks.review({**biller, 'routeId': None} if route is Ellipsis else biller, None if route is Ellipsis else route, None if passthroughs is Ellipsis else passthroughs, read)
    return {'biller': records.hide(biller), 'route': records.hide(route) if isinstance(route, dict) else None,
            'passthroughs': [] if passthroughs is Ellipsis else records.hide(passthroughs),
            'templates': [records.hide(t) for t in read.values() if t], 'findings': findings, 'problems': problems}


# --- New records ------------------------------------------------------------------------------------------------

def blank(kind, opco, values):
    """A complete new record from the few values a person has to give."""
    ident = values.get(KEY[kind]) or ''
    if kind == 'route':
        prefix = config.route_prefix()
        return {'routeId': ident, 'uri': '', 'active': True, 'serviceNames': ['Archway'], 'order': 0,
                'filters': [{'name': 'RewritePath', 'args': {'_genkey_0': f'{prefix}/{ident}/(?<segment>.*)', '_genkey_1': '/$\\{segment}'}}],
                'metadata': {'connect-timeout': '5000', 'response-timeout': '5000', 'addPayloadInResponseHeaders': False, 'isVpnRoute': False,
                             'addDigitalSignature': False, 'addVerifySignature': False},
                'predicates': [{'name': 'Path', 'args': {'pattern': f'{prefix}/{ident}/**'}}], 'namespace': 'Billers'}
    if kind == 'passthrough':
        return {'name': '', 'serviceId': [config.service_id()] if config.service_id() else [], 'method': 'POST', 'domain': '', 'apiUrl': '', 'requestUrl': '', 'valid': True,
                'useRewritePathAsApiUrl': False, 'deleted': False, 'serviceUrlType': 'PUBLIC', 'appVersion': '1.0.0', 'buildNumber': '1', 'description': '',
                'usePassthroughDomain': False, 'skipReqBodyTransformation': False, 'skipResBodyTransformation': False, 'callMockApi': False, 'skipEncryption': False,
                'asyncLookupEnabled': False, 'serviceNames': ['Archway'], 'routeId': '', 'config': {}}
    if kind == 'template':
        return {'flowName': ident, 'tenantId': opco, 'url': '', 'httpMethod': 'POST', 'connectionType': 'REST', 'status': 'ENABLED', 'headers': {},
                'requestTransformationType': 'JSONTOJSON', 'requestTemplate': '', 'requestInput': '{}', 'idealRequestOutput': '',
                'responseTransformationType': None, 'responseTemplate': None, 'responsePayload': None, 'responseIdealResponse': None, 'requireValidation': False, 'downstreamName': 'Partner-aggregator',
                'serviceNames': [], 'namespace': 'Biller', 'application': [], 'connectionDetails': {}, 'reason': 'Created with Biller AI', 'version': '1.0'}
    return {'code': ident, 'name': '', 'categoryCode': '', 'routeId': '', 'formMappings': [], 'apiMappings': [], 'displayOrder': {}, 'acceptsAdhoc': False, 'catalogSupported': False,
            'childFlag': False, 'sendForApproval': False, 'dualPartnerFlag': False, 'customFlowSeqFlag': False, 'preCustomSeqApiFlag': False, 'popular': False,
            'defaultCurrency': countries.OPCOS[opco][1], 'supportedCurrency': [countries.OPCOS[opco][1]], 'paymentModes': [], 'paymentPartners': {}, 'flowSeq': {}, 'paymentSourceTxnFlowMapping': {}}


REQUIRED = {'biller': ('code', 'name'), 'route': ('routeId', 'uri'), 'passthrough': ('name', 'routeId', 'domain', 'apiUrl'), 'template': ('flowName', 'url')}


def problems_in(kind, body, opco):
    """Things that must be fixed before a record can be saved."""
    found = [f'Add {field}.' for field in REQUIRED[kind] if not str(body.get(field) or '').strip()]
    ident = str(body.get(KEY[kind]) or '')
    if kind != 'passthrough' and ident and not re.fullmatch(r'[\w.\-]{1,120}', ident):
        found.append(f'{KEY[kind]} can use letters, numbers, dots, dashes and underscores only.')
    for field in ({'route': ['uri'], 'passthrough': ['domain']}.get(kind) or []):
        if body.get(field) and not re.fullmatch(r'https?://[^\s/?#]+[^\s]*', str(body[field])):
            found.append(f'{field} must be a full address that starts with https://.')
    if kind == 'template' and not re.fullmatch(r'[A-Za-z0-9_\-]{1,20}', str(body.get('tenantId') or '')):
        found.append('Add tenantId, such as the country code.')
    return found


def advice(kind, before, body, opco=''):
    """Worth knowing before confirming, without blocking."""
    found = []
    metadata = body.get('metadata') or {}
    if kind == 'template' and body.get('tenantId') and opco and str(body['tenantId']).upper() != opco:
        found.append(f"Its tenantId is {body['tenantId']}, but it is saved in {countries.name(opco)}. Check that this is intended.")
    if kind == 'route' and str(body.get('uri', '')).startswith('http://'):
        found.append('This route calls the partner over plain HTTP.')
    if kind == 'route' and isinstance(metadata, dict) and ((metadata.get('sslCertificatesConfig') or {}).get('skipHostCertificateVerification')) is True:
        found.append('This route does not check the partner’s certificate.')
    if kind == 'route' and before and before.get('active') is not False and body.get('active') is False:
        found.append('Switching this route off stops every biller that uses it.')
    if kind == 'biller' and before and before.get('status') != 'DISABLED' and body.get('status') == 'DISABLED':
        found.append('Customers will not be able to pay this biller while it is disabled.')
    if kind == 'biller' and body.get('retryAllowed') and (not before or records.diff(before.get('retryConfigDetails'), body.get('retryConfigDetails')) or not before.get('retryAllowed')):
        found.append('Retries are on. Make sure the partner rejects duplicate payments.')
    if kind == 'biller' and not before and not body.get('apiMappings'):
        found.append('No APIs are connected yet. Add them after the pass-throughs exist.')
    return found


def draft_create(kind, opco, body, typed=None):
    """A new record as it would be sent. `typed`: what a person just entered for it. A key in that is in no record yet, so it has to travel back with the confirmation."""
    whole, body = body, records.hide(body)
    shown = dict(records.leaves(body))
    for path, value in records.leaves(typed or {}):
        if shown.get(path) == records.HIDDEN and value not in (None, '', records.HIDDEN):
            body = records.put(body, path, records.get(whole, path))
    return {'action': 'create', 'kind': kind, 'opco': opco, 'params': _params(kind, body), 'body': body,
            'changes': [], 'fingerprint': '', 'missing': problems_in(kind, body, opco), 'warnings': advice(kind, None, body, opco)}


def _params(kind, body):
    """How a new record is found again once it is saved."""
    params = {'id': str(body.get(KEY[kind]) or body.get('name') or ''), 'routeId': str(body.get('routeId') or '')}
    if kind == 'template' and body.get('tenantId'):
        params['tenantId'] = str(body['tenantId'])
    return params


def draft_update(kind, opco, params, body):
    """Compare an edited record with the live one. Nothing is sent."""
    live = fetch(kind, opco, params)
    try:
        wanted = records.restore(body, live)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    changes = records.diff(live, wanted)
    if any(c['path'] == KEY[kind] for c in changes):
        raise HTTPException(422, f'{KEY[kind]} identifies this {NOUN[kind]} and cannot be changed. Create a copy instead.')
    shown = records.hide(wanted)
    hidden = {c['path'] for c in changes} - {c['path'] for c in records.diff(records.hide(live), shown)}
    for c in changes:
        if c['path'] in hidden:
            c['before'], c['after'] = records.HIDDEN, 'a new hidden value'
        elif c['before'] is not None or c['after'] is not None:
            c['before'], c['after'] = (dict(records.leaves(records.hide(live))).get(c['path'], c['before']), dict(records.leaves(shown)).get(c['path'], c['after']))
    # A newly typed password has to travel back with the confirmation, so it stays in the body.
    kept = shown
    for path in hidden:
        kept = records.put(kept, path, records.get(wanted, path))
    return {'action': 'update', 'kind': kind, 'opco': opco, 'params': params, 'body': kept, 'changes': changes, 'fingerprint': records.fingerprint(live),
            'missing': problems_in(kind, wanted, opco) if kind != 'passthrough' else [], 'warnings': advice(kind, live, wanted, opco)}


def copy_of(kind, record, opco, ident):
    """A new record for another country or name, without anything the organisation's systems assign."""
    old = str(record.get(KEY[kind]) or '')
    body = records.unmanaged(records.hide(record))
    if kind == 'passthrough':
        body['name'] = ident or body.get('name')
    else:
        body[KEY[kind]] = ident or old
    if 'tenantId' in body:
        body['tenantId'] = opco
    notes = []
    if kind == 'route' and ident and ident != old:
        body = _replace(body, f'/{old}/', f'/{ident}/')
    if kind == 'biller':
        linked = sum(bool(m.get('passthroughId')) for m in body.get('apiMappings') or [] if isinstance(m, dict))
        body['defaultCurrency'] = countries.OPCOS[opco][1]
        if body.get('supportedCurrency'):
            body['supportedCurrency'] = [countries.OPCOS[opco][1]]
        if linked:
            notes.append(f'{linked} APIs still point to the original pass-throughs. Create those first, then change each passthroughId.')
    if any(value == records.HIDDEN for _, value in records.leaves(body)):
        notes.append('Passwords are not copied. Replace every hidden value before you confirm.')
    return body, notes


def _replace(value, old, new):
    if isinstance(value, dict):
        return {k: _replace(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace(v, old, new) for v in value]
    return value.replace(old, new) if isinstance(value, str) else value


# --- Confirmed changes --------------------------------------------------------------------------------------------

def apply(request, user, db, auuid):
    """Send a confirmed draft, then read the record back to see what was really saved."""
    kind, opco, params, body = request.kind, request.opco, dict(request.params), request.body
    if not config.writes_allowed():
        raise HTTPException(422, 'Changes are switched off in this environment. Set ESB_ALLOW_WRITES=true to allow them.')
    label = f"{NOUN[kind]} “{params.get('id') or body.get(KEY[kind]) or body.get('name')}” in {countries.name(opco)}"
    live = None
    if request.action == 'update':
        live = fetch(kind, opco, params)
        if records.fingerprint(live) != request.fingerprint:
            raise HTTPException(409, f'Someone changed this {NOUN[kind]} after you opened it. Open it again, then repeat your change.')
        try:
            body = records.restore(body, live)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not records.diff(live, body):
            raise HTTPException(422, 'Nothing is different from the live record.')
        if kind == 'passthrough':
            sent = {PASSTHROUGH_UPDATE.get(k, k): v for k, v in body.items()}
        else:
            sent = body
        ids = {'id': live.get('id') or params.get('id'), 'code': params.get('id')}
    else:
        body = _uncovered(kind, body, getattr(request, 'keys', None), getattr(request, 'source', None))
        wrong = problems_in(kind, body, opco)
        if any(value == records.HIDDEN for _, value in records.leaves(body)):
            wrong.append('Replace the hidden values.')
        if wrong:
            raise HTTPException(422, ' '.join(wrong))
        ident = body.get(KEY[kind]) or body.get('name')
        params = _params(kind, body)
        try:
            fetch(kind, opco, params)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
        else:
            raise HTTPException(409, f'There is already a {NOUN[kind]} “{ident}” in {countries.name(opco)}. Open it to change it.')
        sent, ids = body, {}
    done = 'Updated' if request.action == 'update' else 'Created'
    try:
        call(f'{kind}.{request.action}', opco, ids=ids, body=sent)
    except NotFound:
        _audit(request, user, db, auuid, live, body, f'{label} was not saved', False)
        raise HTTPException(502, 'The organisation API did not recognise this address or record, so nothing was saved.') from None
    except HTTPException as exc:
        _audit(request, user, db, auuid, live, body, f'{label}: {exc.detail}', False)
        raise
    saved, unsaved, note = None, [], ''
    try:
        saved = fetch(kind, opco, params)
        # Only what was asked for is checked; ids, versions and dates are expected to move.
        now = {path.lower(): value for path, value in records.leaves(saved)}
        asked = records.diff(live, body) if live else [{'path': p, 'after': v} for p, v in records.leaves(body) if v not in (None, '', [], {})]
        unsaved = [c['path'] for c in asked if c['after'] is not None and str(now.get(c['path'].lower())) != str(c['after'])]
        if unsaved:
            note = 'The API accepted this, but these values are not in the saved record: ' + ', '.join(unsaved[:8]) + ('…' if len(unsaved) > 8 else '') + '.'
    except HTTPException as exc:
        note = f'The API accepted this, but the record could not be read back: {exc.detail}'
        if kind == 'biller' and body.get('sendForApproval') or exc.status_code == 404:
            note += ' It may be waiting for approval.'
    _learn(kind, opco, saved or body, user, db)
    activity.step('esb.saved', f'{auuid}: {done.lower()} {label}' + (f', with {len(unsaved)} values not confirmed' if unsaved else ''))
    _audit(request, user, db, auuid, live, body, f'{done} {label}', True, unsaved)
    return {'kind': 'saved', 'agent': kind, 'opco': opco, 'params': params, 'record': records.hide(saved) if saved else None, 'unsaved': unsaved, 'note': note,
            'reply': f'{done} {label}.' + (f' {note}' if note else ' I read it back and everything was saved.')}


def _uncovered(kind, body, *origins):
    """A copy with its hidden values, from the records it was made of. What none of them has stays hidden."""
    for origin in origins:
        if origin is None or not any(value == records.HIDDEN for _, value in records.leaves(body)):
            continue
        there = dict(records.leaves(fetch(kind, origin.opco, {'id': origin.id, 'tenantId': origin.tenantId})))
        for path, value in records.leaves(body):
            if value == records.HIDDEN and there.get(path) not in (None, '', records.HIDDEN):
                body = records.put(body, path, there[path])
    return body


def _learn(kind, opco, record, user, db):
    """A saved template was looked at by a person, so how it maps is remembered at once. Saving never fails because of it."""
    if kind != 'template':
        from app.biller_ai import finder
        try:
            finder.note(db, kind, opco, record)
        except Exception as exc:
            exception_event('app.biller_ai.service.note', exc, handled=True)
            db.rollback()
        return
    from app.biller_ai import learning
    from app.services import template_work
    try:
        learning.learn_saved(db, opco, record)
        template_work.remember_record(record, user, db)
    except Exception as exc:
        exception_event('app.biller_ai.service.learn', exc, handled=True)
        db.rollback()


def _audit(request, user, db, auuid, live, body, summary, success, unsaved=()):
    """Who changed what, and how it was before. Passwords are hidden here too."""
    changes = records.diff(records.hide(live), records.hide(body)) if live else []
    ControlRoomService(PostgresControlRoomRepository(db)).record_turn(
        user_id=user.id, message=f'{request.action} {request.kind}', agent_name=AGENTS[request.kind], result_message=summary[:1000], task_type='BILLER_AI_CHANGE',
        success=success, confidence=None, result_data={'by': auuid, 'action': request.action, 'kind': request.kind, 'opco': request.opco, 'params': dict(request.params),
                                                       'changes': changes[:200], 'unsaved': list(unsaved), **({'before': records.hide(live)} if live and success else {})})


# --- What was changed -----------------------------------------------------------------------------------------------

def _events(user, db, *where, most=50):
    from sqlalchemy import select
    from app.control_room.db_models import ActivityEventModel as Event
    return db.scalars(select(Event).where(Event.user_id == user.id, Event.event_type == 'BILLER_AI_CHANGE', *where).order_by(Event.id.desc()).limit(most)).all()


def _said(*path):
    """A value inside the details of a change, to search by."""
    from app.control_room.db_models import ActivityEventModel as Event
    return Event.details_json[path if len(path) > 1 else path[0]].as_string()


def _told(event, *keys):
    details = event.details_json or {}
    return {'id': event.id, 'at': event.created_at.isoformat() + 'Z', 'agent': event.agent_name, 'summary': event.summary, 'ok': event.status == 'COMPLETED', 'back': bool(details.get('before')),
            **{k: details.get(k) for k in ('action', 'kind', 'opco', 'params', *keys)}}


def history(user, db, auuid):
    """The changes this person made."""
    return [_told(e, 'changes') for e in _events(user, db, _said('by') == auuid)]


def latest(user, db, most=8):
    """What was changed last in the organisation's systems from here, by anyone."""
    return [_told(e, 'by') for e in _events(user, db, most=most * 2) if e.status == 'COMPLETED'][:most]


def changes_of(user, db, kind, opco, params):
    """Every change of one record that was saved from here, whoever made it, the latest first. The lines of a template that changed are in `lines`."""
    from app.services import template_work
    tenant = params.get('tenantId') or opco
    found = []
    for event in _events(user, db, _said('kind') == kind, _said('opco') == opco, _said('params', 'id') == params.get('id', '')):
        if ((event.details_json.get('params') or {}).get('tenantId') or opco) != tenant:
            continue
        told, texts = _told(event, 'by', 'changes'), {**{fields[0]: side for side, fields in sculpt.SIDES.items()}, 'url': 'url'}
        # A plain address is one value like the others. One that is filled at run time is code.
        code = [c for c in told['changes'] or [] if kind == 'template' and c['path'] in texts and (c['path'] != 'url' or is_code(f"{c.get('before')}{c.get('after')}"))]
        told['lines'] = {texts[c['path']]: template_work.lines(str(c.get('before') or ''), str(c.get('after') or '')) for c in code}
        told['changes'] = [c for c in told['changes'] or [] if c not in code]
        found.append(told)
    return found


def as_it_was(user, db, change):
    """A record as it was before this change, to look at and then save like any other change. Nothing is sent."""
    from app.control_room.db_models import ActivityEventModel as Event
    event = next(iter(_events(user, db, Event.id == change)), None)
    details = event.details_json if event else {}
    if not details.get('before'):
        raise HTTPException(404, 'How it was before this change was not kept, so it cannot be put back from here.')
    live = fetch(details['kind'], details['opco'], details['params'])
    return {'kind': details['kind'], 'opco': details['opco'], 'params': details['params'], 'record': records.as_before(details['before'], records.hide(live))}
