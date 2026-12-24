"""The HTTP status of the partner's answer, as a field that a response template can ask for.

The answer itself does not have it, so it comes with the additional properties of the call. Which property that is, the configuration says.
A template asks whether it is there first, so without it the other conditions decide.
"""
import os
import re


def key():
    """The name of the additional property, such as httpStatusCode."""
    name = os.getenv('HTTP_STATUS_PROPERTY', '').strip()
    return name if re.fullmatch(r'[A-Za-z_]\w{0,60}', name) else 'httpStatusCode'


def name():
    """What the field is called beside the fields of the answer."""
    return 'addProps.' + key()


def expression():
    return 'additionalProperties.' + key()


def used(template):
    return re.search(rf'\badditionalProperties\??\.{key()}\b', template or '') is not None


def bag(properties, template):
    """The additional properties for a run: 200 when nobody says anything else."""
    return {key(): 200, **(properties or {})} if used(template) else dict(properties or {})
