"""Whether an answer of the partner says that it worked, and what our status, code and message are then.

A result code with a known value for success decides, or the state of the payment when the document says what its values mean. Without one, the
samples show the difference: a field that only a good answer has, or one that only the failed answer has. The state of a bill or an account, such as
UNPAID, says nothing about the call, so there an answer that has a state is a good one. Pending is never a success.
"""
import re
from dataclasses import dataclass, field

from app.transformations import billing_terms, contracts, matching, outcome_rules, roles
from app.transformations.document_codes import BAD
from app.transformations.document_payloads import yes_and_no
from app.transformations.languages import english

PENDING = re.compile(r'(?i)pending|\bpend\b|\bpdng\b|await|waiting|unconfirmed|queued|initiated|scheduled|submitted|\bnew\b|processing|in[ _-]?pro(?:gress|cess)|not[ _-]?started|on[ _-]?hold|requires|unspecified|'
                     r'en[ _]?cours|en[ _]?attente|pendente|em[ _]?processamento|aguardando')
STATES = {'status', 'state', 'standing'}
# In these the state is the one of a customer, a bill or an account, and none of the call.
ABOUT_THINGS = {'LookupDetails', 'AccountStatus', 'CreateAccount'}
# What only a good answer has, the most telling first.
TELLING = ('partner reference', 'token', 'customer name', 'account', 'amount due', 'amount', 'customer id')
TROUBLE = {'error', 'fault', 'failure', 'failed'}
WORKED = set('success successful ok valid isvalid posted created paid approved accepted found exists processed completed done registered issuccess enrolled credited confirmed recorded'.split())
# "profileSaved": true says that it worked.
DID = WORKED | set('saved sent received queued delivered updated acknowledged settled sold loaded opened activated succeeded done submitted notified credited debited transferred'.split())
# Words for a payment that is neither done nor refused. Alone they say it, inside a sentence they can mean anything.
STILL = set('requested approved submitted unresolved received sent created open held unknown ambiguous authorized authorised accepted new review'.split())
FOLLOWS = 'Follows the result of the partner'
WITH_STATUS = 'Goes with our status'
OWN = 'The partner repeats our own number in another field, and this is its own'
DONE = set('success successful succeeded completed complete paid settled done finalised finalized executed credited delivered posted ok succes reussi sucesso'.split())
ACCEPTED = {'accepted', 'approved', 'confirmed', 'processed'}
NOT_DONE = {'not', 'un', 'partially', 'partial', 'with', 'no', 'never', 'be'}


@dataclass
class Known:
    """What the document says about the fields of an answer, besides the samples."""
    listed: dict = field(default_factory=dict)  # {field: {value: what it means}}
    echoed: set = field(default_factory=set)    # The fields that repeat our request. A failed answer may do that as well.
    made: set = field(default_factory=set)      # The fields whose sample value is nobody's: 0 and false of a sample that was built from a field table.
    asked: bool = False                         # Our request is known, so that a number which it does not have is the partner's own.
    why: str = ''                               # What the document says about the state that was used, for the person who looks at it.
    states: set = field(default_factory=set)    # The fields that hold how a payment stands, whatever they are called.
    waits: tuple = ()                           # The values of the result code that say it is still going on.
    sensed: dict = field(default_factory=dict)  # {field: what its values mean}, an outcome_rules.Sense each.
    decided: dict | None = None                 # The rule for our status, where the document leaves no doubt.


def _path(name):
    return tuple(int(p) if p.isdigit() else p for p in re.sub(r'\{[^}]*\}', '', name).split('.'))


def _words(name):
    return set(roles.words(_path(name)[-1]))


def _in_list(name):
    return any(isinstance(p, int) for p in _path(name))


def _is_word(value):
    return isinstance(value, str) and bool(re.search(r'[A-Za-z]{2}', value)) and len(value) <= 40 and len(value.split()) <= 3


def _split(value):
    """The words of a value: ACCEPTED_SETTLEMENT and acceptedSettlement are two."""
    return {w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-zà-ÿ]+', str(value))}


def is_state(name):
    return bool(_words(name) & STATES)


def successes(listed):
    """The values for success among the ones that a document explains. ACCEPTED is none of them beside COMPLETED: there it is only on its way."""
    sound = lambda text: not PENDING.search(text) and not _split(text) & NOT_DONE and not BAD.search(' '.join(sorted(_split(text))))
    wins = [value for value, text in (listed or {}).items() if _split(text) & (DONE | ACCEPTED) and sound(text)]
    return [value for value in wins if _split(listed[value]) & DONE] or wins


def meanings(value, listed=None, name=''):
    """(the values that say it worked, the ones that say it is still going on) of a state: as the document explains them, or like its example.

    name: the field, because statut and estado have words in their own language."""
    wins, listed = successes(listed), listed or {}
    waits = [one for one, text in listed.items() if one not in wins and (PENDING.search(text) or wins and _split(text) & ACCEPTED and not _split(text) & NOT_DONE)]
    like = str(value or '')
    lower, title = (lambda words: [w.lower() for w in words]), (lambda words: [w.replace('_', ' ').title() for w in words])
    # Without an example nobody knows how the partner writes it.
    styled = lambda words: words if like.isupper() else lower(words) if like.islower() else title(words) if like else words + title(words) + lower(words)
    leaf = str(_path(name)[-1]).lower() if name else ''
    language = 'fr' if re.search(r'etat|statut(?!s)|resultat|retour', leaf) else 'pt' if re.search('estado|resultado|situacao', leaf) else ''
    done = styled(['SUCCESS', 'SUCCESSFUL', 'COMPLETED', 'PAID'] + {'fr': ['SUCCES', 'EFFECTUE', 'PAYE'], 'pt': ['SUCESSO', 'PROCESSADO', 'PAGO']}.get(language, [])) + ['OK']
    going = styled(['PENDING', 'PROCESSING', 'IN_PROGRESS'] + {'fr': ['EN_COURS', 'EN_ATTENTE'], 'pt': ['PENDENTE', 'EM_PROCESSAMENTO']}.get(language, []))
    return wins or ([value] if like and not PENDING.search(like) else done), waits or going


USUAL = {'success', 'successful', 'completed', 'paid', 'ok'}


def is_guess(rule, good, listed=None):
    """Whether the good values of a rule are the usual words, because neither the document nor its example has one."""
    branch = rule['branches'][0]
    values = {str(one).casefold() for one in branch['value']} if isinstance(branch.get('value'), list) else set()
    known = {str(one).casefold() for one in (listed or {})} | {str(good.get(branch['field'])).casefold()}
    return USUAL <= values and not values & known


def doubt(rule, good, listed=None):
    """What a person has to know about a rule that the document does not settle."""
    branch = rule['branches'][0]
    called = re.sub(r'\{[^}]*\}', '', branch['field']).split('.')[-1]
    if is_guess(rule, good, listed):
        return f'The document does not say which value of {called} means success, so the usual words for it are used. Ask the partner for the exact ones'
    if branch['operator'] in ('ne', 'exists') and branch.get('value') in ('', None):
        return f'The answer has no field that says how it went. When {called} is there, it counts as a success'
    return FOLLOWS


def still_going(listed, wins):
    """The values of a state that are neither a success nor a failure, such as REQUESTED and SUBMITTED beside COMPLETED and FAILED."""
    return [value for value, said in (listed or {}).items() if str(value) not in wins and (PENDING.search(f'{value} {said}') or _split(value) <= STILL and _split(value))]


def _of_an_error(name, value):
    """Is this what an error is called? VALIDATION_ERROR in error.code is no success, although the sample of a schema has it beside everything else."""
    around = set().union(*(roles.words(p) for p in _path(name)[:-1] if isinstance(p, str)))
    return bool(around & (TROUBLE | {'errors', 'faults'})) or _is_word(value) and bool(_split(value) & (TROUBLE | {'invalid', 'exception', 'denied', 'rejected', 'declined', 'refused', 'erreur', 'erro'}))


def _is_one_of(name, values, then):
    return {'field': name, 'operator': 'in', 'value': values, 'then': then} if len(values) > 1 else {'field': name, 'operator': 'eq', 'value': values[0], 'then': then}


def _states(good, known):
    """The fields that hold a state in a word, such as ACTIVE or PAID_OUT, or in a code that the document explains."""
    speaks = lambda name: (_words(name) & STATES or roles.words(_path(name)[-1]) == ('result',)) and not _words(name) & {'message', 'description', 'text', 'reason', 'code'}
    return [name for name, value in good.items() if name in known.states or (_is_word(value) or value in ('', None) or successes(known.listed.get(name))) and speaks(name) and not _in_list(name)]


def _telling(good, bad, known, blank=False):
    """The field that says best that this is a good answer: one that the failed answer does not have or has empty. blank: going by the names, because the sample has no values."""
    ranked = []
    for order, (name, value) in enumerate(good.items()):
        path = _path(name)
        if (name in bad if blank else value in ('', None)) or isinstance(value, (bool, dict, list)) or _in_list(name) or bad and bad.get(name) not in ('', None):
            continue
        concept = (billing_terms.concept(path) or ('',))[0] or roles.role(path, value)[0]
        words = _words(name)
        if words & {'message', 'description', 'date', 'time', 'currency', 'request', 'timestamp'} or concept in ('date', 'currency') and not bad or concept in ('our reference', 'reference') and not bad and (name in known.echoed or not known.asked) or blank and matching.speaks_of_outcome(path):
            continue
        rank = 0 if words & {'receipt', 'token'} else 1 + TELLING.index(concept) if concept in TELLING else len(TELLING) + (1 if words & (STATES | {'number', 'id', 'name'}) else 2)
        if not blank or rank < len(TELLING) + 2 and not words & {'page', 'cursor', 'next', 'version', 'type'}:
            ranked.append((rank + (50 if name in known.echoed and not bad else 0), order, name))
    return min(ranked)[2] if ranked else ''


def _only_one(good):
    """An answer with a single field: having it is all that it can say."""
    names = [name for name, value in good.items() if not isinstance(value, (bool, dict, list)) and not _in_list(name) and _words(name) != {'header'}]
    return names[0] if len(names) == 1 and not matching.speaks_of_outcome(_path(names[0])) and not _words(names[0]) & {'message', 'description', 'text', 'reason', 'code', 'error', 'cursor', 'page', 'next', 'total', 'count'} else ''


def _trouble(good, bad):
    """The field that says best that something went wrong: one that only the failed answer has, such as error or faultstring."""
    ranked = []
    for order, (name, value) in enumerate(bad.items()):
        path, words = _path(name), _words(name)
        parents = {'.'.join(name.split('.')[:i]) for i in range(1, len(name.split('.')))}
        if name in good or parents & set(good) or isinstance(value, (bool, dict, list)) or _in_list(name):
            continue
        around = set().union(*(roles.words(p) for p in path if isinstance(p, str)))
        rank = next((i for i, some in enumerate((TROUBLE, {'code'}, {'reason'}, {'message', 'text'}, {'description', 'detail', 'title'})) if words & some), 5)
        if rank < 5 or around & TROUBLE:
            ranked.append((rank, order, name))
    return min(ranked)[2] if ranked else ''


def _of_the_call(name):
    """Is this the state of the call itself, whatever was asked for? responseStatus and resultat are."""
    return bool(_words(name) & {'response', 'result', 'return', 'reply'})


def says_success(name):
    """“success” and “isValid” say it themselves, also where a schema has false everywhere. withdrawStatus does not."""
    return str(_path(name)[-1]).lower().replace('_', '') in ('success', 'successful', 'issuccess', 'issuccessful', 'succeeded', 'requestsuccessful', 'valid', 'isvalid', 'verified', 'isverified', 'accepted', 'posted', 'paid', 'ispaid')


def main_rule(rule, good, bad, status, preset, known):
    """(the rule for our status, is it certain). rule: what a result code gives, or None."""
    if known.decided:
        return known.decided, True
    yes, no = status['success'], status['failure']
    decide = lambda branch, other: {'target': status['field'], 'branches': [branch], 'else': other}
    filled = lambda name: decide({'field': name, 'operator': 'ne', 'value': '', 'then': yes}, no)
    is_ = lambda value, text: str(value).strip().lower() == text
    explained = lambda name: successes(known.listed.get(name))
    if rule and rule['branches'][0].get('then') == yes and _of_an_error(rule['branches'][0]['field'], rule['branches'][0].get('value')):
        rule = None
    if rule:
        branch = rule['branches'][0]
        name, value = branch['field'], branch.get('value')
        state = _is_word(value) and not matching._good(value, _path(name))
        if is_(value, 'true') or is_(value, 'false'):
            # A sample that was made from a schema has false everywhere. "error": false is the good one, though.
            good_one = 'false' if _words(name) & TROUBLE else 'true'
            return decide({'field': name, 'operator': 'eq', 'value': good_one, 'then': yes}, no), is_(value, good_one)
        if state and preset in ABOUT_THINGS and _words(name) & (STATES | {'result'}) and not _split(value) & DID:
            other = bad.get(name)
            if _is_word(other) and not re.search(r'(?i)\b(?:active|paid|open|closed|enabled)\b', other):
                return decide({'field': name, 'operator': 'eq', 'value': other, 'then': no}, yes), False
            if not PENDING.search(value):
                return filled(name), False
        elif state and preset in ABOUT_THINGS and _split(value) & DID and not _split(value) & WORKED and not PENDING.search(value):
            return rule, False  # "delivered": a good word, only an unusual one.
        elif not state or not PENDING.search(value) and value in meanings(value, known.listed.get(name), name)[0]:
            return rule, True
    # Names that are not English, such as codeRetour, or a word for success that is known everywhere.
    tells = matching.indicator({name: (_path(name), value) for name, value in good.items() if not _of_an_error(name, value)})
    if tells and not (bad and bad.get(tells[0]) == tells[1]):
        return matching.outcome(status['field'], yes, tells) | {'else': no}, matching.certain(yes, tells)
    # "answer": "OK", where the failed answer has "NO": whatever it is called, it says how it went.
    pair = yes_and_no({name: value for name, value in good.items() if not _in_list(name)}, bad or {})
    if pair and not isinstance(good[pair], bool):
        return decide({'field': pair, 'operator': 'eq', 'value': good[pair], 'then': yes}, no), True
    # The state of a payment, from what the document says about its values. One that is still pending is no success.
    states = [name for name in _states(good, known) if preset not in ABOUT_THINGS or _of_the_call(name)]
    for name in sorted(states, key=lambda name: not explained(name)):
        if explained(name) or PENDING.search(str(good[name])):
            if explained(name):
                each = known.listed[name].items()
                known.why = f'The document says what “{_path(name)[-1]}” can be: ' + ', '.join(value if value.lower() in said.lower() else f'{value} = {said}' for value, said in each)[:160]
            return decide(_is_one_of(name, meanings(good[name], known.listed.get(name), name)[0], yes), no), bool(explained(name))
    # "posted": true, where the failed answer has false.
    flags = [name for name, value in good.items() if isinstance(value, bool) and name in known.made and not _words(name) & TROUBLE]
    named = lambda name: str(_path(name)[-1]).lower() in WORKED or bool(_words(name) & (DID | {'status', 'result'})) and not _words(name) & (TROUBLE | {'more', 'next', 'last', 'page', 'test', 'sandbox', 'partial'})
    flag = next((name for name, value in good.items() if is_(value, 'true') and bad and is_(bad.get(name), 'false')), '') or next(
        (name for name, value in good.items() if (is_(value, 'true') or name in flags) and named(name)), '') or (flags[0] if len(flags) == 1 == len(good) else '')
    if flag:
        return decide({'field': flag, 'operator': 'eq', 'value': 'true', 'then': yes}, no), says_success(flag) or bool(bad and is_(bad.get(flag), 'false') and is_(good[flag], 'true'))
    # "error": false, where the failed answer has true.
    flag = next((name for name, value in good.items() if is_(value, 'false') and _words(name) <= TROUBLE | {'is', 'has', 'any'} and not is_(bad.get(name), 'false')), '')
    if flag:
        return decide({'field': flag, 'operator': 'eq', 'value': 'false', 'then': yes}, no), is_(bad.get(flag), 'true')
    name = _telling(good, bad, known)
    if name:
        return filled(name), False
    # From here on the sample has only names. A receipt or a token is there when it worked, and a state has a word for it.
    name = _telling(good, bad, known, True)
    if name and _words(name) & {'receipt', 'token'}:
        return filled(name), False
    if states:
        return decide(_is_one_of(states[0], meanings(good[states[0]], known.listed.get(states[0]), states[0])[0], yes), no), False
    # A result code without a known value: only the partner can say.
    unknown = [one for one, value in good.items() if value in ('', None) and 'code' in _words(one) and matching.speaks_of_outcome(_path(one)) and one not in bad]
    name = name if not unknown or bad else ''
    name = name or (next(iter(_states(good, known)), '') if preset == 'AccountStatus' and not unknown else '') or _only_one(good)
    if name:
        return filled(name), False
    name = _trouble(good, bad)
    return (decide({'field': name, 'operator': 'ne', 'value': '', 'then': no}, yes), False) if name else (None, False)


def shown(rule, status, good, bad, known):
    """({field: value} for the good sample, {field: value} for the failed one): what they need so that they show what the rule looks at.

    A sample that was made from a schema has no values, and the field that only a failed answer has is not in the good one."""
    branch = rule['branches'][0]
    name, value, works = branch['field'], branch.get('value'), branch['then'] == status['success']
    example = contracts.example(str(_path(name)[-1])) or 'DEMO'
    one, other = good.get(name), bad.get(name)
    if branch['operator'] == 'ne':
        return ({name: example} if works and one in ('', None) else {} if works or name in good else {name: ''}), ({name: example} if not works and other in ('', None) else {})
    allowed = value if isinstance(value, list) else [value]
    made = one in ('', None) or isinstance(one, bool) or name in known.made or next(iter(known.listed.get(name) or {None: ''})) == one  # Nobody wrote this value: it is the first that is allowed.
    typed = lambda text: text == 'true' if isinstance(one, bool) else int(text) if isinstance(one, (int, float)) and re.fullmatch(r'-?\d+', str(text)) else text
    return ({name: typed(allowed[0])} if works and made and str(one).lower() not in {str(v).lower() for v in allowed} else {}), {}


def pending_word(status):
    """What our status says while a payment is still going on: PENDING beside SUCCESS and FAILED. None for a status that only knows good and bad."""
    worked = status.get('success')
    return status.get('pending') or (matching.pending_of(worked) if isinstance(worked, str) and matching.pending_of(worked) != matching.failure_of(worked) else None)


def with_pending(rule, status, good, preset, known):
    """The rule for our status, with the values that say neither yes nor no: they are not reported as a failure, because the partner may still finish the payment.

    Only values that the document explains, that its example shows, or that are known from a standard. Nothing is made up."""
    branch, pending = rule['branches'][0], pending_word(status)
    if not pending or preset in ('LookupDetails', 'AccountStatus') or len(rule['branches']) != 1 or branch.get('operator') not in ('eq', 'in') or branch.get('then') != status['success'] or branch.get('also') or branch.get('any'):
        return rule
    name, wins = branch['field'], {str(one) for one in (branch['value'] if isinstance(branch['value'], list) else [branch['value']])}
    listed = known.listed.get(name) or {}
    waits = [value for value in dict.fromkeys([*(meanings('', listed, name)[1] if successes(listed) or any(PENDING.search(text) for text in listed.values()) else []), *still_going(listed, wins), *known.waits]) if value not in wins and (value in listed or value in known.waits)]
    shown = good.get(name)
    if isinstance(shown, str) and PENDING.search(shown) and _is_word(shown) and shown not in {*waits, *wins}:
        waits.append(shown)
    return {**rule, 'branches': [branch, _is_one_of(name, waits[:20], pending)]} if waits else rule


def follow(rule, status, name, value):
    """The same decision for another of our fields: 200 where the status is SUCCESS, 202 where it is PENDING, and 400 where it is FAILED."""
    other, going = matching.failure_of(value), pending_word(status)
    turn = lambda then: value if then == status['success'] else matching.pending_of(value) if going and then == going else other
    return {'target': name, 'branches': [{**branch, 'then': turn(branch['then'])} for branch in rule['branches']], 'else': turn(rule['else'])}


def reference(good, known):
    """(the partner's own reference in an answer, is it certain): receiptNumber before transactionId, and never a number that we sent."""
    levels = {}
    for name, value in good.items():
        path = _path(name)
        if name not in known.echoed and not isinstance(value, bool) and not _in_list(name) and (level := matching.whose(path)) is not None:
            levels.setdefault(level, []).append((len(_words(name)), len(path), name))
    best = sorted(levels[min(levels)]) if levels else []
    return (best[0][2], len(best) == 1 and min(levels) < 3) if best and (len(best) == 1 or best[0][:2] < best[1][:2]) else ('', False)


# In a document of the partner, "your" is us and "our" is the partner.
YOURS = re.compile(r"\b(?:your|you|clients?|callers?|senders?|requesters?|merchants?|original|echo\w*|same|(?:in|from|of) the request)\b")
THEIRS = re.compile(r'\b(?:our|generated|assigned|internal|issued|given|returned|receipt|(?:of|for) the (?:payment|collection|transaction|transfer|disbursement|deposit|withdrawal|sale|purchase|vend|topup|recharge))\b')
NUMBER = re.compile(r'\b(?:references?|receipt|confirmation|identifier|id|number)\b')


def answer_part(text):
    """What a description of a field in an answer says that it holds, by the names of billing_terms. '' when it does not say."""
    said = english(str(text or '')).lower()
    if billing_terms.DUE.search(said):
        return 'amount due'
    if re.search(r'\b(?:tokens?|voucher|recharge) (?:code|pin|number|to (?:enter|load|key))|\b(?:the|\d+[- ]digits?) token\b', said) and not re.search(r'\b(?:access|bearer|session|auth\w*)\b', said):
        return 'token'
    part, sure = roles.by_description(text)
    if sure and part in ('customer name', 'account'):
        return part
    return ('our reference' if YOURS.search(said) else 'partner reference' if THEIRS.search(said) else '') if NUMBER.search(said) and part in ('', 'reference') else ''


def described(open_ones, fields, good, known):
    """{our field: (partner field, its description)} for fields of ours that no name fills, where one description of the partner says that it is the one."""
    said = {}
    for one in fields:
        if one.path in good and one.path not in known.echoed and one.description and not _in_list(one.path):
            said.setdefault(answer_part(one.description), []).append(one)
    found = {name: said.get((billing_terms.concept(_path(name)) or ('',))[0]) or [] for name in open_ones}
    return {name: (ones[0].path, ones[0].description) for name, ones in found.items() if len(ones) == 1}


def settle(rule, ours, good, bad, preset, known=None, chosen=None):
    """{our field: ('rule', condition, certain) or ('field', partner field, certain)} for everything of ours that depends on how it went.

    rule: what the result code gives for our status, or None; ours: our answer; good, bad: the fields of the partner's answers; preset: ours with id and status;
    chosen: {our field: partner field} so far."""
    status, known = preset.get('status') or {}, known or Known()
    if not status.get('field'):
        return {}
    good = {name: '' if name in known.made and not isinstance(value, bool) else value for name, value in good.items()}
    main, certain = main_rule(rule, good, bad, status, preset['id'], known)
    if not main:
        return {}
    main = with_pending(main, status, good, preset['id'], known)
    found = {status['field']: ('rule', main, certain)}
    states = [name for name in _states(good, known) if good[name] not in ('', None) or known.listed.get(name) or preset['id'] not in ('LookupDetails', 'CreateAccount')]
    decides = main['branches'][0]['field']
    for name, value in ours.items():
        path, words = _path(name), _words(name)
        if name == status['field'] or _in_list(name):
            continue
        if words & STATES and words & {'account', 'customer', 'subscriber'}:
            # The state itself is the answer that was asked for.
            own = [one for one in states if one != decides or not matching._good(good[one], _path(one))] or [one for one in states if one == decides and preset['id'] == 'AccountStatus']
            best = [one for one in own if _words(one) & {'account', 'customer', 'subscriber', 'member', 'policy', 'card', 'line', 'user'}] or own
            if best:
                found[name] = ('field', best[0], len(best) == 1)
            elif preset['id'] == 'AccountStatus' and str(value).casefold() == 'active':
                turned = follow(main, status, name, value)
                same = lambda then: then if then == value else 'INACTIVE' if str(value).isupper() else 'Inactive'
                found[name] = ('rule', {**turned, 'branches': [{**b, 'then': same(b['then'])} for b in turned['branches']], 'else': same(turned['else'])}, False)
        elif words & STATES and words & {'transaction', 'payment'} and (told := next((one for one in sorted(known.sensed.values(), key=lambda one: (one.name == decides, not one.of('waits'))) if one.state), None)):
            waits = 'PENDING' if str(value).isupper() else 'Pending'
            found[name] = ('rule', outcome_rules.rule(told, name, value, waits, matching.failure_of(value)), outcome_rules.is_plain(told))
        elif words & STATES and words & {'transaction', 'payment'}:
            own = [one for one in states if not (one == decides and len(states) > 1 and certain)] or states
            best = next((one for one in own if _words(one) & {'transaction', 'payment'}), own[0] if own else '')
            if best:
                explained = known.listed.get(best)
                wins, waits = meanings(good[best], explained, best)
                found[name] = ('rule', {'target': name, 'branches': [_is_one_of(best, wins, value), _is_one_of(best, waits, 'PENDING' if str(value).isupper() else 'Pending')], 'else': matching.failure_of(value)},
                               matching._good(good[best], _path(best)) or bool(successes(explained)))
            else:
                found[name] = ('rule', follow(main, status, name, value), False)
        elif (chosen or {}).get(name) in known.echoed and (billing_terms.concept(path) or ('',))[0] == 'partner reference':
            # The partner repeats our own number. Its own is another one.
            other, sure = reference(good, known)
            if other:
                found[name] = ('field', other, sure)
        elif matching.says_outcome(path, value):
            found[name] = ('rule', follow(main, status, name, value), certain)
        elif words == {'message'} and str(value).strip().casefold() in matching.SUCCESS_WORDS:
            found[name] = ('text', follow(main, status, name, value), certain)
    return found
