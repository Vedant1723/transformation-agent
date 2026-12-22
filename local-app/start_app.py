"""Start the whole app on this computer: renderer, backend and UI. Ctrl+C stops everything."""
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
BACKEND = ROOT / 'backend'
UI = next((place / name for place in (ROOT, ROOT.parent) for name in ('biller-ai-ui', 'transformation-agent-ui') if (place / name).is_dir()), None)
LOGS = ROOT / 'runtime-private' / 'logs'
WINDOWS = os.name == 'nt'
running = []


class Stop(Exception):
    pass


def say(text):
    print(text, flush=True)


def fetch(url, timeout=3):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        return error.code, ''
    except (OSError, ValueError):
        return 0, ''


def busy(port):
    for host in ('127.0.0.1', '::1'):
        try:
            with socket.create_connection((host, port), timeout=.5):
                return True
        except OSError:
            continue
    return False


def start(name, command, folder, env=None):
    log = (LOGS / f'{name}.log').open('w', encoding='utf-8', errors='replace')
    options = {'creationflags': subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {'start_new_session': True}
    process = subprocess.Popen(command, cwd=folder, env={**os.environ, 'PYTHONUTF8': '1', **(env or {})},
                               stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, **options)
    running.append((name, process))
    return process


def wait(name, process, ready, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            break
        if ready():
            return
        time.sleep(1)
    log = LOGS / f'{name}.log'
    tail = '\n'.join(log.read_text(encoding='utf-8', errors='replace').splitlines()[-15:])
    raise Stop(f'The {name} did not start.\n\n{tail}\n\nFull log: {log}')


def stop_all():
    for _, process in reversed(running):
        if process.poll() is not None:
            continue
        if WINDOWS:
            subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True)
        else:
            os.killpg(process.pid, signal.SIGTERM)


def find_java():
    name = 'java.exe' if WINDOWS else 'java'
    places = [Path(os.environ['JAVA_HOME']) / 'bin' / name] if os.environ.get('JAVA_HOME') else []
    if shutil.which('java'):
        places.append(Path(shutil.which('java')))
    if WINDOWS:
        for base in (r'C:\Program Files\Java', r'C:\Program Files\Eclipse Adoptium', r'C:\Program Files\Microsoft', r'C:\Program Files\Amazon Corretto',
                     r'C:\Program Files\Zulu', str(Path.home() / '.jdks')):
            places += sorted(Path(base).glob('*/bin/java.exe'), reverse=True) if Path(base).is_dir() else []
    for place in places:
        try:
            if subprocess.run([str(place), '-version'], capture_output=True, timeout=20).returncode == 0:
                return str(place)
        except (OSError, subprocess.SubprocessError):
            continue
    return None


# The local renderer answers on these; your own server uses the paths in your settings.
LOCAL_PATHS = {'JAVA_RUNTIME_REQUEST_PATH': '/sculpt/template/validate/v3', 'JAVA_RUNTIME_RESPONSE_PATH': '/sculpt/template/validate/v2'}


def renderer():
    """Your own JAVA_RUNTIME_URL wins; otherwise run the local FreeMarker renderer."""
    if os.environ.get('JAVA_RUNTIME_URL'):
        say('  Renderer: ' + os.environ['JAVA_RUNTIME_URL'] + ' (from JAVA_RUNTIME_URL)')
        return {'JAVA_RUNTIME_PROTOCOL': os.environ.get('JAVA_RUNTIME_PROTOCOL', 'sculpt')}
    port = next((p for p in range(8090, 8100) if 'local-renderer' in fetch(f'http://127.0.0.1:{p}/health', 1)[1] or not busy(p)), None)
    java = find_java()
    if java is None or port is None:
        say('  Renderer: not started, because Java was not found. Mapping works; testing and approving will not.')
        say('            Install Java 8 or newer, or set JAVA_RUNTIME_URL to your Sculpt server.')
        return {'JAVA_RUNTIME_PROTOCOL': 'sculpt', 'JAVA_RUNTIME_URL': 'http://127.0.0.1:8090', **LOCAL_PATHS}
    url = f'http://127.0.0.1:{port}'
    if not busy(port):
        process = start('renderer', [java, '-cp', str(HERE / 'renderer' / 'lib' / '*'), 'LocalRenderer', str(port)], HERE)
        wait('renderer', process, lambda: fetch(url + '/health', 1)[0] == 200, 40)
    say(f'  Renderer: local FreeMarker on port {port} (not your Sculpt)')
    return {'JAVA_RUNTIME_PROTOCOL': 'sculpt', 'JAVA_RUNTIME_URL': url, 'JAVA_RUNTIME_BEARER_TOKEN': '', **LOCAL_PATHS}


def settings():
    """Use your own addresses from runtime-private/settings.env, which Git ignores. Settings already in the window win."""
    file = ROOT / 'runtime-private' / 'settings.env'
    if not file.exists():
        return
    for line in file.read_text(encoding='utf-8-sig').splitlines():
        name, separator, value = line.strip().partition('=')
        if separator and not name.startswith('#') and value.strip():
            os.environ.setdefault(name.strip(), value.strip().strip('"'))
    say('  Settings: runtime-private/settings.env')


def organisation(env):
    """Your own addresses win; otherwise the biller, route and pass-through APIs are simulated with invented data."""
    if os.environ.get('ESB_BASE_URL') or os.environ.get('JAVA_RUNTIME_URL'):
        say('  Organisation APIs: from your ESB_BASE_URL or JAVA_RUNTIME_URL setting')
        return env
    port = next((p for p in range(8100, 8110) if not busy(p)), None)
    if port is None:
        say('  Organisation APIs: not started, because ports 8100 to 8109 are in use.')
        return env
    from org_simulator import PATHS
    process = start('organisation', [sys.executable, str(HERE / 'org_simulator.py'), str(port)], HERE)
    wait('organisation', process, lambda: fetch(f'http://127.0.0.1:{port}/health', 1)[0] == 200, 20)
    say(f'  Organisation APIs: simulated on port {port} with invented data (not your systems)')
    return {**env, 'ESB_BASE_URL': f'http://127.0.0.1:{port}/{{opco}}', 'ESB_BEARER_TOKEN': 'demo', 'ESB_SERVICE_ID': 'demo_web', 'ESB_CHANNEL_NAME': 'demo',
            'ESB_ROUTE_PREFIX': '/partners', **{'ESB_PATH_' + name: path for name, path in PATHS.items()}}


def packages():
    if not all(find_spec(name) for name in ('fastapi', 'uvicorn', 'alembic', 'lxml', 'pdfplumber', 'yaml')):
        say('  Installing Python packages. This happens once.')
        result = subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', str(BACKEND / 'requirements-runtime.lock.txt')])
        if result.returncode:
            raise Stop('The Python packages could not be installed. Check your internet connection or company proxy, then try again.')


def backend(env):
    config = ROOT / 'runtime-private' / 'local-config.json'
    port = json.loads(config.read_text(encoding='utf-8'))['port'] if config.exists() else 8020
    base = f'http://127.0.0.1:{port}/transformation-agent'
    if busy(port):
        raise Stop(f'Port {port} is already in use, probably by an earlier copy of the backend. Close that window, then try again.')
    process = start('backend', [sys.executable, '-m', 'scripts.run_local'], BACKEND, {'LOG_LEVEL': os.environ.get('LOG_LEVEL', 'INFO'), **env})
    wait('backend', process, lambda: fetch(base + '/ready', 5)[0] == 200, 120)
    say(f'  Backend:  {base}/api/v2/docs')
    return f'http://127.0.0.1:{port}'


def runs_on(version, needed):
    """Is v22.13.1 good for a range such as ^22.12.0 || >=24.0.0? The UI says in its package.json what it needs."""
    have = tuple(int(n) for n in re.findall(r'\d+', version)[:3])
    for sign, least in re.findall(r'(\^|>=)\s*([\d.]+)', needed):
        least = tuple(int(n) for n in least.split('.'))
        if have >= least and (sign == '>=' or have[0] == least[0]):
            return True
    return False


def ui(address):
    if UI is None:
        raise Stop('The biller-ai-ui folder was not found beside or inside this project.')
    node, npm = shutil.which('node'), shutil.which('npm')
    if not node or not npm:
        raise Stop('Node.js was not found. Install Node 22.12 or later from https://nodejs.org, open a new window, and try again.')
    version = subprocess.run([node, '--version'], capture_output=True, text=True).stdout.strip()
    needed = json.loads((UI / 'package.json').read_text(encoding='utf-8')).get('engines', {}).get('node', '')
    if needed and not runs_on(version, needed):
        raise Stop(f'This version of the UI needs Node {needed}, and this computer has {version}. For Node 22.12 or later, use the branch of the UI whose name ends with node-22-13.')
    installed = UI / 'node_modules' / '.package-lock.json'
    if not installed.exists() or installed.stat().st_mtime < (UI / 'package-lock.json').stat().st_mtime:
        say('  Installing UI packages. This happens once and can take a few minutes.')
        if subprocess.run([npm, 'ci', '--no-audit', '--no-fund', '--loglevel=error'], cwd=UI, stdin=subprocess.DEVNULL).returncode:
            raise Stop('The UI packages could not be installed. Check your internet connection or company proxy, then try again.')
        installed.touch()
    port = next((p for p in range(4200, 4210) if not busy(p)), None)
    if port is None:
        raise Stop('Ports 4200 to 4209 are all in use. Close other Angular apps and try again.')
    address_ui = f'http://localhost:{port}'
    process = start('ui', [npm, 'start', '--', '--port', str(port)], UI, {
        'TA_BACKEND': address, 'TA_LOCAL_CONFIG': str(ROOT / 'runtime-private' / 'local-config.json'), 'NG_CLI_ANALYTICS': 'false'})
    wait('ui', process, lambda: fetch(address_ui + '/transformation-agent/ready', 5)[0] == 200, 180)
    say(f'  UI:       {address_ui}')
    return address_ui


def main():
    LOGS.mkdir(parents=True, exist_ok=True)
    for name in ('SIGINT', 'SIGTERM', 'SIGBREAK'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.default_int_handler)
    say('Starting Biller AI\n')
    try:
        settings()
        packages()
        address = ui(backend(organisation(renderer())))
        say('\nReady. Keep this window open while you test. Press Ctrl+C to stop everything.')
        if '--no-browser' not in sys.argv:
            webbrowser.open(address)
        while True:
            for name, process in running:
                if process.poll() is not None:
                    raise Stop(f'The {name} stopped unexpectedly. Log: {LOGS / (name + ".log")}')
            time.sleep(2)
    except Stop as problem:
        say('\n' + str(problem))
        return 1
    except KeyboardInterrupt:
        say('\nStopping.')
        return 0
    finally:
        stop_all()


if __name__ == '__main__':
    sys.exit(main())
