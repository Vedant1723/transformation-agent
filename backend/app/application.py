"""Application composition; no transformation business logic belongs here."""
import logging
import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.deployment import validate_environment
from app.core.runtime_settings import RuntimeSettings


def create_application() -> FastAPI:
    from app.core.observability import configure_logging, RequestLoggingMiddleware
    from app.core.activity import payload_mode, step
    configure_logging()
    payload_mode()
    # A standalone deployment never issues or accepts local login tokens.
    os.environ.setdefault('AUTH_MODE', 'gateway')
    validate_environment()
    runtime = RuntimeSettings.from_environment()
    step('app.started', f"Starting: {os.environ['AUTH_MODE']} sign-in, templates rendered by {runtime.protocol} at {runtime.base_url}, "
         f"{'token set' if runtime.bearer_token else 'no token set'}, payload logging {payload_mode()}")
    if not runtime.tls_verify:
        step('app.tls_verify_off', 'The certificate of the Java service is NOT checked, so its token and payloads could be intercepted. '
             'Set JAVA_RUNTIME_TLS_VERIFY=true and SSL_CERT_FILE before production.', logging.WARNING)
    if payload_mode() == 'full':
        step('app.payload_logging', 'Payloads are logged with real customer values. Use LOG_PAYLOADS=masked in production.', logging.WARNING)
    # Validate configuration before importing database-dependent controllers.
    from app.api.contract_v2 import create_contract_app
    from app.api.transformation_handoff import router
    from app.api.workbench import router as workbench_router
    from app.biller_ai import config as biller_ai
    from app.biller_ai.api import router as biller_ai_router
    biller_ai.validate()

    application = FastAPI(title='Transformation Agent', version='2.0.0')
    origins = [value.strip() for value in os.getenv('CORS_ORIGINS', '').split(',') if value.strip()]
    if origins:
        application.add_middleware(CORSMiddleware, allow_origins=origins,
                                   allow_credentials=True, allow_methods=['GET', 'POST'],
                                   allow_headers=['Content-Type', 'X-Authenticated-User', 'X-Gateway-Key', 'x-channel-name', 'x-service-id', 'x-auuid'])
    integration_api = create_contract_app([router, biller_ai_router, workbench_router])
    application.state.integration_api = integration_api
    application.mount('/api/v2', integration_api)

    @application.get('/health', tags=['Health'])
    def health():
        return {'st': True, 'msg': 'success', 'msgId': 'SUCCESS',
                'data': {'status': 'UP', 'service': 'transformation-agent'}}

    @application.get('/ready', tags=['Health'])
    def ready():
        from fastapi.responses import JSONResponse
        from app.services.readiness import readiness
        result = readiness()
        return JSONResponse(result, status_code=200 if result['st'] else 503)

    # Every endpoint without a value in its path is named in the log; anything else stays "an unknown path".
    application.add_middleware(RequestLoggingMiddleware, routes={'/api/v2' + route.path for route in integration_api.routes if '{' not in route.path})
    return application
