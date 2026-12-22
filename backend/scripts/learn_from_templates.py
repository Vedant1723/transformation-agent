"""Read the live Sculpt templates of every country and learn from them, from a terminal or a scheduled job.

    python -m scripts.learn_from_templates                      every country
    python -m scripts.learn_from_templates --countries KE,UG    only these
    python -m scripts.learn_from_templates --again              also templates that did not change
    python -m scripts.learn_from_templates --status             only show the last run

It uses the settings of the service (DATABASE_URL, ESB_BASE_URL, ESB_PATH_TEMPLATE_LIST, the token) and does the same as the button
in the UI and POST /biller-ai/learning. It can run beside the service: a country is never read twice at once.
It ends with 0 when all went well, 1 when a country failed, 2 when a setting is missing, and 130 when it was stopped with Ctrl+C.
"""
import argparse
import sys
import time

from fastapi import HTTPException

from app.biller_ai import countries, learning

QUIET = 10


def report(country):
    """What came of one country, with the reasons for what was not used."""
    name, state = f"{country['name']:18}", country['state']
    if state == 'never':
        return
    if state == 'failed':
        print(f"{name} failed: {country['problem']}", flush=True)
        return
    text = f"{country['learned']} of {country['read']} templates used, {country['changed']} new or changed"
    print(f'{name} {text}' if state == 'done' else f"{name} {state} after {country['read']} of {country['total']}", flush=True)
    if country['problem']:
        print(f"{'':18} {country['problem']}")
    for title, unread in (('nothing to learn from', False), ('not used', True)):
        for skipped in country['skipped']:
            if skipped['unread'] == unread:
                print(f"{'':18} {title}: {skipped['count']} × {skipped['reason']}, such as {', '.join(skipped['examples'])}", flush=True)


def summary(state):
    learned = state['learned']
    if learned:
        print(f"\nIt knows {learned['fields']} field matches from {learned['templates']} live templates.")
        if learned['check']:
            check = learned['check']
            print(f"On {check['tested']} field matches of partners it was not shown, it chose the right field {check['correct']} times. Matching by name alone got {check['correct_by_name_only']}.")
    if state['problem']:
        print(state['problem'])


def follow(db, asked):
    """Print each country when it is finished, and now and then what is going on."""
    told, said = set(), time.monotonic()
    while True:
        state = learning.status(db)
        for country in state['countries']:
            if country['opco'] in asked - told and country['state'] not in learning.BUSY:
                told.add(country['opco'])
                report(country)
                said = time.monotonic()
        if not state['running']:
            return state
        if time.monotonic() - said > QUIET:
            now = [c['name'] + (f" {c['read']} of {c['total']}" if c['total'] else '') for c in state['countries'] if c['state'] == 'running']
            print('... reading ' + ', '.join(now) if now else '... putting together what was read', flush=True)
            said = time.monotonic()
        time.sleep(1)
        learning.resume(db)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--countries', default='', help='Country codes with commas between them. All of them when left out.')
    parser.add_argument('--again', action='store_true', help='Read every template again, also those that did not change.')
    parser.add_argument('--status', action='store_true', help='Only show the last run.')
    args = parser.parse_args()
    opcos = [code.strip().upper() for code in args.countries.split(',') if code.strip()]
    unknown = [code for code in opcos if code not in countries.OPCOS]
    if unknown:
        parser.error(f"Unknown country: {', '.join(unknown)}. Use {', '.join(countries.OPCOS)}.")
    from app.database.session import SessionLocal
    with SessionLocal() as db:
        if args.status:
            state = learning.status(db)
            for country in state['countries']:
                report(country)
            summary(state)
            return 0
        asked = set(opcos or countries.OPCOS)
        try:
            print(f"Reading the live templates of {len(asked)} {'country' if len(asked) == 1 else 'countries'}.", flush=True)
            learning.start(db, opcos, args.again, 'script')
            state = follow(db, asked)
        except HTTPException as exc:
            print(exc.detail, file=sys.stderr)
            return 2
        except KeyboardInterrupt:
            learning.stop(db)
            learning.close()
            print('Stopped. What was read is kept, and is not read again next time.')
            return 130
        summary(state)
        return 1 if state['problem'] or any(c['state'] == 'failed' for c in state['countries'] if c['opco'] in asked) else 0


if __name__ == '__main__':
    sys.exit(main())
