"""V2.1 data-protection regression tests. Needs Playwright + Chromium, and git history for the upgrade test."""
import itertools, json, os, shutil, subprocess, time, tempfile, threading, traceback
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).parent
BASE = '0348eea'  # the released V2.0
KEY = 'daily-performance-v1'
SITE = Path(tempfile.mkdtemp())
MODE = {'v': 'ok'}

class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header('Cache-Control', 'max-age=600')  # like GitHub Pages
        super().end_headers()
    def do_GET(self):
        if MODE['v'] == 'down':
            self.close_connection = True
        elif MODE['v'] == 'redirect' and self.headers['Host'].startswith('localhost'):
            self.send_response(301); self.send_header('Location', f'http://127.0.0.1:{server.server_port}/moved')
            self.send_header('Cache-Control', 'no-store'); self.end_headers()
        elif MODE['v'] in ('500', 'portal'):
            body = b'<h1>Sign in to Wi-Fi</h1>'
            self.send_response(500 if MODE['v'] == '500' else 200)
            self.send_header('Content-Type', 'text/html'); self.send_header('Content-Length', str(len(body)))
            self.end_headers(); self.wfile.write(body)
        else:
            super().do_GET()

CLOCK = itertools.count(int(time.time()), 10)
def touch(*names):
    # SimpleHTTPServer compares whole-second mtimes; give every rewrite a distinct one.
    for n in names:
        t = next(CLOCK); os.utime(SITE / n, (t, t))

def reset_site():
    MODE['v'] = 'ok'
    for f in ['index.html', 'sw.js', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png']:
        shutil.copy(ROOT / f, SITE / f)
        touch(f)
    shutil.copytree(ROOT / 'vendor', SITE / 'vendor', dirs_exist_ok=True)

server = ThreadingHTTPServer(('localhost', 0), partial(Handler, directory=str(SITE)))
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f'http://localhost:{server.server_port}/'

def state(meal='KEEPME', **extra):
    rng = {'cal': [1, 2], 'p': [1, 2], 'c': [1, 2], 'f': [1, 2]}
    s = {'profiles': {t: rng for t in ['high', 'moderate', 'recovery']},
         'schedule': [{'type': 'high', 'activity': 'x', 'goals': []}] * 7,
         'logs': {'2026-01-02': {'type': None, 'meals': [{'name': meal, 'cal': 500, 'p': 1, 'c': 1, 'f': 1}], 'done': {}, 'custom': []}}}
    s.update(extra)
    return s

V1 = json.dumps(state())
V2 = json.dumps(state(recipes=[{'name': 'r', 'ingredients': [{'name': 'i', 'cal': 1, 'p': 0, 'c': 0, 'f': 0}]}], recentFoods=[]))
BAD_MEAL = V1.replace('"p": 1', '"p": null')

class App:
    def __init__(self, browser, stored=None, init='', **ctx):
        self.ctx = browser.new_context(viewport={'width': 390, 'height': 700}, **ctx)
        self.answers, self.asked = [], []
        if stored is not None:
            self.ctx.add_init_script(f"if(!sessionStorage.seeded){{localStorage.setItem('{KEY}',{json.dumps(stored)});sessionStorage.seeded=1}}")
        if init: self.ctx.add_init_script(init)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(3000)
        self.page.on('dialog', self.dialog)
        self.page.goto(URL)
    def dialog(self, d):
        self.asked.append(d.message)
        d.accept() if (self.answers.pop(0) if self.answers else False) else d.dismiss()
    def stored(self, key=KEY): return self.page.evaluate('k=>localStorage.getItem(k)', key)
    def js(self, code): return self.page.evaluate(code)
    def meal(self, name='new'):
        if not self.page.locator('#mealName').is_visible(): self.page.get_by_text('Enter nutrition manually').click()
        self.page.fill('#mealName', name); self.page.fill('#mealCal', '10'); self.page.click('#addMeal')
    def restore(self, text):
        self.page.set_input_files('#importFile', files=[{'name': 'b.json', 'mimeType': 'application/json', 'buffer': text.encode()}])
        self.page.wait_for_timeout(200)
    def text(self, sel): return self.page.inner_text(sel)

FAIL_WRITES = "window.FAIL=false;const s=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(window.FAIL&&this===localStorage)throw new DOMException('q','QuotaExceededError');return s.call(this,k,v)};"

def locked(b, raw):
    a = App(b, raw)
    assert a.stored() == raw, 'overwritten on load'
    assert a.page.is_visible('#alert') and 'untouched' in a.text('#alert'), a.text('body')[:200]
    assert a.js("document.getElementById('openFood').closest('section').inert"), 'editing not blocked'
    a.page.reload(); assert a.stored() == raw
    return a

def test_truncated_json_is_preserved(b): locked(b, V1[:-5])
def test_invalid_record_is_preserved(b): locked(b, BAD_MEAL)
def test_malformed_schedule_is_preserved(b): locked(b, json.dumps(state(schedule=[None] * 7)))
def test_newer_schema_is_preserved(b): locked(b, json.dumps(state(schemaVersion=2)))
def test_unreadable_storage_is_never_written(b):
    a = App(b, init="window.W=0;Storage.prototype.getItem=()=>{throw new Error('denied')};Storage.prototype.setItem=()=>{window.W++}")
    assert a.js('window.W') == 0 and 'untouched' in a.text('#alert')

def test_start_fresh_needs_confirmation_and_keeps_original(b):
    a = locked(b, BAD_MEAL)
    a.page.click('#alert >> text=Start fresh'); assert a.stored() == BAD_MEAL
    a.answers = [True]; a.page.click('#alert >> text=Start fresh')
    assert json.loads(a.stored())['logs'] == {}
    assert a.js("Object.entries(localStorage).filter(e=>e[0].includes('-copy-')).map(e=>e[1])") == [BAD_MEAL]

def test_data_corrupted_while_open_is_not_overwritten(b):
    a = App(b, V1); a.js(f"localStorage.setItem('{KEY}','{{broken')"); a.meal()
    assert a.stored() == '{broken' and 'untouched' in a.text('#alert')

def test_invalid_extras_keep_a_copy(b):
    raw = json.dumps(state(recipes=[{'name': 'broken'}])); a = App(b, raw)
    assert a.js("Object.entries(localStorage).filter(e=>e[0].includes('-copy-')).map(e=>e[1])") == [raw]
    assert 'invalid' in a.text('#alert')

def test_same_bad_record_is_copied_once(b):
    a = App(b, json.dumps(state(recipes=[{'name': 'broken'}])))
    for i in range(3):
        a.meal(f'm{i}'); a.page.reload()
    assert a.js("Object.keys(localStorage).filter(k=>k.includes('-copy-')).length") == 1

def test_v1_and_v2_data_load_without_rewrite(b):
    numeric = state(); numeric['logs']['2026-01-02'].update(weight=180.5, sleep='7', notes='n')
    for raw in [V1, V2, json.dumps(numeric)]:
        a = App(b, raw); assert a.stored() == raw and not a.page.is_visible('#alert')
        a.meal(); logs = json.loads(a.stored())['logs']
        assert [m['name'] for m in logs['2026-01-02']['meals']] == ['KEEPME'] and len(logs) == 2

def test_failed_write_is_prominent_and_retryable(b):
    a = App(b, V1, FAIL_WRITES); a.js('window.FAIL=true'); a.meal()
    assert 'NOT SAVED' in a.text('#alert') and a.stored() == V1
    assert a.js("(()=>{const r=document.getElementById('alert').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight})()"), 'off screen'
    a.page.click('#openFood'); assert 'NOT SAVED' in a.text('#dialogAlert'); a.page.click('#closeFood')
    a.js('window.FAIL=false'); a.page.click('#alert >> text=Retry')
    assert not a.page.is_visible('#alert') and '"new"' in a.stored()

def test_settings_do_not_claim_success_on_failure(b):
    a = App(b, V1, FAIL_WRITES); a.js('window.FAIL=true')
    a.page.get_by_text('Customize targets').click(); a.page.click('#saveSettings')
    assert a.text('#settingsError') != 'Saved.'

def test_bad_backups_are_rejected(b):
    a = App(b, V1); a.answers = [True] * 20
    for bad in ['{', 'null', '[]', BAD_MEAL, json.dumps(state(schemaVersion=9)), json.dumps(state(recipes={})),
                json.dumps(state(recentFoods=[{'id': 1}])), json.dumps(state(logs=[]))]:
        a.restore(bad); assert a.stored() == V1, bad[:60]; assert 'Unable to restore' in a.text('#storageStatus')
    assert not a.asked

def test_restore_confirms_counts_and_keeps_previous(b):
    for incoming in [json.dumps(state('FROM-V1')), V2]:
        a = App(b, V1)
        a.restore(incoming); assert a.stored() == V1 and '1 meals' in a.asked[0]
        a.answers = [True]; a.restore(incoming)
        assert json.loads(a.stored()) == json.loads(incoming) and a.stored(KEY + '-previous') == V1

def test_restore_write_failure_changes_nothing(b):
    a = App(b, V1, FAIL_WRITES); a.js('window.FAIL=true'); a.answers = [True, True]; a.restore(json.dumps(state('OTHER')))
    assert a.stored() == V1 and a.js("state.logs['2026-01-02'].meals[0].name") == 'KEEPME' and 'unchanged' in a.text('#storageStatus')

def test_restore_recovers_locked_app(b):
    a = locked(b, BAD_MEAL); a.answers = [True]; a.restore(V2)
    assert json.loads(a.stored()) == json.loads(V2) and not a.page.is_visible('#alert')
    assert BAD_MEAL in a.js("Object.values(localStorage)")

SHARE = "window.S=[];navigator.canShare=()=>true;navigator.share=async d=>{if(window.ERR)throw new DOMException('x',window.ERR);window.S.push(await d.files[0].text())};"
def test_export_uses_share_sheet_with_fallbacks(b):
    a = App(b, V1, SHARE, has_touch=True, is_mobile=True)
    a.page.click('#export'); a.page.wait_for_timeout(200); assert json.loads(a.js('window.S[0]')) == json.loads(V1)
    a.js("window.ERR='AbortError'"); a.page.click('#export'); a.page.wait_for_timeout(200); assert 'cancelled' in a.text('#storageStatus')
    a.js("window.ERR='NotAllowedError'")
    with a.page.expect_download() as d: a.page.click('#export')
    assert json.loads(Path(d.value.path()).read_text()) == json.loads(V1)
    with a.page.expect_download(): a.page.click('#downloadBackup')

def test_locked_export_returns_original_bytes(b):
    a = locked(b, BAD_MEAL)
    with a.page.expect_download() as d: a.page.click('#export')
    assert Path(d.value.path()).read_text() == BAD_MEAL

def install(a):
    a.js("navigator.serviceWorker.register('./sw.js').then(()=>navigator.serviceWorker.ready)")
    a.page.wait_for_function('navigator.serviceWorker.controller'); a.page.reload()

def publish(marker):
    p = SITE / 'index.html'; p.write_text(p.read_text().replace('Make today count.', marker)); touch('index.html')

def test_offline_serves_latest_version_seen(b):
    reset_site(); a = App(b); install(a); publish('RELEASE-TWO'); a.page.reload()
    assert a.text('h1') == 'RELEASE-TWO'
    for mode in ['down', '500', 'portal', 'down']:
        MODE['v'] = mode; a.page.reload(); assert a.text('h1') == 'RELEASE-TWO', mode

def test_server_redirect_is_followed(b):
    reset_site(); a = App(b); install(a); MODE['v'] = 'redirect'; a.page.reload()
    assert a.page.url.startswith('http://127.0.0.1'), a.page.url

def test_upgrade_from_v2_0_replaces_old_cache(b):
    reset_site()
    for f in ['index.html', 'sw.js']:
        (SITE / f).write_bytes(subprocess.check_output(['git', '-C', str(ROOT), 'show', f'{BASE}:{f}']))
        touch(f)
    a = App(b, V1); install(a)
    a.js("caches.open('performance-other-app')")
    reset_site(); a.js('navigator.serviceWorker.getRegistration().then(r=>r.update())')
    # wait_for_function does not await promises, so poll: the old cache goes only when the new worker activates.
    for _ in range(100):
        if a.js("caches.keys().then(k=>!k.includes('performance-v2-1'))"): break
        a.page.wait_for_timeout(100)
    else: raise AssertionError('new worker did not activate')
    # The new worker, not merely a new cache, must be in control before going offline.
    for _ in range(100):
        if a.js("navigator.serviceWorker.getRegistration().then(r=>!!r.active&&r.active.state==='activated'&&!r.installing&&!r.waiting&&navigator.serviceWorker.controller===r.active)"): break
        a.page.wait_for_timeout(100)
    else: raise AssertionError('new worker is not the active controller')
    assert sorted(a.js('caches.keys()')) == ['performance-other-app', 'performance-v2-4']
    MODE['v'] = 'down'; a.page.reload()
    assert a.page.inner_text('.eyebrow') == 'PERSONAL PERFORMANCE / V2.3', a.page.inner_text('.eyebrow')
    assert json.loads(a.stored())['logs'] == json.loads(V1)['logs']  # V2.0 rewrites the text on load
    assert a.js('!!navigator.serviceWorker.controller')
    assert a.js('typeof window.ZXing') == 'undefined'
    assert a.js("new Promise((ok,no)=>{const s=document.createElement('script');s.src='./vendor/zxing-0.23.0.min.js';s.onload=()=>ok(typeof ZXing.MultiFormatReader);s.onerror=()=>no(Error('decoder unavailable offline'));document.head.append(s)})") == 'function'

def test_open_page_is_told_about_update(b):
    reset_site(); a = App(b); install(a)
    p = SITE / 'sw.js'; p.write_text(p.read_text() + '\n// next release'); touch('sw.js')
    a.js('navigator.serviceWorker.getRegistration().then(r=>r.update())')
    a.page.wait_for_selector('#updateBar', state='visible')

def test_targets_and_schedule_unchanged(b):
    pick = lambda s: s[s.index('const defaults='):s.index('logs:{}};')]
    old = subprocess.check_output(['git', '-C', str(ROOT), 'show', f'{BASE}:index.html'], text=True)
    assert pick(old) == pick((ROOT / 'index.html').read_text())

# --- Review round 2: conflicts, unsaved work, reload safety, record validation ---
FAIL_IF = "window.FAIL=null;const s=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(window.FAIL!==null&&k.includes(window.FAIL))throw new DOMException('q','QuotaExceededError');return s.call(this,k,v)};"
OTHER = json.dumps(state('OTHER-WINDOW'))
def put(a, value, key=KEY): a.page.evaluate('([k,v])=>v===null?localStorage.removeItem(k):localStorage.setItem(k,v)', [key, value])
def copies(a): return a.js("Object.entries(localStorage).filter(e=>e[0].includes('-copy-')).map(e=>e[1])")
def click(a, label): a.page.click(f'#alert >> text={label}')
def names(raw): return [m['name'] for l in json.loads(raw)['logs'].values() for m in l['meals']]

def test_external_change_is_not_overwritten(b):
    for initial, external in [(V1, OTHER), (V1, None), (None, OTHER)]:
        a = App(b, initial); put(a, external); a.meal()
        assert a.stored() == external, (initial is None, external is None, 'overwritten')
        assert 'changed outside' in a.text('#alert')

def test_other_window_is_noticed_immediately(b):
    a = App(b, V1); other = a.ctx.new_page(); other.goto(URL)
    other.evaluate('([k,v])=>localStorage.setItem(k,v)', [KEY, OTHER])
    a.page.wait_for_selector('#alert', state='visible'); assert 'changed outside' in a.text('#alert')

def test_conflict_load_stored_version_confirms_discard(b):
    a = App(b, V1); put(a, OTHER); a.meal('mine')
    click(a, 'Load stored version'); assert a.asked and 'mine' in a.text('#meals')
    a.answers = [True]; click(a, 'Load stored version')
    assert not a.page.is_visible('#alert') and a.stored() == OTHER
    a.meal('after'); assert 'after' in names(a.stored()) and 'OTHER-WINDOW' in names(a.stored())

def test_conflict_keep_this_window_keeps_a_copy(b):
    a = App(b, V1, FAIL_IF); put(a, OTHER); a.meal('mine')
    click(a, 'Keep this window'); assert a.stored() == OTHER
    a.js("window.FAIL='-copy-'"); a.answers = [True, False]; click(a, 'Keep this window'); assert a.stored() == OTHER
    a.js("window.FAIL=null"); a.answers = [True]; click(a, 'Keep this window')
    assert 'mine' in names(a.stored()) and OTHER in copies(a)

def unsaved(b, initial=V1):
    a = App(b, initial, FAIL_IF); a.js(f"window.FAIL='{KEY}'"); a.meal('UNSAVED'); a.js('window.FAIL=null')
    return a

def test_restore_keeps_unsaved_records(b):
    a = unsaved(b); a.answers = [True]; a.restore(V2)
    assert 'UNSAVED' in names(a.stored(KEY + '-previous')) and json.loads(a.stored()) == json.loads(V2)

def test_restore_without_safety_copy_needs_second_confirmation(b):
    a = unsaved(b); a.js("window.FAIL='-previous'"); a.answers = [True, False]; a.restore(V2)
    assert len(a.asked) == 2 and a.stored() == V1 and 'UNSAVED' in a.text('body')

def test_failed_restore_keeps_earlier_pre_restore_copy(b):
    a = App(b, V1, FAIL_IF); put(a, 'EARLIER', KEY + '-previous')
    a.js(f"(()=>{{const f=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){{if(k==='{KEY}')throw new Error('q');return f.call(this,k,v)}}}})()")
    a.answers = [True, True]; a.restore(V2)
    assert a.stored() == V1 and a.stored(KEY + '-previous') == 'EARLIER'

def test_unsaved_records_survive_a_lock_and_start_fresh(b):
    a = App(b, V1); put(a, '{broken'); a.meal('UNSAVED')
    with a.page.expect_download() as d: click(a, 'Export unsaved changes')
    assert 'UNSAVED' in Path(d.value.path()).read_text()
    a.answers = [True]; click(a, 'Start fresh')
    assert '{broken' in copies(a) and any('UNSAVED' in c for c in copies(a))

def reload_button(a):
    a.js("window.SAME=1;document.getElementById('updateBar').classList.remove('hidden')"); a.page.click('#reload'); a.page.wait_for_timeout(300)

def test_reload_protects_failed_save(b):
    a = App(b, V1, FAIL_IF); a.js(f"window.FAIL='{KEY}'"); a.meal('UNSAVED'); reload_button(a)
    assert a.asked and a.js('window.SAME') == 1
    a.js('window.FAIL=null'); a.asked.clear(); reload_button(a)  # saving works again: save, then reload
    assert not a.asked and 'UNSAVED' in names(a.stored()) and a.js('window.SAME') is None

def test_reload_protects_unfinished_entries(b):
    def typed(a): a.page.get_by_text('Enter nutrition manually').click(); a.page.fill('#mealName', 'half typed')
    def goal(a): a.page.fill('#customGoal', 'half typed')
    def targets(a): a.page.get_by_text('Customize targets').click(); a.page.fill('#high-cal-0', '3000')
    def draft(a):
        a.page.click('#openFood'); a.page.click('#showStaples'); a.page.locator('#foodResults button').first.click()
        a.page.click('#addIngredient'); a.page.click('#foodDialog summary')
        a.js("document.getElementById('foodDialog').close()")
    for make in [typed, goal, targets, draft]:
        a = App(b, V1); make(a); reload_button(a)
        assert a.asked and a.js('window.SAME') == 1, make.__name__
    a = App(b, V1); reload_button(a); assert not a.asked and a.js('window.SAME') is None

def test_update_button_works_while_locked(b):
    a = App(b, BAD_MEAL); assert not a.js("document.getElementById('updateBar').inert")

def odd(**change):
    s = state(); day = s['logs']['2026-01-02']
    if 'key' in change: s['logs'] = {change['key']: day}
    else: day.update(change)
    return json.dumps(s)
ODD = [odd(key='2026-02-30'), odd(key='garbage'), odd(done={'x': 'yes'}), odd(weight='heavy'), odd(sleep='30'), odd(weight=-1)]

def test_unusual_records_are_copied_not_locked(b):
    for raw in ODD:
        a = App(b, raw); assert a.stored() == raw and copies(a) == [raw] and 'invalid' in a.text('#alert'), raw[-120:]
        assert not a.js("document.getElementById('openFood').closest('section').inert")
    a = App(b, odd(weight='180.5', sleep='7', done={'x': False})); assert not a.page.is_visible('#alert') and not copies(a)

def test_unusual_records_in_backup_need_confirmation(b):
    for raw in ODD[:4]:
        a = App(b, V1); a.restore(raw); assert a.asked and 'invalid' in a.asked[0] and a.stored() == V1
        a.answers = [True]; a.restore(raw); assert json.loads(a.stored()) == json.loads(raw)

def test_failed_recovery_copy_leaves_data_untouched(b):
    a = App(b, ODD[0], "const s=Storage.prototype.setItem;Storage.prototype.setItem=function(k,v){if(k.includes('-copy-'))throw new Error('q');return s.call(this,k,v)};")
    assert a.stored() == ODD[0] and 'untouched' in a.text('#alert')
def test_copies_made_in_the_same_millisecond_are_both_kept(b):
    a = App(b, V1); a.js("Date.now=()=>1000;keepCopy('one');keepCopy('two')")
    assert sorted(copies(a)) == ['one', 'two']

def test_externally_deleted_records_are_not_dropped(b):
    a = App(b, V1); put(a, None); a.meal('mine')
    click(a, 'Load stored version'); assert a.asked and 'KEEPME' in a.js('JSON.stringify(state)')  # that day is not on screen
    a.answers = [True]; a.restore(V2); assert 'KEEPME' in names(a.stored(KEY + '-previous'))
    a = App(b, V1); put(a, None); reload_button(a); assert a.asked and a.js('window.SAME') == 1

def test_start_fresh_after_another_change_keeps_unsaved(b):
    a = App(b, V1); put(a, '{broken'); a.meal('UNSAVED'); put(a, OTHER)
    a.answers = [True]; click(a, 'Start fresh')
    assert a.stored() == OTHER and 'UNSAVED' in a.js('JSON.stringify(state)') and 'changed outside' in a.text('#alert')

def test_no_false_unsaved_warning(b):
    today = json.loads(odd(key='2027-01-01', weight='heavy'))
    a = App(b, json.dumps(today), has_touch=False); reload_button(a); assert not a.asked, a.asked
    a = App(b, V1); a.page.fill('#sleep', '7'); a.page.locator('#sleep').blur(); reload_button(a); assert not a.asked, a.asked
    a = App(b, V1); a.page.click('#openFood'); a.page.click('#showStaples'); a.page.locator('#foodResults button').first.click()
    a.page.click('#closeFood'); reload_button(a); assert not a.asked, a.asked


if __name__ == '__main__':
    failed = []
    with sync_playwright() as p:
        exe = shutil.which('chromium')
        browser = p.chromium.launch(args=['--no-sandbox'], **({'executable_path': exe} if exe else {}))
        tests = [(n, f) for n, f in list(globals().items()) if n.startswith('test_')]
        for name, fn in tests:
            reset_site()
            try:
                fn(browser); print('PASS', name)
            except Exception as e:
                failed.append(name); print('FAIL', name, '|', (str(e) or traceback.format_exc().splitlines()[-2]).strip().split('\n')[0][:110])
            for c in browser.contexts: c.close()
        browser.close()
    server.shutdown()
    print(f'{len(tests) - len(failed)}/{len(tests)} passed')
    raise SystemExit(bool(failed))
