"""What ISO 20022 says about its own messages, where the document of the partner does not.

Such a message (pacs, pain, camt, acmt) has names of a few letters that mean the same everywhere: TxSts is the status of the payment and ACSP is one that is not settled
yet. The document of the partner comes first. This fills what it leaves open, and says when a person has to look at it.
"""
import re

_ROOT = re.compile(r'(?:FIToFI|FinInstn|Cstmr|CdtrPmtActvtn|PmtRtr|RsltnOfInvstgtn|GetAcct|RtrAcct|GetTx|RtrTx|Acct(?:Opng|Mntnc|Clsg|Excld|Req|Rpt|Mgmt|Swtch|Dtls)|IdVrfctn|BkToCstmr|DbtrPmtActvtn)\w*')

SETTLED = {'ACSC': 'settlement completed', 'ACCC': 'settlement completed on the account of the creditor'}
UNDERWAY = {'ACSP': 'accepted, settlement in process', 'ACCP': 'accepted after the customer check, still in process', 'ACTC': 'accepted after the technical check, still in process',
            'ACWC': 'accepted with a change, still in process', 'ACWP': 'accepted, posting still in process', 'ACFC': 'funds checked, still in process', 'RCVD': 'received, still in process', 'PDNG': 'pending'}
REFUSED = {'RJCT': 'rejected', 'CANC': 'cancelled', 'BLCK': 'blocked'}
CODES = {**SETTLED, **UNDERWAY, **REFUSED}

# The same in every message of one kind.
_CODES_OF_THE_MESSAGE = {'SttlmMtd': 'how the banks settle', 'ChrgBr': 'who bears the charges', 'PmtMtd': 'the payment method', 'MsgDefIdr': 'the kind of message', 'BizSvc': 'the business service', 'InstrPrty': 'the priority',
                         'SeqTp': 'the sequence type', 'BtchBookg': 'booked as a batch or not', 'ReqTp': 'the kind of request'}
_CODES_AROUND = {'SvcLvl': 'the service level', 'LclInstrm': 'the local instrument', 'CtgyPurp': 'the purpose of the payment', 'ClrSys': 'the clearing system', 'SchmeNm': 'the kind of number'}
_WE = {'InstgAgt', 'Fr', 'DbtrAgt'}
_SWITCH = {'To'}


# Our names for the numbers of ISO 20022 that nothing of ours is like: Othr.Id says nothing by itself.
_CALLED = {'InstdAgt': 'receivingInstitution', 'CdtrAgt': 'beneficiaryInstitution', 'AcctSvcr': 'accountInstitution', 'IntrmyAgt1': 'intermediaryInstitution', 'CdtrAcct': 'accountNumber',
           'Cdtr': 'beneficiaryId', 'Dbtr': 'customerId', 'UltmtCdtr': 'finalBeneficiaryId', 'UltmtDbtr': 'finalPayerId'}


PARTIES = set(_CALLED.values()) - {'accountNumber'}
# The short words that the names of ISO 20022 are made of.
_WORDS = dict(pair.split(':') for pair in '''Msg:message Cre:creation Dt:date Tm:time Prc:process Nm:name Ccy:currency Sts:status Othr:other Lgl:legal Ctry:country Opr:operation Attchd:attached Doc:document Ackd:acknowledged
Acct:account Ownr:owner Svcr:servicer Orgnl:original Instr:instruction Ref:reference Tx:transaction Pmt:payment Inf:information Req:request Rsn:reason Addtl:additional Rmt:remittance Ustrd:unstructured Amt:amount Cdtr:creditor Dbtr:debtor
Agt:agent Fin:financial Instn:institution Org:organisation Orgs:organisations Tp:type Cd:code Prtry:proprietary Adr:address Pstl:postal Twn:town Bldg:building Nb:number Phne:phone Mob:mobile Ctct:contact Dtls:details Issr:issuer Lcl:local Purp:purpose
Ctgy:category Grp:group Hdr:header Initg:initiating Pty:party Svc:service Lvl:level Sttlm:settlement Intr:inter Bk:bank Chrg:charge Br:bearer Val:value Idr:identifier Clr:clearing Sys:system Mmb:member Vrfctn:verification Ind:indicator Rslt:result'''.split())


def plain(path):
    """attachedDocumentName for AttchdDocNm, and processId for PrcId.Id."""
    words = lambda part: [_WORDS.get(one, one.lower()) for one in re.findall(r'[A-Z][a-z]*|[a-z]+|\d+', re.sub(r'\{[^}]*\}', '', part))]
    last = words(path[-1])
    if len(path) > 1 and (last in (['id'], ['name'], ['type'], ['code'], ['status'], ['reference']) or last == ['creation', 'date', 'time']):
        before = next((words(part) for part in reversed(path[:-1]) if part not in ('Othr', 'FinInstnId', 'OrgId', 'PrvtId', 'Id', 'Refs')), [])
        last = before[:-1] + last if before[-1:] == ['id'] else before + last
    return last[0] + ''.join(word.capitalize() for word in last[1:]) if last else ''


def called(path):
    """A name of ours for a number such as InstdAgt.FinInstnId.Othr.Id, '' when the standard says nothing about it."""
    path = [str(part) for part in path]
    if len(path) < 3 or not is_one(['.'.join(path)]) or path[-1].startswith('@'):
        return ''
    party = next((_CALLED[part] for part in reversed(path[:-1]) if part in _CALLED), '') if path[-1] in ('Id', 'BICFI', 'BIC', 'MmbId') else ''
    return party or plain(path)


def parts(name):
    return [p for p in re.sub(r'\{[^}]*\}', '', str(name)).split('.') if not p.isdigit()]


def is_one(names):
    """Whether these are the fields of an ISO 20022 message."""
    return any(_ROOT.fullmatch(part) for name in names for part in parts(name)[:3])


def _status_field(values):
    """The most exact status in a report: the one of the payment before the one of its group."""
    for leaf in ('TxSts', 'PmtInfSts', 'GrpSts'):
        found = [name for name, value in values.items() if parts(name)[-1:] == [leaf] and not isinstance(value, (dict, list))]
        if found:
            return found[0]
    return ''


def outcome(values):
    """(field, {code: what it means}) of a status report, or None. values: {field: value} of the partner's answer."""
    if not is_one(values):
        return None
    name = _status_field(values)
    return (name, CODES) if name and str(values[name] or 'ACSC') in CODES else None


def failed(payload):
    """The status report as it comes when the payment was refused: with RJCT, and the reason where the standard has it. '' when this is no such report."""
    if not isinstance(payload, str):
        return ''
    found = re.search(r'<(?P<ns>(?:[\w.-]+:)?)TxSts>[^<]*</(?P=ns)TxSts>', payload)
    if not found:
        return ''
    ns = found['ns']
    reason = f'<{ns}StsRsnInf><{ns}Rsn><{ns}Cd>AC04</{ns}Cd></{ns}Rsn><{ns}AddtlInf>Closed account number</{ns}AddtlInf></{ns}StsRsnInf>'
    whole = payload[:found.start()] + f'<{ns}TxSts>RJCT</{ns}TxSts>{reason}' + re.sub(rf'<{ns}StsRsnInf>.*?</{ns}StsRsnInf>|<{ns}StsRsnInf\s*/>', '', payload[found.end():], count=1, flags=re.S)
    return whole


def said(name, value):
    """What to tell the person about the status that decides, and whether he has to look at it."""
    known = f'{parts(name)[-1]} is the payment status of ISO 20022: ACSC and ACCC say that it is settled, ACSP, ACCP, ACTC, PDNG and RCVD that it is still going on, RJCT and CANC that it was refused'
    if value in UNDERWAY:
        return f'{known}. The example has {value}, which is no final answer. Ask the partner whether ACSC or ACCC follows, or whether {value} is the last that he sends', True
    return known, False


def fill(rows, values, described, holders, said_by_plan=(), asks=False):
    """Fills the fields of a request that the standard explains, and that nothing else has filled for certain. Changes rows in place and gives the names that are settled.

    rows: {partner field: mapping row}; values: {partner field: value of the sample}; described: the fields that the document explains; holders: {what it is: [our fields]}. asks: it asks about a payment that was made."""
    settled = set()
    if not is_one(rows):
        return settled
    ours = lambda part: (holders.get(part) or [''])[0]

    def give(name, source, reason, check=False):
        rows[name].update(source_field=source, reason=reason, confidence=.8 if check else .95, check=check)
        for key in ('suggestions', 'fixed'):
            rows[name].pop(key, None)
        settled.add(name)

    for name, row in rows.items():
        path, value = parts(name), values.get(name)
        if name in said_by_plan or not path or value in ('', None) or isinstance(value, (dict, list)):
            continue
        leaf, around = path[-1], path[:-1]
        code = _CODES_OF_THE_MESSAGE.get(leaf) or next((text for part, text in _CODES_AROUND.items() if part in around), '')
        if code and not (name in described and row.get('source_field') and not row.get('check')):
            give(name, f'={value}', f'{leaf} is {code} in ISO 20022. It is the same in every message')
        elif leaf == 'NbOfTxs' and str(value) == '1':
            give(name, '=1', 'The number of payments in the message. We send one')
        elif leaf in ('InstrId', 'EndToEndId', 'TxId', 'PmtInfId') and ours('reference') and (not row.get('source_field') or row.get('check')):
            give(name, ours('reference'), f'{leaf} is a number of the sender for this payment in ISO 20022')
        elif asks and leaf in ('OrgnlEndToEndId', 'OrgnlTxId', 'OrgnlInstrId') and ours('reference') and (not row.get('source_field') or row.get('check')):
            give(name, ours('reference'), f'{leaf} is the number of the payment that is asked about in ISO 20022', leaf != 'OrgnlEndToEndId')
        elif leaf == '@Ccy' and ours('currency') and (not row.get('source_field') or row.get('check')):
            give(name, ours('currency'), 'The currency of the amount')
        elif 'FinInstnId' in around or leaf in _WE | _SWITCH:
            who = next((part for part in reversed(path) if part in _WE | _SWITCH), '')
            if who:
                give(name, f'={value}', f'{who} is {"the switch or bank that gets the message" if who in _SWITCH else "who sends the message"} in ISO 20022. {value} is the one of the example. Enter '
                                        f'{"theirs" if who in _SWITCH else "the one that you got from the partner"}', True)
        elif 'CdtrAcct' in around and leaf == 'Id' and ours('account') and (not row.get('source_field') or row.get('check')):
            give(name, ours('account'), 'CdtrAcct is the account that is credited in ISO 20022')
        elif called(path) in PARTIES and row.get('source_field') and row['source_field'] == ours('account'):
            row.update(source_field='', check=True)  # The number of a bank or a person, and not the one of the account.
            row.pop('suggestions', None)
        elif 'DbtrAcct' in around and leaf == 'Id' and ours('phone') and rows[name].get('source_field') != ours('phone'):
            give(name, ours('phone'), 'DbtrAcct is the account that is debited in ISO 20022. With us that is the wallet of the customer, so it gets his number. Check how the partner wants it', True)
    return settled


def own_number(rows, values, keep=()):
    """A question about a payment has a number of its own. With the one of the payment in it, asking again would look like the same message."""
    asks = {row.get('source_field') for name, row in rows.items() if (parts(name) or [''])[-1].startswith('Orgnl')} - {'', None}
    for name, row in rows.items():
        if is_one(rows) and name not in keep and 'MsgId' in parts(name)[-2:] and row.get('source_field') in asks and row['source_field'][0] not in '=@' and values.get(name) not in ('', None):
            row.update(source_field='@now:epoch milliseconds', reason='MsgId is the number of this message, and not the one of the payment. So every question gets a new one', confidence=.8, check=True)
            for key in ('suggestions', 'fixed'):
                row.pop(key, None)
