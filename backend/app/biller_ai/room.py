"""The control room: every partner in every country at a glance, what needs a look, and what was changed last.

All of it is known already from what was read and saved, so it asks nobody and answers at once, also with thousands of templates.
"""
from app.biller_ai import countries, learning, service
from app.services import live_index, template_review

OFF, LIVE, LOOK = '0', '1', '2'


def overview(db, user, presets):
    """`rows`: a partner with its countries. For each there is one character per API of `apis`: 1 live, 2 live and worth a look, 0 switched off, - not there."""
    lives, worth = live_index.entries(db), template_review.listing(db, most=10 ** 6)
    serious = {(item['opco'], item['tenant'] or item['opco'], item['flow']) for kind in worth['kinds'] if kind['serious'] for item in kind['items']}
    used = {live.api for live in lives}
    apis = [{'id': api, 'name': preset['name']} for api, preset in presets.items() if api in used]
    slot = {api['id']: at for at, api in enumerate(apis)}
    if used - set(slot):
        apis.append({'id': '', 'name': 'Other'})
    partners, by_country = {}, {}
    for live in lives:
        there = by_country.setdefault(live.opco, {'templates': 0, 'look': 0, 'partners': set()})
        look = (live.opco, live.tenant, live.flow) in serious
        there['templates'] += 1
        there['look'] += look
        if not live.partner:
            continue
        there['partners'].add(live.partner)
        states = partners.setdefault(live.partner, {'lives': [], 'at': {}})
        states['lives'].append(live)
        cell, at = states['at'].setdefault(live.opco, ['-'] * len(apis)), slot.get(live.api, len(apis) - 1)
        # Of several for one API, the one that needs a person is shown.
        cell[at] = max(cell[at], LOOK if look and not live.off else OFF if live.off else LIVE)
    rows = [{'id': partner, 'name': live_index.called(states['lives']), 'templates': len(states['lives']), 'at': {opco: ''.join(cell) for opco, cell in states['at'].items()}} for partner, states in partners.items()]
    rows.sort(key=lambda row: (-len(row['at']), -row['templates'], row['name'].lower()))
    order = [opco for opco in sorted(countries.OPCOS, key=countries.name) if opco in by_country]
    return {'apis': apis, 'countries': [{'opco': opco, **by_country[opco], 'partners': len(by_country[opco]['partners'])} for opco in order], 'rows': rows, 'templates': len(lives), 'look': len(serious),
            'nameless': sum(not live.partner for live in lives), 'read_at': learning.read_at(db), 'read': worth['read'], 'before': worth['before'], 'running': learning.busy(db), 'changes': service.latest(user, db)}
