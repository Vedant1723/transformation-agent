"""Tests default to an isolated database, never office credentials."""
import os

os.environ['APP_ENV'] = 'development'
os.environ['AUTH_MODE'] = 'gateway'
os.environ['DATABASE_URL'] = 'sqlite://'
os.environ.setdefault('JAVA_RUNTIME_REQUEST_PATH', '/sculpt/template/validate/v3')
os.environ.setdefault('JAVA_RUNTIME_RESPONSE_PATH', '/sculpt/template/validate/v2')

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def answers_with_plain_names(request, monkeypatch):
    """PLAIN_ANSWERS = True in a module: the standard APIs answer with status, code and message, as one that somebody saved can. How a partner's answer is understood is tested
    with these names. test_answer_form.py has what the organisation's own form makes of it."""
    if not getattr(request.module, 'PLAIN_ANSWERS', False):
        return
    from app.services import presets
    common = {'status': 'SUCCESS', 'code': '200', 'message': 'Success'}
    for key, more in {'LookupDetails': {'customer': {'name': 'Demo Customer', 'accountNumber': '1234567890'}, 'amountDue': 100.5}, 'ProcessTxn': {'partnerReference': 'REF0001', 'token': ''},
                      'TxnStatus': {'transactionStatus': 'COMPLETED', 'partnerReference': 'REF0001'}}.items():
        monkeypatch.setitem(presets.FORMATS, key, (presets.FORMATS[key][0], {**common, **more}))
