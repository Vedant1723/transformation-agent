"""The live templates by name, in memory: what the search looks through, whose they are, and which API they are for.

It comes from what was learned, so it needs no call to the organisation. After a change only the rows that changed are read again.
"""
import re
import threading
import weakref
from collections import Counter
from datetime import timedelta
from typing import NamedTuple

from sqlalchemy import func, select

from app.biller_ai import countries
from app.knowledge.db_models import KnowledgeItemModel as Item
from app.transformations.workbench import leaves, normalize, path_name

TEMPLATE = 'LIVE_TEMPLATE'
# Words that say what a template does and not whose it is.
DOES = set('''process processing txn txns transaction transactions trans tran lookup lookups details detail status query enquiry inquiry enquire validate validation validator verify verification
    pay payment payments paybill billpay bill bills billing notify notification confirm confirmation reverse reversal refund token tokens vend vending create creation account accounts get post check balance fetch
    request response req res resp reply api apis uat prod test sit dev preprod template templates flow flows sculpt json xml soap rest new old update service services info information callback advice purchase
    topup recharge prepaid postpaid collection collections disbursement disburse deposit customer partner biller billers integration sync async do call'''.split())
# Where or how a template runs. That is no API: acme-ke-prod does not say what it does.
WHERE = set('uat prod production test testing sit dev preprod staging live demo api apis template templates flow flows sculpt json xml soap rest new old v'.split())


class Live(NamedTuple):
    opco: str
    tenant: str
    flow: str
    off: bool
    low: str
    parts: frozenset
    partner: str  # okra-water
    called: str  # Okra Water
    api: str  # ProcessTxn, or what the name says that it does. Empty: neither the name nor its fields say it.
    found: list | None  # What is worth a look in it. None: it was read by a version that did not look.


class _State:
    def __init__(self):
        self.mark, self.rows, self.lives, self.words, self.lock = None, {}, [], {}, threading.Lock()


_kept = weakref.WeakKeyDictionary()
_guard = threading.Lock()


def pieces(flow, opco=''):
    """The words of a name, without its country and version: okra-water-ke-ProcessTxn and OkraWaterProcessTxnKE_v2 have okra, water, Process and Txn.

    A name that begins with the country, such as Kenya Power, keeps it."""
    words = re.findall(r'(?<![A-Za-z])[vV]\d+(?![A-Za-z])|[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', flow)
    place = set(re.findall(r'[a-z]+', countries.name(opco).lower())) if opco in countries.OPCOS else set()
    return [w for i, w in enumerate(words) if w.lower() != opco.lower() and not (i and w.lower() in place) and not re.fullmatch(r'[vV]\d+', w)]


def _whose(words):
    """The words that are the partner's name, and those that say what the template does."""
    own = [w for w in words if w.lower() not in DOES]
    # A number at the end is no name.
    while own and own[-1].isdigit():
        own.pop()
    return own, [w for w in words if w.lower() in DOES]


def _live(meta, presets, words):
    from app.services.presets import suggest
    flow, opco = str(meta.get('flow') or ''), str(meta.get('country') or '')
    own, does = _whose(pieces(flow, opco))
    does = [w for w in does if w.lower() not in WHERE]
    api = words.get(' '.join(does).lower())
    if api is None:
        api = words[' '.join(does).lower()] = suggest(' '.join(does), presets) or ' '.join(does)
    return Live(opco, str(meta.get('tenant') or opco), flow, meta.get('why') == 'Disabled in Sculpt', flow.lower(), frozenset(re.split(r'[^a-z0-9]+', flow.lower())) | {p.lower() for p in pieces(flow)},
                '-'.join(w.lower() for w in own), ' '.join(w if w != w.lower() else w.capitalize() for w in own), api, meta.get('found'))


def _by_fields(db, rows, presets):
    """What a template is for when its name does not say it: the standard API whose request has most of the fields that it reads."""
    asked = {key: {path_name(path) for path, _ in leaves(normalize(preset['request'], 'XML' if isinstance(preset['request'], str) else 'JSON'))} for key, preset in presets.items()}
    open_ = [ident for ident, live in rows.items() if not live.api]
    for start in range(0, len(open_), 400):
        for ident, value in db.execute(select(Item.id, Item.value).where(Item.id.in_(open_[start:start + 400]))):
            reads = {source for side in (value or {}).get('sides') or [] if side.get('direction') == 'REQUEST' for source in (side.get('fields') or {}).values() if source[:1] != '@' and not source.startswith(('addProps', 'header'))}
            shares = sorted(((len(reads & fields), key) for key, fields in asked.items()), reverse=True)
            # Two fields of ours, more than any other API has, and at least half of those that are read.
            if shares and shares[0][0] >= 2 and shares[0][0] * 2 >= len(reads) and (len(shares) == 1 or shares[0][0] > shares[1][0]):
                rows[ident] = rows[ident]._replace(api=shares[0][1])
    return rows


def entries(db):
    """Every live template that is known: [Live]."""
    from app.services.presets import built_in
    engine = db.get_bind()
    with _guard:
        state = _kept.setdefault(engine, _State())
    mark = tuple(db.execute(select(func.count(Item.id), func.max(Item.updated_at)).where(Item.knowledge_type == TEMPLATE)).one())
    if state.mark == mark:
        return list(state.lives)
    with state.lock:
        if state.mark != mark:
            presets, ask = built_in(), select(Item.id, Item.metadata_json).where(Item.knowledge_type == TEMPLATE)
            read = lambda rows: _by_fields(db, {ident: _live(meta, presets, state.words) for ident, meta in rows}, presets)
            rows = {}
            if state.mark and state.mark[1] and mark[0]:
                # Most of the time one template was saved. A little more is read, because the clocks of two instances differ.
                rows = {**state.rows, **read(db.execute(ask.where(Item.updated_at >= state.mark[1] - timedelta(seconds=5))))}
            if len(rows) != mark[0]:
                rows = read(db.execute(ask))
            # A template that was read twice at the same moment is one template.
            state.rows, state.lives = rows, list({(live.opco, live.tenant, live.flow): live for _, live in sorted(rows.items(), key=lambda row: row[0])}.values())
            state.mark = mark
    return list(state.lives)


def partners(db):
    """{partner: [Live]}."""
    found = {}
    for live in entries(db):
        if live.partner:
            found.setdefault(live.partner, []).append(live)
    return found


def size(db, opco=''):
    """How much is known: {'templates', 'partners', 'countries'}, of one country or of all."""
    lives = [live for live in entries(db) if not opco or live.opco == opco]
    return {'templates': len(lives), 'partners': len({live.partner for live in lives if live.partner}), 'countries': len({live.opco for live in lives})}


def called(lives):
    """How most of its templates write the partner's name."""
    return Counter(live.called for live in lives).most_common(1)[0][0]


def shared_name(flow, opco):
    """What the same template is called in every country: okra-water-prod for okra-water-ke-prod."""
    return '-'.join(w.lower() for w in pieces(flow, opco)) or flow


def of(flow, opco):
    """The partner a flow belongs to: okra-water."""
    return '-'.join(w.lower() for w in _whose(pieces(flow, opco))[0])
