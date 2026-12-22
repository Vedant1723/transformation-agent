"""Invented Sculpt templates for the local stand-in: partners, countries and writing styles as varied as real ones.

Every partner, name, number and key here is made up. The same seed always gives the same templates.
"""
import json
import random
import re
import uuid

COUNTRIES = {'CD': 'CDF', 'CG': 'XAF', 'GA': 'XAF', 'KE': 'KES', 'MG': 'MGA', 'MW': 'MWK', 'NE': 'XOF', 'NG': 'NGN', 'RW': 'RWF', 'SC': 'SCR', 'TD': 'XAF', 'TZ': 'TZS', 'UG': 'UGX', 'ZM': 'ZMW'}
PARTNERS = ('acacia-power baobab-water cedar-tv dune-gas ebony-school falcon-net gazelle-fees harbor-tax impala-cable jackal-power kudu-water lagoon-tv marula-insure nectar-net okapi-power '
            'pangolin-water quill-school raven-tv savanna-gas tamarind-tax umbra-net vervet-power willow-insure xeric-water yucca-tv zebu-fees').split()

# What partners call the same thing.
NAMES = {
    'phone': 'mobile number|phone|msisdn|customer phone|phone number|mobile|payer phone|contact number|subscriber msisdn|customer msisdn',
    'amount': 'amount|amt|txn amount|paid amount|payment amount|total|bill amount paid',
    'currency': 'currency|ccy|currency code|curr',
    'ref': 'transaction id|trx id|txn ref|request id|reference|client reference|external id|trans id|payment reference',
    'account': 'account number|acct no|customer number|meter no|smartcard no|invoice number|student id|policy no|bill reference|control number',
    'time': 'timestamp|transaction date|trx time|payment date|request time',
    'channel': 'channel|source channel|payment channel|origin',
    'note': 'narration|description|remarks|payment note',
    'biller': 'biller code|merchant code|vendor id|service code',
    'result': 'status code|response code|code|result code|err code',
    'text': 'message|description|response message|status desc|result text',
    'holder': 'customer name|name|full name|acct name|account holder name|cust name',
    'due': 'amount due|balance|outstanding amount|bill amount|arrears|total due|amt due',
    'receipt': 'receipt number|receipt no|receipt|provider reference|confirmation no|partner txn id',
    'token': 'token|recharge pin|voucher code|electricity token',
    'state': 'transaction status|txn state|payment status|status',
}
# Where the organisation keeps it: in the request for each API, and in its own response.
OURS = {
    'LookupDetails': ({'phone': 'msisdn', 'account': 'customerReferenceNo', 'channel': 'channel'}, {'text': 'message', 'result': 'code', 'holder': 'customer.name', 'account': 'customer.accountNumber', 'due': 'amountDue'}),
    'ProcessTxn': ({'phone': 'payer.account.details.msisdn', 'amount': 'payer.txnAmount.total', 'currency': 'payer.txnAmount.currency', 'ref': 'txn.ref', 'account': 'orderDetails.accountNumber', 'time': 'txn.ts',
                    'channel': 'meta.channel', 'note': 'txn.note', 'biller': 'payee.code'}, {'text': 'message', 'result': 'code', 'receipt': 'partnerReference', 'token': 'token'}),
    'TxnStatus': ({'ref': 'transactionId', 'biller': 'billerCode'}, {'text': 'message', 'result': 'code', 'state': 'transactionStatus', 'receipt': 'partnerReference'}),
}
VALUES = {'phone': '0788000000', 'amount': '1500', 'currency': 'RWF', 'ref': 'REF-0001', 'account': '5550001112', 'time': '2026-01-01T00:00:00Z', 'channel': 'USSD', 'note': 'Bill payment', 'biller': 'DEMO', 'result': '00',
          'text': 'Success', 'holder': 'Demo Customer', 'due': '2500', 'receipt': 'RCP-0001', 'token': '1111-2222', 'state': 'PAID'}
CASES = {
    'camel': lambda w: w[0] + ''.join(x.title() for x in w[1:]), 'pascal': lambda w: ''.join(x.title() for x in w), 'snake': '_'.join, 'upper': lambda w: ''.join(w).upper(),
}
STYLES = ('plain', 'alias', 'bare', 'guarded', 'default', 'macro', 'formatted')


def put(tree, path, value):
    parts = path.split('.')
    for part in parts[:-1]:
        tree = tree.setdefault(part, {})
    tree[parts[-1]] = value


class Partner:
    """One way of naming fields, laying out messages and writing templates."""

    def __init__(self, name, seed):
        self.name, pick = name, random.Random(f'{seed}{name}')
        self.pick, case = pick, CASES[pick.choice(['camel', 'camel', 'pascal', 'snake', 'snake', 'upper'])]
        self.fields = {what: case(pick.choice(names.split('|')).split(' ')) for what, names in NAMES.items()}
        # No two things have the same name.
        for what in list(self.fields):
            while list(self.fields.values()).count(self.fields[what]) > 1:
                self.fields[what] = case((what + ' ' + pick.choice(['value', 'info', 'field'])).split(' '))
        self.style = pick.choice(STYLES)
        self.layout = pick.choice(['flat', 'flat', 'nested', 'wrapped', 'xml', 'soap'])
        self.countries = sorted(pick.sample(sorted(COUNTRIES), pick.choice([1, 2, 3, 4, 6])))
        self.key = ''.join(pick.choice('abcdef0123456789') for _ in range(24))

    def paths(self, wants):
        """Where each thing sits in this partner's message."""
        root = {'flat': '', 'nested': 'data.', 'wrapped': 'payload.body.', 'xml': 'Message.', 'soap': 'Envelope.Body.Payment.'}[self.layout]
        return {what: root + self.fields[what] for what in wants}


def reference(style, path, root='body.request'):
    """How a person writes one value. Every style means the same."""
    whole = f'{root}.{path}'
    if style == 'alias':
        head, _, last = path.rpartition('.')
        return f'"${{{"in_" + head.replace(".", "_") if head else "req"}.{last}}}"'
    return {'plain': f'"${{{whole}}}"', 'bare': f'"${whole}"', 'guarded': f'<#if {whole}?has_content>"${{{whole}}}"<#else>null</#if>', 'default': f'"${{({whole})!""}}"',
            'macro': f'<@text value=({whole})!""/>', 'formatted': f'"${{{whole}?string?json_string}}"'}[style]


def header(style, paths, xml=False, root='body.request'):
    lines = ["<#assign body = xml['child::node()']>" if xml else '<#assign body = JsonUtils.getJsonAsMap(input)>']
    if style == 'alias':
        lines.append(f'<#assign req = {root}>')
        for head in sorted({p.rpartition('.')[0] for p in paths if '.' in p}):
            lines.append(f'<#assign in_{head.replace(".", "_")} = {root}.{head}>')
    if style == 'macro':
        lines.append('<#macro text value>"${value}"</#macro>')
    return '\n'.join(lines) + '\n'


def write(partner, targets, style, extra, root='body.request', xml_source=False):
    """(template, {output field: input field}) that fills the targets: {output path: input path}."""
    truth, tree = {}, {}
    for target, source in targets.items():
        put(tree, target, ('@', source))
        truth[target] = source
    for path, value in extra.items():
        put(tree, path, value)
    if partner is None or partner.layout not in ('xml', 'soap'):
        def text(node, indent=1):
            if isinstance(node, dict):
                inner = (',\n' + '  ' * indent).join(json.dumps(k) + ': ' + text(v, indent + 1) for k, v in node.items())
                return '{\n' + '  ' * indent + inner + '\n' + '  ' * (indent - 1) + '}'
            return reference(style, node[1], root) if isinstance(node, tuple) else node
        return header(style, targets.values(), xml_source, root) + text(tree), truth
    # XML has no quotes around values.
    bare = lambda path: re.sub(r'^"(.*)"$', r'\1', reference('alias' if style == 'alias' else 'default' if style in ('guarded', 'macro', 'bare') else style, path, root)).replace('?json_string', '?xml')

    def xml(node, name, indent=0):
        tag = ('soapenv:' if name in ('Envelope', 'Body') else 'pay:') + name if partner.layout == 'soap' else name
        space = ' xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:pay="urn:demo:pay"' if name == 'Envelope' else ''
        if isinstance(node, dict):
            return '  ' * indent + f'<{tag}{space}>\n' + ''.join(xml(v, k, indent + 1) for k, v in node.items()) + '  ' * indent + f'</{tag}>\n'
        return '  ' * indent + f'<{tag}>' + (bare(node[1]) if isinstance(node, tuple) else re.sub('^"|"$', '', node)) + f'</{tag}>\n'
    (name, node), = tree.items()
    if partner.layout == 'soap':
        ns = lambda part: '{http://schemas.xmlsoap.org/soap/envelope/}' + part if part in ('Envelope', 'Body') else '{urn:demo:pay}' + part
        truth = {'.'.join(ns(p) for p in target.split('.')): source for target, source in truth.items()}
    return header(style, targets.values(), xml_source, root) + '<?xml version="1.0" encoding="UTF-8"?>\n' + xml(node, name), truth


def sample(paths, partner=None, numbers=()):
    """An example message: {thing: path} filled with the usual values."""
    tree = {}
    for what, path in paths.items():
        put(tree, path, int(VALUES[what]) if what in numbers else VALUES[what])
    if partner is None or partner.layout not in ('xml', 'soap'):
        return json.dumps(tree, indent=2)
    xml = lambda node, name: f'<{name}>' + (''.join(xml(v, k) for k, v in node.items()) if isinstance(node, dict) else str(node)) + f'</{name}>'
    (name, node), = tree.items()
    return xml(node, name)


def templates(partners=PARTNERS, seed=7):
    """[(country, Sculpt record, {side: {output field: input field}})]. The last part is what a reader should find; it is not sent."""
    made = []
    for name in partners:
        partner = Partner(name, seed)
        for api, (asks, gives) in OURS.items():
            for country in partner.countries:
                pick = random.Random(f'{seed}{name}{api}{country}')
                markup = partner.layout in ('xml', 'soap')
                # Request: our fields to the partner's.
                wants = {what: ours for what, ours in asks.items() if what in ('phone', 'account', 'ref', 'amount') or pick.random() < .75}
                theirs = partner.paths(wants)
                place = next(iter(theirs.values())).rpartition('.')[0]
                inside = lambda key: (place + '.' if place else '') + key
                extra = {inside('apiKey'): f'"demo-key-{partner.key}"', inside('requestDate'): '"${.now?string("yyyy-MM-dd")}"'}
                request, request_truth = write(partner, {theirs[w]: wants[w] for w in wants}, partner.style, extra)
                ours = sample({**{w: asks[w] for w in asks}})
                envelope = json.dumps({'inputRequest': json.loads(ours), 'inputHeaders': {'x-id': '1'}, 'additionalProperties': {}})
                # Response: the partner's fields to ours.
                back = partner.paths(gives)
                source = {what: re.sub(r'^\w+\.', '', path) if markup else path for what, path in back.items()}
                code = f'body.{source["result"]}'
                status = {'status': f'"<#if {code} == "00">SUCCESS<#else>FAILED</#if>"'}
                response, response_truth = write(None, {gives[w]: source[w] for w in gives}, partner.style if partner.style != 'formatted' else 'plain', status, 'body', markup and partner.layout == 'xml')
                if partner.layout == 'soap':
                    response, response_truth = None, None  # Their replies are read by another flow.
                flow = f'{name}-{country.lower()}-{api}'
                record = {'id': uuid.uuid5(uuid.NAMESPACE_URL, flow).hex[:24], 'flowName': flow, 'tenantId': country, 'optLock': pick.randint(0, 9), 'status': 'ENABLED',
                          'url': f'https://api.{name}.example/{api.lower()}', 'httpMethod': 'POST', 'connectionType': 'REST', 'headers': {'x-api-key': f'demo-key-{partner.key}'},
                          'requestTransformationType': 'JSONTOXML' if markup else 'JSONTOJSON', 'requestTemplate': request, 'requestInput': envelope,
                          'idealRequestOutput': sample(theirs, partner) if partner.layout != 'soap' else '',
                          'responseTransformationType': ('XMLTOJSON' if markup else 'JSONTOJSON') if response else None, 'responseTemplate': response,
                          'responsePayload': sample(back, partner) if response else None, 'responseIdealResponse': None,
                          'requireValidation': False, 'downstreamName': 'Partner-aggregator', 'serviceNames': [], 'namespace': 'Biller', 'application': [], 'connectionDetails': {},
                          'updatedAt': f'2026-{pick.randint(1, 12):02}-{pick.randint(1, 28):02}T09:00:00Z', 'updatedBy': 'demo', 'version': '1.0'}
                truth = {'request': request_truth, **({'response': response_truth} if response else {})}
                # Real systems have gaps.
                luck = pick.random()
                if luck < .3:
                    record.update(requestInput=pick.choice([None, '', '{}']), idealRequestOutput=None, responsePayload=None)
                elif luck < .36:
                    record['status'] = 'DISABLED'
                elif luck < .39:
                    record['requestTemplate'] = request.replace('}', '', 1) if '<#if' not in request else request.replace('</#if>', '', 1)
                    truth.pop('request')
                elif luck < .42:
                    record.update(requestTemplate='<#assign body = JsonUtils.getJsonAsMap(input)>', requestInput='{}', idealRequestOutput='')
                    truth.pop('request')
                made.append((country, record, truth))
    return made


PARSE = '<#assign body = JsonUtils.getJsonAsMap(input)>\n'
# A macro many people copy: it prints whatever object it is given, by calling itself.
PRINT = ('<#macro print it><#if it?is_hash>{<#list it?keys as key>"${key}": <@print it=it[key]/><#if key_has_next>, </#if></#list>}<#elseif it?is_sequence>[<#list it as one><@print it=one/>'
         '<#if one_has_next>, </#if></#list>]<#elseif it?is_number>${it?c}<#else>"${it}"</#if></#macro>\n')
NOTHING = 'No request or response template'
# What real systems also have: (name, type, template, what there is to learn, or the start of the reason why there is nothing).
# `run`: it can only be learned by running it.
EVERYDAY = [
    ('test-flow', None, None, NOTHING), ('status-check', None, '', NOTHING), ('setup-only', 'JSONTOJSON', PARSE, NOTHING),
    ('fixed-answer', 'JSONTOJSON', '{"status": "SUCCESS", "code": "200"}', 'Only fixed values'),
    ('flag-answer', 'JSONTOJSON', PARSE + '{"status": "<#if body.request.channel == "USSD">1<#else>2</#if>"}', 'Its values depend on conditions'),
    ('pass-on', 'JSONTOJSON', '${input}', 'Passes its input on'), ('pass-on-printed', 'JSONTOJSON', PARSE + PRINT + '<@print it=body.request/>', 'Passes its input on'),
    ('text-message', 'JSONTOJSON', PARSE + 'Dear customer, your payment of ${body.request.payer.txnAmount.total} was received.', 'Writes plain text'),
    ('form-post', 'JSONTOJSON', PARSE + 'mobile=${body.request.payer.account.details.msisdn?url}&amt=${body.request.payer.txnAmount.total}\n&trx_ref=${body.request.txn.ref}&apiKey=demo-key-form',
     {'mobile': 'payer.account.details.msisdn', 'amt': 'payer.txnAmount.total', 'trx_ref': 'txn.ref'}),
    ('query', 'JSONTOJSON', PARSE + '?meter_no=${body.request.orderDetails.accountNumber}&kind=lookup', {'meter_no': 'orderDetails.accountNumber'}),
    ('card-switch', 'JSONTOXML', PARSE + '0=0200\n3=001000\n4=${body.request.payer.txnAmount.total}\n37=${body.request.txn.ref}', {'4': 'payer.txnAmount.total', '37': 'txn.ref'}),
    ('printed-part', 'JSONTOJSON', PARSE + PRINT + '{"phoneNo": "${body.request.payer.account.details.msisdn}", "order": <@print it=body.request.orderDetails/>}', {'phoneNo': 'payer.account.details.msisdn'}),
    ('numbered', 'JSONTOJSON', PARSE + '<#assign n = 0><#assign all = "">{"lines": [<#list [body.request.txn] as t><#assign n++><#assign all += t.ref>{"no": ${n}, "txnId": "${body.request.txn.ref}"}</#list>], "acct": "${body.request.orderDetails.accountNumber}"}',
     {'lines.0.txnId': 'txn.ref', 'acct': 'orderDetails.accountNumber'}),
    ('commented', 'JSONTOJSON', PARSE + "{ // who pays\n  'payerPhone': '${body.request.payer.account.details.msisdn}', /* old: \"x\" */ 'fee': '0' }", {'payerPhone': 'payer.account.details.msisdn'}),
]
RUN = [
    ('object-first', 'JSONTOJSON', PARSE + PRINT + '<#assign out = {"contact": body.request.payer.account.details.msisdn, "sum": body.request.payer.txnAmount.total}>\n<@print it=out/>',
     {'contact': 'payer.account.details.msisdn', 'sum': 'payer.txnAmount.total'}),
    ('built-as-text', 'JSONTOJSON', PARSE + '<#assign out = "{"><#assign out += "\\"tel\\": \\"" + body.request.payer.account.details.msisdn + "\\""><#if body.request.txn.ref??><#assign out += ", \\"trace\\": \\"" + body.request.txn.ref + "\\""></#if>${out}}',
     {'tel': 'payer.account.details.msisdn', 'trace': 'txn.ref'}),
    ('picked', 'JSONTOJSON', PARSE + '<#function pick from name><#return (from[name])!""></#function>{"trxRef": "${pick(body.request.txn, "ref")}"}', {'trxRef': 'txn.ref'}),
]


def everyday():
    """[(country, Sculpt record, what there is to learn or why nothing)]: the untidy part of a real system, the same in every country."""
    asks = OURS['ProcessTxn'][0]
    sent = json.dumps({'inputRequest': json.loads(sample(asks)), 'inputHeaders': {}, 'additionalProperties': {}})
    return [(country, {'id': uuid.uuid5(uuid.NAMESPACE_URL, name + country).hex[:24], 'flowName': f'misc-{name}-{country.lower()}', 'tenantId': country, 'optLock': 0, 'status': 'ENABLED', 'url': f'https://{name}.example/{country.lower()}',
                       'httpMethod': 'POST', 'connectionType': 'REST', 'headers': {}, 'requestTransformationType': kind, 'requestTemplate': template, 'requestInput': sent if template else None, 'idealRequestOutput': None,
                       'responseTransformationType': None, 'responseTemplate': None, 'responsePayload': None, 'responseIdealResponse': None, 'updatedAt': '2026-01-01T09:00:00Z', 'updatedBy': 'demo', 'version': '1.0'}, learns)
            for country in COUNTRIES for name, kind, template, learns in EVERYDAY + RUN]


def flawed():
    """[(country, Sculpt record, what is wrong)]: templates that work and are still worth a look."""
    order = lambda *names: ',\n  '.join(f'"{theirs}": "${{body.{"request." if root else ""}{ours}}}"' for theirs, ours, root in names)
    pay = [('mobile', 'payer.account.details.msisdn', 1), ('amt', 'payer.txnAmount.total', 1), ('meter_no', 'orderDetails.accountNumber', 1)]
    reply = [('message', 'result_text', 0), ('partnerReference', 'receipt', 0)]
    sent = json.dumps({'inputRequest': json.loads(sample(OURS['ProcessTxn'][0])), 'inputHeaders': {}, 'additionalProperties': {}})
    came = json.dumps({'result_code': '00', 'result_text': 'Accepted', 'receipt': 'RCP-0001'}, indent=2)
    good = '{\n  "status": "<#if body.result_code == "00">SUCCESS<#else>FAILED</#if>",\n  ' + order(*reply) + '\n}'
    cases = [
        ('okra-water', 'KE', 'always', '{\n  ' + order(*pay, ('trx_ref', 'txn.ref', 1)) + '\n}', '{\n  "status": "SUCCESS",\n  "code": "200",\n  ' + order(*reply) + '\n}'),
        ('okra-water', 'UG', 'always', '{\n  ' + order(*pay, ('trx_ref', 'txn.ref', 1)) + '\n}', '{\n  "status": "SUCCESS",\n  "code": "200",\n  ' + order(*reply) + '\n}'),
        ('sorrel-tv', 'TZ', 'typo', '{\n  ' + order(*pay[:2], ('smartcard', 'orderDetails.acountNumber', 1), ('trx_ref', 'txn.ref', 1)) + '\n}', good),
        ('fennel-net', 'RW', 'reference', '{\n  ' + order(*pay) + '\n}', good),
    ]
    return [(country, {'id': uuid.uuid5(uuid.NAMESPACE_URL, name + country).hex[:24], 'flowName': f'{name}-{country.lower()}-ProcessTxn', 'tenantId': country, 'optLock': 0, 'status': 'ENABLED', 'url': f'https://api.{name}.example/processtxn',
                       'httpMethod': 'POST', 'connectionType': 'REST', 'headers': {}, 'requestTransformationType': 'JSONTOJSON', 'requestTemplate': PARSE + request, 'requestInput': sent, 'idealRequestOutput': None,
                       'responseTransformationType': 'JSONTOJSON', 'responseTemplate': PARSE + response, 'responsePayload': came, 'responseIdealResponse': None, 'requireValidation': False, 'downstreamName': 'Partner-aggregator',
                       'serviceNames': [], 'namespace': 'Biller', 'application': [], 'connectionDetails': {}, 'updatedAt': '2026-01-01T09:00:00Z', 'updatedBy': 'demo', 'version': '1.0'}, wrong)
            for name, country, wrong, request, response in cases]


def local():
    """[(country, Sculpt record, '')]: a partner whose payment is live in Kenya only, with a lot in it that belongs to Kenya. Its lookup is live in Uganda too, with the address and the key of Uganda."""
    pay = """{
  "meterNumber": "${body.request.orderDetails.accountNumber}",
  "amount": "${body.request.payer.txnAmount.total}",
  "currency": "KES",
  "countryCode": "KE",
  "phoneNumber": "+254${body.request.payer.account.details.msisdn?replace("^(\\\\+?254|0)", "", "r")}",
  "reference": "${body.request.txn.ref}",
  "source": "AIRTEL_KE",
  "remarks": "Kenya Power bill"
}"""
    paid = '{\n  "status": <#if (body.resultCode!"") == "00">"SUCCESS"<#else>"FAILED"</#if>,\n  "message": "${body.resultText!}",\n  "partnerReference": "${body.receiptNumber!}"\n}'
    look = '{\n  "meterNumber": "${body.request.customerParameters.accountNumber}",\n  "countryCode": "%s"\n}'
    seen = '{\n  "status": <#if (body.resultCode!"") == "00">"SUCCESS"<#else>"FAILED"</#if>,\n  "customerName": "${body.customer!}"\n}'
    asks = lambda api: json.dumps({'inputRequest': json.loads(sample(OURS[api][0])), 'inputHeaders': {}, 'additionalProperties': {}})
    record = lambda country, api, host, key, request, response, came: (country, {
        'id': uuid.uuid5(uuid.NAMESPACE_URL, 'moringa' + country + api).hex[:24], 'flowName': f'moringa-energy-{country.lower()}-{api}', 'tenantId': country, 'optLock': 0, 'status': 'ENABLED', 'url': f'https://{host}/v1/{"payments" if api == "ProcessTxn" else "customers"}',
        'httpMethod': 'POST', 'connectionType': 'REST', 'headers': {'Authorization': key, 'X-Country': country, 'Accept': 'application/json'}, 'requestTransformationType': 'JSONTOJSON', 'requestTemplate': PARSE + request, 'requestInput': asks(api), 'idealRequestOutput': None,
        'responseTransformationType': 'JSONTOJSON', 'responseTemplate': PARSE + response, 'responsePayload': json.dumps(came), 'responseIdealResponse': None, 'requireValidation': False, 'downstreamName': 'Partner-aggregator',
        'serviceNames': [], 'namespace': 'Biller', 'application': [], 'connectionDetails': {}, 'updatedAt': '2026-01-01T09:00:00Z', 'updatedBy': 'demo', 'version': '1.0'}, '')
    paid_reply, seen_reply = {'resultCode': '00', 'resultText': 'Accepted', 'receiptNumber': 'RCP-0001'}, {'resultCode': '00', 'customer': 'Demo Customer'}
    return [record('KE', 'ProcessTxn', 'api.moringa-energy.example', 'Basic demo-ke', pay, paid, paid_reply), record('KE', 'LookupDetails', 'api.moringa-energy.example', 'Basic demo-ke', look % 'KE', seen, seen_reply),
            record('UG', 'LookupDetails', 'uganda.moringa-energy.example', 'Basic demo-ug', look % 'UG', seen, seen_reply)]


if __name__ == '__main__':
    found = templates()
    print(len(found), 'templates in', len({c for c, _, _ in found}), 'countries')
    for _, record, _ in found[:60:20]:
        print('\n#', record['flowName'], record['requestTransformationType'], '\n' + record['requestTemplate'], '\n--- response\n' + str(record['responseTemplate']))
