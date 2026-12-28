"""The same template in more countries: what it would be there, as a draft for each. Nothing is saved.

What belongs to the country is changed on the way: its name, currency, dialling code, codes and time (see country_words). The address and the keys
of the partner are taken from its other templates in that country, when it has any. Where the template is live already, only its texts are replaced.
What cannot be known is said, so that a person looks at it before saving.
"""
import contextvars
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from app.biller_ai import countries, records, sculpt, service
from app.core import activity
from app.core.observability import exception_event, traced
from app.services import country_words, live_index, presets, template_work
from app.transformations import address_template
from app.transformations.address_template import is_code, site
from app.transformations.template_reader import Unreadable


def renamed(flow, one, two):
    """okra-water-ke-ProcessTxn and OkraWaterKE for Uganda: okra-water-ug-ProcessTxn and OkraWaterUG. A name without a country stays."""
    if one == two:
        return flow
    name, found = countries.name(one).replace(' ', '').lower(), []
    for i, piece in enumerate(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+|[^A-Za-z0-9]+', flow)):
        if piece.lower() == one.lower():
            piece = two.upper() if piece.isupper() else two.lower() if piece.islower() else two.capitalize()
        elif i and piece.lower() == name:  # A name that begins with the country is a brand, such as Kenya Power.
            new = countries.name(two).replace(' ', '')
            piece = new.upper() if piece.isupper() else new.lower() if piece.islower() else new
        found.append(piece)
    return ''.join(found)


def known(flow, opco, db):
    """What is known without asking anyone: ({country: this template there}, {country: [the partner's other templates there]})."""
    partner, lives = live_index.of(flow, opco), live_index.entries(db)
    me = next((live for live in lives if live.opco == opco and live.flow == flow), None)
    same, others = {}, {}
    for live in lives:
        if live.opco == opco or live.off or not live.partner or live.partner != (me.partner if me else partner):
            continue
        if live.flow == renamed(flow, opco, live.opco):
            same[live.opco] = live
        elif me and (live.api == me.api if me.api else live_index.shared_name(live.flow, live.opco) == live_index.shared_name(flow, opco)):
            same.setdefault(live.opco, live)
        else:
            others.setdefault(live.opco, []).append(live)
    return same, others


def family(flow, opco, db):
    """For the page of one template: whose it is, and where else it is live. From what is known, without a call."""
    same, _ = known(flow, opco, db)
    partner = live_index.of(flow, opco)
    lives = live_index.partners(db).get(partner, [])
    return {'also': [{'opco': live.opco, 'flow': live.flow, 'tenant': live.tenant} for _, live in sorted(same.items(), key=lambda pair: countries.name(pair[0]))],
            'partner': {'id': partner, 'name': live_index.called(lives), 'templates': len(lives)} if len(lives) > 1 else None}


def along(flow, opco, db):
    """What this template is for, and the partner's other templates in the same country. A partner that is new somewhere mostly needs all of them."""
    apis = presets.built_in()
    lives = [live for live in live_index.partners(db).get(live_index.of(flow, opco), []) if live.opco == opco]
    count = Counter(live.api for live in lives)
    # Two for the same API are told apart by their own names.
    called = lambda live: apis[live.api]['name'] if live.api in apis and count[live.api] == 1 else live.flow
    order = list(apis)
    others = sorted((live for live in lives if live.flow != flow and not live.off), key=lambda live: (order.index(live.api) if live.api in order else 99, live.flow))
    return {'what': next((called(live) for live in lives if live.flow == flow), flow), 'along': [{'flow': live.flow, 'tenant': live.tenant, 'name': called(live)} for live in others[:12]]}


def _address(url, near, one, two):
    """(the partner's address in that country, where it comes from: sibling, changed or same)."""
    if one != two and ('<#' in url or '${' in url):
        try:
            address = address_template.read(url)
        except Unreadable:
            return url, 'same'
        message = address_template.message(address)
        adapted = country_words.adapt(message, one, two)[0] if address.parts else message
        address = address_template.with_message(address, adapted) if adapted != message else address
        address.bits = [country_words.address(bit, one, two)[0] if isinstance(bit, str) else bit for bit in address.bits]
        new, there = address_template.write(address), site((near or {}).get('url'))
        if there and site(new):
            return new.replace(site(new), there, 1), 'sibling'
        return new, 'changed' if new != url else 'same'
    new, changed = country_words.address(url, one, two)
    if near:
        there, here = urlsplit(site(near.get('url'))), urlsplit(new)
        if there.scheme and there.netloc:
            return urlunsplit((there.scheme, there.netloc, *here[2:])), 'sibling'
    return new, 'changed' if changed else 'same'


def _filled_there(there, here, one, two):
    """(the address that is live there, with its parts filled the way they are here, what a person should look at). Its host and path are right for that country already."""
    if not is_code(there + here):
        return there, ''
    try:
        now, ours = address_template.read(there), address_template.read(_address(here, None, one, two)[0])
    except Unreadable:
        return there, ''
    changing = lambda address, where: [part for part in address.parts if (part.where == 'query') == (where == 'query') and is_code(part.code)]
    path, behind = (changing(now, 'path'), changing(ours, 'path')), ({part.raw: part for part in changing(now, 'query')}, {part.raw: part for part in changing(ours, 'query')})
    if len(path[0]) != len(path[1]) or set(behind[0]) != set(behind[1]):
        return there, f'Its URL there has other parts than here, so it stays as it is: {address_template.pattern(there)}'
    pairs = [*zip(*path, strict=True), *((behind[0][name], behind[1][name]) for name in behind[0])]
    if all(old.code == new.code for old, new in pairs):
        return there, ''
    now.new = [new.code for old, new in pairs if old.code != new.code]
    for old, new in pairs:
        old.code = new.code
    return address_template.write(now), ''


def _headers(headers, near, one, two):
    """(headers for that country, the names of those that come from another template there)."""
    adapted = json.loads(country_words.adapt(json.dumps(headers, ensure_ascii=False), one, two)[0])
    own = {str(name).lower(): value for name, value in ((near or {}).get('headers') or {}).items() if value not in (None, '')} if isinstance((near or {}).get('headers'), dict) else {}
    taken = [name for name in adapted if name.lower() in own and own[name.lower()] != adapted[name]]
    return {name: own[name.lower()] if name in taken else value for name, value in adapted.items()}, taken


def _texts(record, one, two, instead):
    """({field: text for that country}, what was changed, what a person should look at, texts that still speak of the other country). `instead`: texts that a person wrote for it."""
    texts, seen, doubts, says = {}, Counter(), [], {}
    for template, sample, ideal, kind in sculpt.SIDES.values():
        for field in (template, sample, ideal):
            value = record.get(field)
            if not value:
                continue
            text, found = country_words.adapt(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), one, two, sample=field != template)
            texts[field] = text if isinstance(value, str) else json.loads(text)
            if field == template:
                seen += found
                text = texts[field] = country_words.say(text, instead, lambda before, after, count: seen.update({(before, after): count}))
                doubts += country_words.doubts(text, two) if one != two else []
                says |= country_words.left(text, one, two) if one != two else {}
        if record.get(template):
            texts[kind] = record.get(kind)
    # What a person wrote is meant like that, even when it names the country.
    return texts, seen, list(dict.fromkeys(doubts)), {said: new for said, new in says.items() if said not in instead.values()}


def _works(before, after, texts):
    """Does every side still run with what was changed in it? '' or why not. Only sides that were changed are run."""
    parts, old = template_work._parts(after), template_work._parts(before)
    for side, part in parts.items():
        if part.template == old[side].template if side in old else True:
            continue
        test = template_work.run(part)[1]
        if test['status'] == 'failed' and template_work.run(old[side])[1]['status'] != 'failed':
            return test['error']
    return ''


def _sibling(lives):
    """(another template of the partner in that country, its record). It says where the partner is and with which key. One that was deleted since it was read does not end the search."""
    for live in lives[:3]:
        try:
            record = service.fetch('template', live.opco, {'id': live.flow, 'tenantId': live.tenant})
        except HTTPException:
            continue  # Only a help. Without any, the address of the first country is used.
        if site(record.get('url')):
            return live, record
    return None, None


def _place(to, source, one, same, others, typed):
    """The template as it would be in one country."""
    from app.services.template_work import lines
    two = to.opco
    live = same.get(two)
    flow = to.name.strip() or (live.flow if live else renamed(str(source.get('flowName') or ''), one, two))
    tenant = to.tenant.strip() or (live.tenant if live and flow == live.flow else two if str(source.get('tenantId') or one).upper() == one else str(source.get('tenantId')))
    found = {'opco': two, 'name': countries.name(two), 'flow': flow, 'tenant': tenant, 'state': 'failed', 'why': '', 'url': '', 'pattern': '', 'method': '', 'headers': {}, 'comes': {}, 'changed': [], 'doubts': [], 'says': [], 'lines': {}, 'draft': None}
    try:
        texts, seen, doubts, says = _texts(source, one, two, to.texts)
        found.update(changed=[{'before': a, 'after': b, 'count': n} for (a, b), n in seen.items()], doubts=doubts, says=[{'text': said, 'instead': new} for said, new in says.items()][:6])
        params = {'id': flow, 'tenantId': tenant}
        try:
            there = service.fetch('template', two, params)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            there = None
        if one == two and there is not None:
            return {**found, 'state': 'taken', 'why': 'There is a template with this name already. Give this one another name.', 'url': str(source.get('url') or ''), 'method': str(source.get('httpMethod') or 'POST'), 'headers': records.hide(source.get('headers') or {})}
        if there is not None:
            # Its address, keys and samples are right for that country already.
            body = {**there, **{field: text for field, text in texts.items() if field not in {s for _, sample, ideal, _ in sculpt.SIDES.values() for s in (sample, ideal)} or sculpt._empty(sculpt._text(there.get(field)), 'JSON')}}
            body['url'], other = _filled_there(str(there.get('url') or ''), str(source.get('url') or ''), one, two)
            found['doubts'] = [*found['doubts'], *([other] if other else [])]
            broken = _works(source, {**source, **texts}, texts)
            draft = service.draft_update('template', two, params, records.hide(body))
            found['comes'] = {'url': 'live', 'headers': []}
        else:
            sibling, near = _sibling(others.get(two, []))
            url, how = _address(str(source.get('url') or ''), near, one, two)
            headers, taken = _headers(source.get('headers') if isinstance(source.get('headers'), dict) else {}, near, one, two)
            body = {**records.unmanaged(source), **texts, 'flowName': flow, 'tenantId': tenant, 'url': url, 'headers': headers}
            broken = _works(source, body, texts)
            # A key that was just entered on the page goes along. The partner's own key in that country is better.
            draft = service.draft_create('template', two, body, {**typed, 'headers': {name: value for name, value in (typed.get('headers') or {}).items() if name not in taken}} if isinstance(typed.get('headers'), dict) else typed)
            draft['source'] = {'opco': one, 'id': str(source.get('flowName') or ''), 'tenantId': str(source.get('tenantId') or one)}
            if taken:
                draft['keys'] = {'opco': two, 'id': sibling.flow, 'tenantId': sibling.tenant}
            found['comes'] = {'url': how, 'headers': taken, 'flow': sibling.flow if near else ''}
        if broken:
            return {**found, 'why': f'It would not work there: {broken[:200]}'}
        old = there if there is not None else source
        found['lines'] = {side: lines(str(old.get(fields[0]) or ''), str(draft['body'].get(fields[0]) or '')) for side, fields in sculpt.SIDES.items() if str(old.get(fields[0]) or '') != str(draft['body'].get(fields[0]) or '')}
        if there is not None and is_code(str(there.get('url') or '')) and there.get('url') != draft['body'].get('url'):
            found['lines']['url'] = lines(str(there.get('url') or ''), str(draft['body'].get('url') or ''))
        found.update(url=str(draft['body'].get('url') or ''), pattern=address_template.pattern(draft['body'].get('url')), method=str(draft['body'].get('httpMethod') or 'POST'), headers=draft['body'].get('headers') or {})
        found['off'] = there is not None and str(there.get('status') or '').upper() == 'DISABLED'
        if there is not None and not draft['changes']:
            return {**found, 'state': 'same', 'why': 'It is the same there already, but disabled.' if found['off'] else 'It is the same there already.'}
        return {**found, 'state': 'new' if there is None else 'there', 'draft': draft}
    except HTTPException as exc:
        return {**found, 'why': str(exc.detail)}
    except Exception as exc:
        exception_event('app.services.replicate', exc, handled=True)
        return {**found, 'why': 'It could not be prepared for this country. The log says why.'}


@traced('app.services.replicate.replicate', level=20)
def replicate(request, db):
    """Without countries: where it makes sense, from what is known already. With them: a draft for each."""
    flow = request.params.get('id', '')
    same, others = known(flow, request.opco, db)
    answer = {'there': sorted(same), 'near': sorted(set(others) - set(same)), 'places': []}
    if not request.to:
        return {**answer, **along(flow, request.opco, db)}
    live = service.fetch('template', request.opco, request.params)
    source = live
    if request.parts or request.values:
        # With what is changed on the page and not saved yet.
        parts = [part.model_copy(update={'template': template_work.as_live(part.template, str(live.get(sculpt.SIDES[part.direction.lower()][0]) or ''))}) for part in request.parts]
        try:
            # A key that is hidden on the page is the one that is live.
            values = {name: value for name, value in records.restore({**records.hide(live), **request.values}, live).items() if name in request.values}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        source = template_work._body(request.model_copy(update={'parts': parts, 'values': values, 'name': ''}), live)
    with ThreadPoolExecutor(max_workers=6) as pool:
        jobs = [pool.submit(contextvars.copy_context().run, _place, to, source, request.opco, same, others, request.values) for to in request.to]
        answer['places'] = [job.result() for job in jobs]
    activity.step('template.replicate', f"{flow} for {', '.join(p['name'] + ' (' + p['state'] + ')' for p in answer['places'])}")
    return answer
