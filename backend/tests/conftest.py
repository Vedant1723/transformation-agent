"""Tests default to an isolated database, never office credentials."""
import os

os.environ['APP_ENV'] = 'development'
os.environ['AUTH_MODE'] = 'gateway'
os.environ['DATABASE_URL'] = 'sqlite://'
os.environ.setdefault('JAVA_RUNTIME_REQUEST_PATH', '/sculpt/template/validate/v3')
os.environ.setdefault('JAVA_RUNTIME_RESPONSE_PATH', '/sculpt/template/validate/v2')
