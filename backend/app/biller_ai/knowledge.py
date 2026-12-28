"""What was learned, for people: the names partners use for each of our fields, and what would be picked for a new name."""
import re

from sqlalchemy import func, select

from app.knowledge.db_models import KnowledgeItemModel as Item
from app.services import field_lessons, live_templates, presets
from app.services.field_learning import current_model
from app.transformations import field_reader, field_sense, matching, understanding
from app.transformations.field_model import path_of
from app.transformations.workbench import leaves, normalize, path_name


def _ours(db, user, side):
    """Our own fields: those of the standard APIs, and those that live templates use."""
    found = {}
    for preset in presets.all_presets(user, db).values():
        payload = preset[side]
        if isinstance(payload, dict):
            found.update({path_name(p): p for p, _ in leaves(normalize(payload, 'JSON')) if p and not any(isinstance(part, int) for part in p)})
    for entry in live_templates.glossary(db):
        if entry['side'] == side:
            found.setdefault(entry['field'], path_of(entry['field']))
    return found


def overview(db, user):
    """The glossary, and how much is known."""
    approved = db.scalar(select(func.count(Item.id)).where(Item.user_id == user.id, Item.source == 'user-feedback', Item.knowledge_type == 'TRANSFORMATION_PATTERN')) or 0
    words = live_templates.glossary(db)
    return {'glossary': words, 'names': sum(len(entry['names']) for entry in words), 'approved': approved, 'lessons': field_lessons.summary(db), 'learned': live_templates.summary(db)}


# What a field is, in plain words, where the word of the reader does not say it.
IS = {'phone': 'the phone number of the customer', 'receiver phone': 'the phone number of the one who receives it', 'account': 'the account of the customer', 'amount': 'the amount that is paid', 'amount due': 'what the customer has to pay', 'total with fee': 'the amount with the fee',
      'other amount': 'an amount, but not the one that is paid', 'currency': 'the currency', 'reference': 'our reference of the transaction', 'partner reference': "the partner's reference of the transaction", 'earlier value': 'something that the partner gave us in an earlier answer', 'date': 'the time of the transaction',
      'other date': 'another date than the one of the transaction', 'customer name': 'the name of the customer', 'first name': 'the first name of the customer', 'last name': 'the last name of the customer', 'biller': 'who is paid', 'caller': 'who calls the partner: that is us', 'secret': 'a password or a key', 'payment method': 'how it is paid',
      'operator': 'the mobile network: that is Airtel', 'channel': 'the channel that the customer used', 'kind of transaction': 'which kind of transaction it is', 'product': 'what is bought', 'count': 'a number of things', 'country': 'the country', 'language': 'the language', 'note': 'a text about the payment', 'email': 'an email address', 'place': 'a place',
      'identity': 'an identity document', 'link': 'an address on the web', 'switch': 'a yes or no', 'version': 'a version', 'seller': 'who sells it for the partner', 'bank': 'which bank it is', 'kind of account': 'which kind of account it is', 'status we send': 'a status that we send', 'session': 'a session', 'balance': 'a balance', 'fee': 'the fee',
      'result code': 'the code that says how it went', 'result text': 'the text that says how it went', 'error code': 'the code of an error', 'error text': 'the reason of a failure', 'token': 'the token that the customer gets', 'payment state': 'the state of the payment', 'account state': 'the state of the account'}


def _as_written(text, meant, known):
    """The words of a description that decided what it says, the way it writes them."""
    meant, found = {word for one in meant for word in one.split()}, {}
    for word in re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text):
        if meant & set(field_reader.tokens(word, known)):
            found.setdefault(word.lower(), word)
    return list(found.values())[:3]


def described(db, user, name, side, text):
    """What this description says that a field is, and which field of ours holds that."""
    by, path = field_lessons.reader_for(user, db), path_of(name) if name else ()
    sense = field_sense.of(path, {'description': text}, '', side, by)
    part, sure = sense.part, round(sense.chance, 2)
    if part not in IS or sense.chance < .4:
        return {'field': '', 'confidence': sure, 'reason': 'It does not know what this describes. In a template it would ask you', 'others': [], 'is': '', 'words': []}
    found = []
    for preset in sorted(presets.all_presets(user, db).values(), key=lambda one: one['id'] != 'ProcessTxn'):
        payload = preset[side]
        if isinstance(payload, dict):
            found += understanding.holders(payload).get(part, []) if side == 'request' else [name_ for name_, value in ((path_name(p), v) for p, v in leaves(normalize(payload, 'JSON')) if p) if understanding.part_of_answer(name_, value) == part]
    if part == 'account' and side == 'request':
        found = ['orderDetails.accountNumber', *found]
    alone = {'secret': 'Nobody but the partner knows it, so it asks for it', 'caller': 'The partner gives it to us, so it asks for it', 'payment method': 'It takes the value of the partner for mobile money', 'operator': 'It takes the value of the partner for Airtel'}
    form = field_sense.phone_form(sense.text, '', '') if part in ('phone', 'receiver phone') else ''
    found = list(dict.fromkeys(found))
    return {'field': found[0] if found else '', 'confidence': sure, 'reason': f'It is {IS[part]}' + ('' if found else '. ' + alone.get(part, 'Our request has no such field, so it adds one' if side == 'request' else 'Our answer has no such field')),
            'others': found[1:4], 'is': part, 'words': _as_written(text, by.why(path, text, '', '', side, 6), by.known), **({'values': sense.codes} if len(sense.codes) > 1 else {}), **({'form': form} if form else {})}


def attempt(db, user, name, side, text=''):
    """What this partner name would be matched with, and why. text: what a document says about it, which comes before the name."""
    name = name.strip()
    if text.strip():
        return described(db, user, name, side, text.strip())
    model, ours = current_model(user.id, db), _ours(db, user, side)
    nothing = matching.Samples({})
    path = path_of(name)
    if side == 'request':
        pool = {field: (parts, '') for field, parts in ours.items()}
        pool.setdefault('orderDetails.accountNumber', (('orderDetails', 'accountNumber'), ''))
        payment = {k: v for k, v in pool.items() if k.startswith(('payer.', 'payee.', 'txn.', 'orderDetails.', 'meta.'))} or pool
        # The payment is the usual request; a lookup uses the same names in fewer places.
        for fields in (payment, pool):
            found, confidence, reason = matching.find(path, '', fields, nothing, model, 'REQUEST')
            if found:
                return {'field': found, 'confidence': round(confidence, 2), 'reason': _said(reason), 'others': [o for o in matching.suggestions(path, '', fields, 4) if o != found]}
        fixed, reason, _ = matching.without_source(path, 'x', 'REQUEST')
        return {'field': '', 'confidence': 0, 'reason': reason or 'Nothing fits clearly. It would be left for you to pick.', 'others': matching.suggestions(path, '', payment, 4), 'fixed': fixed == '='}
    best = []
    for field, target in ours.items():
        found, confidence, reason = matching.find(target, '', {name: (path, '')}, nothing, model, 'RESPONSE')
        if found:
            best.append((confidence, field, reason))
    best.sort(key=lambda item: (-item[0], len(item[1])))
    if not best:
        return {'field': '', 'confidence': 0, 'reason': 'Nothing fits clearly. It would be left for you to pick.', 'others': []}
    return {'field': best[0][1], 'confidence': round(best[0][0], 2), 'reason': _said(best[0][2]), 'others': [field for _, field, _ in best[1:4]]}


def _said(reason):
    from app.services.template_work import SAID
    return SAID.get(reason, reason)
