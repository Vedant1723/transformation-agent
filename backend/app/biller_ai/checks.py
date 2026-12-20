"""Plain findings about a biller and the records linked to it."""

PAYMENT = {'ProcessTxn', 'ProcessTxnPull', 'CustomProcesTxn'}


def review(biller, route, passthroughs, templates):
    """Return [{level, text, agent}], most serious first. Missing parts are only reported when they were looked up."""
    found = []
    def add(level, agent, text):
        found.append({'level': level, 'agent': agent, 'text': text})
    mappings = [m for m in biller.get('apiMappings') or [] if isinstance(m, dict)]
    active = [m for m in mappings if m.get('status') != 'DISABLED']
    if biller.get('status') == 'DISABLED':
        add('warn', 'biller', 'This biller is disabled.')
    if not mappings:
        add('warn', 'biller', 'No APIs are connected to this biller.')
    if biller.get('routeId') and route is None:
        add('bad', 'route', f"Route “{biller['routeId']}” was not found.")
    if route:
        metadata = route.get('metadata') or {}
        if route.get('active') is False:
            add('bad', 'route', 'The route is switched off, so every call through it fails.')
        if ((metadata.get('sslCertificatesConfig') or {}).get('skipHostCertificateVerification')) is True:
            add('warn', 'route', 'The route does not check the partner’s certificate.')
        if str(route.get('uri', '')).startswith('http://'):
            add('warn', 'route', 'The route calls the partner over plain HTTP.')
    if passthroughs is not None:
        known = {str(p.get('id')) for p in passthroughs}
        for m in active:
            if m.get('integrationType') == 'ARCHWAY' and str(m.get('passthroughId')) not in known:
                add('bad', 'passthrough', f"{m.get('apiName')} points to a pass-through that is not on this route.")
    for name, template in templates.items():
        if template is None:
            add('bad', 'template', f'Template “{name}” was not found.')
        elif template.get('status') == 'DISABLED':
            add('warn', 'template', f'Template “{name}” is disabled.')
    names = {m.get('apiName') for m in active}
    for step in (biller.get('flowSeq') or {}).values():
        if mappings and step not in names:
            add('bad', 'biller', f'The payment flow uses {step}, but no active API has that name.')
    retry = biller.get('retryConfigDetails') or {}
    if biller.get('retryAllowed') and retry.get('maxRetries') and names & PAYMENT:
        add('warn', 'biller', f"Retries are on, up to {retry['maxRetries']}. If that covers payments, make sure the partner rejects duplicates.")
    if names & PAYMENT and not names & {'TxnStatus', 'CustomTxnStatus', 'TxnStatusPull'}:
        add('warn', 'biller', 'Payments have no status check, so unclear results cannot be confirmed.')
    seen = set()
    for m in active:
        key = (m.get('apiName'), m.get('seq'))
        if key in seen:
            add('warn', 'biller', f'{key[0]} has two active calls at position {key[1]}.')
        seen.add(key)
    off = len(mappings) - len(active)
    if off:
        add('info', 'biller', f"{off} API{' is' if off == 1 else 's are'} disabled.")
    return sorted(found, key=lambda f: ('bad', 'warn', 'info').index(f['level']))
