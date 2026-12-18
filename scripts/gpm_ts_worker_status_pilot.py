"""Run one verified GPM-to-TS worker-status pilot through production SSH."""
import base64
import hashlib
import json
import os
import re
import subprocess
import urllib.request


INSPECTION_REF = "64d11803161867ce9def9d63610ffb52e8023daf"
INSPECTION_BLOB = "4c4a7baa3834cc1608efba72442df3576cdea887"
REVIEWED_REF = "c71db9a6709e1ee947181459d6c7bd2dbaaa1eaf"
REVIEWED_SENDER_BLOB = "ca478efea6f693ffc15db18e4e5145ee7c96600b"
REVIEWED_SENDER_URL = (
    "https://raw.githubusercontent.com/tonimasite-dotcom/gpm_platform/"
    + REVIEWED_REF + "/app/worker_verification_delivery.py"
)
REMOTE = r'''
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import time
import types
from urllib import request

from app import app_orders_api as api, crew_storage

app_root = Path(bundle['approved_app_root'])
assert os.environ.get('SSH_CONNECTION', '').split()[2] == bundle['approved_backend']
assert Path.cwd() == app_root and app_root.resolve(strict=True) == app_root
assert subprocess.check_output(['git', 'remote', 'get-url', 'origin'], text=True).strip() == (
    'https://github.com/tonimasite-dotcom/gpm_platform.git'
)
assert subprocess.check_output(['systemctl', 'is-active', bundle['approved_service']], text=True).strip() == 'active'
assert api.is_production_environment() and api.is_postgres_enabled()
assert api.CRM_SYNC_INSTANCE == 'https://ts.workstaffcrm.ru'

module = types.ModuleType('gpm_ts_reviewed_worker_status_sender')
sys.modules[module.__name__] = module
exec(compile(bundle.pop('sender'), '<reviewed-status-sender>', 'exec'), module.__dict__)
session = bundle['session']
phase = bundle['phase']
assert re.fullmatch(r'[a-f0-9]{32}', session)
parent = Path('/run')
assert parent.resolve(strict=True) == parent
area = parent / ('gpm-ts-status-pilot-' + session)
assert area.parent == parent

def cleanup():
    if not area.exists():
        return
    assert area.resolve(strict=True) == area and area.name == 'gpm-ts-status-pilot-' + session
    shutil.rmtree(area)

def secure_area():
    assert area.resolve(strict=True) == area
    state = area.stat()
    assert state.st_uid == os.getuid() and stat.S_IMODE(state.st_mode) == 0o700

def emit(**values):
    print('GPM_WORKER_PILOT ' + json.dumps({'session': session, 'phase': phase, **values}, separators=(',', ':')))

def public_pem_certificate(data):
    assert re.fullmatch(rb'-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\r?\n?', data)
    subprocess.run(['/usr/bin/openssl', 'x509', '-inform', 'PEM', '-noout'], input=data,
                   capture_output=True, check=True, timeout=5)

def encrypt(payload, cert):
    result = subprocess.run(
        ['/usr/bin/openssl', 'cms', '-encrypt', '-binary', '-outform', 'DER', '-aes-256-gcm',
         '-recip', str(cert), '-keyopt', 'rsa_padding_mode:oaep', '-keyopt', 'rsa_oaep_md:sha256'],
        input=json.dumps(payload, separators=(',', ':')).encode(), capture_output=True, check=True, timeout=10,
    )
    return base64.b64encode(result.stdout).decode('ascii')

def open_payload(capsule, cert, key):
    result = subprocess.run(
        ['/usr/bin/openssl', 'cms', '-decrypt', '-binary', '-inform', 'DER', '-recip', str(cert), '-inkey', str(key)],
        input=base64.b64decode(capsule, validate=True), capture_output=True, check=True, timeout=10,
    )
    return json.loads(result.stdout)

def read_candidates(worker_id=None):
    with api.db_connection() as connection:
        connection.set_session(readonly=True, isolation_level='REPEATABLE READ', autocommit=False)
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL statement_timeout = '12s'")
            cursor.execute('SHOW transaction_read_only')
            assert cursor.fetchone()[0] == 'on'
        candidates, skipped = module.read_snapshots(connection, worker_id)
        if worker_id is not None:
            return candidates, {}, dict(skipped)
        registry = crew_storage.one(
            connection, f'SELECT count(*) AS count FROM {crew_storage.LINKS} WHERE source_instance=?',
            (api.CRM_SYNC_INSTANCE,),
        )
        previous = crew_storage.one(connection, f"""
            SELECT count(*) AS count
            FROM {api.TABLE_NAME}
            WHERE data->>'source_instance'=?
              AND NULLIF(data->>'crew_crm_leader_id', '') IS NOT NULL
              AND NULLIF(data->>'crew_leader_account_id', '') IS NOT NULL
            """, (api.CRM_SYNC_INSTANCE,))
        return candidates, {'registry_links': registry['count'], 'confirmed_order_receipts': previous['count']}, dict(skipped)

if phase == 'discard':
    cleanup()
    emit(outcome='discarded')
elif phase == 'prepare':
    ts_cert = base64.b64decode(bundle['capsule'], validate=True)
    public_pem_certificate(ts_cert)
    candidates, counts, skipped = read_candidates()
    if not candidates:
        emit(outcome='no_eligible_pairs', skipped=skipped, **counts)
    else:
        area.mkdir(mode=0o700)
        try:
            secure_area()
            ts_cert_path = area / 'ts-cert.pem'
            ts_cert_path.write_bytes(ts_cert)
            source_cert = area / 'gpm-cert.pem'
            source_key = area / 'gpm-key.pem'
            subprocess.run(
                ['/usr/bin/openssl','req','-x509','-newkey','rsa:3072','-nodes','-sha256','-days','1',
                 '-subj','/CN=GPM single worker status pilot','-keyout',str(source_key),'-out',str(source_cert)],
                capture_output=True, check=True, timeout=20,
            )
            source_key.chmod(0o600)
            candidates.sort(key=lambda c: (c.identity_status == 'not_submitted' or c.npd_status == 'not_submitted',
                                           c.identity_status == 'not_submitted', c.worker_id))
            matching_key = secrets.token_hex(32)
            pairs = []
            for item in candidates[:24]:
                challenge = '\n'.join(('gpm-ts-worker-pilot-match-v1', item.profile_id, str(item.worker_id), item.phone))
                proof = hmac.new(matching_key.encode('ascii'), challenge.encode('ascii'), hashlib.sha256).hexdigest()
                pairs.append({'profile_id': item.profile_id, 'worker_id': item.worker_id, 'phone_proof': proof})
            state = {'created': time.time(), 'pairs': {str(p['worker_id']): p['profile_id'] for p in pairs}}
            (area / 'selection.json').write_text(json.dumps(state), encoding='utf-8')
            capsule = encrypt({'session': session, 'matching_key': matching_key, 'pairs': pairs}, ts_cert_path)
            emit(outcome='prepared', eligible=len(candidates), offered=len(pairs), skipped=skipped, **counts,
                 gpm_certificate=base64.b64encode(source_cert.read_bytes()).decode('ascii'), capsule=capsule)
        except BaseException:
            cleanup()
            raise
elif phase == 'send':
    secure_area()
    state = json.loads((area / 'selection.json').read_text(encoding='utf-8'))
    assert 0 <= time.time() - state['created'] <= 2400
    choice = open_payload(bundle['capsule'], area/'gpm-cert.pem', area/'gpm-key.pem')
    assert set(choice) == {'session', 'worker_id', 'profile_id', 'token'}
    assert choice['session'] == session and type(choice['worker_id']) is int
    assert state['pairs'].get(str(choice['worker_id'])) == choice['profile_id']
    assert re.fullmatch(r'[a-f0-9]{64}', choice['token'])
    candidates, _, _ = read_candidates(choice['worker_id'])
    assert len(candidates) == 1 and candidates[0].profile_id == choice['profile_id']
    candidate = candidates[0]
    opener = request.build_opener(request.ProxyHandler({}), module.NoRedirect())
    result = module.send_snapshot(candidate, choice['token'], opener.open)
    receipt = {'session': session, 'worker_id': candidate.worker_id, 'profile_id': candidate.profile_id,
               'revision': candidate.revision, 'identity_status': candidate.identity_status,
               'npd_status': candidate.npd_status, 'result': result}
    capsule = encrypt(receipt, area/'ts-cert.pem')
    cleanup()
    emit(outcome='acknowledged', capsule=capsule)
else:
    raise RuntimeError('invalid phase')
'''


def pinned_file(url, expected_blob):
    with urllib.request.urlopen(url, timeout=10) as response:
        source = response.read(40000)
    blob = hashlib.sha1(f"blob {len(source)}\0".encode() + source).hexdigest()
    if blob != expected_blob:
        raise SystemExit("Reviewed repository file verification failed")
    return source.decode()


def existing_inspection_route(workflow):
    host = re.search(r"'root@([0-9.]+)','bash -se'", workflow)
    root = re.search(r"root = Path\('(/[A-Za-z0-9._/-]+)'\)", workflow)
    config = re.search(r"\\n\. (/[A-Za-z0-9._/-]+)\\nset \+a", workflow)
    if host is None or root is None or config is None:
        raise SystemExit("The approved inspection route has an unexpected format")
    return host[1], root[1], config[1]


def main():
    phase = os.environ["PILOT_PHASE"]
    session = os.environ["PILOT_SESSION"]
    capsule = os.environ.get("PILOT_CAPSULE", "")
    if phase not in {"prepare", "send", "discard"} or session != "c5d11dfa0115637d4f2f01f81f2fff3b":
        raise SystemExit("Invalid pilot dispatch parameters")
    if phase != "discard" and (len(capsule) > 16000 or re.fullmatch(r"[A-Za-z0-9+/=]+", capsule) is None):
        raise SystemExit("Encrypted pilot input or public certificate is required")
    if phase == "discard" and capsule:
        raise SystemExit("The cleanup phase takes no payload")
    inspector_url = (
        "https://raw.githubusercontent.com/tonimasite-dotcom/gpm_platform/"
        + INSPECTION_REF + "/.github/workflows/inspect-gpm-order-readonly.yml"
    )
    inspector = pinned_file(inspector_url, INSPECTION_BLOB)
    host, root, env_file = existing_inspection_route(inspector)
    sender = pinned_file(REVIEWED_SENDER_URL, REVIEWED_SENDER_BLOB)
    bundle = json.dumps({"phase": phase, "session": session, "capsule": capsule, "sender": sender,
                         "approved_backend": host, "approved_app_root": root, "approved_service": "gpm-app-api.service"})
    program = "import json\nbundle=json.loads(" + repr(bundle) + ")\n" + REMOTE
    compile(program, "<one-worker-status-pilot>", "exec")
    shell = (
        "set -euo pipefail\n"
        f"cd {root}\n"
        f"test ! -L {root}\n"
        f"set -a\n. {env_file}\nset +a\n"
        "export PYTHONDONTWRITEBYTECODE=1\n"
        ".venv/bin/python - <<'GPM_ONE_WORKER_PILOT'\n"
        + program + "\nGPM_ONE_WORKER_PILOT\n"
    )
    result = subprocess.run(
        ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "IdentitiesOnly=yes",
         "-o", "ConnectTimeout=15", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
         f"root@{host}", "bash -se"],
        input=shell, text=True, capture_output=True, timeout=150,
    )
    if result.returncode:
        types = [name for name in (
            "AssertionError", "FileNotFoundError", "UndefinedTable", "UndefinedColumn",
            "ReadOnlySqlTransaction", "QueryCanceled", "DeliveryError", "CalledProcessError", "Permission denied",
        ) if name in result.stderr]
        print(json.dumps({"phase": phase, "outcome": "failed", "error_types": types}))
        raise SystemExit("GPM pilot failed; private output withheld")
    summaries = [line for line in result.stdout.splitlines() if line.startswith("GPM_WORKER_PILOT ")]
    if len(summaries) != 1:
        raise SystemExit("GPM pilot did not return a single authenticated result")
    value = json.loads(summaries[0].removeprefix("GPM_WORKER_PILOT "))
    if value.get("session") != session or value.get("phase") != phase:
        raise SystemExit("Unrelated GPM pilot result")
    print(summaries[0])


if __name__ == "__main__":
    main()
