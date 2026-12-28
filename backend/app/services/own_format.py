"""A format of ours for an API that none of the standard APIs fits: a token, a reversal, the registration of a merchant.

It is a proposal, and as small as it can be. The answer begins like every answer of ours, with status, code and message, and goes on with what the partner sends,
under plain names. The request starts with our transaction number, and gets a field for whatever the partner needs that nobody else can know (request_gaps does that).
"""
import re

from app.transformations import matching
from app.transformations.request_gaps import _called
from app.transformations.workbench import leaves, normalize, path_name

ID = 'Own'
STATUS = {'field': 'status', 'success': 'SUCCESS', 'failure': 'FAILED', 'pending': 'PENDING'}
MOST = 40
NOTE = 'None of our standard APIs does this, so this format of ours is a proposal. Its names can be changed.'


def _wrapped(path):
    """Without the envelope of a message: Envelope, Body, and the element or object around everything."""
    return [part for part in path if not (isinstance(part, str) and re.fullmatch(r'(?i)(?:\{[^}]*\})?(?:envelope|body|data|response|result|payload|document)', part))] or list(path[-1:])


def answer(payload, fmt, leave_out=()):
    """({our field: example}, {our field: the partner's field}) for what the partner sends. leave_out: the fields that status and message are made of."""
    ours, mappings = {}, {}
    try:
        found = [(path, value) for path, value in leaves(normalize(payload, fmt)) if path]
    except (ValueError, TypeError, RecursionError):
        return ours, mappings
    for path, value in found:
        name = path_name(path)
        if name in leave_out or isinstance(value, (dict, list)) or len(mappings) >= MOST or matching.SECRETS.search(str(path[-1])) and 'token' not in str(path[-1]).lower():
            continue
        at = next((i for i, part in enumerate(path) if isinstance(part, int)), None)
        if at is not None:
            if any(part != 0 for part in path if isinstance(part, int)) or at == 0:
                continue  # The first entry shows how all of them look.
            # A list stays a list, with the names of the partner.
            node, whole = ours, [str(path[at - 1]).rpartition('}')[2], *path[at:]]
            for one, after in zip(whole, whole[1:]):
                one = one.rpartition('}')[2] if isinstance(one, str) else one
                fresh = [] if isinstance(after, int) else {}
                if isinstance(node, list):
                    if not node:
                        node.append(fresh)
                    node = node[0]
                else:
                    node = node.setdefault(one, fresh)
            last = str(whole[-1]).rpartition('}')[2]
            if isinstance(node, dict):
                node[last] = value
                mappings['.'.join(str(part).rpartition('}')[2] if isinstance(part, str) else str(part) for part in whole)] = name
            continue
        parts = _wrapped(path)
        called = next((one for one in (*_called(tuple(parts)), '_'.join(map(str, parts))) if one not in ours and one not in ('status', 'code', 'message')), None)
        if called:
            ours[called] = value
            mappings[called] = name
    return ours, mappings


def standard(name, request, response, outcome):
    """The format in the form of a standard API, and the mappings of its answer. outcome: how the answer says whether it worked, as onboarding.outcome_of has it, or None."""
    more, mappings = answer(response.payload, response.format, {(outcome or {}).get('field') if not (outcome or {}).get('present') else '', (outcome or {}).get('message')}) if response and not isinstance(response.payload, list) else ({}, {})
    return {'id': ID, 'name': name or 'This API', 'keywords': '', 'custom': True, 'request': {'transactionId': 'TXN1000000001'},
            'response': {'status': 'SUCCESS', 'code': '200', 'message': 'Success', **more}, 'status': dict(STATUS)}, mappings
