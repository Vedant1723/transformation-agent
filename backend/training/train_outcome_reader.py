"""Trains the outcome reader (app/transformations/outcome_reader.py) from outcome_corpus.py and writes outcome_reader.json.gz. Needs numpy and scipy, only here.

    python backend/training/train_outcome_reader.py             train and write
    python backend/training/train_outcome_reader.py --check     train on two thirds of the sentences and test on the others, write nothing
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
from scipy import sparse

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
from app.transformations import outcome_reader  # noqa: E402
from outcome_corpus import MEANINGS, SLOTS  # noqa: E402
from train_field_reader import fitted  # noqa: E402

rnd = random.Random(20261228)
VALUES = {'done': 'SUCCESS SUCCESSFUL COMPLETED PAID POSTED SETTLED OK DONE APPROVED BOOKED VENDED CREDITED FULFILLED DELIVERED TAKEN ACCEPTED CONFIRMED CLEARED SOLD CLOSED_WON PROCESSED',
          'waits': 'PENDING PROCESSING IN_PROGRESS QUEUED SUBMITTED INITIATED WAITING HELD ON_HOLD PARKED UNDER_REVIEW SCHEDULED RECEIVED REQUESTED ENQUEUED RUNNING ONGOING SUSPENSE IN_SUSPENSE UNALLOCATED PARTIALLY_PAID PARTIAL OPEN NEW AWAITING_APPROVAL ACCEPTED STARTED CREATED UNCONFIRMED',
          'refused': 'FAILED REJECTED DECLINED ERROR REFUSED CANCELLED EXPIRED REVERSED INVALID DENIED ABORTED TIMED_OUT RETURNED UNABLE NOT_FOUND BLOCKED UNPAID UNSUCCESSFUL VOIDED BOUNCED',
          'other': 'PREPAID POSTPAID CASH CARD MONTHLY INDIVIDUAL CORPORATE USSD WEB APP'}
TAILS = ['', '', '', '', '', '', '.', ' (final)', ', see the text', ', see message', ' by us', ' on our side', ', no action needed']


def filled(line):
    for _ in range(4):
        line = re.sub(r'\{(\w+)\}', lambda m: rnd.choice(SLOTS[m[1]].split('|')), line)
    return line


def corpus():
    blocks = {}
    for block in re.split(r'\n(?=\[)', MEANINGS.strip()):
        title, *lines = block.strip().splitlines()
        blocks[title.strip('[]')] = list(dict.fromkeys(line.strip() for line in lines if line.strip()))
    return blocks


WORDS = {title: lines.split() for block in (HERE / 'outcome_words.txt').read_text().strip().split('\n\n') for title, lines in [block.split(']\n', 1)] for title in [title.strip('[')]}
AROUND = ['{it} was %s', 'the {it} was %s', 'the {it} is %s', '%s', '%s by the {who}', '{it} %s', 'the {it} has been %s']


def rows_of(blocks, each, words=False):
    made = []
    if words:
        for title, some in WORDS.items():
            for word in some:
                made += [(filled(rnd.choice(AROUND) % word), '', title) for _ in range(6)] + [('', word.upper(), title)]
                if title == 'done':
                    made += [(filled(f'{rnd.choice(["the {it} was not %s", "not %s", "could not be %s"])}' % word), '', 'refused'), (filled('not yet %s' % word), '', 'waits'), (filled('will be %s {when}' % word), '', 'waits')]
        # The French and Portuguese lists are long and rarely drawn, so each of their words comes a few times for certain.
        for slot, title in (('didf', 'done'), ('didp', 'done'), ('badf', 'refused'), ('badp', 'refused'), ('whyf', 'refused'), ('whyp', 'refused')):
            made += [(said, '', title) for said in SLOTS[slot].split('|') for _ in range(12)]
        made += [('', rnd.choice([value, value.lower()]), title) for title, some in VALUES.items() for value in some.split() for _ in range(25)]
    for title, lines in blocks.items():
        for i in range(each):
            said = filled(lines[i % len(lines)])
            said += rnd.choice(TAILS[:-1] if title == 'waits' else TAILS)
            chance = rnd.random()
            value = '' if chance < .6 else rnd.choice(VALUES[title].split())
            if chance > .84:
                # The word alone: one of the list, or a sentence that is short enough to be one.
                short = re.sub(r'[^\w ]', '', filled(lines[i % len(lines)])).strip()
                value = short.upper().replace(' ', '_') if chance > .9 and len(short.split()) <= 2 and short.isascii() else value
                said = ''
            value = value if rnd.random() < .5 else value.lower() if rnd.random() < .5 else value.replace('_', ' ').title().replace(' ', '')
            made.append((said, value, title))
    return made


def matrix(rows, at=None):
    found = [outcome_reader.features(said, value) for said, value, _ in rows]
    if at is None:
        seen = collections.Counter(key for one in found for key in one)
        at = {key: i for i, key in enumerate(sorted(key for key, times in seen.items() if times > 1))}
    data, column, start = [], [], [0]
    for one in found:
        for key, weight in one.items():
            if key in at:
                column.append(at[key]); data.append(weight)
        start.append(len(column))
    return sparse.csr_matrix((data, column, start), shape=(len(rows), len(at)), dtype=np.float32), at


def trained(blocks, each, strength=2e-4):
    rows, kinds = rows_of(blocks, each, True), outcome_reader.KINDS
    x, at = matrix(rows)
    y = np.array([kinds.index(row[-1]) for row in rows])
    weights = fitted(x, y, len(kinds), np.ones((len(rows), len(kinds)), dtype=bool), strength)
    kept = {}
    for key, i in at.items():
        line = [(j, round(float(w), 2)) for j, w in enumerate(weights[i]) if abs(w) >= .05]
        if line:
            kept[key] = [part for pair in line for part in pair]
    return {'weights': kept}


def score(model, rows):
    right, mixed, sure = 0, collections.Counter(), [0, 0]
    for said, value, title in rows:
        chance, _ = model.read(said, value)
        best = max(chance, key=chance.get)
        right += best == title
        if best != title:
            mixed[f'{title} read as {best}: {said} | {value}'] += 1
        if chance[best] >= .85:
            sure[0] += 1; sure[1] += best == title
    print(f'{right} of {len(rows)} right ({100 * right / len(rows):.1f} %); of the {sure[0]} it is sure of, {100 * sure[1] / max(sure[0], 1):.1f} % are right')
    for line, _ in mixed.most_common(25):
        print('   ', line)


if __name__ == '__main__':
    asked = argparse.ArgumentParser()
    asked.add_argument('--check', action='store_true'); asked.add_argument('--each', type=int, default=9000)
    asked = asked.parse_args()
    blocks = corpus()
    print({title: len(lines) for title, lines in blocks.items()})
    if asked.check:
        learn, test = {}, {}
        for title, lines in blocks.items():
            apart = set(rnd.sample(range(len(lines)), len(lines) // 3))
            learn[title], test[title] = [line for i, line in enumerate(lines) if i not in apart], [line for i, line in enumerate(lines) if i in apart]
        print('sentences that it never saw:'); score(outcome_reader.Reader(trained(learn, asked.each)), [row for row in rows_of(test, 300) if row[0] and not row[1]])
    else:
        data = trained(blocks, asked.each)
        with open(outcome_reader.FILE, 'wb') as raw, gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0) as file:
            file.write(json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode())
        print(len(data['weights']), 'words and pairs of words,', outcome_reader.FILE.stat().st_size // 1024, 'KB'); score(outcome_reader.Reader(data), rows_of(blocks, 200))
