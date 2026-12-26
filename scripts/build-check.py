"""Cross-platform packaging check, independent of Docker daemon availability."""
from pathlib import Path
import subprocess
import sys
import yaml
root = Path(__file__).resolve().parents[1]
compose = yaml.safe_load((root/'compose.yaml').read_text(encoding='utf-8'))
service = compose['services']['yuban']
assert service['ports']==['127.0.0.1:8765:8765']
assert service['volumes']==['fish_store:/var/lib/yuban']
assert 'fish_store' in compose['volumes']
assert 'HEALTHCHECK' in (root/'Dockerfile').read_text(encoding='utf-8')
assert (root/'web/dist/index.html').exists()
subprocess.run([sys.executable, str(root/'scripts/docker-smoke.py'),'--check'],check=True)
print('Static package checks passed')
