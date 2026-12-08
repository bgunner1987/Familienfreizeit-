"""Exercise the real fetch entry point with only the shipped runtime on sys.path."""

import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import types
from unittest.mock import Mock, patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
START = ROOT / "deploy/START_PI_040_QUELLENFIX1.txt"
SOCIAL = ROOT / "backend/ff_select/social.py"


def run_isolated(runtime, program):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", "import sys;sys.path.insert(0,sys.argv[1]);" + program, str(runtime)],
        capture_output=True,
        text=True,
        timeout=25,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return json.loads(result.stdout.strip())


OFFLINE_IMPORT = """
import asyncio,json
from pathlib import Path
from ff_core.security import PublicFetcher
from ff_probe.config import Settings
async def main():
    try:
        await PublicFetcher(Settings(Path('/tmp/ff-q1-unused'))).fetch('https://www.facebook.com/events/example')
    except Exception as exc:
        print(json.dumps({'class':type(exc).__name__,'code':getattr(exc,'code',None)}))
asyncio.run(main())
"""


def test_missing_runtime_module_reproduces_failure_before_dns(tmp_path):
    runtime = tmp_path / "backend"
    shutil.copytree(ROOT / "backend", runtime, ignore=shutil.ignore_patterns("__pycache__"))
    (runtime / "ff_select/social.py").unlink()
    assert run_isolated(runtime, OFFLINE_IMPORT)["class"] == "ModuleNotFoundError"


def test_shipped_runtime_preserves_social_boundary_without_network():
    assert run_isolated(ROOT / "backend", OFFLINE_IMPORT) == {"class": "SourceError", "code": "social_hint_only"}
    reference = ROOT / "tests/native034/ff_select/social.py"
    if reference.is_file():  # reference copy is not part of the GitHub repository
        assert SOCIAL.read_bytes() == reference.read_bytes()


def test_all_local_absolute_imports_exist_in_runtime_even_inside_functions():
    missing = []
    for source in (ROOT / "backend").rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text())):
            modules = (
                [node.module]
                if isinstance(node, ast.ImportFrom) and node.level == 0
                else [alias.name for alias in node.names]
                if isinstance(node, ast.Import)
                else []
            )
            for module in modules:
                if module and module.split(".")[0] in {"ff_app", "ff_core", "ff_probe", "ff_select"}:
                    path = ROOT / "backend" / module.replace(".", "/")
                    if not path.with_suffix(".py").is_file() and not (path / "__init__.py").is_file():
                        missing.append((str(source.relative_to(ROOT)), module))
    assert not missing


def test_real_public_fetcher_probe_engine_sqlite_and_source_api(tmp_path):
    # A real TCP server is private to this test. Only the DNS/SSRF boundary for
    # this one exact local fixture origin is replaced; production guards remain unchanged.
    result = run_isolated(
        ROOT / "backend",
        """
import asyncio,json,tempfile
from datetime import datetime,UTC,timedelta
from pathlib import Path
from aiohttp import web,ClientSession
from aiohttp.test_utils import TestServer
from unittest.mock import patch,AsyncMock
from ff_app.api import create_app,KEY
from ff_app.engine import Engine
from ff_core.security import PublicFetcher
from ff_probe.config import Settings,TZ

async def main():
    now=datetime.now(TZ)
    saturday=now.date()+timedelta(days=(5-now.weekday())%7 or 7)
    event={'@context':'https://schema.org','@type':'Event','name':'SYNTHETISCHER Familien-Testmarkt',
           'startDate':str(saturday)+'T10:00:00+01:00','endDate':str(saturday)+'T12:00:00+01:00',
           'url':'https://example.org/synthetic-q1',
           'location':{'@type':'Place','name':'SYNTHETISCHER Testort','address':'SYNTHETISCH, 21354 Bleckede'}}
    body=('<html><head><script type="application/ld+json">'+json.dumps(event)+'</script></head><body>SYNTHETISCH</body></html>').encode()
    hits=[]
    async def serve(request):
        hits.append(request.path)
        if request.path=='/robots.txt':
            return web.Response(text='User-agent: *\\nAllow: /\\n',content_type='text/plain')
        response=web.StreamResponse(headers={'Content-Type':'text/html; charset=utf-8'})
        await response.prepare(request)
        for pos in range(0,len(body),23):
            await response.write(body[pos:pos+23]);await asyncio.sleep(0.001)
        await response.write_eof()
        return response
    public=web.Application();public.router.add_get('/{path:.*}',serve)
    async with TestServer(public) as fixture:
        base=str(fixture.make_url('')).rstrip('/')
        async def local_fixture_only(url,**kwargs):
            assert url.startswith(base+'/'), 'Unexpected outside request in fixture test'
            return ['127.0.0.1']
        with tempfile.TemporaryDirectory(prefix='ff-q1-synthetic-') as folder:
            directory=Path(folder)/'data'
            app=create_app(directory,'synthetic-test-secret-1234567890',routing_dir=Path(folder)/'routing',demo=True,scheduler=False)
            engine=app[KEY]['engine'];state=app[KEY]['state']
            source={'title':'SYNTHETISCHE TCP-Quelle','url':base+'/events','max_depth':0}
            state.db.execute('DELETE FROM app_sources')
            state.db.execute('INSERT INTO app_sources(id,data) VALUES(?,?)',('q1',json.dumps(source)))
            state.db.commit()
            async with TestServer(app) as backend:
                with patch('ff_core.security.validate_url',new=local_fixture_only),patch('ff_app.engine.enrich',new=AsyncMock()):
                    await engine.collect()
                row=dict(state.db.execute("SELECT * FROM app_sources WHERE id='q1'").fetchone())
                saved=json.loads(state.db.execute("SELECT data FROM app_source_events WHERE source_id='q1'").fetchone()[0])
                async with ClientSession() as client:
                    async with client.get(backend.make_url('/api/v1/sources'),headers={'Authorization':'Bearer synthetic-test-secret-1234567890'}) as response:
                        status=response.status;payload=await response.json()
                answer={'status':row['status'],'events':len(saved),'last_success':bool(row['last_success']),
                        'http_status':status,'api_status':payload['sources'][0]['status'],'hits':hits}
            # Reopen the actual SQLite file after shutting down the service.
            from ff_app.state import State
            reopened=State(directory,demo=True)
            answer['persistent_events']=len(json.loads(reopened.db.execute("SELECT data FROM app_source_events WHERE source_id='q1'").fetchone()[0]))
            reopened.store.close()
            print(json.dumps(answer))
asyncio.run(main())
""",
    )
    assert result == {
        "status": "supported",
        "events": 1,
        "last_success": True,
        "http_status": 200,
        "api_status": "supported",
        "hits": ["/robots.txt", "/events"],
        "persistent_events": 1,
    }


def launch_code():
    text = START.read_text()
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("python3 -B - <<"))
    return "\n".join(lines[start + 1 : -1]) + "\n"


@pytest.fixture
def installation(tmp_path):
    root = tmp_path / "familienfreizeit-bedienpaket-v0.4.0"
    for name in [
        "VERSION",
        "backend/ff_core/security.py",
        "deploy/manage.py",
        "deploy/install_pi.py",
        "deploy/compose.yaml",
    ]:
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    (root / "backend/ff_select").mkdir(parents=True)
    source = tmp_path / "familienfreizeit-auswahltest-v0.3.0/ff_select/social.py"
    source.parent.mkdir(parents=True)
    shutil.copyfile(SOCIAL, source)
    foreign = tmp_path / "familienfreizeit-routing/READY.json"
    foreign.parent.mkdir(parents=True)
    foreign.write_text("SYNTHETISCH: bestehender Router unverändert")
    return root, source, foreign


def apply_launcher(home):
    managed = types.ModuleType("synthetic_manage")
    managed.verify = Mock()
    managed.update = Mock(return_value=home / "SYNTHETISCHE-SICHERUNG")
    managed.compose = Mock()
    loader = types.SimpleNamespace(exec_module=lambda module: None)
    spec = types.SimpleNamespace(loader=loader)
    with (
        patch.object(Path, "home", return_value=home),
        patch("os.geteuid", return_value=1000),
        patch("importlib.util.spec_from_file_location", return_value=spec),
        patch("importlib.util.module_from_spec", return_value=managed),
        patch.object(sys, "path", list(sys.path)),
    ):
        exec(compile(launch_code(), "actual-q1-launcher", "exec"), {"__name__": "__main__"})
    return managed


def test_actual_launcher_checked_copy_idempotence_and_own_service_only(installation):
    root, source, foreign = installation
    protected = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    protected[source] = source.read_bytes()
    protected[foreign] = foreign.read_bytes()
    ast.parse(launch_code(), feature_version=(3, 11))
    managed = apply_launcher(root.parent)
    target = root / "backend/ff_select/social.py"
    assert (
        hashlib.sha256(target.read_bytes()).hexdigest()
        == "586dbadfa3a485f8857b7ddc17924b78c72513231cef0c33cbd30e67a4995468"
    )
    assert target.stat().st_mode & 0o777 == 0o644
    managed.verify.assert_called_once_with()
    managed.update.assert_called_once_with()
    assert managed.compose.call_args.args[0][:3] == ["exec", "-T", "backend"]
    before = target.stat().st_mtime_ns
    apply_launcher(root.parent)
    assert target.stat().st_mtime_ns == before
    assert all(path.read_bytes() == body for path, body in protected.items())


@pytest.mark.parametrize(
    "bad", ["source_changed", "runtime_changed", "source_symlink", "target_symlink", "wrong_machine"]
)
def test_launcher_refuses_unexpected_input_without_overwrite(installation, bad):
    root, source, foreign = installation
    target = root / "backend/ff_select/social.py"
    if bad == "source_changed":
        source.write_text("# SYNTHETISCH verändert")
    elif bad == "runtime_changed":
        (root / "backend/ff_core/security.py").write_text("# SYNTHETISCH anderer Stand")
    elif bad == "source_symlink":
        source.unlink()
        source.symlink_to(SOCIAL)
    elif bad == "target_symlink":
        target.symlink_to(foreign)
    else:
        (root / "VERSION").unlink()
    before = foreign.read_bytes()
    with pytest.raises(SystemExit):
        apply_launcher(root.parent)
    assert foreign.read_bytes() == before
    assert not target.exists() or target.is_symlink()
