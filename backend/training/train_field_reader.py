"""Trains the field reader (app/transformations/field_reader.py) from field_corpus.py and writes field_reader.json.gz. Needs numpy and scipy, only here.

    python backend/training/train_field_reader.py                 train and write
    python backend/training/train_field_reader.py --check         train on two thirds of the sentences and test on the others, write nothing

Every sentence of the corpus becomes many fields: with other words in its slots, with and without a name, with names that say nothing or lead
astray, with an example or without. So the model learns to weigh a description, a name and an example against each other.
"""
import argparse
import collections
import gzip
import json
import random
import re
import sys
from pathlib import Path

import numpy as np
from scipy import optimize, sparse

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from app.transformations import field_reader  # noqa: E402
from field_corpus import ASIDE, BEFORE, BEHIND, FIELDS, NOTHING, NOUNS, SLOTS, VAGUE  # noqa: E402

BOTH, ASKED, ANSWERED = ('request', 'response'), ('request',), ('response',)
SIDES = {'caller': ASKED, 'secret': ASKED, 'payment method': BOTH, 'operator': BOTH, 'channel': ASKED, 'earlier value': ASKED, 'link': BOTH, 'version': ASKED, 'status we send': ASKED, 'receiver phone': BOTH, 'kind of account': BOTH, 'language': ASKED, 'seller': BOTH, 'session': BOTH,
         'result code': ANSWERED, 'result text': ANSWERED, 'error code': ANSWERED, 'error text': ANSWERED, 'token': ANSWERED, 'payment state': ANSWERED, 'account state': ANSWERED, 'balance': ANSWERED, 'note': BOTH, 'partner reference': ANSWERED, 'biller': BOTH, 'switch': BOTH}
BRANDS = 'Volta Aquaflow Starview Edupay Faulu Jubilee Bimapoa Goalbet Netlink Solaris Remita Kopafuel Mazao Akiba Zuku Lipagate Payhub Umoja Tausi Kivu Nyota Simba Twiga Maji Umeme Sokowatch Eneo Regideso Kazang Zesco Nawec Startimes Canalbox Gotv Mawingu Ecobus Transzam Moyo Tamani'.split()
rnd = random.Random(20261226)


def example_of(name):
    n = lambda size: ''.join(rnd.choice('0123456789') for _ in range(size))
    date = lambda: rnd.choice(['2026-01-01', '20260101101500', '01/01/2026', '2026-01-01T10:15:00', '2026-01-01 10:15:00', 1767262500000, '2026-01-01T10:15:00Z', '10:15'])
    code = lambda: rnd.choice(['R', 'TX', 'P-', 'MM-', 'REF', 'T', 'A-', '']) + n(rnd.choice([1, 4, 6, 9]))
    money = lambda: rnd.choice([rnd.randrange(10, 9000) * 10, f'{rnd.randrange(10, 9000) * 10}.00', rnd.randrange(100, 90000) / 10, str(rnd.randrange(100, 90000))])
    phone = lambda: rnd.choice(['07', '2547', '+2567', '7', '2607', '09', '2439']) + n(8)
    names = lambda: rnd.choice(['Asha', 'Jane', 'John', 'Grace', 'Paul']) + ' ' + rnd.choice(['Rao', 'Doe', 'Okello', 'Atim', 'Mwangi'])
    person = lambda: (lambda whole: whole.split()[0] if rnd.random() < .2 else whole.upper() if rnd.random() < .3 else whole)(names())
    pick = lambda *some: rnd.choice(some)
    return {'phone': phone, 'receiver phone': phone, 'account': lambda: pick(n(11), n(6), 'ST-' + n(4), 'POL-' + n(5), 'LN-' + n(4), n(10), 'C-1', 'KBX 123A', 'SK-' + n(5), 'INV-' + n(4)),
            'amount': money, 'amount due': money, 'fee': lambda: pick(0, 50, '25.00', 1.5), 'total with fee': money, 'balance': money, 'other amount': money, 'currency': lambda: pick('KES', 'UGX', 'TZS', 'ZMW', 'XAF', '404', '800', 'USD'),
            'reference': code, 'partner reference': code, 'earlier value': code, 'date': date, 'other date': lambda: pick('2026-01-31', '202601', '31/01/2026', '2026-02', 'JAN2026', '1990-05-12', 2026),
            'customer name': person, 'first name': lambda: names().split()[0], 'last name': lambda: names().split()[1], 'biller': lambda: pick('KPLC', '1201', 'VOLTEX', 'WATER-01', n(5), 'City Water Company', 'Coffee House', 'Volta Power Ltd', 'Green Hill School'), 'caller': lambda: pick('AIRTEL', 'airtel', 'AIRTELMONEY', '5521', 'P-77', 'airtel_ug'),
            'secret': lambda: pick('ab12cd', '********', 'secret', '9f86d081884c7d65'), 'payment method': lambda: pick('CASH', 'MOBILE_MONEY', '01', 'CARD', 'CA', '2', 'MM', 'WALLET'), 'operator': lambda: pick('AIRTEL', 'MTN', 'SAFARICOM', 'airtel_money', 'MPESA'),
            'channel': lambda: pick('USSD', 'APP', 'WEB', '1', 'MOBILE'), 'kind of transaction': lambda: pick('PAYMENT', 'C2B', 'SALE', 'REPAYMENT', '01', 'BILLPAY', 'CREDIT'), 'product': lambda: pick('COMPE36', 'DATA-1GB', 'WATER', 'P1', 'Gold', '12', 'Compact Plus', 'Daily 1 GB bundle', 'Running shoes, blue', 'Prepaid'),
            'count': lambda: pick(1, 2, 3, 12, 30, '1', 45.2), 'bank': lambda: pick('STANUGKA', '04', '040147', 'Equity Bank', '011', 'HFBU', 'KCB', 'SBICUGKX', '232'), 'country': lambda: pick('KE', 'UG', 'KEN', '254', 'TZ', 'Kenya', 404), 'language': lambda: pick('en', 'fr', 'EN', 'sw', 'pt'), 'note': lambda: pick('Fees', 'Payment for January', 'Bill payment', 'thanks'),
            'email': lambda: pick('jane@mail.example', 'a.rao@x.example'), 'place': lambda: pick('Nairobi', 'Plot 12, Main Street', 'Kampala', '-1.28', 'Nairobi West', 'Central Province', '00100', '14'), 'identity': lambda: pick(n(8), 'M', 'F', 'NATIONAL_ID', 'A' + n(7)), 'link': lambda: 'https://partner.example/callback',
            'switch': lambda: pick(True, False, 'Y', 'N', 1), 'version': lambda: pick('1.0', '2', 'v1', 'JSON', '2.0'), 'seller': lambda: pick('T-01', '0012', 'BR-3', '10.1.2.3', 'Westlands Branch', 'Main Office'), 'result code': lambda: pick('00', '0', 200, 'SUCCESS', 'OK', True, '000', 'Y'), 'result text': lambda: pick('Approved', 'Success', 'Payment posted', 'Found'),
            'error code': lambda: pick('E12', 404, 'INVALID_ACCOUNT'), 'error text': lambda: pick('Unknown customer', 'Meter is blocked', ''), 'token': lambda: pick('1234 5678 9012 3456 7890', n(20), n(16)), 'payment state': lambda: pick('POSTED', 'PENDING', 'COMPLETED', 'TS', 1),
            'account state': lambda: pick('ACTIVE', 'A', 'OPEN', True, 'Active'), 'kind of account': lambda: pick('S', 'SAVINGS', 'WALLET', 'INDIVIDUAL', 'PREPAID'), 'status we send': lambda: pick('SUCCESS', 'COMPLETED', 'S'), 'session': code,
            'something else': lambda: pick('', 'blue', 'Main hall', 'A1', 7, 0.25, 'daily', 'Terms and conditions', n(6), 'x-104', True, 'IN_PROGRESS', 'a3f5c2', 'Standard rule set')}.get(name, lambda: '')()


def type_of(value):
    return rnd.choice(['String', 'string', 'varchar', 'text', 'Alphanumeric', '']) if isinstance(value, str) else 'Boolean' if isinstance(value, bool) else rnd.choice(['Number', 'Integer', 'Decimal', 'int', ''])


def restyled(name):
    """The same name in another way of writing it."""
    parts = re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+', name.split('.')[-1])
    way, around = rnd.randrange(8), name.split('.')[:-1]
    leaf = (name.split('.')[-1] if way < 3 or not parts else '_'.join(p.lower() for p in parts) if way == 3 else ''.join(p[:1].upper() + p[1:].lower() for p in parts) if way == 4
            else parts[0].lower() + ''.join(p[:1].upper() + p[1:].lower() for p in parts[1:]) if way == 5 else '_'.join(p.upper() for p in parts) if way == 6 else ''.join(p.lower() for p in parts))
    return [*around, leaf]


def filled(line):
    for _ in range(6):
        line = re.sub(r'\{(\w+)\}', lambda m: rnd.choice(SLOTS[m[1]].split('|')), line)
    return line


def described(line, known=True):
    """A sentence of the corpus as one document writes it. known: it is about something of ours, and stays that with words around it that nobody knows."""
    text = filled(line)
    if known and rnd.random() < .22:
        chance = rnd.random()
        if chance < .55:
            text = text.rstrip('.') + rnd.choice(ASIDE)
        elif chance < .8:
            text = re.sub(r'\b(the|a|an|your|our) (?=[a-z])', lambda m: m[0] + 'NOUN ', text, count=1)  # The registered customer is a customer.
        else:
            text = rnd.choice(NOTHING) + '. ' + text[:1].upper() + text[1:]
    if rnd.random() < .35 and re.match(r'\{|[A-Z][a-z]', line) and not re.match(r'(?:Who|What|How|Where|Which|When|Whether|Why|Is|Was|Did|Only|Any|A|An|The|Your|Our)\b|.*\bor\b|.*=', line):
        text = rnd.choice(BEFORE) + (text[0].lower() + text[1:] if text[1:2].islower() else text)
    if rnd.random() < .4:
        text += filled(rnd.choice(BEHIND))
    text = re.sub(r'BRAND', lambda m: rnd.choice(BRANDS), text)
    text = re.sub(r'NOUN', lambda m: rnd.choice(NOUNS), text)
    return text[:1].upper() + text[1:] if rnd.random() < .85 else text


def corpus():
    """{what a field is: (sentences, names)}"""
    found = {}
    for block in re.split(r'\n(?=\[)', FIELDS.strip()):
        title, *lines = block.strip().splitlines()
        names = [name for line in lines if line.startswith('names:') for name in line[6:].split()]
        said, called = found.get(title.strip('[]'), ([], []))
        said += [line for line in lines if not line.startswith('names:') and line.strip() and line not in said]
        found[title.strip('[]')] = (said, called + [name for name in names if name not in called])
    return found


def fields(blocks, each):
    """Made-up fields: [(path, text, example, type, side, what it is)]."""
    made, every = [], [name for _, names in blocks.values() for name in names]
    for title, (lines, names) in blocks.items():
        for i in range(each):
            side = rnd.choice(SIDES.get(title, BOTH))
            chance, value = rnd.random(), example_of(title) if rnd.random() < .5 else ''
            text = '' if chance < .2 else described(rnd.choice(NOTHING), False) if chance < .3 and title != 'something else' else described(lines[i % len(lines)] if i < 3 * len(lines) else rnd.choice(lines), title not in ('something else', 'container'))
            who, silent = rnd.random(), chance < .3 and title != 'something else'
            path = restyled(names[i % len(names)] if not text and i < 4 * len(names) else rnd.choice(names)) if not text or silent or who < .55 else [rnd.choice(VAGUE)] if who < .8 else restyled(rnd.choice(every))
            made.append((path, text, value, type_of(value), side, title))
    return made


def matrix(rows, known, at=None):
    """Features as a sparse matrix. at: {feature: column}, or None to make it of what is there more than twice."""
    found = [field_reader.features(path, text, value, kind, side, known) for path, text, value, kind, side, _ in rows]
    if at is None:
        seen = collections.Counter(key for one in found for key in one)
        at = {key: i for i, key in enumerate(sorted(key for key, times in seen.items() if times > 2))}
    data, column, start = [], [], [0]
    for one in found:
        for key, weight in one.items():
            if key in at:
                column.append(at[key]); data.append(weight)
        start.append(len(column))
    return sparse.csr_matrix((data, column, start), shape=(len(rows), len(at)), dtype=np.float32), at


def fitted(x, y, classes, allowed, strength):
    """Weights of a softmax regression, where a side only knows its own kinds of fields."""
    count, wide = x.shape
    shut = np.where(allowed, 0, -1e4).astype(np.float32)
    truth = np.zeros((count, classes), dtype=np.float32); truth[np.arange(count), y] = 1
    turned = x.T.tocsr()

    def loss(flat):
        w = flat.reshape(wide, classes).astype(np.float32)
        z = x @ w + shut
        z -= z.max(axis=1, keepdims=True)
        p = np.exp(z); p /= p.sum(axis=1, keepdims=True)
        cost = -np.log(np.maximum(p[np.arange(count), y], 1e-12)).sum() / count + strength * float((w * w).sum()) / 2
        return cost, ((turned @ (p - truth)) / count + strength * w).astype(np.float64).ravel()
    return optimize.minimize(loss, np.zeros(wide * classes), jac=True, method='L-BFGS-B', options={'maxiter': 160, 'maxcor': 8}).x.reshape(wide, classes)


def trained(blocks, each, strength=1e-5):
    names, rows = list(blocks), fields(blocks, each)
    known = {word for lines, _ in blocks.values() for line in lines for _ in range(12) for word in field_reader.tokens(re.sub('BRAND|NOUN', ' ', filled(line)))} | {'BRAND', '#'}
    x, at = matrix(rows, known)
    y = np.array([names.index(row[-1]) for row in rows])
    sides = {side: [i for i, name in enumerate(names) if side in SIDES.get(name, BOTH)] for side in BOTH}
    allowed = np.zeros((len(rows), len(names)), dtype=bool)
    for i, row in enumerate(rows):
        allowed[i, sides[row[4]]] = True
    weights = fitted(x, y, len(names), allowed, strength)
    kept = {}
    for key, i in at.items():
        line = [(j, round(float(w), 2)) for j, w in enumerate(weights[i]) if abs(w) >= .08]
        if line:
            kept[key] = [part for pair in line for part in pair]
    return {'names': names, 'sides': sides, 'known': sorted(known), 'weights': kept, 'heat': 1.0}


def model_of(data):
    return field_reader.Reader({**data, 'weights': {key: [(at[i], at[i + 1]) for i in range(0, len(at), 2)] for key, at in data['weights'].items()}})


def score(model, rows):
    right, mixed, sure, names = collections.Counter(), collections.Counter(), [0, 0], {'something else', 'container'}
    for path, text, value, kind, side, title in rows:
        (best, chance), *_ = model.read(path, text, value, kind, side)
        right[title] += best == title
        if best != title:
            mixed[title, best] += 1
        if chance >= .9 and best not in names:
            sure[0] += 1; sure[1] += best == title  # “Something else” decides nothing, so it can do no harm.
    total = collections.Counter(row[-1] for row in rows)
    print(f'{sum(right.values())} of {len(rows)} right ({100 * sum(right.values()) / len(rows):.1f} %); of the {sure[0]} it is sure of, {100 * sure[1] / max(sure[0], 1):.1f} % are right')
    print('weakest:', ', '.join(f'{name} {100 * right[name] / total[name]:.0f} %' for name in sorted(total, key=lambda n: right[n] / total[n])[:8]))
    print('mixed up:', ', '.join(f'{a} for {b} ({n})' for (b, a), n in mixed.most_common(12)))


if __name__ == '__main__':
    asked = argparse.ArgumentParser()
    asked.add_argument('--check', action='store_true'); asked.add_argument('--each', type=int, default=2400)
    asked = asked.parse_args()
    blocks = corpus()
    print(len(blocks), 'kinds of fields,', sum(len(lines) for lines, _ in blocks.values()), 'sentences,', sum(len(names) for _, names in blocks.values()), 'names')
    if asked.check:
        apart = {title: rnd.sample(range(len(lines)), len(lines) // 3) for title, (lines, _) in blocks.items()}
        learn = {title: ([line for i, line in enumerate(lines) if i not in apart[title]], names) for title, (lines, names) in blocks.items()}
        test = {title: ([line for i, line in enumerate(lines) if i in apart[title]], names) for title, (lines, names) in blocks.items()}
        model = model_of(trained(learn, asked.each))
        print('sentences that it never saw:'); score(model, [row for row in fields(test, 120) if row[1]])
    else:
        data = trained(blocks, asked.each)
        with open(field_reader.FILE, 'wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as file:
            file.write(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode())
        print(len(data['weights']), 'words and pairs of words,', field_reader.FILE.stat().st_size // 1024, 'KB'); score(model_of(data), fields(blocks, 60))
