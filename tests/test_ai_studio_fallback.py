#!/usr/bin/env python3
"""Offline end-to-end tests against each actual agy-ask entry point."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ENTRIES = [ROOT / 'bin/agy-ask']

class FallbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.work = self.home / 'work'
        self.work.mkdir()
        self.agy = self.home / 'agy'
        self.agy.write_text('''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1:] == ['models']:
 print('gemini-4-neon-high\\tExample')
elif '-p' in sys.argv:
 if os.getenv('USAGE') == 'error': sys.exit(1)
 if os.getenv('USAGE') == 'malformed': print('{}'); sys.exit(0)
 fraction = {'positive': 0.1, 'zero': 0, 'tiny': 0.00001, '5h': 1}.get(os.getenv('USAGE'), 0.1)
 groups = [{'name':'Gemini Models','buckets':[{'id':'gemini-weekly','window':'weekly','remaining_fraction':fraction},{'id':'gemini-5h','window':'5h','remaining_fraction':0 if os.getenv('USAGE') == '5h' else 1}]}]
 print(json.dumps({'status':'SUCCESS','command':{'name':'usage','data':{'groups':groups}}}))
else:
 if os.getenv('AGY_FAIL'): print('429 network quota unclear', file=sys.stderr); sys.exit(1)
 print(json.dumps({'event':'result','result':{'status':'SUCCESS','response':'agy-ok'}}))
''')
        self.agy.chmod(0o755)
        config = {'cli_paths': {'agy': str(self.agy)}, 'roles': {'gemini_advisor': {'provider':'agy','model':'gemini-4-neon-high','effort':'high'}}, 'timeouts': {'agy_seconds': 10}, 'ai_studio_fallback': {'enabled': True, 'model':'gemini-3.5-flash-lite'}}
        p = self.home / '.local/share/ai-collab/config.json'; p.parent.mkdir(parents=True); p.write_text(json.dumps(config))
        # sitecustomize intercepts network within the real Python entry point; no actual API calls.
        (self.home / 'sitecustomize.py').write_text('''import io, json, os, urllib.request, urllib.error
class Response(io.BytesIO):
 def __enter__(self): return self
 def __exit__(self, *args): self.close()
class Opener:
 def open(self, request, timeout):
  assert request.full_url == 'https://generativelanguage.googleapis.com/v1beta/models/' + os.getenv('API_MODEL', 'gemini-3.5-flash-lite') + ':generateContent'
  assert request.get_header('X-goog-api-key') == 'test-secret'
  body = json.loads(request.data)
  assert body['contents'][0]['parts'][0]['text']
  if os.getenv('API_FAIL'): raise urllib.error.HTTPError(request.full_url, 429, 'failure', {}, None)
  return Response(json.dumps({'candidates':[{'finishReason':'STOP','content':{'parts':[{'text':'studio-ok'}]}}]}).encode())
urllib.request.build_opener = lambda *args: Opener()
''')
        self.env = {**os.environ, 'HOME':str(self.home), 'PYTHONPATH':str(self.home), 'GEMINI_API_KEY':'test-secret'}

    def run_entry(self, entry, usage='positive', work=False, **env):
        return subprocess.run([entry, *(['--work'] if work else []), '--dir', str(self.work)], input='审查文本', text=True, capture_output=True, env={**self.env, 'USAGE':usage, **env})

    def test_routing(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry):
                for usage in ('positive','tiny','error','malformed'):
                    r=self.run_entry(entry,usage); self.assertEqual((r.returncode,r.stdout),(0,'agy-ok'),r.stderr)
                for usage in ('zero','5h'):
                    r=self.run_entry(entry,usage); self.assertEqual((r.returncode,r.stdout),(0,'studio-ok'),r.stderr)
                r=self.run_entry(entry,'zero',work=True); self.assertEqual((r.returncode,r.stdout),(0,'agy-ok'),r.stderr)
                r=self.run_entry(entry,'zero',API_FAIL='1'); self.assertNotEqual(r.returncode,0); self.assertIn('HTTP 429',r.stderr); self.assertNotIn('test-secret',r.stderr)
                r=self.run_entry(entry,'positive',AGY_FAIL='1'); self.assertNotEqual(r.returncode,0); self.assertNotIn('studio-ok',r.stdout)
                r=self.run_entry(entry,'zero',GEMINI_API_KEY=''); self.assertNotEqual(r.returncode,0); self.assertIn('GEMINI_API_KEY',r.stderr)
                config_path=self.home / '.local/share/ai-collab/config.json'; config=json.loads(config_path.read_text()); config['ai_studio_fallback']['enabled']=False; config_path.write_text(json.dumps(config))
                r=self.run_entry(entry,'zero'); self.assertEqual((r.returncode,r.stdout),(0,'agy-ok'),r.stderr)
                del config['ai_studio_fallback']; config_path.write_text(json.dumps(config))
                r=self.run_entry(entry,'zero'); self.assertEqual((r.returncode,r.stdout),(0,'agy-ok'),r.stderr)


    def test_model_configuration(self):
        config_path=self.home / '.local/share/ai-collab/config.json'
        config=json.loads(config_path.read_text())
        config['ai_studio_fallback']['model']='gemini-other-model'
        config_path.write_text(json.dumps(config))
        r=self.run_entry(ENTRIES[0], 'zero', API_MODEL='gemini-other-model')
        self.assertEqual((r.returncode, r.stdout),(0,'studio-ok'),r.stderr)
        config['ai_studio_fallback']['model']='../../bad'
        config_path.write_text(json.dumps(config))
        r=self.run_entry(ENTRIES[0], 'zero')
        self.assertNotEqual(r.returncode,0)
        self.assertIn('ai_studio_fallback.model',r.stderr)

if __name__ == '__main__': unittest.main()
