"""Who a document is from: “Savings Finance Bank” of “Savings Finance Bank – MNO API Documentation v1.2 (final)”.

The title says it most of the time, and so does the name of the file. When both only say what the document is, a line of its first page or the address does."""
import re

# What a document is, and never who wrote it.
KIND = re.compile(r'(?i)\b(?:with (?:\w+ ){0,2}(?:descriptions?|examples?|samples?)|apis?|software|development|synthetic|samples?|training|rest(?:ful)?|soap|json|xml|https?|web ?services?|open ?api|swagger|integrations?|specifications?|specs?|documents?|documentation|docs?|guides?|manuals?|handbook|technical|functional|interfaces?|collection|postman|'
                  r'endpoints?|developers?|references?|requirements?|onboarding|contracts?|overview|introduction|final|draft|signed|copy|new|updated|latest|partners?|third[ -]party|'
                  r'v(?:er(?:sion)?)?\.? ?\d+(?:[._]\d+)*|versions?|rev(?:ision)?\.? ?\d*|\d+(?:[._]\d+)+|\d{4}[-_ ]\d\d[-_ ]\d\d|\d{6,8})\b')
# Alone they name nobody: “Payment Gateway”, “MNO”, “Bill Payments”.
NOBODY = set('''mno mnos telco operator operators bank banks biller billers merchant merchants payment payments pay bill bills gateway gateways wallet wallets mobile money transaction transactions transfer transfers collection collections
disbursement disbursements service services platform system systems core switch utility utilities customer customers account accounts validation status for and of the a an to with by via from using in on uat test testing sandbox staging production prod live
airtel mtn ussd b2b b2c c2b p2p w2b b2w public private internal external general table contents page confidential untitled document new wip host online digital channel channels agent agents vendor vendors request response requests responses process flow flows
notes note architecture html reference full'''.split())
_COMPANY = re.compile(r'(?i)\b(?:bank|ltd|limited|plc|inc|llc|gmbh|sarl|s\.?a\.?|company|corporation|corp|co-?operative|sacco|authority|university|college|school|hospital|insurance|assurance|microfinance|finance|power|energy|water|electricity|telecom|'
                      r'communications?|network|holdings?|group|society|trust|fund|agency|board|commission|council|ministry|technologies|solutions|banque|societe|société|compagnie|banco|empresa)\b')
_LEGAL = re.compile(r'(?i)[\s,]+(?:ltd|limited|plc|inc|llc|gmbh|sarl|pvt|private limited|(?:company|co)\.? (?:ltd|limited))\.?$')


def _said(text):
    """What is left of a line without the words for the kind of document, in the pieces that dashes and colons make of it."""
    text = re.sub(r'\([^)]*\)|\[[^\]]*\]', lambda m: ' ' if KIND.search(m[0]) or not re.search(r'[^\W\d]{2}', m[0]) else m[0], re.sub(r'(?<=\w)[_]+|\.(?=[A-Za-z])', ' ', str(text or '')))
    # “(c) 2026 Kilima Power Ltd. All rights reserved.”
    text = re.sub(r'(?i)(?:©|\(c\)|\bcopyright\b)[\s©,]*(?:\(c\)\s*)?(?:(?:19|20)\d\d(?:\s*[-–]\s*(?:20)?\d\d)?[\s,]*)?|[\s.,]*\ball rights reserved\b.*', ' ', text)
    found = []
    for piece in re.split(r'\s+[-–—|/]\s+|\s*[:|–—]\s*|\s{3,}', text):
        piece = re.sub(r'\s+', ' ', KIND.sub(' ', piece)).strip(' -–—:,.()[]&/#*')
        words = piece.split()
        while len(words) > 1 and re.fullmatch(r'\d', words[-1]):
            words.pop()  # The second download of a file.
        while words and words[-1].lower() in NOBODY and not _COMPANY.fullmatch(words[-1]):
            words.pop()
        while words and words[0].lower() in ('for', 'of', 'and', 'the', 'to', 'with', 'by', 'from'):
            words.pop(0)
        if words and any(word.lower().strip('.,') not in NOBODY and re.search(r'[^\W\d_]{2}', word) for word in words):
            found.append(' '.join(words))
    return found


def _host(url):
    host = re.match(r'https?://([^/:?#]+)', str(url or ''))
    parts = [part for part in host[1].lower().split('.') if part] if host else []
    if not parts or re.fullmatch(r'[\d.]+', host[1]) or 'dummy' in parts or parts[-1] in ('localhost', 'local'):
        return ''
    parts = [part for part in parts[:-1] if part not in ('co', 'com', 'org', 'net', 'ac', 'go', 'gov', 'or', 'example')]
    return parts[-1] if parts and parts[-1] not in NOBODY and not KIND.fullmatch(parts[-1]) else ''


def _spelled(host, lines):
    """savingsfinancebank, the way the document writes it: Savings Finance Bank."""
    for line in lines:
        words = re.findall(r"[^\W_][\w'&-]*", line)
        for start in range(len(words)):
            for end in range(start + 1, min(start + 6, len(words)) + 1):
                if re.sub(r'\W', '', ''.join(words[start:end])).lower() == host and words[start][:1].isupper():
                    return ' '.join(words[start:end])
    return ' '.join(part[:1].upper() + part[1:] for part in host.split('-'))


def name_of(title, filename, lines=(), urls=(), running=()):
    """The partner, or '' when nothing says who it is. lines: the beginning of the document; running: what stands at the top and the bottom of its pages."""
    file = re.split(r'[\\/]', str(filename))[-1].rsplit('.', 1)[0]
    file = re.sub(r'[_\-]+|(?<!\d)\.|\.(?!\d)', ' ', re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', file) if ' ' not in file and '_' not in file and '-' not in file else file)
    lines = [str(line).strip() for line in lines if str(line).strip()]
    ranked = []
    for much, text in ((3, title), (2, file), *((2.2, line) for line in running if len(line) <= 90), *((1, line) for line in lines[:25] if len(line) <= 70 and not re.search(r'https?://|[{}<>=@|]', line))):
        for at, piece in enumerate(_said(text)[:3]):
            company = bool(_COMPANY.search(piece))
            if much in (1, 2.2) and not (company and re.match(r'[A-Z0-9]', piece) and len(piece.split()) in range(2, 7) and not re.search(r'[.?!]\s*$', str(text))):
                continue  # A line of the first page has to look like the name of a company.
            ranked.append((much + 2 * company - .1 * max(len(piece.split()) - 4, 0) - .5 * at, piece))
    if ranked:
        best = max(ranked, key=lambda one: one[0])[1]
        best = _LEGAL.sub('', best).strip(' ,')[:60]
        return best if best.count('(') == best.count(')') else re.sub(r'\s*\([^()]*$|[()]', '', best)
    host = next(filter(None, map(_host, urls)), '')
    return _spelled(host, lines[:200])[:60] if host else ''
