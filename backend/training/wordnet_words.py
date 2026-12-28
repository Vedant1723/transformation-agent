"""Widens the vocabulary of the outcome reader with the synonyms of WordNet, and writes outcome_words.txt. Only needed to make that list again.

    python backend/training/wordnet_words.py <the folder of WordNet 3.0 with data.verb and data.adj>

From words whose meaning is clear it goes to the words that mean the same or a kind of it. A word that is reached from two sides is left out. The list is
plain text, so that it can be read through and corrected by hand. WordNet 3.0, Copyright 2006 by Princeton University, all rights reserved; see NOTICE_WORDNET.txt.
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

# word: how deep its kinds are followed.
ROOTS = {
    'done': {'v': 'complete:1 finish:1 succeed:1 achieve:1 accomplish:1 fulfill:1 approve:1 accept:0 settle:0 pay:1 credit:0 deliver:1 grant:1 authorize:1 confirm:1 validate:1 enroll:1 register:0 activate:1 issue:0 refill:0 recharge:0 redeem:0 disburse:1 acquire:0 obtain:0 receive:0 record:1 ratify:0 certify:0 endorse:0 permit:0 install:0 reconcile:0',
             'a': 'successful correct valid complete finished available accurate operational perfect satisfactory'},
    'waits': {'v': 'wait:1 await:0 delay:1 postpone:1 defer:1 examine:1 check:0 verify:0 inspect:1 investigate:1 review:0 scrutinize:0 analyze:0 search:1 consider:0 evaluate:0 assess:0 queue:0 schedule:0 plan:0 process:0 forward:0 transmit:0 escalate:0 suspend:0 retry:0',
              'a': 'unfinished incomplete undecided uncertain unresolved provisional temporary slow late preliminary unconfirmed'},
    'refused': {'v': 'refuse:1 reject:1 fail:0 deny:1 decline:0 cancel:1 abort:0 prohibit:1 block:0 reverse:0 revoke:1 annul:1 invalidate:1 expel:1 terminate:0 disconnect:1 discard:1 abandon:1 return:0 refund:0 lose:0 destroy:1 crash:0 malfunction:0 prevent:1 dismiss:0 disqualify:0 ban:0 withdraw:0 exclude:0 disapprove:0 lapse:0',
                'a': 'invalid wrong incorrect false unsuccessful impossible insufficient unavailable illegal unauthorized unacceptable missing nonexistent erroneous defective faulty dead broken inactive ineligible'},
}


# Read through by hand: these say something else in a payment, or nothing.
OUT = set('''misdelivered underpaid overpaid dropped down shot easy had took snapped bribed tripped close closed charged discharged dressed fattened fattening filmed photographed finagled wangled roaring booming shewn sparked struck straight drafted entered begun
footed rank taped total undefiled wrote mint sheer surgical signed terminable supplanted superseded superceded replaced triggered pluperfect submitted acting called carried caught felt half named working cased advanced alpha beta fingered bushwhacked ambushed ambuscaded waylaid
undressed wildcat shipboard neither posthumous ripe subtle communicated imparted conveyed judged valued measured raked divined compared free light lifted short lean stable turned neutral noble poor innocent crossed asleep stray rendered consumed burnt blank thinned fired departed
lifeless levelled tabled gone retired hindered indifferent murdered assassinated raped slain treated dictated wanted'''.split())


def load(folder, kind):
    """({offset: ([words], [(pointer, offset, pos)])}, {word: [offsets, the commonest first]})"""
    sets, order = {}, {}
    name = {'v': 'verb', 'a': 'adj'}[kind]
    for line in (folder / f'data.{name}').read_text().splitlines():
        if line.startswith(' '):
            continue
        parts = line.split(' ')
        count = int(parts[3], 16)
        words = [re.sub(r'\(.*\)', '', parts[4 + 2 * i]).lower() for i in range(count)]
        at = 4 + 2 * count
        links = [(parts[at + 1 + 4 * i], parts[at + 2 + 4 * i], parts[at + 3 + 4 * i]) for i in range(int(parts[at]))]
        sets[parts[0]] = (words, links)
    for line in (folder / f'index.{name}').read_text().splitlines():
        if not line.startswith(' '):
            parts = line.split()
            order[parts[0]] = parts[-int(parts[2]):]
    return sets, order


def past(verb, irregular):
    if verb in irregular:
        return irregular[verb]
    if verb.endswith('e'):
        return verb + 'd'
    if re.search(r'[^aeiou]y$', verb):
        return verb[:-1] + 'ied'
    if re.fullmatch(r'[^aeiou]*[aeiou][bdgmnprt]', verb):
        return verb + verb[-1] + 'ed'
    return verb + 'ed'


def main(folder):
    folder, votes = Path(folder), defaultdict(lambda: defaultdict(int))
    irregular = {}
    for line in (folder / 'verb.exc').read_text().splitlines():
        form, *bases = line.split()
        for base in bases:
            if not form.endswith('ing') and not form.endswith('s'):
                irregular[base] = form  # The last one is the participle.
    for kind in ('v', 'a'):
        sets, order = load(folder, kind)
        for title, roots in ROOTS.items():
            for root in roots[kind].split():
                word, _, deep = root.partition(':')
                todo = [(offset, int(deep or 0)) for offset in order.get(word, [])[:2 if kind == 'v' else 1]]
                seen = set()
                while todo:
                    offset, left = todo.pop()
                    if offset in seen or offset not in sets:
                        continue
                    seen.add(offset)
                    words, links = sets[offset]
                    for one in words:
                        votes[one, kind][title] += 1
                    for sign, to, pos in links:
                        if sign == '&' and kind == 'a' or sign == '~' and left:
                            todo.append((to, left - 1))
    lines = defaultdict(set)
    for (word, kind), kinds in votes.items():
        if len(kinds) == 1 and re.fullmatch(r'[a-z]{4,14}', word):
            lines[next(iter(kinds))].add(past(word, irregular) if kind == 'v' else word)
    lines = {title: words - OUT for title, words in lines.items()}
    twice = {word for a in lines for b in lines if a != b for word in lines[a] & lines[b]}
    Path(__file__).with_name('outcome_words.txt').write_text(''.join(f'[{title}]\n' + ' '.join(sorted(words - twice)) + '\n\n' for title, words in lines.items()))
    print({title: len(words - twice) for title, words in lines.items()})


if __name__ == '__main__':
    main(sys.argv[1])
