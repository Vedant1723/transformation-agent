"""The complete onboarding record of a biller, from a contract that was read.

onboarding_rules.json says for every value what it is: the same for every biller, something that the contract has to say, or worked out from it. The rules are data, so a
person can read and change them. What the contract does not say stays empty and is asked for. Nothing is invented, and no secret of a contract is written into the record.
"""
import copy
import functools
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import ValidationError

from app.biller_ai import config, countries, sculpt
from app.core.observability import traced
from app.freemarker.explain import Story
from app.schemas.onboarding import OnboardRequest
from app.services import onboarding, own_format, template_work
from app.transformations import document_sequence, matching
from app.transformations.meaning import words

PRESETS = ('LookupDetails', 'ProcessTxn', 'TxnStatus', 'CreateAccount', 'AccountStatus')
LOOKUP, PAY, STATUS, REVERSE = 'LookupDetails', 'ProcessTxn', 'TxnStatus', 'ReverseTxn'
YES, NO = {'true', 'yes', 'y', 'enabled', 'allowed', 'on'}, {'false', 'no', 'n', 'disabled', 'not allowed', 'off'}
NOTHING = {'', '-', 'n/a', 'na', 'none', 'null', 'tbd', 'tbc', 'to be confirmed', 'to be provided', 'not specified'}
SETUP = '<#assign body = JsonUtils.getJsonAsMap(input)>'
OURS = re.compile(r'\b(?:orderDetails|customerParameters|customerReferenceNo|payer|payee|txn)(?:\.\w+)*\b')
AMOUNT = 'payer.txnAmount.total'
REPEATED = 'additionalInfo.lookupRequest'


@functools.lru_cache(maxsize=1)
def rules():
    return json.loads(Path(__file__).with_name('onboarding_rules.json').read_text(encoding='utf-8'))


class Report:
    """Where each value came from. missing: a person has to give it. confirm: there is a value, and somebody has to look at it.
    later: the partner wants it, and it is set up outside of this record for now."""
    def __init__(self):
        self.missing, self.confirm, self.later, self.contract, self.derived, self.defaults = [], [], [], [], [], []

    def ask(self, field, why, suggestion=None):
        self.missing.append({'field': field, 'why': why, **({'suggestion': suggestion} if suggestion not in (None, '', []) else {})})

    def check(self, field, why, value=None):
        item = {'field': field, 'why': why, **({'value': value} if value is not None else {})}
        if item not in self.confirm:
            self.confirm.append(item)

    def out(self):
        return {'complete': not self.missing, 'missing': self.missing, 'confirm': self.confirm, 'later': self.later, 'fromContract': self.contract, 'derived': self.derived, 'defaults': self.defaults}


def _made(section, given):
    """One part of the record with every key in its place. given: the values that are not the same for everybody."""
    known = rules()[section]
    if strange := set(given) - set(known):
        raise KeyError(f'{section}: {sorted(strange)}')
    return {key: given[key] if key in given else copy.deepcopy(rule.get('value')) for key, rule in known.items()}


def _split(name):
    """LookupDetails1 is Lookup and Details1, bank_code is bank and code. Nothing in them is changed."""
    return re.findall(r'(?:[A-Z]+(?![a-z])|[A-Z]?[a-z]+)\d*|\d+', str(name))


def _plain(text):
    return re.sub(r'[^a-z0-9]', '', str(text).lower())


def _said(settings, names):
    """(name of the setting, its value) for the first of these names that the contract has."""
    for name in names or ():
        for key, value in settings.items():
            if _plain(key) == _plain(name):
                value = value.get('UAT') if isinstance(value, dict) else value
                if str(value or '').strip().lower() not in NOTHING:
                    return key, str(value).strip()
    return '', ''


def _vocabulary(text, kind):
    """(the codes that a text names, the parts of it that no code is known for)"""
    known, found, left = rules()['words'][kind], [], []
    for part in filter(None, (one.strip() for one in re.split(r'[,;/|\n]|\band\b', text))):
        mine = [code for code, spoken in known.items() if any(re.search(rf'\b{re.escape(one)}\b', part.lower()) for one in (code.lower(), *spoken))]
        found += [code for code in mine if code not in found]
        if not mine:
            left.append(part)
    return found, left


def _read(text, rule):
    """(value, what is not clear about it) of a setting of the contract. None: it cannot be used."""
    how, allowed = rule.get('read'), rule.get('allowed')
    if how == 'yesno':
        word = text.lower().strip('. ')
        return (True, '') if word in YES else (False, '') if word in NO else (None, f'The contract says “{text}”, and this is yes or no')
    if how == 'direction':
        found = [one for one in ('PUSH', 'PULL') if re.search(rf'\b{one}\b', text.upper())]
        return (found, '') if found else (None, f'The contract says “{text}”, and this is PUSH or PULL')
    if how in ('channels', 'modes'):
        found, left = _vocabulary(text, how)
        return found or None, f'The contract also names “{", ".join(left)}”, and no code of ours is known for it' if left else ''
    if how == 'digits':
        digits = re.sub(r'[\s+()-]', '', text)
        return (digits, '') if digits.isdigit() else (None, f'The contract says “{text}”, and this is a number')
    if how == 'list':
        return [one for one in re.split(r'[,;/\s]+', text) if one], ''
    if how == 'code':
        return (text, '') if re.fullmatch(r'[\w.-]+', text) else (None, f'The contract says “{text}”, and that is not one code')
    value = re.sub(r'[\s-]+', '_', text.upper()) if how == 'upper' or allowed else text
    if allowed and value not in allowed:
        return None, f'The contract says “{text}”, and this is one of {", ".join(allowed)}'
    return value, ''


def _sentence(text):
    return text if text.rstrip().endswith(('.', '?', '!')) else f'{text.rstrip()}.'


def code_of(name):
    return re.sub(r'[^a-z0-9]+', '-', str(name).lower()).strip('-')[:40]


def _settings(document, answers, opco, report):
    """The values of the biller itself: the answers of a person first, then the contract, then what is the same for everybody."""
    settings, made = document.get('settings') or {}, {}
    if document.get('partner') and not _said(settings, ['Biller Name', 'Partner name'])[1]:
        settings = {**settings, 'Biller Name': document['partner']}
    for key, rule in rules()['biller'].items():
        if rule['kind'] == 'system':
            continue
        if key in answers:
            made[key] = answers[key]
            continue
        name, text = _said(settings, rule.get('said'))
        value, doubt = _read(text, rule) if text else (None, '')
        if value is not None:
            made[key] = value
            report.contract.append({'field': key, 'value': value, 'said': f'{name}: {text}'})
            if doubt:
                report.check(key, doubt + '.', value)
        elif rule.get('required'):
            report.ask(key, (doubt or 'The contract does not say it') + '.' + (f' {rule["note"]}' if rule.get('note') else ''), [one.strip() for one in re.split(r'[,/]', text)] if text and doubt else rule.get('allowed'))
        elif rule['kind'] == 'default':
            report.defaults.append({'field': key, 'value': rule['value'], **({'note': rule['note']} if rule.get('note') else {})})
            if doubt:
                report.check(key, f'{doubt}. The usual value is used.', rule['value'])
        elif doubt:
            report.check(key, doubt + '.')
    if not made.get('code') and made.get('name'):
        made['code'] = code_of(made['name'])
        report.check('code', 'The contract gives no code. It was made from the name.', made['code'])
    if made.get('code') and not re.fullmatch(r'[\w.-]{1,60}', str(made['code'])):
        raise HTTPException(422, f'“{str(made["code"])[:60]}” cannot be the code of a biller. It can use letters, numbers, dots, dashes and underscores.')
    currency = countries.OPCOS[opco][1]
    if (made.get('defaultCurrency') or currency) != currency:
        report.check('defaultCurrency', f'The currency of {countries.name(opco)} is {currency}, and the contract says {made["defaultCurrency"]}. Is it the right country?', made['defaultCurrency'])
    if not made.get('defaultCurrency'):
        made['defaultCurrency'] = currency
        report.derived.append({'field': 'defaultCurrency', 'value': currency, 'how': rules()['biller']['defaultCurrency']['how']})
    return made, settings


# ------------------------------------------------------------------ the APIs

def _leaves(value, path=()):
    if isinstance(value, dict):
        for key, one in value.items():
            yield from _leaves(one, (*path, str(key)))
    elif isinstance(value, list):
        for one in value[:1]:
            yield from _leaves(one, (*path, '[]'))
    else:
        yield path, value


def _keys(side):
    payload = (side or {}).get('payload')
    return {_plain(path[-1]) for path, _ in _leaves(payload) if path and path[-1] != '[]'}


def _by_words(operation):
    """The name that live billers use for an API which none of our standard ones is, or ''."""
    says = ' '.join(words(operation['name'])) + ' ' + str((operation.get('standard') or {}).get('purpose') or (operation.get('plan') or {}).get('evidence') or (operation.get('skipped') or {}).get('evidence') or '').lower()
    return next((name for name, spoken in rules()['apiNames'].items() if name != '_' and any(re.search(rf'\b{re.escape(one)}', says) for one in spoken)), '')


GIVES_TOKEN = re.compile(r'(?i)auth(?:entication|orization)?\b|\btoken\b|\blog ?in\b|\bsession\b')


def _is_login(operation):
    """An API that only gives a token. The route takes care of that, and no flow has it."""
    says = f"{' '.join(words(operation['name']))} {(operation.get('skipped') or {}).get('evidence') or ''}"
    return operation.get('preset') is None and bool(GIVES_TOKEN.search(says)) and bool(_keys(operation.get('response')) & {'token', 'accesstoken', 'jwt', 'idtoken', 'sessionid', 'sessiontoken', 'bearertoken'})


def _is_callback(operation):
    """The partner calls us with this one. No flow of ours calls it."""
    return bool({'callback', 'webhook', 'ipn'} & set(words(f"{operation['name']} {_path(operation.get('url'))}")))


def _in_order(found):
    """Lookups in the order in which they need each other: one that asks for what another one answers comes after it. Otherwise as in the contract."""
    left, done = list(found), []
    given = {id(one): _keys(one.get('response')) - _keys(one.get('request')) for one in found}
    needs = {id(one): _keys(one.get('request')) | {_plain(part.get('name') or '') for part in one.get('parameters') or []} for one in found}
    while left:
        free = next((one for one in left if not any(other is not one and needs[id(one)] & given[id(other)] and not needs[id(other)] & given[id(one)] for other in left)), left[0])
        done.append(free)
        left.remove(free)
    return done


def _answered(one, answers):
    """The key of a person's answer about this API, or ''. Two APIs of a contract can have one name, so its id counts first."""
    return next((key for key in (f'api:{one.get("id")}', f'api:{one["name"]}') if key in answers), '')


def _preset_of(name):
    """The standard API that a name of the platform stands for: ProcessTxnPull and LookupDetails2 are one of ours."""
    plain = re.sub(r'\d+$', '', re.sub(r'Pull(?=\d*$)', '', name))
    return plain if plain in PRESETS else None


def _as_named(name, operation):
    """The operation as the API that a person said it is. A plan that was made for another one is not followed."""
    preset = _preset_of(name)
    if preset == operation.get('preset') or name.startswith(REVERSE):
        return operation
    return {**operation, 'preset': preset, 'plan': {'about': (operation.get('plan') or {}).get('about') or {'name': operation['name']}, 'evidence': (operation.get('plan') or {}).get('evidence')}}


def name_apis(operations, answers, direction, report):
    """([(name, operation)] in the order of the flow, [(operation, why it is left out)]).

    answers: {'api:<id or name in the contract>': our name, or None to leave it out}."""
    found, out, rest, taken = [], [], [], set()
    for one in operations:
        key = _answered(one, answers)
        if not key:
            rest.append(one)
        elif not answers[key]:
            out.append((one, 'You left it out.'))
        else:
            name = str(answers[key])
            if not re.fullmatch(r'[A-Za-z]\w{0,59}', name):
                raise HTTPException(422, f'“{name[:60]}” cannot be the name of an API.')
            if name in taken:
                raise HTTPException(422, f'Two APIs have the name {name}.')
            taken.add(name)
            found.append((name, _as_named(name, one)))

    def free(name):
        """The name, or the next one of its kind that nobody has."""
        mine = next(one for one in (name, *(f'{name}{n}' for n in range(1, 500))) if one not in taken)
        taken.add(mine)
        return mine
    of = {preset: [] for preset in PRESETS}
    others = []
    for one in rest:
        if _is_callback(one):
            out.append((one, 'The partner calls us with it, so it is in no flow.'))
            report.check('callbackConfigDetails', f'The partner calls us with “{one["name"]}”. It is no API of a flow, and no live biller that is known shows how it is set up here.')
        else:
            of.get(one.get('preset'), others).append(one)
    of[LOOKUP] = _in_order(of[LOOKUP])
    for preset in PRESETS:
        # When the money is pulled, the platform calls the payment and its status ProcessTxnPull and TxnStatusPull.
        called = f'{preset}Pull' if direction == ['PULL'] and preset in (PAY, STATUS) else preset
        found += [(free(called), one) for one in of[preset]]
    for preset in (PAY, STATUS):
        if len(of[preset]) > 1:
            report.check('apis', f'The contract has {len(of[preset])} APIs for {preset}: {", ".join(one["name"] for one in of[preset])}. The flow uses the first.')
    for one in others:
        key = f'api:{one["name"]}'
        if _is_login(one):
            out.append((one, 'It only gives a token. The route takes care of that, so it is in no flow.'))
            report.derived.append({'field': key, 'value': None, 'how': out[-1][1]})
        elif name := _by_words(one):
            name = free(name)
            found.append((name, one))
            report.check(f'apis.{name}', f'“{one["name"]}” does what other billers call {name}. Is that the name here?', name)
        else:
            out.append((one, 'None of our APIs does what it does.'))
            report.ask(key, f'None of our APIs does what “{one["name"]}” does, so it is left out. Under which name does the platform call it?')
    order = lambda item: next((i for i, start in enumerate((LOOKUP, PAY, STATUS)) if item[0].startswith(start)), 9)
    return sorted(found, key=order), out


def _side(side):
    """A side of an operation as the generator takes it."""
    if not side or side.get('payload') in (None, ''):
        return None
    return {'format': side.get('format') or 'JSON', 'payload': side['payload'], 'fields': side.get('fields') or [], 'built': bool(side.get('built')), 'inAddress': bool(side.get('inAddress'))}


def _made_of(side, part):
    """What a template makes of its sample, or '' when our FreeMarker cannot say it."""
    source = part['source'] if isinstance(part['source'], str) else json.dumps(part['source'], ensure_ascii=False)
    try:
        result = Story(part['result']['template'], source, side.upper(), part['source_format'], part['target_format']).result
    except (ValueError, TypeError, KeyError):
        return ''
    if result is None or not result.fine:
        return ''
    try:
        return json.dumps(json.loads(result.output), ensure_ascii=False, indent=2) if part['target_format'] == 'JSON' else result.output
    except ValueError:
        return result.output


def _moves(url):
    return bool(re.search(r'<#|\$\{', url or ''))


def _verified(name, given, report):
    """What a person made of the templates of an API. They are taken as they are, and read again for the forms."""
    made = {'problems': {}}
    for side in ('request', 'response'):
        part = given.get(side)
        if part is None:
            continue
        view = template_work.open_part(part)
        if not view.get('unreadable'):
            for row in view['rows']:
                if (part.notes.get(row['target_field']) or {}).get('reason') == matching.SECRET and row.get('check'):
                    report.ask(f'apis.{name}.{side}.{row["target_field"]}', SECRET_WANTED)
        elif side == 'request':
            report.check(f'apis.{name}.form', 'The request template can only be read as code here, so check that its form has every field.')
        if view['test']['status'] == 'failed':
            report.ask(f'apis.{name}.{side}', _sentence(f'Its template goes wrong with its sample: {view["test"]["error"]}'[:300]))
        made[side] = {'source': part.source, 'target': part.target, 'source_format': part.source_format, 'target_format': part.target_format, 'headers': part.headers, 'properties': part.properties,
                      'shown': part.target or view['test'].get('output') or '',
                      'result': {'template': part.template, 'mappings': view['rows'], **({'url': part.url} if side == 'request' and _moves(part.url) else {})}}
    return made


SECRET_WANTED = 'The partner wants a secret in the message. It is never taken from a contract, and it should not stand in a template. Where does it come from?'


def _text(value):
    return '' if value in (None, '') else value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2)


def _of_this_biller(source, target, code, opco):
    """Our sample is one of another country and of nobody. Where the partner's message does not show it, it can be the one of this biller."""
    text = _text(source)
    for ours, own in (('KE', opco), ('KES', countries.OPCOS[opco][1]), ('demo_biller', code), ('DEMO_BILLER', code)):
        if f'"{ours}"' not in target:
            text = text.replace(f'"{ours}"', f'"{own}"')
    return text


def _generated(name, operation, code, opco, user, db, report, given=None):
    """(the templates of an API as the generator makes them, or as a person gives them, and whether its answer is a bare list)."""
    preset = operation['preset'] if operation.get('preset') in PRESETS else own_format.ID
    sides = {one: _side(operation.get(one)) for one in ('request', 'response', 'errorResponse')}
    bare = bool(sides['response']) and isinstance(sides['response']['payload'], list)
    if bare:
        # With accessRequestParams the platform hands the answer over as {inputRequest, responseBody}. Only so a template can read a list.
        sides['response'] = {**sides['response'], 'payload': {'responseBody': sides['response']['payload']}, 'fields': [{**one, 'path': f'responseBody.{one["path"]}' if re.match(r'\d', str(one.get('path') or '')) else one.get('path')} for one in sides['response']['fields']]}
        sides['errorResponse'] = None
    if given and (given.get('request') or given.get('response')):
        return _verified(name, given, report), bare
    if not sides['request'] and not sides['response'] and not operation.get('parameters'):
        report.ask(f'apis.{name}', f'The contract has no request and no answer of “{operation["name"]}”, so it has no templates.')
        return None, bare
    asked = {'preset': preset, **{key: value for key, value in sides.items() if value}, 'country': opco, 'run_tests': True, 'use_learned': True}
    if operation.get('parameters'):
        asked.update(url=operation.get('templateUrl') or operation.get('url') or '', parameters=operation['parameters'])
    if operation.get('plan') and preset != own_format.ID:
        asked['plan'] = operation['plan']
    else:
        asked['plan'] = {'about': (operation.get('plan') or {}).get('about') or {'name': operation['name']}}
    try:
        made = onboarding.onboard(OnboardRequest(**asked), user, db)['data']
    except (HTTPException, ValidationError, ValueError) as exc:
        report.ask(f'apis.{name}', f'No template could be made for “{operation["name"]}”: {str(getattr(exc, "detail", "") or "its samples cannot be read")[:200]}')
        return None, bare
    if name.startswith(REVERSE) and sides['response']:
        # What it asks for is its own, and it answers like a payment.
        paid = {**{key: value for key, value in asked.items() if key not in ('url', 'parameters')}, 'preset': PAY}
        try:
            again = onboarding.onboard(OnboardRequest(**paid), user, db)['data']
        except (HTTPException, ValidationError, ValueError):
            again = {}
        if again.get('response'):
            made['response'] = again['response']
            made.get('problems', {}).pop('response', None)
        else:
            made.pop('response', None)
            report.ask(f'apis.{name}.response', 'It answers like a payment, and no such template could be made from the answer in the contract.')
    elif preset == own_format.ID and made.get('response'):
        report.check(f'apis.{name}.response', 'Only what a lookup, a payment and a status check answer is known. This one has our plain structure. What does the platform expect here?')
    for side, why in (made.get('problems') or {}).items():
        report.ask(f'apis.{name}.{side}', str(why)[:300])
    for side in ('request', 'response'):
        part = made.get(side)
        if not part:
            continue
        for row in part['result']['mappings']:
            if row.get('check'):
                source, at = row.get('source_field') or '', f'apis.{name}.{side}.{re.sub(r"[{}]|^address:", "", row["target_field"])}'
                if row.get('reason') == matching.SECRET:
                    report.ask(at, SECRET_WANTED)
                    continue
                report.check(at, _sentence(row.get('reason') or 'Nothing says where it comes from'), source.lstrip('=') or None)
        good = next((test for test in part.get('tests') or [] if test.get('ok') and test.get('name') == 'Your example' and test['result'].get('output')), None)
        # What the template really makes of the sample is the ideal, and no example of ours. Without Sculpt, our own FreeMarker says it.
        part['shown'] = good['result']['output'] if good else _made_of(side, part)
        if side == 'request':
            part['source'] = _of_this_biller(part['source'], _text(part['shown'] or part['target']), code, opco)
        failed = [test['name'] for test in part.get('tests') or [] if not test.get('ok')]
        if failed:
            report.check(f'apis.{name}.{side}', f'These tests of the generated template do not pass: {", ".join(failed)[:200]}.')
        elif part.get('test_problem'):
            report.check(f'apis.{name}.{side}', f'The generated template could not be tested here: {part["test_problem"]}')
    return made, bare


# ------------------------------------------------------------------ the forms

def _ours(path):
    """Does the platform fill this field of our request?"""
    known = rules()['ourOwn']
    return path in known['names'] or path.startswith(tuple(known['starts'])) and path != AMOUNT


def _answers_of(made):
    """[(name, String or Array, where it stands, its sample value, the names beside it)] of everything that our answer to a lookup has."""
    part = (made or {}).get('response') or {}
    target = part.get('shown') or part.get('target')
    try:
        info = (json.loads(target) if isinstance(target, str) else target or {}).get('additionalInfo') or {}
    except (ValueError, AttributeError):
        return []
    found = []

    def walk(value, path):
        for key, one in value.items():
            if isinstance(one, dict):
                walk(one, f'{path}.{key}')
            elif isinstance(one, list) and one and isinstance(one[0], dict):
                found.extend((inner, 'Array', f'{path}.{key}', sample, list(one[0])) for inner, sample in one[0].items() if not isinstance(sample, (dict, list)))
            elif not isinstance(one, list):
                found.append((key, 'String', path, one, []))
    walk(info, 'additionalInfo')
    return found


HIDDEN = {'pin', 'password', 'secret', 'passcode', 'mpin'}
ANYTHING = {'id', 'code', 'value', 'number', 'no', 'name', 'type', 'text', 'key', 'status', 'ref'}  # “Id” alone can be anybody's. Only the same place is the same thing.


def _without_secrets(text):
    """A sample without what stands in its fields for a secret."""
    cover = lambda found: found[1] + '****' if HIDDEN & set(words(found['name'])) else found[0]
    text = re.sub(r'("(?P<name>[\w.-]+)"\s*:\s*")(?:[^"\\]|\\.)+', cover, text)
    return re.sub(r'(<(?P<name>[\w.:-]+)[^<>]*>)[^<>]+(?=</)', cover, text)


def _wanted(name, operation, made, report):
    """{path in our request: what the contract says about it} for everything that the customer or an earlier answer has to give."""
    wanted = {}
    rules_of = {one['path']: one for side in ('request',) for one in ((operation.get(side) or {}).get('fields') or []) if one.get('path')}
    rules_of.update({one['name']: one for one in operation.get('parameters') or []})
    for row in ((made or {}).get('request') or {}).get('result', {}).get('mappings', []):
        source = str(row.get('source_field') or '')
        if source and source[0] not in '=@' and OURS.match(source) and not _ours(source):
            whole = re.sub(r'\{[^}]*\}', '', row['target_field'])
            theirs = whole.split('.')[-1]
            if HIDDEN & set(words(theirs)):
                report.ask(f'apis.{name}.request.{whole}', 'Whose is it? One of the customer needs a protected field, and one of ours does not belong into a form. It is in no form.')
                continue
            wanted.setdefault(source, {**(rules_of.get(whole) or rules_of.get(theirs) or {}), 'theirs': whole if _plain(theirs) in ANYTHING else theirs})
    for one in (operation.get('standard') or {}).get('fields') or []:
        path = one.get('to') or ''
        if OURS.match(path) and not _ours(path):
            before = next((key for key, value in wanted.items() if _plain(value.get('theirs')) == _plain(one['name'])), path)
            known = wanted.pop(before, {}) if before != path else wanted.get(path, {})
            wanted[path] = {**known, 'theirs': one['name'], 'required': one.get('mandatory', True), 'min': one.get('minimum'), 'max': one.get('maximum'), 'kind': one.get('type'), 'description': one.get('rule') or known.get('description')}
    return wanted


def _shown_as(key, beside):
    """What the customer reads for a code of a list: its name."""
    stem = _plain(re.sub(r'(?i)(code|id|key|number|no)$', '', key))
    named = [one for one in beside if one != key and re.search(r'(?i)name|text|title|label|desc', one)]
    return next((one for one in named if stem and _plain(one).startswith(stem)), named[0] if named else key)


def _alike(*names):
    """These names, and the other ones for the same thing."""
    return {*names, *(one for group in rules()['words']['same'] for one in group if set(names) & set(group))}


def _spoken(path):
    parts = [part for part in path.split('.') if part != 'total']
    return 'Amount' if path == AMOUNT else ' '.join(word[:1].upper() + word[1:] for word in _split(parts[-1]))


def form_of(name, code, opco, wanted, before, asked, report):
    """The form of an API. before: [(API, its answers)] of the flow so far; asked: {path, or the partner's name of the field: (API, name)} of what the customer gave already."""
    fields, chosen = [], {}

    def add(path, about, **given):
        given = {'name': 'amount' if path == AMOUNT else path.split('.')[-1], 'parentHierarchy': path, **given}
        amount = path == AMOUNT or str(about.get('kind') or '').upper() == 'BIGDECIMAL'
        seen = given.get('showExpression', 'true') == 'true'
        pattern = about.get('pattern')
        label = given.pop('label', None) or f'Enter {_spoken(path)}'
        fields.append(_made('formField', {'label': label, 'hint': label, 'type': 'number' if amount else 'string', 'regex': pattern, 'javaPattern': pattern, 'showExpression': 'true', 'editable': seen, 'dataType': 'BIGDECIMAL' if amount else 'STRING',
                                          'mandatory': about.get('required') is not False, 'skipValidation': False, 'fieldMin': about.get('min'), 'fieldMax': about.get('max'), 'displayOrder': len(fields) + 1, 'multiplePrevResKeys': False,
                                          'requirePrevResData': False, 'visible': seen, **given}))
        return fields[-1]

    lists = {}
    for path, about in wanted.items():
        key = _plain(about.get('theirs') or path.split('.')[-1])
        match = next(((api, *one) for api, answers in reversed(before) for one in answers if one[3] not in ('', None) and _plain(one[0]) in _alike(key, _plain(path.split('.')[-1]))), None)
        if path in asked or key in asked and not (match and match[2] == 'Array'):
            continue
        if match and match[2] == 'Array':
            lists.setdefault((match[0], match[3]), []).append((path, about, match))
        elif match:
            chosen[path] = match
    for (api, where), items in lists.items():
        items.sort(key=lambda item: item[0] == AMOUNT)  # The thing is chosen, and its price goes along.
        path, about, (_, key, _, _, _, beside) = items[0]
        shown, more = _shown_as(key, beside), {}
        if path == AMOUNT and shown != key:
            # Only the price is sent. The customer chooses by its name, and the amount follows unseen.
            add(shown, {}, label=f'Choose {_spoken(AMOUNT)}', type='array', requirePrevResData=True, prevFlowName=api, prevResKey=shown, prevResDisplayKey=shown, prevResKeyType='Array', prevResKeyHierarchy=where, skipValidation=True,
                multiplePrevResKeys=True, prevResKeyList=[shown, key], prevResKeyListParentHierarchy={shown: shown, key: AMOUNT})
            add(path, about, showExpression='false')
            report.check(f'apis.{name}.form.amount', f'The customer chooses it from {where} of {api} by {shown}, and the amount goes along.', AMOUNT)
            continue
        if len(items) > 1:
            more = {'multiplePrevResKeys': True, 'prevResKeyList': [match[1] for _, _, match in items], 'prevResKeyListParentHierarchy': {match[1]: one for one, _, match in items}}
        add(path, about, label=f'Choose {_spoken(path if path == AMOUNT else re.sub(r"(?i)(?<=[a-z])(code|id)$", "", path.split(".")[-1]))}', type='array', requirePrevResData=True, prevFlowName=api, prevResKey=key, prevResDisplayKey=shown, prevResKeyType='Array', prevResKeyHierarchy=where, skipValidation=True, **more)
        report.check(f'apis.{name}.form.{path.split(".")[-1]}', f'The customer chooses it from {where} of {api} and reads {shown} there.', path)
        for one, about_it, _ in items[1:]:
            add(one, about_it, showExpression='false')
    for path, about in wanted.items():
        if any(field['parentHierarchy'] == path for field in fields):
            continue
        if again := asked.get(path) or asked.get(_plain(about.get('theirs'))) if path not in chosen else None:
            add(path, about, showExpression='false', requirePrevResData=True, prevFlowName=again[0], prevResKey=again[1], prevResDisplayKey=again[1], prevResKeyType='String', prevResKeyHierarchy=REPEATED, skipValidation=True)
        elif path in chosen:
            api, key, _, where, *_ = chosen[path]
            seen = 'true' if path == AMOUNT else 'false'
            field = add(path, about, showExpression=seen, requirePrevResData=True, prevFlowName=api, prevResKey=key, prevResDisplayKey=key, prevResKeyType='String', prevResKeyHierarchy=where, skipValidation=path != AMOUNT)
            if path == AMOUNT:
                report.check(f'apis.{name}.form.amount', f'{api} answers with {key}, so the amount starts with it. Can the customer change it?', field['editable'])
        else:
            add(path, about)
    if not fields:
        return None
    return _made('formMapping', {'groupName': f'{code}_{name}', 'form': _made('form', {'fields': fields, 'tenantId': opco})})


# ------------------------------------------------------------------ the parts of the record

def _domain(operation, settings, environment, report):
    url = urlsplit(re.sub(r'\{[^}]*\}', 'x', str(operation.get('url') or '')))
    said = next((value for key, value in settings.items() if re.search(r'(?i)^(?:base )?(?:domain|url|host)$|^base', key)), None)
    here = (said.get(environment) if isinstance(said, dict) else said if environment == 'UAT' else None) or ''
    given = f'{url.scheme}://{url.netloc}' if url.scheme and url.netloc else ''
    match = re.match(r'https?://[^/\s]+', str(here))
    return match[0] if match and (environment != 'UAT' or not given) else given if environment == 'UAT' else ''


def _path(url):
    """The path and the question of an address, without its host."""
    return re.sub(r'^\s*https?://[^/?#\s]*', '', str(url or '')) or '/'


def _filled_path(url):
    """An address with our fields in it, without its host. What FreeMarker needs stands in front of it."""
    begin = re.match(r'(?:\s*<#(?:setting|assign)\b[^>]*>)*\s*', url).end()
    return ('' if re.search(r'<#assign\s+body\b', url[:begin]) else SETUP) + url[:begin].strip() + _path(url[begin:])


OF_THE_SIDES = {'tenantId', 'url', 'requestTemplate', 'responseTemplate', 'requestInput', 'responsePayload', 'idealRequestOutput', 'responseIdealResponse', 'requestTransformationType', 'responseTransformationType', 'updatedAt'}


def _mapping(name, operation, made, bare, base, report, settings=None):
    """One API mapping with its pass-through and its template."""
    code, opco, kind, domain = base['code'], base['opco'], base['kind'], base['domain'](operation)
    flow, url = f'{code}-{name}-0', '/' + '-'.join(_split(name)).lower()
    request, response = (made or {}).get('request'), (made or {}).get('response')
    method = str(operation.get('method') or '').upper()
    if not domain:
        report.ask(f'apis.{name}.domain', f'The contract has no host of “{operation["name"]}” for {base["environment"]}.')
    if not method:
        report.ask(f'apis.{name}.httpMethod', 'The contract does not say GET, POST or something else.')
    filled = ((request or {}).get('result') or {}).get('url') or ''
    path = _path(operation.get('url'))
    moving = bool(filled) or method == 'GET'
    if not filled and re.search(r'\{[^}]*\}', path):
        report.ask(f'apis.{name}.url', f'Nothing says what fills the parts of {path[:120]}.')
    samples = {}
    for side, part in (('request', request), ('response', response)):
        if part:
            samples.update(sculpt.fields(side, {'template': part['result']['template'], 'source': _text(part['source']), 'target': _text(part.get('shown') or part['target']), 'headers': part.get('headers'), 'properties': part.get('properties'), 'sourceFormat': part['source_format'], 'targetFormat': part['target_format']}))
    samples = {key: _without_secrets(value) if value and key in ('requestInput', 'responsePayload', 'idealRequestOutput', 'responseIdealResponse') else value for key, value in samples.items()}
    template = _made('template', {'requestTransformationType': 'JSONTOJSON', 'responseTransformationType': 'JSONTOJSON', 'requestTemplate': SETUP if made else None, 'responseTemplate': None, **samples,
                                  'flowName': f'{code}-{flow}', 'url': _filled_path(filled or path) if moving else domain or None, 'httpMethod': method or None, 'tenantId': opco, 'downstreamName': code})
    # Whatever a person set in the flow template goes along. Its sides and its address come from the verified templates.
    template.update({key: copy.deepcopy(value) for key, value in (settings or {}).items() if key in template and key not in OF_THE_SIDES})
    if made and not template['responseTemplate']:
        report.ask(f'apis.{name}.response', f'The contract shows no answer of “{operation["name"]}”.')
    if kind == 'BACKBONE':
        # What stands behind the backbone is reached by the name of its flow. It has no pass-through, so the template is given beside the record.
        base['templates'].append(template)
        return _made('mapping', {'seq': 0, 'url': None, 'tenantId': opco, 'integrationType': kind, 'partnerFlowName': template['flowName'], 'passthrough': None})
    about = str((operation.get('standard') or {}).get('purpose') or (operation.get('plan') or {}).get('evidence') or operation['name']).strip()
    passthrough = _made('passthrough', {'name': flow, 'domain': domain or None, 'apiUrl': re.split(r'[{?]', path)[0], 'requestUrl': url, 'description': about[:1].upper() + about[1:200], 'routeId': code,
                                        'config': {'transformation': {'flowName': template['flowName'], 'tenantId': opco}, **({'accessRequestParams': True} if bare else {})}, 'transformURL': moving, 'template': template})
    return _made('mapping', {'seq': 0, 'url': url, 'tenantId': opco, 'integrationType': kind, 'passthrough': passthrough})


def _route(code, domain, passthroughs, document, settings, report):
    prefix = config.route_prefix()
    if not prefix:
        report.ask('route.predicates', 'ESB_ROUTE_PREFIX is not set, so the path of the route is not known.')
    filters = [{'name': 'RewritePath', 'args': {'_genkey_0': f'{prefix}/{code}/(?<segment>.*)', '_genkey_1': '/$\\{segment}'}}, {'name': 'CircuitBreaker', 'args': {'name': code}}]
    headers = {str(one.get('name')): str(one.get('value') or '') for operation in document.get('operations') or [] for one in operation.get('headers') or [] if isinstance(one, dict)}
    said = _said(settings, ['Authentication', 'Authentication Type', 'Security'])[1]
    shown = next((value for name, value in headers.items() if name.lower() == 'authorization'), '')
    if re.search(r'(?i)\bbasic\b', f'{said} {shown}'):
        filters.append({'name': 'AuthenticationFilter', 'args': copy.deepcopy(rules()['authentication']['BASIC_AUTH'])})
        report.ask('route.filters.AuthenticationFilter', 'The user and the password for the partner. They are secrets, so they are never taken from a contract. Enter them in the route.')
    elif said and not re.search(r'(?i)^no(?:ne)?\b', said) or shown:
        kind = said or re.sub(r'(?i)^(\w+)\s.*', r'\1 token', shown)
        report.later.append({'field': 'route.filters.AuthenticationFilter', 'why': f'The partner wants “{kind[:120]}”. The route has no filter for it yet.'})
    keys = sorted(name for name in headers if re.search(r'(?i)key|secret|signature|token|client|hash', name))
    if keys:
        report.ask('headers', f'The partner wants {", ".join(keys)} in the header. Where do these values come from? They are never taken from the contract.')
    return _made('route', {'routeId': code, 'predicates': [{'name': 'Path', 'args': {'pattern': f'{prefix}/{code}/**'}}], 'filters': filters, 'uri': domain or None, 'passthroughURLList': passthroughs})


def _open_points(document, record, settings, named, environment, report):
    """What the contract says and the record cannot hold, or holds in another way."""
    names = [name for name, _ in named]
    if REVERSE in names and not record['reversalAllowed']:
        report.check('reversalAllowed', 'The contract has an API that gives the money back. false is the usual value. Should the platform call it by itself?', False)
    if len(record['txnDirection']) > 1:
        report.check('flows', 'The contract has money that is pushed and money that is pulled. The one that pulls has to be called ProcessTxnPull, and its status TxnStatusPull. Which API is it?', [name for name in names if name.startswith((PAY, STATUS))])
    if record['provisioningMode'] == 'ASYNC' and not any(name.startswith(STATUS) for name in names):
        report.ask(f'api:{STATUS}', 'The result comes later, and the contract has no API that asks for it.')
    tries = {key: value for key, value in settings.items() if re.search(r'(?i)retr|back-?off', key) and not re.search(r'(?i)allowed', key)}
    if tries:
        report.check('retryConfigDetails', f'The contract says {"; ".join(f"{key}: {value}" for key, value in tries.items() if isinstance(value, str))[:300]}. The usual values are used. Are these the same retries?', record['retryConfigDetails'])
    protected = [name for name, operation in named if (operation.get('standard') or {}).get('encrypted') or (operation.get('plan') or {}).get('encryption')]
    if protected:
        said = next((str(value.get('UAT') if isinstance(value, dict) else value) for key, value in settings.items() if re.search(r'(?i)protection|encrypt', key)), 'the message is encrypted')
        report.later.append({'field': 'encryption', 'why': f'{", ".join(protected)}: “{said[:120]}”. The templates make the plain message.'})
    used = json.dumps(record, ensure_ascii=False)
    lost = sorted({one for value in settings.values() for one in OURS.findall(str(value)) if '.' in one and one not in used and f'body.request.{one}' not in used})
    if lost:
        report.check('forms', f'The contract names {", ".join(lost)}, and no API uses {"it" if len(lost) == 1 else "them"}. Is something else called so here?')
    fixed = {key: value for key, value in settings.items() if isinstance(value, dict) and value.get('UAT') and value['UAT'] != value.get('PROD') and f'"{value["UAT"]}\\"' in used.replace('\\\\', '\\')}
    for key, value in fixed.items():
        report.check(key, 'The templates have the value of UAT. PROD has another one.' + (' Change it before this record is used there.' if environment == 'PROD' else ''), value['UAT'])


KNOWN_ELSEWHERE = re.compile(r'(?i)domain|url|authentication|protection|encrypt|payload type|retr|back-?off|order detail')


def _not_used(settings):
    """The names of settings that have no place in the record, such as an account of the wallet."""
    read = {_plain(name) for rule in rules()['biller'].values() for name in rule.get('said') or ()}
    return [key for key in settings if _plain(key) not in read and not KNOWN_ELSEWHERE.search(key)]


@traced('app.biller_ai.onboarding.build', level=20)
def _shown(name, operation, made):
    """An API as the page shows it: its templates can be opened, changed and tested there."""
    sides = {side: {key: part.get('shown') or part[key] if key == 'target' else part[key] for key in ('source', 'target', 'source_format', 'target_format', 'result')} for side in ('request', 'response') if (part := (made or {}).get(side))}
    return {'name': name, 'id': operation.get('id'), 'api': operation['name'], **sides, 'problems': (made or {}).get('problems') or {}, 'open': (made or {}).get('open') or []}


def _step(value, part):
    """(the holder, the key in it) of one step into the record. An item of a list is found by its name, or by its place."""
    if isinstance(value, dict) and str(part) in value:
        return str(part)
    if isinstance(value, list):
        if str(part).isdigit() and int(part) < len(value):
            return int(part)
        return next((i for i, one in enumerate(value) if isinstance(one, dict) and one.get('name') == part), None)
    return None


def _change(record, changes, report):
    """What a person changed by hand, on top of everything. A place that is not there any more is reported and never made."""
    for one in changes:
        at, path = record, one['path']
        for part in path[:-1]:
            key = _step(at, part)
            at = None if key is None else at[key]
            if at is None:
                break
        key = _step(at, path[-1]) if at is not None else None
        if key is None:
            report.check('changes', f'Your change of {".".join(map(str, path))[:200]} has no place in the record any more, so it is not in it.')
        else:
            at[key] = copy.deepcopy(one['value'])


def _requirement(apis, lookups, named, stated, chosen, settings, report):
    """Has the customer to go through the lookup? It is mandatory when a later call cannot be made without its answer. Otherwise the contract decides, and then what the calls share.

    stated: the value that the contract, or with chosen a person, gives."""
    def is_now(value, how):
        report.contract[:] = [one for one in report.contract if one['field'] != 'fetchRequirement']
        report.derived.append({'field': 'fetchRequirement', 'value': value, 'how': how})
        return value

    if not lookups:
        return stated or is_now('UNSUPPORTED', 'The contract has no API that looks something up.')
    needs, shares, repeated = {}, {}, []
    for api in apis:
        for field in ((api.get('formMapping') or {}).get('form') or {}).get('fields') or []:
            if not field.get('requirePrevResData') or str(field.get('prevFlowName')) not in lookups:
                continue
            again = field.get('prevResKeyHierarchy') == REPEATED
            # What the customer gave there already is known without its answer, and an amount that only starts with it can be typed.
            typed = again or field.get('prevResKeyType') != 'Array' and field['parentHierarchy'] == AMOUNT
            repeated += [field] if again and api['name'].startswith(PAY) else []
            if not typed and field.get('mandatory'):
                needs.setdefault((api['name'], field['prevFlowName']), []).append(field['name'])
            elif api['name'].startswith(PAY):
                shares.setdefault((api['name'], field['prevFlowName']), []).append(field['name'])
    needed = ' '.join(f'{api} cannot be called without {_listed(names)} from the answer of {lookup}.' for (api, lookup), names in needs.items())
    looks = [operation for name, operation in named if name.startswith(LOOKUP)]
    words_of = next((one['plan']['sequence'] for one in looks if (one.get('plan') or {}).get('sequence')), None) or document_sequence.said(
        [(one.get('standard') or {}).get('purpose') for one in looks] + [f'{key}: {value}' for key, value in settings.items() if isinstance(value, str) and re.search(r'(?i)look ?up|enquir|inquir|validat|\bflow\b', key)])
    if chosen:
        value = stated
        if needed and value != 'MANDATORY':
            report.check('fetchRequirement', f'You chose {value}. {needed} Can the payment be made without the lookup?', value)
    elif needed:
        if stated not in (None, 'MANDATORY'):
            report.check('fetchRequirement', f'The contract says {stated}. {needed} So MANDATORY is used. Is that right?', 'MANDATORY')
        value = is_now('MANDATORY', needed) if stated != 'MANDATORY' else stated
    elif stated:
        value = stated
    elif words_of:
        value = is_now(words_of['value'], f'The contract says: “{words_of["quote"]}”')
    elif shares:
        value = is_now('MANDATORY', ' '.join(f'{api} goes on with {_listed(names)} from {lookup}.' for (api, lookup), names in shares.items()) + ' The contract does not say that the lookup can be left out.')
    else:
        how = f'No later call uses anything from {_listed(lookups)}, and the contract does not say that it has to come first.'
        report.check('fetchRequirement', f'{how} Can the customer pay without it?', 'OPTIONAL')
        value = is_now('OPTIONAL', how)
    if value != 'MANDATORY':
        # Whoever pays without the lookup has not given it yet, so the payment asks for it. After a lookup it stands there already.
        for field in repeated:
            label = f'Enter {_spoken(field["parentHierarchy"])}'
            field.update({'label': label, 'hint': label, 'showExpression': 'true', 'visible': True, 'editable': True, 'skipValidation': False})
    return value


def _listed(names):
    return names[0] if len(names) == 1 else f'{", ".join(names[:-1])} and {names[-1]}'


def build(document, opco, user, db, answers=None, environment='UAT', templates=None, changes=None):
    """{'record': the complete onboarding record, 'report': what is missing, what has to be looked at and where the rest comes from, 'templates': the ones of BACKBONE}.

    document: what reading the contract gave. answers: {field: value} from a person. They count more than the contract.
    templates: {id or name of an API: {request, response}} as a person verified them. changes: [{path, value}], put in at the end."""
    answers, report = dict(answers or {}), Report()
    unknown = [key for key in answers if not key.startswith('api:') and key not in rules()['biller']]
    if unknown:
        raise HTTPException(422, f'There is no field {", ".join(map(str, unknown[:5]))} in the record of a biller.')
    operations = [one for one in document.get('operations') or [] if isinstance(one, dict) and one.get('name')]
    if not operations:
        raise HTTPException(422, 'This document has no API, so there is nothing to onboard.')
    values, settings = _settings(document, answers, opco, report)
    code = values.get('code') or ''
    if not code:
        report.ask('code', 'Neither the contract nor a person gave a name or a code.')
    base = {'code': code, 'opco': opco, 'kind': values.get('integrationType') or rules()['biller']['integrationType']['value'], 'environment': environment, 'templates': [],
            'domain': lambda operation: _domain(operation, settings, environment, report)}
    named, out = name_apis(operations, answers, values.get('txnDirection') or rules()['biller']['txnDirection']['value'], report)
    apis, passthroughs, before, asked, shown = [], [], [], {}, []
    for name, operation in named:
        given = (templates or {}).get(str(operation.get('id'))) or (templates or {}).get(operation['name'])
        if given and given.get('request') and given['request'].url and not _moves(given['request'].url):
            operation = {**operation, 'url': given['request'].url}
        made, bare = _generated(name, operation, code, opco, user, db, report, given)
        shown.append(_shown(name, operation, made))
        mapping = _mapping(name, operation, made, bare, base, report, (given or {}).get('settings'))
        api = {'name': name, 'apiMappings': [mapping]}
        if name.startswith((LOOKUP, PAY)):
            wanted = _wanted(name, operation, made, report)
            if form := form_of(name, code, opco, wanted, before, asked, report):
                api['formMapping'] = form
            if name.startswith(LOOKUP):
                before.append((name, _answers_of(made)))
                asked = {**{one: (name, path.split('.')[-1]) for path, about in wanted.items() for one in (path, _plain(about.get('theirs'))) if one}, **asked}
        apis.append(api)
        if mapping['passthrough']:
            passthroughs.append(mapping['passthrough'])
    names = [name for name, _ in named]
    lookups = [name for name in names if name.startswith(LOOKUP)]
    if any(api.get('formMapping') for api in apis):
        report.check('forms', 'The labels are suggestions. Give the text that the customer should read.')
    made = {'routeId': code, 'partnerForm': code, 'flows': names, **values, 'tenantId': opco}
    if 'flowSeq' not in answers:
        pays = [name for name in names if name.startswith(PAY)][:1]
        steps = [*lookups, *pays]
        made['flowSeq'] = {str(i): name for i, name in enumerate(steps)}
        report.derived.append({'field': 'flowSeq', 'value': made['flowSeq'], 'how': rules()['biller']['flowSeq']['how']})
        if not pays:
            report.ask(f'api:{PAY}', 'The contract has no API that pays, so the flow does not end.')
        if len(lookups) > 1:
            report.check('flowSeq', 'There is more than one lookup. Does every payment go through all of them, or does the customer choose a way (customFlowSeq)?', made['flowSeq'])
    made['fetchRequirement'] = _requirement(apis, lookups, named, made.get('fetchRequirement'), 'fetchRequirement' in answers, settings, report)
    if made.get('customFlowSeqFlag') and not made.get('customFlowSeq'):
        report.ask('customFlowSeq', 'customFlowSeqFlag is true, so the steps of each choice are needed.')
    domains = list(dict.fromkeys(one['domain'] for one in passthroughs if one['domain']))
    if len(domains) > 1:
        report.check('route.uri', f'The contract has more than one host: {", ".join(domains[:5])}. A route has one.', domains[0])
    route = _route(code, domains[0] if domains else '', passthroughs, document, settings, report)
    details = _made('accountDetails', {'msisdn': made.get('msisdn'), 'nickName': made.get('nickName')})
    record = _made('biller', {**made, 'apis': apis, 'route': route, 'account': [_made('account', {'tenantId': opco, 'address': code, 'details': details})],
                              'metadata': _made('metadata', {'code': code, 'name': made.get('name'), 'tenantId': opco})})
    report.derived += [{'field': key, 'value': record[key], 'how': rules()['biller'][key]['how']} for key in ('routeId', 'partnerForm', 'flows')]
    _open_points(document, record, settings, named, environment, report)
    for question in document.get('questions') or []:
        if isinstance(question, dict) and question.get('question'):
            report.check('contract', f'{question["question"]} ({", ".join(question.get("operations") or [])})')
    _change(record, changes or [], report)
    return {'record': record, 'report': {**report.out(), 'notUsed': _not_used(settings)}, 'apis': shown, 'leftOut': [{'id': one.get('id'), 'api': one['name'], 'why': why} for one, why in out],
            **({'templates': base['templates']} if base['templates'] else {})}
