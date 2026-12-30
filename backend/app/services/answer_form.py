"""The form of the organisation's answers, and how it is filled from what an answer of a partner says.

    lookup                     {"st": true, "msgid": "200", "msg": "…", "additionalInfo": {…}}
    payment and its status     {"st": true, "msgid": "200", "msg": "…", "txnRes": {"partnerResponse": {…}, "authCode": "…", "processingStatus": "PROCESSED"}}

What a partner's answer says is worked out with plain names (status, code, message, partnerReference, …), the same for every form. This turns that into the form above:
st and msgid know yes and no. additionalInfo and partnerResponse are maps, so whatever the partner sends goes into them under its own name, as a text. processingStatus is
what happens to the money, so it is careful: PROCESSED and REJECTED are only written for what surely means that, and everything else is QUEUED.
"""
import copy
import re
from dataclasses import replace

from app.transformations import business_conditions, matching, outcome_rules, reply_outcome, value_meanings
from app.transformations.document_codes import BAD
from app.transformations.workbench import leaves, normalize, path_name

LOOKUP, PAYMENT = 'lookup', 'payment'
STATUS = {'field': 'st', 'success': True, 'failure': False}
PLAIN = {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED', 'pending': 'PENDING'}
PLAIN_TEXT = {'done': 'Success', 'waits': 'Pending'}
DONE, REFUSED, OPEN = 'PROCESSED', 'REJECTED', 'QUEUED'
PROCESSING, MAP = 'txnRes.processingStatus', {LOOKUP: 'additionalInfo', PAYMENT: 'txnRes.partnerResponse'}
KEPT = 'All details of the partner are passed on under their own names'
MOST = 60
# {our field: its plain name}
NAMES = {LOOKUP: {'st': 'status', 'msgid': 'code', 'msg': 'message', 'additionalInfo.customerReferenceNo': 'customer.accountNumber', 'additionalInfo.fullName': 'customer.name'},
         PAYMENT: {'st': 'status', 'msgid': 'code', 'msg': 'message', 'txnRes.authCode': 'partnerReference', PROCESSING: 'transactionStatus'}}


def of(answer):
    """Which form an answer of ours has, or None."""
    if not isinstance(answer, dict) or not {'st', 'msgid', 'msg'} <= set(answer):
        return None
    inside = answer.get('txnRes')
    return PAYMENT if isinstance(inside, dict) and 'processingStatus' in inside else LOOKUP if isinstance(answer.get('additionalInfo'), dict) else None


def names(answer):
    """{our field: its plain name} for this answer. A key that somebody added to additionalInfo is looked for by its name. partnerResponse is the partner's, so its keys are examples."""
    form = of(answer)
    if not form:
        return {}
    inside = answer['additionalInfo'] if form == LOOKUP else {}
    more = {f'{MAP[form]}.{key}': key for key, value in (inside if isinstance(inside, dict) else {}).items() if not isinstance(value, (dict, list)) and f'{MAP[form]}.{key}' not in NAMES[form]}
    return {**NAMES[form], **more}


def plain(preset):
    """A standard API with plain names in its answer. One that has another form stays as it is."""
    answer = preset.get('response')
    form = of(answer)
    if not form:
        return preset
    made = {'status': 'SUCCESS', 'code': '200', 'message': 'Success'}
    if form == LOOKUP:
        made.update(customer={'name': 'Demo Customer', 'accountNumber': '1234567890'}, amountDue=100.5)
    else:
        made.update({'transactionStatus': 'COMPLETED', 'partnerReference': 'REF0001'} if preset.get('id') == 'TxnStatus' else {'partnerReference': 'REF0001', 'token': ''})
    for name, called in names(answer).items():
        if name not in NAMES[form]:
            made.setdefault(called, _at(answer, name))
    return {**preset, 'response': made, 'status': dict(PLAIN)}


def plain_plan(side, answer):
    """(the plan of an answer with plain names, {our field: partner field} for what has none)."""
    known, direct = names(answer), {}
    mappings = {}
    for name, source in (side.get('mappings') or {}).items():
        if name in known:
            mappings[known[name]] = source
        elif name.startswith(('additionalInfo.', 'txnRes.')):
            direct[name] = source
        else:
            mappings[name] = source
    return {**side, 'mappings': mappings, 'conditions': [{**one, 'target': known.get(one['target'], one['target'])} for one in side.get('conditions') or []]}, direct


def name_questions(plan, presets):
    """The questions about an answer, with the names that our fields really have. What only goes into a map needs none."""
    api = {op['name']: (presets.get(op.get('preset')) or {}).get('response') for op in plan['operations']}
    kept = []
    for one in plan['review']:
        answer = api.get(one['operation'])
        if one['field'] and of(answer) and re.match(r'Which result codes mean|Where does .* come from\? The partner response', one['question']):
            name = called(one['field'], answer)
            if not name:
                continue
            one = {**one, 'field': name, 'question': one['question'].replace(f"that {one['field']} can", f'that {name} can').replace(f"Where does {one['field']} come", f'Where does {name} come')}
        kept.append(one)
    plan['review'] = kept


def called(name, answer):
    """The plain name of one of our fields as this answer calls it, or '' when it has no such field."""
    return next((ours for ours, simple in names(answer).items() if simple == name), '')


def _at(node, name):
    for part in name.split('.'):
        node = node.get(part) if isinstance(node, dict) else None
    return node


def _put(node, path, value):
    for part, after in zip(path, path[1:]):
        fresh = [] if isinstance(after, int) else {}
        if isinstance(node, list):
            if not node:
                node.append(fresh)
            node = node[0]
        else:
            node = node.setdefault(part, fresh)
    if isinstance(node, dict):
        node[path[-1]] = value
    elif not node:
        node.append(value)


def _text(value):
    return '' if value is None else str(value).lower() if isinstance(value, bool) else str(value)


def _local(part):
    return re.sub(r'^\{[^}]*\}', '', str(part)).lstrip('@').rpartition(':')[2] if isinstance(part, str) else part


def details(payload, fmt, leave_out=(), taken=()):
    """({path in the map: example}, {path in the map: partner field}): everything that the partner sends, under its own names. A list stays a list.

    Two fields with the same name get the name of what they stand in as well."""
    found, sources = {}, {}
    rows = [(path, value) for path, value in leaves(normalize(payload, fmt)) if path]
    secret = lambda path: matching.SECRETS.search(str(path[-1])) and 'token' not in str(path[-1]).lower()
    # What the first item of a list fills elsewhere stays in the list: the others have one as well.
    rows = [(path, value) for path, value in rows if (path_name(path) not in leave_out or any(isinstance(part, int) for part in path)) and not isinstance(value, (dict, list)) and not secret(path)
            and not any(isinstance(part, int) and part for part in path)]  # The first item shows how all of them look.
    whole = []
    for path, value in rows:
        at = next((i for i, part in enumerate(path) if isinstance(part, int)), None)
        # The place of the name in the partner's path, and what follows it: the items of a list.
        whole.append((path, value, len(path) - 1 if at is None else at - 1))
    tops = {}
    for path, _, at in whole:
        if at >= 0:
            tops.setdefault(_local(path[at]), set()).add(path[:at + 1])
    for path, value, at in whole:
        if at < 0 or len(sources) >= MOST:
            continue
        name, up = _local(path[at]), at
        while (len(tops[_local(path[at])]) > 1 or name in taken) and up > 0:
            up -= 1
            name = f'{_local(path[up])}_{name}'
            if len({one[max(up, 0):] for one in tops[_local(path[at])]}) == len(tops[_local(path[at])]) and name not in taken:
                break
        name = f'partner_{name}' if name in taken else name
        if not re.fullmatch(r'[^\s.\[\]{}"$<>]+', str(name)):
            continue
        inside = (name, *(_local(part) for part in path[at + 1:]))
        if inside not in found:
            found[inside], sources[inside] = _text(value), path_name(path)
    return found, sources


# ---------------------------------------------------------------- st, msgid, processingStatus

def _turned(rule, target, turn):
    """The same decision with other words. A branch at the end that gives what the rest gives anyway is left out."""
    branches = [{**{key: value for key, value in branch.items() if key not in ('then', 'from', 'format')}, 'then': turn(branch.get('then'))} for branch in rule['branches']]
    other = turn(rule['else'])
    while len(branches) > 1 and branches[-1]['then'] == other:
        branches.pop()
    return {'target': target, 'branches': branches, 'else': other}


def _eq(name, values, then):
    values = list(dict.fromkeys(str(value) for value in values))
    return {'field': name, 'operator': 'in', 'value': values[:50], 'then': then} if len(values) > 1 else {'field': name, 'operator': 'eq', 'value': values[0], 'then': then}


_NO = reply_outcome.TROUBLE | {'refused', 'rejected', 'declined', 'cancelled', 'canceled', 'reversed', 'denied'}
# The codes of our own platform, which partners of the group use as well.
GROUP = {'TS': DONE, 'TF': REFUSED}
# After these nobody knows what became of the payment. Asking again is safe, and giving the money back is not.
_UNSURE = re.compile(r"(?i)time[- ]?d?[- ]?out|no response|not? (?:reply|answer)|unreachable|not reachable|malfunction|(?:system|server|host|network|switch|connection)\W+(?:\w+\W+)?(?:error|fail\w*|down|busy|unavailable|problem)|internal (?:\w+ )?error|technical|unavailable|try again|\bretry|status unknown|erreur (?:technique|syst|interne)|indisponible|erro (?:t[eé]cnico|do sistema|interno)|indispon[ií]vel")
# These say that the question about a payment failed, and nothing about the payment.
_ASKING = re.compile(r"(?i)not found|no such|does not exist|unknown (?:payment|transaction|reference|order|request|id)|invalid (?:request|reference|parameter|credential|format)|bad request|wrong (?:credential|password|user)|credential|unauthori[sz]ed|not authori[sz]ed|access denied|permission|introuvable|inexistant|n[aã]o encontrad")


def processing(rule, good, bad, known, others=(), reference='', pays=True):
    """(the condition of processingStatus, (what a person has to know about it or '', whether he has to look at it)). rule: the one of the state of the payment, with SUCCESS or COMPLETED, PENDING and FAILED.

    known: a reply_outcome.Known. others: the fields of which the document says that every value it does not name is a failure. reference: the partner's own number in the answer.
    pays: it answers a payment. When only the question about one fails, that says nothing about the payment."""
    word = lambda then: DONE if str(then).upper() in ('SUCCESS', 'COMPLETED') else OPEN if str(then).upper() == 'PENDING' else REFUSED
    branches = [{**{key: value for key, value in branch.items() if key != 'from'}, 'then': word(branch.get('then'))} for branch in rule['branches']]
    wins = [branch for branch in branches if branch['then'] == DONE]
    first = (wins or branches)[0]
    name = first['field']
    if not wins:
        # Only a failure can be told: an error that is there. That none is there proves no payment, so the number that the partner gives for one has to be there.
        proof = [{'field': reference, 'operator': 'exists', 'then': DONE}] if reference else []
        return {'target': PROCESSING, 'branches': branches + proof, 'else': OPEN if proof else DONE}, ('', False) if proof else ('The answer shows a payment that worked only by having no error', True)
    done = lambda value: any(business_conditions.holds(test, value) for branch in wins for test in business_conditions.tests(branch) if test['field'] == name)
    waits = [branch for branch in branches if branch['then'] == OPEN]
    still = lambda value: any(business_conditions.holds(test, value) for branch in waits for test in business_conditions.tests(branch) if test['field'] == name)
    refused = [branch for branch in branches if branch['then'] == REFUSED]
    sense, told = known.sensed.get(name), known.listed.get(name) or {}
    open_ = lambda said: bool(_UNSURE.search(str(said)) or not pays and _ASKING.search(str(said)))
    values, unsure = [], [str(value) for value, said in told.items() if open_(f'{value} {said}'.replace('_', ' '))]
    if sense:
        unsure += [outcome_rules.shown_as(one) for one in sense.of('refused') if open_(one.get('means')) or open_(str(one.get('value') or '').replace('_', ' '))]
        refused = [branch for branch in refused if branch['field'] != name]
        refused += outcome_rules.branches(replace(sense, kinds=[kind if outcome_rules.shown_as(one) not in unsure else '' for one, kind in zip(sense.values, sense.kinds)]), 'refused', REFUSED)
    values += [value for value, said in told.items() if not done(value) and not still(value) and not reply_outcome.PENDING.search(f'{value} {said}') and (BAD.search(f'{value} {said}'.replace('_', ' ').lower()) or _refuses(said, value))]
    shown = bad.get(name)
    if shown not in ('', None) and not isinstance(shown, (dict, list)) and not done(_text(shown)) and not still(_text(shown)):
        values.append(_text(shown))
    if first['operator'] == 'eq' and str(first.get('value')).lower() in ('true', 'false') and not first.get('also'):
        values.append('false' if str(first['value']).lower() == 'true' else 'true')
    values = [value for value in dict.fromkeys(map(str, values)) if value not in unsure and not still(value) and not any(business_conditions.holds(test, value) for branch in refused for test in business_conditions.tests(branch) if test['field'] == name)]
    if values:
        alone = next((branch for branch in refused if branch['field'] == name and branch['operator'] in ('eq', 'in') and not branch.get('also')), None)
        if alone:
            refused[refused.index(alone)] = _eq(name, [*(alone['value'] if isinstance(alone['value'], list) else [alone['value']]), *values], REFUSED)
        else:
            refused.insert(0, _eq(name, values, REFUSED))
    if first['operator'] in ('ne', 'exists'):
        # A receipt says that it worked, and an error that it did not.
        empty = sorted((name for name, value in good.items() if value in ('', None) and reply_outcome._words(name) & _NO and '.0' not in name), key=lambda one: 'code' not in reply_outcome._words(one))
        trouble = reply_outcome._trouble(good, bad) or next(iter(empty), '')
        refused += [{'field': trouble, 'operator': 'exists', 'then': REFUSED}] if trouble and trouble != name else []
    elif pays:
        # The call itself can fail, and then the field that decides is not there.
        said_no = [one for one, value in good.items() if one != name and reply_outcome.says_success(one) and str(value).lower() == 'true']
        refused += [{'field': one, 'operator': 'eq', 'value': 'false', 'then': REFUSED} for one in said_no[:1]]
        trouble = reply_outcome._trouble(good, bad) if bad and bad.get(name) in ('', None) and not said_no else ''
        refused += [{'field': trouble, 'operator': 'exists', 'then': REFUSED}] if trouble else []
    everything = name in others
    if everything:
        refused = [branch for branch in refused if branch['field'] != name] + [{'field': name, 'operator': 'exists', 'then': REFUSED}]
    if unsure and any(branch['operator'] not in ('eq', 'in') for branch in refused):
        waits = [*waits, _eq(name, [value for value in unsure if re.fullmatch(r'[\w.-]+', value)] or [unsure[0]], OPEN)]
    if sense and sense.accepted:
        # The contract says that this answer only takes the payment on. Whether it was paid, the status of the transaction says.
        wins = [{**branch, 'then': OPEN} for branch in wins]
    broad = any(branch['operator'] not in ('eq', 'in') for branch in refused)  # A range of failures can have a value in it that is still going on.
    found, seen = [], set()
    before = [branch for branch in waits if branch['field'] != name]  # Another field says that it is still going on, whatever this one says.
    for branch in [*before, *wins, *(waits if broad else []), *refused]:
        key = str(sorted((k, str(v)) for k, v in branch.items()))
        if key not in seen:
            seen.add(key)
            found.append(branch)
    note = f'After {", ".join(dict.fromkeys(unsure))[:80]} nobody knows what became of the payment, so it stays {OPEN}' if unsure else ''
    note = f'This answer only says that the payment was taken on, so it is never {DONE} here' if sense and sense.accepted else note
    return {'target': PROCESSING, 'branches': found[:10], 'else': OPEN}, (note, False) if refused else (f'The document does not say which answers are a refusal, so everything but a success stays {OPEN}', True)


def by_live_names(rows, answer, given, model, ruled=()):
    """What nothing else filled is filled by what live templates of other partners put there: AC_DESC in fullName. The model knows our fields by their real names."""
    pool = {name: tuple(name.split('.')) for name, value in given.items() if not isinstance(value, (bool, dict, list)) and '.0' not in name}
    for target, simple in NAMES[of(answer)].items():
        row = rows.get(simple)
        if target in ('st', 'msgid', 'msg', PROCESSING) or not row or simple in ruled or row['source_field'] not in ('', '='):
            continue
        exact = [name for name, path in pool.items() if model.seen(tuple(target.split('.')), path)]
        guess = (exact[0], .9) if len(exact) == 1 else model.best(tuple(target.split('.')), pool)
        if guess:
            row.update(source_field=guess[0], confidence=round(guess[1], 2), check=not model.seen(tuple(target.split('.')), pool[guess[0]]), reason='Live templates of other partners fill it from a field with this name')
            row.pop('suggestions', None)


def _of_a_word(name, value, known):
    """The decision for a field that holds the state of a payment in a word, when nothing explains it: the word of the example is the good one, unless it says something else."""
    listed = known.listed.get(name)
    wins, waits = reply_outcome.meanings(value, listed, name)
    branches = [_eq(name, wins, 'COMPLETED'), _eq(name, [one for one in waits if one not in wins] or ['PENDING'], 'PENDING')]
    refused = [code for code, kind in GROUP.items() if kind == REFUSED] if str(value) in GROUP else []
    return {'target': 'transactionStatus', 'branches': branches + ([_eq(name, refused, 'FAILED')] if refused else []), 'else': 'FAILED'}


def with_failed(partner, failure):
    """The good example with the fields that only the failed one has, empty: the map of an answer passes them on as well."""
    if failure is None or failure.format != partner.format or isinstance(partner.payload, list) or isinstance(failure.payload, list):
        return {}
    mine, theirs = [{path: value for path, value in leaves(normalize(one.payload, one.format)) if path} for one in (partner, failure)]
    if partner.format == 'XML' and {path[0] for path in mine} != {path[0] for path in theirs}:
        return {}
    whole = lambda path: any(path[:i] in mine for i in range(1, len(path) + 1)) or any(one[:len(path)] == path for one in mine)
    return {path: '' for path, value in theirs.items() if not any(isinstance(part, int) for part in path) and not isinstance(value, (dict, list)) and not whole(path)}


def _refuses(said, value):
    kind, sure = value_meanings.outcome_reader.meaning(str(said), '' if str(value).isdigit() else str(value))
    return kind == 'refused' and sure >= value_meanings.MAYBE


# ---------------------------------------------------------------- the whole answer

def fill(answer, preset, partner, plain_rows, conditions, reasons, unsure, good, bad, known, grow=True, direct=None):
    """Our answer in its real form: {'ours', 'rows', 'conditions', 'reasons', 'unsure', 'names', 'notes'}.

    plain_rows, conditions, reasons, unsure: what was decided, with plain names. grow: put everything that the partner sends into the map; not into a sample that a person entered."""
    form, ours = of(answer), copy.deepcopy(answer)
    rules = {rule['target']: rule for rule in conditions}
    made, rows, why, look, renamed, notes = [], {}, {}, set(), {}, []
    status, code, message = rules.get('status'), plain_rows.get('status') or {}, plain_rows.get('message') or {}
    if form == PAYMENT and status and preset.get('id') != 'TxnStatus':
        # “status”: “success” beside “payment_status”: “pending”: the order was taken, and the money is still on its way.
        asked = {name for branch in status['branches'] for name in (test['field'] for test in business_conditions.tests(branch))}
        still = next((name for name in reply_outcome._states(good, known) if name not in asked and isinstance(good[name], str) and reply_outcome.PENDING.search(good[name])), None)
        if still:
            waits = {'field': still, 'operator': 'eq', 'value': good[still], 'then': PLAIN['pending']}
            rules['status'] = status = {**status, 'branches': [waits, *status['branches']][:10]}
            reasons = {**reasons, 'status': f"{reasons.get('status') or reply_outcome.FOLLOWS}. {matching.leaf(reply_outcome._path(still))} can still be {good[still]} then"}
            unsure = set(unsure) | {'status'}
            text = rules.get('message')
            at = next((i for i, branch in enumerate(text['branches']) if not branch.get('from') and branch.get('then') == PLAIN_TEXT['done']), None) if text else None
            if at is not None:
                rules['message'] = {**text, 'branches': [*text['branches'][:at], {**waits, 'then': PLAIN_TEXT['waits']}, *text['branches'][at:]][:10]}

    def row(target, source, reason='', check=False, **more):
        rows[target] = {'target_field': target, 'source_field': source, 'confidence': 1.0 if not check else .6, 'reason': reason, 'check': check, **more}

    def moved(simple, target):
        """A field that only has another name in the real form."""
        renamed[simple] = target
        if simple in rules:
            made.append({**rules[simple], 'target': target})
            row(target, '')
        elif simple in plain_rows:
            rows[target] = {**plain_rows[simple], 'target_field': target}
        else:
            row(target, '=', 'The partner sends nothing like it, so it stays empty')
        if simple in reasons:
            why[target] = reasons[simple]
        if simple in unsure:
            look.add(target)

    good_id = str(answer['msgid'] or '200')
    bad_id = str(matching.failure_of(good_id)) if good_id != '200' else '400'
    if status:
        made.append(_turned(status, 'st', lambda then: then == PLAIN['success']))
        made.append(_turned(status, 'msgid', lambda then: good_id if then == PLAIN['success'] else bad_id))
        row('st', ''), row('msgid', '')
        why['st'], why['msgid'] = reasons.get('status', reply_outcome.FOLLOWS), reply_outcome.WITH_STATUS
        look |= {'st'} if 'status' in unsure else set()
    else:
        always = code.get('source_field') == f"={PLAIN['success']}"
        row('st', '=true' if always else '=false', code.get('reason') or matching.NO_OUTCOME, True, **({'suggestions': code['suggestions']} if code.get('suggestions') else {}))
        row('msgid', f'={good_id if always else bad_id}', code.get('reason') or matching.NO_OUTCOME, False)

    moved('message', 'msg')
    if form == LOOKUP:
        moved('customer.accountNumber', 'additionalInfo.customerReferenceNo')
        moved('customer.name', 'additionalInfo.fullName')
        _named_in_the_text(made, rows, why, message)
    else:
        moved('partnerReference', 'txnRes.authCode')
        state = rules.get('transactionStatus') or status
        its_own = (plain_rows.get('transactionStatus') or {}).get('source_field') or ''
        if 'transactionStatus' not in rules and its_own[:1] not in ('', '=', '@') and its_own in good:
            state = _of_a_word(its_own, good[its_own], known)
            reasons = {**reasons, 'transactionStatus': (plain_rows['transactionStatus'].get('reason') or reply_outcome.FOLLOWS)}
            rules = {**rules, 'transactionStatus': state}
        if state:
            reference = rows['txnRes.authCode']['source_field']
            others = {one.path for one in partner.fields if one.path and one.others == 'refused'}
            rule, (doubt, ask) = processing(state, good, bad, known, others, reference if reference[:1] not in ('', '=', '@') else '', preset.get('id') != 'TxnStatus')
            made.append(rule)
            row(PROCESSING, '')
            from_ = 'transactionStatus' if 'transactionStatus' in rules else 'status'
            said = reasons.get(from_) or reply_outcome.FOLLOWS
            if said == reply_outcome.FOLLOWS and status and status['branches'][0]['field'] == state['branches'][0]['field']:
                said = reasons.get('status') or said
            said = re.sub(r', and counts? as a failure', f', and stays {OPEN}', said)
            why[PROCESSING] = f'{said}. {doubt}' if doubt else f'{said}. Every other answer stays {OPEN}' if rule['else'] == OPEN and said != reply_outcome.FOLLOWS and OPEN not in said else said
            if from_ in unsure or ask:
                look.add(PROCESSING)
        else:
            row(PROCESSING, f'={OPEN}', code.get('reason') or matching.NO_OUTCOME, True)
    renamed.update({'status': 'st', 'code': 'msgid'})
    for target, simple in names(answer).items():
        if target not in rows and simple in {**plain_rows, **rules} and target not in NAMES[form]:
            moved(simple, target)  # A key of the map that the standard API asks for.
            if not grow and rows[target]['source_field'] == '=':
                rows[target]['check'] = True  # Somebody wants it there.

    # The map: what the partner sends, under the partner's names.
    if grow:
        decides = {test['field'] for rule in made if rule['target'] == 'st' for branch in rule['branches'] for test in business_conditions.tests(branch) if test['operator'] not in ('ne', 'exists')}
        used = {one['source_field'] for name, one in rows.items() if name.startswith('additionalInfo.')}
        # Only what msg shows is not repeated in the map, and not what it looks at.
        text = {name for rule in made if rule['target'] == 'msg' for name in [*(branch.get('from') for branch in rule['branches']), rule.get('else_from')] if name} - used | {rows['msg']['source_field']}
        root = MAP[form].split('.')
        node = _at(ours, MAP[form])
        kept = dict(node) if form == LOOKUP else {}
        shown, sources = details(partner.payload, partner.format, decides | text | used if form == LOOKUP else (), set(kept))
        _put(ours, root, kept)
        for inside, value in shown.items():
            _put(ours, (*root, *inside), value)
            target = '.'.join(map(str, (*root, *inside)))
            row(target, sources[inside], KEPT)
        if len(sources) >= MOST:
            notes.append(f'The partner sends very many fields. The first {MOST} of them are passed on.')
    else:
        for path, _ in leaves(normalize(ours, 'JSON')):
            target = path_name(path)
            if target not in rows:
                row(target, (direct or {}).get(target, '='), 'Our sample has it, and nothing of the partner is surely the same', target not in (direct or {}))
    for target, source in (direct or {}).items():
        if target in rows:
            row(target, source, 'You chose it')
            made = [rule for rule in made if rule['target'] != target]
    for target in ('st', 'msgid'):
        ours[target] = STATUS['success'] if target == 'st' else good_id
    return {'ours': ours, 'rows': rows, 'conditions': [rule for rule in made if rule['target'] in rows], 'reasons': why, 'unsure': look, 'names': renamed, 'notes': notes}


def _named_in_the_text(made, rows, why, message):
    """“msg” of a lookup is the text of the partner. A partner that sends one only when it failed has none for a customer that was found, and there it is his name."""
    name = rows['additionalInfo.fullName']['source_field']
    rule = next((one for one in made if one['target'] == 'msg'), None)
    if not rule or name[:1] in ('', '=', '@') or rule['branches'][-1].get('from') == name:
        return
    at = next((i for i, branch in enumerate(rule['branches']) if not branch.get('from') and str(branch.get('then')).lower() == 'success'), None)
    if at is not None:
        there = rule['branches'][at]['field'] == name and rule['branches'][at]['operator'] in ('ne', 'exists')
        rule['branches'] = [*rule['branches'][:at], {'field': name, 'operator': 'exists', 'from': name}, *rule['branches'][at + there:]][:10]
