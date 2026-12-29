"""Build a local, allowlisted source zip without copying any installed environment."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ENTRY = (
    'launcher.py requirements.txt requirements-dev.txt Dockerfile .dockerignore compose.yaml '
    '.env.example .gitignore README.md docs/contracts.md docs/assist-guide.md '
    'fish/assist.py fish/advice.py fish/safety.py fish/readonly.py fish/xgj.py '
    'fish/duty.py fish/duty_rules.py fish/duty_stock.py fish/duty_match.py docs/duty.md '
    'tests/test_duty.py tests/test_duty_stock.py tests/test_duty_rules.py tests/test_duty_match.py '
    'web/src/duty.ts web/src/duty.test.ts web/src/DutyPanel.vue '
    'docs/login.md fish/personal.py fish/personal_browser.py '
    'docs/live.md fish/live.py fish/live_reply.py fish/live_page.py '
    'tests/test_live.py tests/test_live_reply.py tests/test_live_page.py tests/test_live_flow.py '
    'tests/test_live_slots.py tests/test_shared_keywords.py '
    'fish/discovery.py tests/test_discovery.py tests/test_live_continuous.py '
    'fish/reception.py fish/live_experts.py tests/test_reception.py tests/test_reception_browser.py '
    'web/src/Reception.ts web/src/ReceptionPanel.vue docs/reception.md '
    'fish/fulfillment.py tests/test_fulfillment.py web/src/FulfillmentPanel.vue docs/fulfillment.md '
    'web/src/LiveInbox.vue web/src/live.ts web/src/live.test.ts '
    'tests/test_personal_login.py tests/test_personal_browser.py tests/test_package.py '
    'web/src/PersonalLogin.vue web/src/personal.ts web/src/personal.test.ts '
    'tests/test_readonly.py tests/test_xgj.py tests/test_personal.py tests/test_vault.py '
    'fish/vault.py web/src/vault.ts web/src/vault.test.ts docs/vault.md docs/reconcile.md docs/personal-seller.md '
    'tests/test_advice.py tests/test_assist.py tests/test_safety.py '
    'fish/__init__.py fish/db.py fish/notify.py fish/chat.py fish/chat_rules.py '
    'fish/chat_models.py fish/archive.py fish/identity.py fish/main.py fish/trade.py '
    'scripts/package.ps1 scripts/docker-smoke.py scripts/soak.py scripts/build-check.py '
    'scripts/browser-test.py scripts/extra_flows.py '
    'scripts/release_version.py tests/test_release_version.py '
    'tests/conftest.py tests/test_trade.py tests/test_chat.py tests/test_system.py '
    'web/package.json web/package-lock.json web/tsconfig.json web/index.html web/vite.config.ts '
    'web/public/fish.svg web/public/sea.svg web/src/style.css web/src/main.ts '
    'web/src/store.ts web/src/model.ts web/src/model.test.ts '
    'web/src/assist.ts web/src/advice.ts web/src/advice.test.ts web/src/reconcile.ts web/src/reconcile.test.ts '
).split()
ENTRY += ['web/src/'+name+'.vue' for name in (
    'App Assistant AssistWorkspace Audit Auth Chat Config Home Inventory OrderPanel OrderView Orders ReadonlyPanel System '
    'PersonalBridge ShopWizard Vault'
).split()]


def clean_check(archive):
    npm = shutil.which('npm.cmd' if os.name=='nt' else 'npm')
    with tempfile.TemporaryDirectory(prefix='yuban-check-') as tmp:
        archive.extractall(tmp)
        folder = Path(tmp)/'Yuban'
        python = folder/'.venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
        def check(*args):
            subprocess.run(args, cwd=folder, check=True)
        check(sys.executable,'-m','venv','.venv')
        check(python,'-m','pip','install','--disable-pip-version-check','--quiet',
              '--only-binary=:all:','-r','requirements-dev.txt')
        check(python,'-m','pip','check')
        check(npm,'--prefix','web','ci','--no-audit','--no-fund')
        check(npm,'--prefix','web','test')
        check(npm,'--prefix','web','run','build')
        check(python,'-X','utf8','scripts/build-check.py')
        check(python,'-X','utf8','-m','pytest','-q','tests')
        check(python,'-X','utf8','scripts/browser-test.py')


if __name__=='__main__':
    files = subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=ROOT)
    available = set(files.decode('utf-8').split('\0'))
    for name in ENTRY:
        path = ROOT/name
        if name not in available or not path.is_file() or path.resolve()!=path:
            raise RuntimeError(f'Unexpectedly ignored, linked or missing file: {name}')
    output = ROOT/'dist'/'Yuban-source.zip'
    output.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(output,'w',zipfile.ZIP_DEFLATED) as archive:
        for name in ENTRY:
            archive.write(ROOT/name, 'Yuban/'+name)
    print(f'Wrote {len(ENTRY)} files to {output.name}', flush=True)
    if '--check' in sys.argv:
        with zipfile.ZipFile(output) as archive:
            clean_check(archive)
