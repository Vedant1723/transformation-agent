"""Who is using the UI: the AUUID they typed, sent as x-auuid. It is a name for the history, not proof of identity."""
import re

from fastapi import Header, HTTPException

AUUID = re.compile(r'[A-Z0-9][A-Z0-9._-]{2,31}')


def clean(value):
    """The AUUID in one spelling, or an empty string when it is not one."""
    value = (value or '').strip().upper()
    return value if AUUID.fullmatch(value) else ''


def required(x_auuid: str = Header(default='', description='AUUID of the person using the UI')):
    auuid = clean(x_auuid)
    if not auuid:
        raise HTTPException(401, 'The request had no valid AUUID. Sign in again. If this keeps happening, the ingress is not passing on the x-auuid header.')
    return auuid
