"""Reading, changing and comparing records without knowing their full schema."""
import copy
import difflib
import hashlib
import json
import re

HIDDEN = '••••••'
SECRET = {'password', 'passwd', 'pwd', 'secret', 'clientsecret', 'token', 'accesstoken', 'apikey', 'privatekey', 'authorization', 'clienttoken', 'credential', 'credentials', 'pin', 'passphrase'}
# x-api-key, clientSecret and Ocp-Apim-Subscription-Key end like this.
SECRET_ENDS = ('apikey', 'secret', 'password', 'passwd', 'token', 'secretkey', 'accesskey', 'subscriptionkey', 'privatekey', 'credential', 'credentials', 'authorization', 'passphrase')
# Set by the organisation's systems, so never part of a copy or a comparison.
MANAGED = {'id', 'optlock', 'createdat', 'updatedat', 'createdby', 'updatedby', 'createddate', 'lastmodifieddate', 'lastmodifiedby', 'lastmodifiedat', 'partnerid', 'circuitstate'}


def _key(name):
    return re.sub(r'[^a-z0-9]', '', str(name).lower())


def secret(name):
    """Does a field with this name hold a password or a key?"""
    key = _key(name)
    return key in SECRET or key.endswith(SECRET_ENDS)


def find(data, key, value):
    """The first object anywhere in the answer whose key has this value, ignoring upper and lower case."""
    if isinstance(data, dict):
        if str(data.get(key, '')).lower() == str(value).lower():
            return data
        data = list(data.values())
    if isinstance(data, list):
        for item in data:
            found = find(item, key, value)
            if found is not None:
                return found
    return None


def rows(data):
    """The list of records in an answer, however it is wrapped."""
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        lists = [value for value in data.values() if isinstance(value, list) and value and isinstance(value[0], dict)]
        if lists:
            return rows(max(lists, key=len))
        nested = [rows(value) for value in data.values() if isinstance(value, dict)]
        return max(nested, key=len, default=[])
    return []


def hide(value, key=''):
    """Replace passwords and tokens before a record leaves the backend."""
    if isinstance(value, dict):
        named = secret(value.get('name', ''))
        return {k: HIDDEN if named and k == 'value' and v else hide(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [hide(item, key) for item in value]
    return HIDDEN if secret(key) and value not in (None, '', False, True) else value


def restore(value, current, path=''):
    """Put hidden values back from the live record. One that cannot be matched is an error, never saved as dots."""
    if isinstance(value, dict):
        source = current if isinstance(current, dict) else {}
        return {k: restore(v, source.get(k), f'{path}.{k}' if path else k) for k, v in value.items()}
    if isinstance(value, list):
        source = current if isinstance(current, list) else []
        def match(i, item):
            # Filters are matched by name, so removing one does not shift another one's password.
            if isinstance(item, dict) and item.get('name'):
                same = [c for c in source if isinstance(c, dict) and c.get('name') == item['name']]
                before = sum(isinstance(v, dict) and v.get('name') == item['name'] for v in value[:i])
                return same[before] if before < len(same) else None
            return source[i] if i < len(source) else None
        return [restore(item, match(i, item), f'{path}.{i}') for i, item in enumerate(value)]
    if value == HIDDEN:
        if current in (None, '') or isinstance(current, (dict, list)):
            raise ValueError(f'Enter a value for {path}. The hidden one could not be found.')
        return current
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if number(value) and number(current) and float(value) == float(current):
        return current  # A browser writes 2.0 as 2 and rounds numbers of more than 15 digits. Neither is a change.
    return value


def leaves(value, path=''):
    if isinstance(value, dict) and value:
        return [leaf for k, v in value.items() for leaf in leaves(v, f'{path}.{k}' if path else str(k))]
    if isinstance(value, list) and value:
        return [leaf for i, v in enumerate(value) for leaf in leaves(v, f'{path}.{i}')]
    return [(path, value)]


def _split(value, path):
    """Path parts, resolved against the record because some keys contain dots."""
    parts, rest = [], path
    while rest:
        if isinstance(value, list):
            part = rest.split('.', 1)[0]
            if not part.isdigit() or int(part) >= len(value):
                raise KeyError(path)
            parts.append(int(part))
        else:
            keys = sorted((k for k in (value or {}) if rest == k or rest.startswith(k + '.')), key=len, reverse=True) if isinstance(value, dict) else []
            part = keys[0] if keys else rest.split('.', 1)[0]
            if not isinstance(value, dict) or (not keys and '.' in rest):
                raise KeyError(path)
            parts.append(part)
        rest = rest[len(str(part)) + 1:]
        value = value[parts[-1]] if isinstance(value, list) else value.get(parts[-1])
    return parts


def put(record, path, value):
    """A copy of the record with one value changed."""
    result = copy.deepcopy(record)
    parts, node = _split(result, path), result
    for part in parts[:-1]:
        node = node[part]
    node[parts[-1]] = value
    return result


def get(record, path):
    for part in _split(record, path):
        record = record[part] if isinstance(record, list) else record.get(part)
    return record


def diff(before, after):
    old, new = dict(leaves(before)), dict(leaves(after))
    same = lambda a, b: a == b and type(a) is type(b)
    return [{'path': path, 'before': old.get(path), 'after': new.get(path), 'kind': 'added' if path not in old else 'removed' if path not in new else 'changed'}
            for path in dict.fromkeys([*old, *new]) if path not in old or path not in new or not same(old[path], new[path])]


def compare(left, right):
    """Differences that matter between two countries; ids and timestamps always differ."""
    return [d for d in diff(left, right) if not any(_key(part) in MANAGED for part in d['path'].split('.'))]


OWN_ID = re.compile(r'(?i)[0-9a-f]{16,64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')


def of_the_country(change, left, right):
    """Is this a difference that every two countries have: the country itself, its currency, or an ID that each system gives out? left and right: (code, name, currency)."""
    before, after = change.get('before'), change.get('after')
    if not isinstance(before, str) or not isinstance(after, str):
        return False
    if OWN_ID.fullmatch(before) and OWN_ID.fullmatch(after):
        return True
    def plain(text, words):
        for word, mark in zip(words, '\1\2\3'):
            text = re.sub(rf'(?i)(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])', mark, text)
        return text
    return plain(before, left) == plain(after, right)


def unmanaged(record):
    if isinstance(record, dict):
        return {k: unmanaged(v) for k, v in record.items() if _key(k) not in MANAGED}
    return [unmanaged(v) for v in record] if isinstance(record, list) else record


def as_before(before, live):
    """An earlier state of a record, with everything that the organisation's systems keep themselves as it is now."""
    if not isinstance(before, dict) or not isinstance(live, dict):
        return before
    own = lambda key: _key(key) in MANAGED or _key(key) in ('version', 'reason')
    return {**{k: live[k] if own(k) and k in live else as_before(v, live.get(k)) for k, v in before.items()}, **{k: v for k, v in live.items() if own(k)}}


def fingerprint(record):
    return hashlib.sha256(json.dumps(record, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


ALIASES = {
    'route': {'timeout': 'metadata.response-timeout', 'read timeout': 'metadata.response-timeout', 'response timeout': 'metadata.response-timeout', 'connection timeout': 'metadata.connect-timeout',
              'connect timeout': 'metadata.connect-timeout', 'url': 'uri', 'address': 'uri', 'target': 'uri', 'domain': 'uri', 'host': 'uri', 'partner url': 'uri', 'status': 'active'},
    'biller': {'retries': 'retryConfigDetails.maxRetries', 'retry': 'retryAllowed', 'retry count': 'retryConfigDetails.maxRetries', 'max retries': 'retryConfigDetails.maxRetries', 'currency': 'defaultCurrency',
               'category': 'categoryCode', 'route': 'routeId', 'nickname': 'nickName', 'reversal': 'reversalAllowed'},
    'passthrough': {'url': 'apiUrl', 'path': 'apiUrl', 'host': 'domain', 'address': 'domain', 'status': 'valid'},
    'template': {'method': 'httpMethod', 'address': 'url', 'request': 'requestTemplate', 'response': 'responseTemplate'},
}


def _words(text):
    return [w.lower() for w in re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', text)]


def resolve(text, record, kind):
    """Field paths that a person could mean, best first. One entry means it is certain."""
    known = [path for path, _ in leaves(record)]
    text = text.strip().strip('"“”\'')
    if text in known:
        return [text]
    alias = ALIASES.get(kind, {}).get(' '.join(_words(text)))
    if alias:
        for path in known:
            if path.lower() == alias.lower() or _key(path) == _key(alias):
                return [path]
    asked = _words(text)
    if not asked:
        return []
    ranked = []
    for path in known:
        have, last = _words(path), _words(path.rsplit('.', 1)[-1])
        hits = sum(max((1 if w == a else .85 if difflib.SequenceMatcher(None, w, a).ratio() >= .82 else 0 for w in have), default=0) for a in asked) / len(asked)
        if hits < .8:
            continue
        extra = len([w for w in last if not any(w == a or difflib.SequenceMatcher(None, w, a).ratio() >= .82 for a in asked)])
        ranked.append((hits - .08 * extra - .06 * path.count('.'), path))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]))
    best = [path for score, path in ranked if score >= ranked[0][0] - .001]
    return best[:8]


UNITS = {'ms': 1, 'millisecond': 1, 'milliseconds': 1, 's': 1000, 'sec': 1000, 'secs': 1000, 'second': 1000, 'seconds': 1000, 'm': 60000, 'min': 60000, 'mins': 60000, 'minute': 60000, 'minutes': 60000}
YES, NO = {'true', 'yes', 'on', 'enabled', 'active', 'allowed', 'enable'}, {'false', 'no', 'off', 'disabled', 'inactive', 'disable'}


def typed(text, before, path=''):
    """Convert what a person wrote to the type the field already has."""
    text = text.strip()
    quoted = re.fullmatch(r'"(.*)"|“(.*)”|\'(.*)\'', text)
    if quoted:
        text = next(g for g in quoted.groups() if g is not None)
    amount = re.fullmatch(r'(-?\d+(?:\.\d+)?)\s*([a-z]+)', text, re.I)
    if amount and amount[2].lower() in UNITS and re.search(r'timeout|inms|interval|delay|ttl', path, re.I):
        # cache lifetimes are in seconds; timeouts and delays are in milliseconds
        scale = UNITS[amount[2].lower()] / (1000 if re.search(r'ttl', path, re.I) else 1)
        text = f'{float(amount[1]) * scale:g}' if float(amount[1]) * scale < 1e6 else str(round(float(amount[1]) * scale))
    if isinstance(before, bool):
        if text.lower() in YES | NO:
            return text.lower() in YES
        raise ValueError(f'{path} is on or off. Say true or false.')
    if isinstance(before, (int, float)):
        try:
            number = float(text)
        except ValueError:
            raise ValueError(f'{path} must be a number.') from None
        return int(number) if number.is_integer() and isinstance(before, int) else number
    if before is None and text.lower() in YES | NO and text.lower() in ('true', 'false'):
        return text.lower() == 'true'
    if text.lower() in ('null', 'none', 'nothing', 'empty', 'blank') and not quoted:
        return None if before is None or not isinstance(before, (str, list, dict)) else [] if isinstance(before, list) else {} if isinstance(before, dict) else ''
    if isinstance(before, (list, dict)):
        try:
            value = json.loads(text)
        except ValueError:
            value = [part.strip() for part in text.split(',')] if isinstance(before, list) else None
        if not isinstance(value, type(before)):
            raise ValueError(f'{path} needs a JSON {"list" if isinstance(before, list) else "object"}.')
        return value
    if isinstance(before, str) and before in ('ENABLED', 'DISABLED') and text.lower() in YES | NO:
        return 'ENABLED' if text.lower() in YES else 'DISABLED'
    return text
