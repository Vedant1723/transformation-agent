"""Conservative collection planning and business-field matching for sample payloads."""
from app.core.observability import traced as _log_traced, exception_event as _log_exception
import re
from difflib import SequenceMatcher
from functools import lru_cache


def local_name(value):
    """Match namespaced XML elements by their business name, not their namespace URI."""
    return re.sub(r'^\{[^}]*\}', '', str(value))


@_log_traced('app.transformations.structure.tokens', level=10)
def tokens(value):
    value = local_name(value)
    words = {w.lower().removesuffix('s') for w in re.sub(r'([a-z])([A-Z])', r'\1 \2', str(value)).replace('_', ' ').split()}
    synonyms = {'line':'item','entry':'item','record':'item','product':'item'}
    return {synonyms.get(word, word) for word in words}


def plural_wrapper(parent, child):
    """Items around Item, Bills around BillDetail, ItemList around Item: a wrapper whose last word is the child's, in the plural.

    Sharing any word is not enough: PaymentResult does not hold a list of ResultCode.
    """
    if local_name(parent).lower() == local_name(child).lower():
        return False
    words = re.sub(r'([a-z])([A-Z])', r'\1 \2', str(local_name(parent))).replace('_', ' ').replace('-', ' ').lower().split()
    if not words:
        return False
    last = words[-1]
    if last in ('list', 'array', 'collection', 'set') and len(words) > 1:
        head = words[-2]
    elif re.search(r'(?<![sui])s$', last):  # Not status, address or analysis.
        head = last[:-3] + 'y' if last.endswith('ies') else last[:-2] if last.endswith(('ses', 'xes', 'ches', 'shes')) else last[:-1]
    else:
        return False
    if not re.search('[aeiouy]', head):
        return False  # Sts is short for status in ISO 20022, and no plural: TxInfAndSts does not hold a list of TxSts.
    synonyms = {'line': 'item', 'entry': 'item', 'record': 'item', 'product': 'item'}
    return synonyms.get(head, head) in tokens(child)


@_log_traced('app.transformations.structure.collections', level=10)
def collections(value, xml=False, path=()):
    found = {}
    if isinstance(value, list):
        found[path] = path + (0,)
        if value:
            found.update(collections(value[0], xml, path + (0,)))
        return found
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + (key,)
            # XML can show only one item in a plural wrapper; DOM still exposes a sequence.
            if xml and path and isinstance(child, (dict,str)) and plural_wrapper(path[-1], key):
                found[child_path] = child_path
            found.update(collections(child, xml, child_path))
    return found


def _held(value, path=()):
    """{the name of a field in this item: its value}, without what stands in lists of its own."""
    if isinstance(value, dict):
        return {name: said for key, inner in value.items() for name, said in _held(inner, path + (key,)).items()}
    return {} if isinstance(value, list) else {path: value}


def alike(one, two):
    """0 to 1: do these two items hold the same things, whatever their lists are called? Equal values and equal names count."""
    mine, theirs = _held(one), _held(two)
    said = lambda value: '' if value is None or isinstance(value, bool) else str(value).strip().casefold()
    values, names = {said(v) for v in theirs.values()} - {'', '0', '1'}, {frozenset(tokens(p[-1])) for p in theirs if p}
    equal = [path for path, value in mine.items() if said(value) in values]
    found = {*equal, *(path for path in mine if path and frozenset(tokens(path[-1])) in names)}
    # One small number that is the same proves nothing.
    return len(found) / len(mine) if len(found) > 1 or any(len(said(mine[path])) > 1 for path in equal) else 0


def in_step(texts, items):
    """Is every text of a list in the item at the same place of the other list? One word that both have by chance proves nothing."""
    return isinstance(items, list) and len(texts) <= len(items) and all(alike(one, items[i]) for i, one in enumerate(texts))


@_log_traced('app.transformations.structure.plan_loops', level=10)
def plan_loops(target, source_collections, xml=False, source_sample=None):
    plans, warnings = {}, []
    def item(path):
        value = source_sample
        for part in path:
            value = value[part] if isinstance(value, dict) and part in value or isinstance(value, list) and isinstance(part, int) and part < len(value) else None
        return value
    def walk(value, path=(), parent=None):
        is_list = isinstance(value, list)
        item_path = path + (0,) if is_list else path
        prototype = value[0] if is_list and value else value
        wrapper = isinstance(value, dict) and path and any(isinstance(v, (dict,list)) and tokens(k) & tokens(path[-1]) for k,v in value.items())
        if is_list or (xml and isinstance(value, (dict,str)) and len(path) > 1 and not wrapper):
            eligible, inside = [], []
            for source, source_item in source_collections.items():
                owners = [p for p, item in source_collections.items() if p != source and source[:len(item)] == item]
                owner = max(owners, key=len) if owners else None
                if owner != parent:
                    continue
                name = path[-1] if path else ''
                score = len(tokens(name) & tokens(source[-1]))
                if score:
                    eligible.append((score, source, source_item))
                elif is_list and value and (same := alike(prototype, item(source_item))) >= .5 and (isinstance(prototype, (dict, list)) or in_step(value, item(source))):
                    inside.append((same, source, source_item))
            # Another name for the list, such as rows for lines, does not matter when what is in it is the same.
            eligible = sorted(eligible or inside, key=lambda x:x[0], reverse=True)
            if eligible and (len(eligible) == 1 or eligible[0][0] > eligible[1][0]):
                if is_list and not value:
                    raise ValueError(f'Target list {".".join(map(str,path))} needs one example item to define the output fields.')
                _, source, source_item = eligible[0]
                plans[item_path] = {'source':source, 'prototype':source_item, 'variable':f'row{len(plans)}'}
                parent = source
            elif eligible:
                warnings.append(f'{".".join(map(str,path))}: multiple source collections match; no loop inferred. Rename the target collection to disambiguate.')
        if is_list:
            if value:
                walk_children(prototype, item_path, parent)
        else:
            walk_children(value, path, parent)
    def walk_children(value,path,parent):
        if isinstance(value,dict):
            for key,child in value.items():
                walk(child,path+(key,),parent)
    walk(target)
    return plans, warnings


ALIASES = {
    'fullname': {'fullname','name'},
    'name': {'name','fullname'},
    'code': {'productid','productcode','code','sku'},
    'description': {'productname','description','name'},
    'price': {'unitprice','price'},
    'msisdn': {'mobilenumber','msisdn','phone','phoneNumber'.lower()},
    'customerphone': {'mobilenumber','msisdn','phone','phonenumber'},
    'amount': {'amount','amt','value','total','4'},
    'currency': {'currency','currencycode','curr','49'},
    '4': {'4','amount'},
    '49': {'49','currency'},
    'currencycode': {'currency','currencycode'},
    'method': {'paymentmethod','method'},
    'value': {'amount','value'},
    'reference': {'transactionid','reference','referenceid'},
    'id': {'customerid','subscriberid','id'},
}
# Phone and transaction-reference names are interchangeable in either direction.
for _group in ({'msisdn','mobilenumber','mobileno','phonenumber','phone','mobile'},
               {'transactionid','txnid','reference','referenceid'}):
    for _name in _group:
        ALIASES[_name] = ALIASES.get(_name, set()) | _group


# Opposite parties of one payment. Their names differ by a letter or two, but they are never the same field.
OPPOSITES = {'payer': 'payee', 'payee': 'payer', 'sender': 'receiver', 'receiver': 'sender',
             'debit': 'credit', 'credit': 'debit', 'debtor': 'creditor', 'creditor': 'debtor',
             'source': 'destination', 'destination': 'source'}


# Whose field it is, in any language: the one who pays, or the one who is paid. A customer's name is never the name of the biller.
PAYS = {'payer', 'customer', 'client', 'subscriber', 'sender', 'debtor', 'buyer', 'consumer', 'tenant', 'student', 'patient', 'passenger', 'member', 'taxpayer', 'borrower', 'insured', 'owner', 'parent', 'candidate', 'resident', 'guest', 'donor', 'depositor'}
IS_PAID = {'payee', 'biller', 'merchant', 'partner', 'beneficiary', 'receiver', 'recipient', 'creditor', 'seller', 'company', 'shop', 'store'}


@lru_cache(maxsize=16384)
def _roles(path):
    return {re.sub(r'[^a-z]', '', local_name(str(p)).lower()) for p in path if not isinstance(p, int)} & set(OPPOSITES)


@lru_cache(maxsize=8192)
def party(path):
    """'pays', 'is paid' or '' for the party that a field belongs to. The name itself counts first, then what is around it."""
    from app.transformations.meaning import words
    for part in reversed([p for p in path if not isinstance(p, int)]):
        found = set(words(local_name(str(part))))
        sides = [name for name, known in (('pays', PAYS), ('is paid', IS_PAID)) if found & known]
        if len(sides) == 1:
            return sides[0]
        if sides:
            return ''  # customerBillerId says both.
    return ''


VAGUE = {'name', 'code', 'type', 'id', 'number'}


def of_another(target_path, source_path):
    """Is "name", "code" or "type" of the source the one of a party that the target does not speak of? "description" is not the name of the biller."""
    whose = party(tuple(source_path))
    return bool(whose) and re.sub(r'[_\s-]+', '', local_name(str(source_path[-1]))).lower() in VAGUE and party(tuple(target_path)) != whose


def opposite(target_path, source_path):
    """True when the target belongs to one party and the source to the other, such as payer and payee, or customer and biller."""
    mine, theirs = _roles(tuple(target_path)), _roles(tuple(source_path))
    if any(OPPOSITES[role] in theirs and role not in theirs for role in mine):
        return True
    one, two = party(tuple(target_path)), party(tuple(source_path))
    return bool(one and two and one != two)


@_log_traced('app.transformations.structure.choose', level=10)
def choose(target_path, candidates):
    # Partner contracts often vary only in casing and separators.
    canonical = lambda value: re.sub(r'[_\s-]+', '', local_name(value)).lower()
    leaf = canonical(target_path[-1])
    aliases = ALIASES.get(leaf, {leaf})
    scored = []
    for name, (path, value) in candidates.items():
        source_leaf = canonical(path[-1])
        if of_another(target_path, path):
            continue
        score = 1.0 if source_leaf == leaf else .94 if source_leaf in aliases else 0
        # Only close lexical matches; unrelated "id" fields must not win on a generic suffix.
        if not score:
            score = SequenceMatcher(None, leaf, source_leaf).ratio()
            if score < .82:
                continue
        context = set().union(*(tokens(p) for p in target_path[:-1]))
        source_context = set().union(*(tokens(p) for p in path[:-1]))
        if 'subscriber' in context:
            context.add('customer')
        score += .04 * len(context & source_context)
        scored.append((score, name))
    scored.sort(reverse=True)
    if not scored or (len(scored)>1 and abs(scored[0][0]-scored[1][0])<.02):
        return '', 0, 'No unambiguous field match'
    return scored[0][1], min(scored[0][0],1), 'Context-aware field match'
