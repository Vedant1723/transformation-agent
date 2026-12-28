"""Contracts that explain their fields in sentences: "We need the member number (mem), and in t you put the time of the payment"."""
import re

from app.transformations.document_payloads import canonical

# Words before what a sentence is about: "we also need", "please send us".
_LEAD = re.compile(r"(?i)^(?:(?:and|or|then|also|please|we|you|it|they|i|the partner|must|should|need(?:s)?|expect(?:s)?|send(?:s)?|sending|give(?:s)?|provide(?:s)?|pass(?:es)?|put(?:s)?|return(?:s)?|answer(?:s)?|get(?:s)?|receive(?:s)?|"
                   r"contain(?:s)?|include(?:s)?|carr(?:y|ies)|with|us|to|write(?:s)?|add(?:s)?|set to \S+|of|consists of|message|request|answer|reply)\s+)+")
_ENDS = re.compile(r'(?<=[.;!?])\s+|(?<=:)\s+(?=[A-Z])')
_SAYS = r'(?:is|are|holds|carries|contains|means|stands for|gives(?: you| us)?|tells(?: you| us)?|says|shows|will be|must be|takes)'
_NO_SENSE = re.compile(r'(?i)^(?:it|this|that|them|these|those|mandatory|optional|required|empty|missing|wrong|not|sent|set|used|there|here|returned|the (?:request|response|body|message|url|path|header|same|following|answer|field|parameter)s?)\b(?:$| (?:below|above|as|when|if|by|in|to)\b.*)')


def _clean(text):
    text = _LEAD.sub('', re.sub(r'\s+', ' ', text).strip(' ,–-"\'“”`*')).strip()
    return '' if len(text) < 3 or not re.search(r'[^\W\d_]{3}', text) or _NO_SENSE.match(text) else text


def about(name, sentence):
    """(what a sentence says about a field, whether its form leaves no doubt), or None."""
    one = r'[`"\'“”*]{0,2}' + re.escape(name) + r'[`"\'“”*]{0,2}'
    found = re.search(rf'(?P<what>[^().,;:]{{3,90}})\(\s*{one}\s*(?:,\s*(?P<more>[^()]{{3,90}}))?\)(?P<which>,\s*(?:which|that) [^.;,()]{{3,80}})?', sentence)
    if found and (what := _clean(found['what'])):
        return ', '.join([what, *filter(None, (found['more'], (found['which'] or '').strip(' ,')))]), True
    found = re.search(rf'(?i:\b(?:in|into)) {one},? (?:(?:you|we|they|please|the partner) )?(?:must |should |can |always )?(?:put|send|give|write|place|expect|return|pass|find|receive|comes?|goes|stands|is|belongs)\s+(?P<what>[^.;]{{3,140}})', sentence)
    if found and (what := _clean(found['what'])):
        return what, True
    found = re.search(rf'(?<![\w.]){one} {_SAYS} (?P<what>[^\d\W][^.;:]{{2,140}})', sentence)
    if found and (what := _clean(found['what'])):
        return what, False
    found = re.search(rf'(?P<what>[^.,;:()]{{3,90}}?) (?:(?:goes|comes|stands|is|belongs) )?(?:in|into|as) {one}(?=[\s.,;:)]|$)', sentence)
    if found and (what := _clean(re.split(r'\band\b', found['what'])[-1])):
        return what, False
    return None


def fields(lines, names, plain):
    """Rows as a table of fields has them, for the names that sentences explain. plain: says of a name whether it needs no explanation."""
    text = ' '.join(line for line in (str(one).replace('\n', ' ').strip() for one in lines) if line and line[0] not in '{[<')
    rows, sentences = [], [one for one in _ENDS.split(text[:20000]) if 8 < len(one) < 700]
    for name in dict.fromkeys(names):
        if not re.fullmatch(r'[A-Za-z_][\w-]{0,40}', name):
            continue
        for sentence in sentences:
            if name not in sentence:
                continue
            found = about(name, sentence)
            if found and canonical(found[0]) != canonical(name) and (found[1] or not plain(name)):
                rows.append({'name': name, 'description': found[0][:300], 'evidence': sentence.strip()[:300]})
                break
    return rows
