"""What a contract says about whether a call may be left out: “This call is optional” or “It must be called before the payment”. Only sentences about the call count, not those about its fields."""
import re

ABOUT = re.compile(r'(?i)\b(?:calls?|called|api|step|look-?up|enquiry|inquiry|validation|verification|operation|endpoint|service|appel|étape)\b')
OF_A_FIELD = re.compile(r'\b(?i:fields?|parameters?|headers?|values?|attributes?|elements?|tags?|champs?)\b|\b[a-z]+[A-Z]\w*\b(?!\s+(?:API|api|call|operation))|[{}"_=]')
MUST = re.compile(r'(?i)\b(?:is|are)\s+(?:mandatory|compulsory|required)\b|\b(?:must|has to|have to|needs? to|shall)\b[^.]{0,40}\b(?:before|prior to|first)\b|\bobligatoire\b|\bobrigat[óo]ri[oa]\b')
MAY = re.compile(r'(?i)\b(?:is|are)\s+(?:not (?:mandatory|required|compulsory)|optional)\b|^\W*optional\W|\b(?:can|may) be (?:skipped|left out|omitted)\b|\bfacultati(?:f|ve|vo|va)\b')


def said(texts):
    """{'value': 'OPTIONAL' or 'MANDATORY', 'quote': the sentence}, or None when the texts say neither, or both."""
    found = {}
    for text in texts:
        for sentence in re.split(r'(?<=[.!?;])\s+|\n', str(text or '')):
            if len(sentence) > 400 or not ABOUT.search(sentence) or OF_A_FIELD.search(sentence):
                continue
            value = 'OPTIONAL' if MAY.search(sentence) else 'MANDATORY' if MUST.search(sentence) else ''
            if value:
                found.setdefault(value, sentence.strip()[:200])
    return next(({'value': value, 'quote': quote} for value, quote in found.items()), None) if len(found) == 1 else None
