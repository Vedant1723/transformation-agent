"""The organisation's standard API formats: starting examples plus the owner's saved versions."""
import copy
import json
import re
from fastapi import HTTPException
from lxml import etree
from sqlalchemy import select
from app.core.observability import traced
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.transformations.meaning import words
from app.transformations.source_presets import preset_payload
from app.transformations.workbench import leaves, normalize, path_name

KIND = 'STANDARD_API'
BUILT_IN = {
    'LookupDetails': ('Customer details', 'account validation|validation|validate|lookup|look up|enquiry|inquiry|customer|account detail|bill detail|fetch bill|get bill|balance|name check|verify'),
    'ProcessTxn': ('Process transaction', 'payment|process|pay bill|pay|purchase|vend|post|transaction|topup|top up|recharge|advice|notify'),
    'TxnStatus': ('Transaction status', 'payment status|status|query transaction|check transaction|transaction enquiry|transaction inquiry|reconcil'),
    'CreateAccount': ('Create account', 'create account|create customer|register|registration|onboard|open account'),
    'AccountStatus': ('Account status', 'account status|customer status'),
}


# Example formats with realistic values. Replace them with the organisation's real contracts in the UI. additionalInfo and partnerResponse are maps: answer_form fills them with all that a partner sends.
FORMATS = {
    # The organisation's lookup contract, with made-up values.
    'LookupDetails': ({'channel': 'leap', 'msisdn': '0788000000', 'tenantId': 'RW', 'customerReferenceNo': '0788000000',
                       'customerParameters': {'user_id': '0788000000'}},
                      {'st': True, 'msgid': '200', 'msg': 'Success', 'additionalInfo': {'customerReferenceNo': '1234567890', 'fullName': 'Demo Customer'}}),
    # The organisation's process-transaction contract, with made-up values. The PIN block is a placeholder.
    'ProcessTxn': ({'meta': {'channel': 'selfcare', 'keyId': '45'},
                    'payer': {'account': {'addrType': 'MOBILE', 'details': {'msisdn': '0788000000'}}, 'countryCode': 'KE',
                              'credentials': [{'data': 'ENCRYPTED-PIN-BLOCK', 'subType': 'MPIN', 'type': 'PIN'}], 'seq': 0,
                              'txnAmount': {'currency': 'KES', 'total': '10'}, 'type': 'INDIVIDUAL'},
                    'payee': {'code': 'demo_biller', 'countryCode': 'KE', 'name': 'demo_biller', 'payAddrType': 'ALIAS',
                              'payAddress': 'demo_biller', 'seq': 0, 'type': 'PARTNER'},
                    'txn': {'ref': '00000000-0000-0000-0000-000000000001', 'countryCode': 'KE', 'externalId': 'EXT-0001',
                            'note': 'Bill payment', 'td': 'PUSH', 'ts': '2026-01-01T00:00:00.000Z', 'txnType': 'TXN_MERCHPAY'},
                    'orderDetails': {}},
                   {'st': True, 'msgid': '200', 'msg': 'Success', 'txnRes': {'partnerResponse': {'reference': 'REF0001'}, 'authCode': 'REF0001', 'processingStatus': 'PROCESSED'}}),
    'TxnStatus': ({'transactionId': 'TXN1000000001', 'billerCode': 'DEMO_BILLER'},
                  {'st': True, 'msgid': '200', 'msg': 'Success', 'txnRes': {'partnerResponse': {'reference': 'REF0001'}, 'authCode': 'REF0001', 'processingStatus': 'PROCESSED'}}),
    'CreateAccount': (preset_payload('CreateAccount'), {'status': 'SUCCESS', 'code': '200', 'message': 'Success', 'accountNumber': '1234567890'}),
    'AccountStatus': (preset_payload('AccountStatus'), {'status': 'SUCCESS', 'code': '200', 'message': 'Success', 'accountStatus': 'ACTIVE'}),
}


def built_in():
    return {key: {'id': key, 'name': name, 'keywords': words, 'custom': False,
                  'request': copy.deepcopy(FORMATS[key][0]), 'response': copy.deepcopy(FORMATS[key][1]),
                  'status': {'field': 'st', 'success': True, 'failure': False} if 'st' in FORMATS[key][1] else {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED', 'pending': 'PENDING'}} for key, (name, words) in BUILT_IN.items()}


def rows(user, db):
    return db.scalars(select(Item).where(Item.user_id == user.id, Item.knowledge_type == KIND).order_by(Item.id)).all()


@traced('app.services.presets.all_presets', level=20)
def all_presets(user, db):
    found = built_in()
    for row in rows(user, db):
        found[row.key] = {**row.value, 'id': row.key, 'custom': True}
    return found


@traced('app.services.presets.listing', level=20)
def listing(user, db):
    return {'success': True, 'data': {'presets': list(all_presets(user, db).values())}}


def check(payload, side):
    fmt = 'XML' if isinstance(payload, str) and payload.lstrip().startswith('<') else 'JSON'
    try:
        fields = {path_name(path) for path, _ in leaves(normalize(payload, fmt))}
    except (ValueError, TypeError, RecursionError, etree.XMLSyntaxError) as exc:
        raise HTTPException(422, f'The {side} is not a valid JSON object or XML document.') from exc
    if not fields:
        raise HTTPException(422, f'The {side} has no fields.')
    return (json.loads(payload) if isinstance(payload, str) and fmt == 'JSON' else payload), fields


@traced('app.services.presets.save', level=20)
def save(request, user, db):
    if request.action == 'delete':
        row = next((r for r in rows(user, db) if r.key == request.id), None)
        if row is None:
            raise HTTPException(404, 'There is no saved version of this API to remove.')
        db.delete(row)
        db.commit()
        return listing(user, db)
    key = request.id or re.sub(r'[^A-Za-z0-9]+', '-', request.name).strip('-')[:60]
    if not key:
        raise HTTPException(422, 'Give this API a name.')
    existing = rows(user, db)
    row = next((r for r in existing if r.key == key), None)
    if not request.id and (row or key in BUILT_IN):
        raise HTTPException(409, 'An API with this name already exists.')
    if row is None and len(existing) >= 100:
        raise HTTPException(422, 'At most 100 standard APIs can be saved.')
    sent, _ = check(request.request, 'request')
    returned, fields = check(request.response, 'response')
    status = request.status.model_dump() if request.status and request.status.field else None
    if status and status['field'] not in fields:
        raise HTTPException(422, f"The status field “{status['field']}” is not in the response.")
    previous = all_presets(user, db).get(key, {})
    value = {'name': request.name.strip(), 'keywords': request.keywords if request.keywords is not None else previous.get('keywords', ''),
             'request': sent, 'response': returned, 'status': status}
    if row:
        row.value = value
    else:
        db.add(Item(knowledge_type=KIND, key=key, value=value, confidence=1.0, scope='USER', user_id=user.id, source='standard-api', metadata_json={}))
    db.commit()
    return listing(user, db)


def suggest(name, presets):
    """Most specific keyword wins; saved formats win ties. None when nothing matches."""
    text = re.sub(r'([a-z])([A-Z])', r'\1 \2', name).lower().replace('_', ' ').replace('-', ' ')
    best = None
    for preset in presets.values():
        words = [w.strip() for w in re.split(r'[|,]', preset.get('keywords') or '') if w.strip()] + [preset['name'].lower()]
        hits = [w for w in words if re.search(r'\b' + (re.escape(w) if not re.fullmatch(r'[a-z ?]+', w) else w), text)]
        if hits:
            rank = (max(len(h) for h in hits), len(hits), preset['custom'])
            if best is None or rank > best[0]:
                best = (rank, preset['id'])
    return best[1] if best else None


def suggest_by_fields(payload, fmt, presets, model):
    """When the title says nothing, the API whose request covers clearly more of the partner's fields."""
    from app.transformations import billing_terms
    try:
        targets = [path for path, _ in leaves(normalize(payload, fmt))][:60]
    except (ValueError, TypeError, etree.XMLSyntaxError):
        return None
    scores = []
    for preset in presets.values():
        try:
            own = 'XML' if isinstance(preset['request'], str) else 'JSON'
            pool = {path_name(path): path for path, _ in leaves(normalize(preset['request'], own))}
        except (ValueError, TypeError, etree.XMLSyntaxError):
            continue
        scores.append((len({found[0] if isinstance(found, tuple) else found for target in targets
                            if (found := model.best(target, pool) or billing_terms.suggest(target, pool))}), preset['id']))
    scores.sort(reverse=True)
    clear = scores and scores[0][0] >= 2 and (len(scores) == 1 or scores[0][0] > scores[1][0])
    if clear and scores[0][1] not in BUILT_IN:
        return scores[0][1]
    meant = by_parts(payload, fmt)
    if meant in presets:
        return meant
    if clear:
        return scores[0][1]
    # No clear overlap of fields: fall back on what the fields mean (a lookup or a process transaction).
    from app.transformations import contracts
    kind = contracts.classify(payload, fmt)['kind']
    preset = {'lookup': 'LookupDetails', 'payment': 'ProcessTxn'}.get(kind)
    return preset if preset in presets else None


def by_parts(payload, fmt):
    """What a request is for, from the parts it has: an amount is paid, a customer alone is looked up, and a payment alone is asked about."""
    from app.transformations.roles import role
    parts, person = {}, set()
    for path, value in leaves(normalize(payload, fmt)):
        part, sure = role(path, value)
        if part:
            parts[part] = parts.get(part) or sure
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            parts.setdefault('number', False)
        person |= {'email', 'address', 'birth', 'gender', 'surname', 'first', 'last'} & set(words(path[-1]))
    if 'amount' in parts or parts.get('reference') and (parts.get('account') or parts.get('phone')) and {'amount', 'number'} & set(parts):
        return 'ProcessTxn'
    if len(person) >= 2:
        return 'CreateAccount'
    if parts.get('account') or 'phone' in parts:
        return 'LookupDetails'
    return 'TxnStatus' if parts.get('reference') else None


def copy_of(preset, side):
    return copy.deepcopy(preset[side])
