"""Field names in samples that were read from pictures.

OCR mixes up letters that look alike: packageld, LoanAccount and expires__in are packageId, loanAccount and expires_in. What the
document writes as text says which one is right, then its field tables, then how the other pictures write the same name.
Every change is reported; a name that nothing confirms is reported as well, so that a person can check it.
"""
import re
from collections import Counter

_ALIKE = [(re.compile(pattern), letter) for pattern, letter in ((r'[^a-z0-9|!@]+', ''), (r'rn', 'm'), (r'vv', 'w'), (r'[i1j|!]', 'l'), (r'[0q@]', 'o'), (r'5', 's'), (r'2', 'z'), (r'8', 'b'), (r'l+', 'l'))]
# Words that really end in "ld". Any other name that does ends in "Id".
_LD = re.compile(r'(?i)(?:field|hold|old|child|build|sold|yield|gold|cold|bold|world|told|should|could|would|shield|guild|weld|mold)$')


NAME = re.compile(r'[a-z\d][A-Z]|_[A-Za-z]')  # Written like a field, not like a word.


def alike(name):
    """The same for two names that OCR can take for each other."""
    name = str(name).lower()
    for pattern, letter in _ALIKE:
        name = pattern.sub(letter, name)
    return name


def words_of(blocks, scanned=False):
    """The names that a document writes as text, or, with scanned, those that were read from its scanned pages."""
    found = []
    for block in blocks:
        if block.kind in ('image', 'note') or block.scanned != scanned:
            continue
        for text in ([cell or '' for row in block.rows for cell in row] if block.kind == 'table' else [block.text]):
            found += re.findall(r'[A-Za-z_][A-Za-z0-9_]{2,60}', text)
    return [name for name in found if NAME.search(name)] if scanned else set(found)


def _keys(record):
    if record['format'] == 'XML':
        return re.findall(r'<(?:[\w.-]+:)?([A-Za-z_][\w.-]*)', record['payload'])
    found = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                found.append(key)
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(record['payload'])
    return found


class Names:
    """Which name is meant by one that was read from a picture."""

    def __init__(self, written, read, scanned=False):
        self.written, self.by_look, self.scanned = written, {}, scanned
        for name in written:
            # "Status" in a heading is a word. Only what is written like a name can correct one.
            if NAME.search(name):
                self.by_look.setdefault(alike(name), set()).add(name)
        self.read, self.also = Counter(read), {}
        for name in self.read:
            self.also.setdefault(alike(name), []).append(name)

    def tidy(self, name, others):
        """What is wrong whatever the document says: letters that no name has in that place."""
        # A capital L inside a word begins one: customerLimit. In ResuLtCode and biLLNo it does not.
        name = re.sub(r'(?<=[a-z])L+(?=[b-df-hj-np-tv-xz]|[A-Z][a-z]|$)', lambda m: m[0].lower(), name)
        name = re.sub(r'_{2,}', '_', name) if not any('__' in other for other in others if other != name) else name
        if re.search(r'[a-z_]ld$', name) and not _LD.search(name) and re.search(r'[A-Z_]|[a-z]Id$', name + ''.join(others)):
            name = name[:-2] + ('Id' if '_' not in name else 'id')
        lower = sum(other[:1].islower() for other in others)
        if lower * 3 > len(others) * 2:
            # The others begin with a small letter, and these look the same in both sizes.
            name = re.sub(r'^(?:lL|Il|IL|[LI|](?=l[a-z]))', 'l', name)
            name = name[1:] if re.match(r'([A-Z])([a-z])', name) and name[0].lower() == name[1] else name
            name = re.sub(r'^[LCSOUVWXZKPF](?=[a-z_])', lambda m: m[0].lower(), name)
        return name

    def better(self, name, documented, others):
        look = alike(name)
        if self.scanned:
            # The field tables were read by OCR too, so all of them vote.
            votes = Counter()
            for other in self.also.get(look, [name]):
                votes[self.tidy(other, others)] += self.read[other] or 1
            best = max(votes.values())
            return name if votes[name] == best else max(votes, key=lambda k: (votes[k], k == self.tidy(name, others)))
        if name in documented or name in self.written:
            return name
        for known in ({k for k in documented if alike(k) == look}, self.by_look.get(look, set())):
            if len(known) == 1:
                return next(iter(known))
        # One letter away from a documented field is that field.
        near = [k for k in documented if len(k) > 2 and (k in (name[1:], name[:-1]) or len(k) == len(name) and sum(a != b for a, b in zip(k, name)) == 1)]
        if len(near) == 1:
            return near[0]
        tidy = self.tidy(name, others)
        same = sorted((k for k in self.also.get(look, []) if k != name), key=lambda k: -self.read[k])
        if same and self.read[same[0]] > self.read[name]:
            return self.tidy(same[0], others)
        return tidy if tidy != name or not same else min([tidy] + [self.tidy(k, others) for k in same], key=lambda k: (-self.read[k], k != name))


def confirm_address(url, names):
    """An address from a scanned page: {requestld} is {requestId}."""
    return re.sub(r'(?<=\{)[A-Za-z_]\w*(?=\})', lambda m: names.better(m[0], set(), ['aB', 'cD']), url)


def confirm(record, documented, names):
    """(payload, [(read, corrected)], [names that nothing confirms]) of a sample from a picture."""
    documented = {name.split('.')[-1] for name in documented if name}
    keys = _keys(record)
    corrected, unconfirmed, sure = [], [], documented | names.written

    def fix(key, taken=()):
        better = names.better(key, documented, [k for k in keys if k != key])
        if better != key and better not in taken:
            corrected.append((key, better))
            key = better
        if key not in sure:
            unconfirmed.append(key)
        return key

    def walk(node):
        if isinstance(node, dict):
            out = {}
            for key, value in node.items():
                out[fix(key, node)] = walk(value)
            return out
        return [walk(value) for value in node] if isinstance(node, list) else node
    if record['format'] == 'XML':
        turned = {key: fix(key) for key in dict.fromkeys(keys)}
        payload = re.sub(r'(</?(?:[\w.-]+:)?)([A-Za-z_][\w.-]*)', lambda m: m[1] + turned.get(m[2], m[2]), record['payload'])
        unconfirmed = [name for name in unconfirmed if name not in ('Envelope', 'Header', 'Body')]
    else:
        payload = walk(record['payload'])
    return payload, list(dict.fromkeys(corrected)), list(dict.fromkeys(unconfirmed))
