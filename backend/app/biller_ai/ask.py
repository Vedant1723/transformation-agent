"""Run an intent: read, compare, or prepare a draft."""
import re

from fastapi import HTTPException

from app.biller_ai import countries, finder, prompts, records, sculpt, service
from app.biller_ai.service import KEY, NOUN
from app.core import activity
from app.services import template_questions

HELP = {'kind': 'help', 'reply': 'I work on billers, routes, pass-throughs and Sculpt templates in every country. Reads run straight away. Changes are shown first, and nothing is saved until you confirm.'}


def ask(request, db=None):
    taught = None if request.pending else template_questions.about_freemarker(request.prompt)
    if taught:
        return {'kind': 'note', 'reply': taught['title'], 'taught': taught}
    if request.pending and not prompts.is_request(request.prompt):
        intent = prompts.answer(request.prompt, request.pending.model_dump())
    else:
        intent = prompts.parse(request.prompt, request.opco or '', request.context.model_dump() if request.context else None)
    if intent.get('kind') == 'question' and db is not None and intent.get('pending', {}).get('need') in ('kind', 'id', 'opco') and intent['pending']['intent'].get('action') != 'create' and (name := intent['pending']['intent'].get('name') or intent['pending']['intent'].get('id')):
        intent = _named(name, intent, db)
    if intent.get('kind') == 'question' and 'pending' in intent:
        activity.step('agent.question', f"Asked: {intent['reply']}")
        return intent
    activity.step('agent.understood', f"Understood: {intent['action']} {intent.get('kind') or ''} {'in ' + ', '.join(intent['opcos']) if intent.get('opcos') else ''}".rstrip())
    # "Open template X in Transform": read and test it, then the UI opens it in the transformation workbench.
    studio = (intent.get('kind') == 'template' and intent['action'] in ('read', 'update') and not intent.get('changes')
              and re.search(r'\b(transform|transformation|workbench|studio)\b', request.prompt, re.I))
    if studio:
        intent = {**intent, 'action': 'read'}
    answer = run(intent, db)
    if studio and answer.get('kind') == 'record':
        answer['open'] = 'studio'
        answer['reply'] += ' Opening it in Transform.'
    return answer


def _alike(kind, name, opco, db):
    """Records that someone may mean by this name, the likeliest first. demo-power-tz means demo-power-ke in Kenya."""
    code = next((c for c in countries.OPCOS if c != opco and re.search(rf'(?i)(?:^|[-_.]){c}(?:$|[-_.])', name)), None) if opco else None
    here = re.sub(rf'(?i)(^|[-_.]){code}(?=$|[-_.])', lambda m: m[1] + opco.lower(), name) if code else name
    items = [i for i in finder.find(db, here, opco, kind or '')['items'] if (not kind or i['kind'] == kind) and (not opco or i['opco'] == opco)]
    return [i for i in items if i['id'].lower() == here.lower()] or items


def _option(item):
    return f"{item['id']} ({item['kind']}, {countries.name(item['opco'])})"


def _named(name, asked, db):
    """A question that the search can answer: which record is “demo power”?"""
    intent = dict(asked['pending']['intent'])
    found = _alike(intent.get('kind') if intent.get('kind') in ('biller', 'route', 'template') else None, name, (intent.get('opcos') or [''])[0], db)
    if not found:
        return asked if not intent.get('name') else {'action': 'note', 'reply': f"I found nothing called “{name}”" + (f" in {countries.name(intent['opcos'][0])}" if intent.get('opcos') else '') + '. Check the spelling, or name the country.'}
    if len(found) == 1 or found[0]['name'].lower() == name.lower() != found[1]['name'].lower():
        pick = found[0]
        return prompts.complete({**intent, 'kind': pick['kind'], 'id': pick['id'], 'opcos': [pick['opco'], *intent['opcos'][1:]], 'tenantId': pick.get('tenantId') or intent.get('tenantId', '')})
    return prompts.question('Which one do you mean?', 'pick', intent, [_option(i) for i in found[:8]])


def run(intent, db=None):
    """Do what was asked. A name that does not exist is looked up, so that nobody has to know the exact code."""
    if intent['action'] == 'note':
        return {'kind': 'note', 'reply': intent['reply']}
    try:
        return _run(intent, db)
    except HTTPException as exc:
        kind, ident = intent.get('kind'), intent.get('id')
        if exc.status_code != 404 or db is None or kind not in ('biller', 'route', 'template') or not ident:
            raise
        found = [i for i in _alike(kind, ident, intent['opcos'][0], db) if i['id'] != ident]
        if not found:
            raise
        if len(found) > 1:
            return prompts.question(f'{exc.detail} Did you mean one of these?', 'pick', intent, [_option(i) for i in found[:8]])
        answer = _run({**intent, 'id': found[0]['id'], 'tenantId': found[0].get('tenantId') or intent.get('tenantId', '')}, db)
        return {**answer, 'reply': f"{exc.detail} I took {found[0]['name']} instead. {answer['reply']}"}


def _run(intent, db=None):
    action, kind = intent['action'], intent.get('kind')
    if action == 'help':
        return HELP
    if action == 'delete':
        return {'kind': 'note', 'reply': 'I cannot delete records, because your organisation has no delete API in the collection. You can disable the record instead.'}
    if action == 'unknown':
        return {**HELP, 'reply': 'I did not understand that. Name a biller, route, pass-through or template and a country, such as “fetch biller demo-power from Kenya”.'}
    opco, ident = intent['opcos'][0], intent['id']
    place = countries.name(opco)
    if action == 'search':
        found = service.search_templates(opco, ident)
        words = f' matching “{ident}”' if ident else ''
        return {'kind': 'list', 'agent': 'template', 'of': 'template', 'opco': opco, 'items': found['items'], 'routeId': '', 'total': found['total'], 'query': ident,
                'reply': (f"{found['total']} template{'' if found['total'] == 1 else 's'}{words} in {place}" + (f", showing the first {len(found['items'])}." if found['total'] > len(found['items']) else '.'))
                if found['items'] else f'No templates{words} were found in {place}.'}
    if kind == 'category':
        items = service.listing('category', opco, {})
        return {'kind': 'list', 'agent': 'biller', 'of': 'category', 'opco': opco, 'items': records.hide(items), 'reply': f"{len(items)} biller categor{'y' if len(items) == 1 else 'ies'} in {place}." if items else f'No biller categories were found in {place}.'}
    if action == 'list' and kind == 'biller' and not intent['category']:
        rows, _, loading, problem, _ = finder.billers(db, opco, wait=25)
        if problem and not rows:
            raise HTTPException(502, problem)
        items = [{'code': r['code'], 'name': r['name'], 'categoryCode': r['category'], 'status': r['status'], 'routeId': r['routeId']} for r in sorted(rows, key=lambda r: (r['name'] or r['code']).lower())]
        return {'kind': 'list', 'agent': 'biller', 'of': 'biller', 'opco': opco, 'items': items[:300], 'total': len(items),
                'reply': f"{len(items)} biller{'' if len(items) == 1 else 's'} in {place}" + (', and more are still being read.' if loading else '.') if items else f'No billers were found in {place}.'}
    if action == 'list' and kind == 'biller':
        items = service.listing('biller', opco, {'category': intent['category']})
        return {'kind': 'list', 'agent': 'biller', 'of': 'biller', 'opco': opco, 'items': records.hide(items), 'reply': f"{len(items)} biller{'' if len(items) == 1 else 's'} in category {intent['category']} in {place}." if items else f"No billers were found in category {intent['category']} in {place}."}
    if intent.get('owner') == 'biller' and kind in ('route', 'passthrough'):
        biller = service.fetch('biller', opco, {'id': ident})
        if not biller.get('routeId'):
            return {'kind': 'note', 'reply': f'Biller “{ident}” in {place} has no route.'}
        ident = biller['routeId']
        intent = {**intent, 'id': ident, 'owner': 'route'}
    if kind == 'passthrough' and action in ('read', 'list') and (intent.get('owner') == 'route' or not intent.get('routeId')):
        items = service.listing('passthrough', opco, {'routeId': ident})
        return {'kind': 'list', 'agent': 'passthrough', 'of': 'passthrough', 'opco': opco, 'routeId': ident, 'items': records.hide(items),
                'reply': f"{len(items)} pass-through{'' if len(items) == 1 else 's'} on route {ident} in {place}." if items else f'No pass-throughs were found on route “{ident}” in {place}.'}
    params = {'id': ident, 'routeId': intent.get('routeId', '')}
    if kind == 'template' and intent.get('tenantId'):
        params['tenantId'] = intent['tenantId']
    if action == 'create':
        return create(intent, opco)
    if action == 'compare':
        return compare(kind, intent['opcos'][:2], params, db)
    if action == 'copy':
        return copy(intent, params)
    if action in ('update', 'enable', 'disable'):
        return update(intent, params)
    if kind == 'biller':
        data = service.trace(opco, ident)
        apis = len({m.get('apiName') for m in data['biller'].get('apiMappings') or []})
        serious = sum(f['level'] == 'bad' for f in data['findings'])
        return {'kind': 'trace', 'agent': 'biller', 'opco': opco, 'params': params, **data,
                'reply': f"{data['biller'].get('name') or ident} in {place}: {apis} API{'' if apis == 1 else 's'}, {len(data['passthroughs'])} pass-through{'' if len(data['passthroughs']) == 1 else 's'}"
                         f"{', ' + str(serious) + (' problem' if serious == 1 else ' problems') if serious else ''}."}
    record = service.fetch(kind, opco, params)
    answer = {'kind': 'record', 'agent': kind, 'opco': opco, 'params': params, 'record': records.hide(record), 'reply': f'{NOUN[kind].capitalize()} “{ident}” in {place}' + (f", tenant {params['tenantId']}." if params.get('tenantId') and params['tenantId'] != opco else '.')}
    if kind == 'template':
        # Every template that is read is also tried with its own samples.
        answer['tests'] = sculpt.test(record)
        answer['reply'] += ' ' + sculpt.summary(answer['tests'])
    return answer


def create(intent, opco):
    kind, values = intent['kind'], {}
    if intent['id']:
        values[KEY[kind] if kind != 'passthrough' else 'name'] = intent['id']
    body = service.blank(kind, opco, values)
    name = intent.get('name') or ''
    if kind == 'biller' and name:
        body['name'] = name
    if kind == 'passthrough':
        body['name'] = intent['id'] if intent.get('owner') != 'route' else ''
        body['routeId'] = intent['id'] if intent.get('owner') == 'route' else intent.get('routeId', '')
    unknown, address = [], ''
    for field, value in intent['changes']:
        paths = records.resolve(field, body, kind)
        if kind == 'biller' and re.match(r'https?://', value):
            address = value  # Of the partner. The form makes a route for it, together with the biller.
            continue
        if kind == 'passthrough' and (whole := re.fullmatch(r'(https?://[^/\s]+)(/\S+)', value)):
            body.update(domain=whole[1], apiUrl=whole[2], requestUrl=whole[2])
            continue
        if re.match(r'https?://', value) and not paths:
            paths = ['uri' if kind == 'route' else 'domain' if kind == 'passthrough' else 'url']
        if len(paths) != 1 or paths[0] not in dict(records.leaves(body)):
            unknown.append(field)
            continue
        try:
            body = records.put(body, paths[0], records.typed(value, records.get(body, paths[0]), paths[0]))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    draft = {**service.draft_create(kind, opco, body), 'name': name, 'address': address}
    if unknown:
        draft['warnings'].append('I could not place: ' + ', '.join(unknown) + '. Set it in the form.')
    return {'kind': 'draft', 'agent': kind, 'draft': draft, 'reply': f"New {NOUN[kind]} for {countries.name(opco)}. " + ('Fill in what is missing, then confirm.' if draft['missing'] else 'Check it, then confirm.')}


def update(intent, params):
    kind, opco = intent['kind'], intent['opcos'][0]
    if kind == 'passthrough' and not params['routeId']:
        return prompts.question('Which route is this pass-through on?', 'routeId', intent)
    live = service.fetch(kind, opco, params)
    changes = list(intent['changes'])
    if intent['action'] != 'update':
        on = intent['action'] == 'enable'
        field = next((f for f in (('status',) if kind in ('biller', 'template') else ('active', 'valid')) if f in live), None)
        if not field:
            return {'kind': 'note', 'reply': f'This {NOUN[kind]} has no on or off setting.'}
        changes = [[field, 'true' if on else 'false']]
    if not changes:
        return {'kind': 'record', 'agent': kind, 'opco': opco, 'params': params, 'record': records.hide(live), 'editing': True,
                'reply': f'Here is {NOUN[kind]} “{params["id"]}” in {countries.name(opco)}. Click a value to change it, or tell me what to set.'}
    wanted = live
    for i, (field, value) in enumerate(changes):
        paths = records.resolve(field, live, kind)
        if not paths:
            return prompts.question(f'I cannot find “{field}” in this {NOUN[kind]}. Which field do you mean?', f'field:{i}', intent)
        if len(paths) > 1:
            return prompts.question(f'“{field}” could be several fields. Which one?', f'field:{i}', intent, paths)
        try:
            new = records.typed(value, records.get(live, paths[0]), paths[0])
        except ValueError as exc:
            return prompts.question(str(exc), f'value:{i}', intent)
        wanted = records.put(wanted, paths[0], new)
    draft = service.draft_update(kind, opco, params, wanted)
    if not draft['changes']:
        return {'kind': 'record', 'agent': kind, 'opco': opco, 'params': params, 'record': records.hide(live), 'reply': 'It already has that value, so there is nothing to change.'}
    count = len(draft['changes'])
    return {'kind': 'draft', 'agent': kind, 'draft': draft, 'record': records.hide(live), 'reply': f"{count} change{'' if count == 1 else 's'} to {NOUN[kind]} “{params['id']}” in {countries.name(opco)}. Nothing is saved yet."}


def compare(kind, opcos, params, db=None):
    def read(opco):
        try:
            return service.fetch(kind, opco, params)
        except HTTPException as exc:
            # The same biller usually has the code of its country in its name.
            found = _alike(kind, params['id'], opco, db) if exc.status_code == 404 and db is not None else []
            if len(found) != 1:
                raise
            return service.fetch(kind, opco, {**params, 'id': found[0]['id'], **({'tenantId': found[0]['tenantId']} if found[0].get('tenantId') else {})})
    left, right = read(opcos[0]), read(opcos[1])
    names = list(dict.fromkeys(str(record.get(KEY[kind]) or params['id']) for record in (left, right)))
    here, there = countries.name(opcos[0]), countries.name(opcos[1])
    all_, places = records.compare(records.hide(left), records.hide(right)), [(code, countries.name(code), countries.OPCOS[code][1]) for code in opcos]
    # The country, its currency and the IDs of its system differ everywhere. What else differs is what someone wants to know.
    usual = [change for change in all_ if opcos[0] != opcos[1] and records.of_the_country(change, *places)]
    changes = [change for change in all_ if change not in usual]
    more = f" {len(usual)} more {'is' if len(usual) == 1 else 'are'} only the country, its currency and IDs of its systems." if usual else ''
    said = f"{len(changes)} difference{'' if len(changes) == 1 else 's'} between {here} and {there}." if changes else f'{here} and {there} are set up the same way.' if usual else f'{here} and {there} match.'
    return {'kind': 'compare', 'agent': kind, 'opcos': opcos, 'params': params, 'changes': changes, 'usual': usual, 'reply': f"{NOUN[kind].capitalize()} “{'” and “'.join(names)}”: {said}{more}"}


def copy(intent, params):
    kind, opcos = intent['kind'], intent['opcos']
    source, target = opcos[0], opcos[-1]
    if source == target and not intent['copyId']:
        return prompts.question('What should the copy be called?', 'copyId', intent)
    to = [opco for opco in opcos[1:] if opco != source] if kind == 'template' else []
    # The page prepares every country at once, with what has to be different there. See services/replicate.py.
    several = {'replicate': {'opco': source, 'params': params, 'to': to, 'name': intent['copyId']}} if to else {}
    if len(to) > 1:
        return {'kind': 'note', 'reply': f"“{params['id']}” from {countries.name(source)} for {', '.join(map(countries.name, to))}.", **several}
    body, notes = service.copy_of(kind, service.fetch(kind, source, params), target, intent['copyId'])
    draft = service.draft_create(kind, target, body)
    draft['warnings'] += notes
    return {**several, 'kind': 'draft', 'agent': kind, 'draft': draft, 'reply': f"Copy of {NOUN[kind]} “{params['id']}” from {countries.name(source)} for {countries.name(target)}. Check it, then confirm."}
