"""V2.3 regression tests: barcode, remembered key, fast logging, limits, undo, Open Food Facts accuracy."""
import base64, json, shutil, traceback
from pathlib import Path
from playwright.sync_api import sync_playwright
from test_data_protection import KEY, V1, ROOT, reset_site, server, state
from test_tracking_v22 import app, food, open_food, row, manual, saved, today_meals, create, add_staple

CODE = '0036000291452'  # valid check digit; UPC-A 036000291452
BARS = '''(code)=>{const L=['0001101','0011001','0010011','0111101','0100011','0110001','0101111','0111011','0110111','0001011'],
 P=['LLLLLL','LLGLGG','LLGGLG','LLGGGL','LGLLGG','LGGLLG','LGGGLL','LGLGLG','LGLGGL','LGGLGL'];
 const inv=s=>[...s].map(b=>b==='1'?'0':'1').join(''),rev=s=>[...s].reverse().join('');let bits='101';
 for(let i=1;i<7;i++){const d=+code[i];bits+=P[+code[0]][i-1]==='L'?L[d]:rev(inv(L[d]))}bits+='01010';
 for(let i=7;i<13;i++)bits+=inv(L[+code[i]]);bits+='101';
 const c=document.createElement('canvas');c.width=640;c.height=480;const x=c.getContext('2d');
 const draw=()=>{x.fillStyle='#fff';x.fillRect(0,0,640,480);x.fillStyle='#000';[...bits].forEach((b,i)=>{if(b==='1')x.fillRect(130+i*4,140,4,200)})};draw();window.barDraw=draw;return c}'''

def nutr(name='Bar', code=CODE, **kw): return food(name, fid=7, gtinUpc=code, **kw)
def scan(a): a.page.click('#scanButton')
def lookup(a, code): scan(a); a.page.fill('#barcodeInput', code); a.page.click('#barcodeLookup'); a.page.wait_for_timeout(300)

def test_manual_barcode_uses_usda_exact_match(b):
    a = app(b, usda={'foods': [nutr('Other', '0123456789012'), nutr('Right bar', '036000291452')]}); lookup(a, CODE)
    assert a.page.is_visible('#portionPanel') and 'Right bar' in a.text('#portionName') and 'Other' not in a.text('#foodResults')
def test_invalid_barcode_is_rejected_without_network(b):
    a = app(b); lookup(a, '0036000291453'); assert 'valid' in a.text('#scanStatus') and not a.queries
def test_barcode_miss_offers_fallbacks_and_off_is_opt_in(b):
    off = {'status': 1, 'product': {'code': CODE, 'product_name': 'Crunch', 'serving_quantity': 30, 'serving_quantity_unit': 'g', 'nutriments': {'energy-kcal_100g': 400}}}
    a = app(b, off=off); lookup(a, CODE); assert not any('openfoodfacts' in q for q in a.queries) and 'Create custom' in a.text('#foodResults')
    a.page.click('#foodResults >> text=Check Open Food Facts'); a.page.wait_for_timeout(300)
    assert '/api/v2/product/' in a.queries[-1] and 'Crunch' in a.text('#portionName')
def test_saved_barcode_works_offline(b):
    a = app(b, usda={'foods': [nutr('Keeper', '036000291452')]}); lookup(a, CODE); a.page.click('#foodResults >> text="Save"')
    a.page.click('#closeFood'); n = len(a.queries); lookup(a, CODE); assert 'Keeper' in a.text('#portionName') and len(a.queries) == n

def test_photo_is_decoded_locally(b):
    a = app(b, usda={'foods': [nutr('Photo bar')]}); scan(a)
    png = a.page.evaluate(f"({BARS})('{CODE}').toDataURL().split(',')[1]"); before = a.stored()
    a.page.set_input_files('#barcodePhoto', files=[{'name': 'p.png', 'mimeType': 'image/png', 'buffer': base64.b64decode(png)}])
    a.page.wait_for_selector('#portionPanel', state='visible'); assert 'Photo bar' in a.text('#portionName')
    assert 'query=036000291452' in a.queries[0] and 'data:image' not in a.stored() and a.stored() == before
def test_camera_scan_decodes_and_releases_camera(b):
    a = app(b, usda={'foods': [nutr('Live bar')]})
    a.js(f"(()=>{{const c=({BARS})('{CODE}');setInterval(barDraw,50);navigator.mediaDevices.getUserMedia=async()=>{{window.fake=c.captureStream(20);return window.fake}}}})()")
    scan(a); a.page.click('#startCamera'); a.page.wait_for_selector('#portionPanel', state='visible', timeout=8000)
    assert 'Live bar' in a.text('#portionName') and a.js("fake.getTracks().every(t=>t.readyState==='ended')")
def test_camera_unsupported_falls_back(b):
    a = app(b); a.js("Object.defineProperty(navigator,'mediaDevices',{value:undefined})"); scan(a); a.page.click('#startCamera')
    assert 'photo' in a.text('#scanStatus').lower() and a.page.is_visible('#barcodeInput')

def settings(a):
    open_food(a)
    if not a.page.is_visible('#usdaKey'): a.page.click('#foodDialog summary')
def test_key_is_remembered_only_on_request_and_never_exported(b):
    a = app(b); settings(a); a.page.fill('#usdaKey', 'SECRET123'); a.page.reload(); settings(a); assert a.page.input_value('#usdaKey') == ''
    a.page.fill('#usdaKey', 'SECRET123'); a.page.check('#rememberKey'); a.page.reload(); settings(a); assert a.page.input_value('#usdaKey') == 'SECRET123'
    a.page.click('#closeFood'); manual(a, Cal=1)
    with a.page.expect_download() as d: a.page.click('#downloadBackup')
    assert 'SECRET123' not in Path(d.value.path()).read_text() and 'SECRET123' not in a.stored()
    settings(a); a.page.click('#clearKey'); assert a.page.input_value('#usdaKey') == '' and 'SECRET123' not in a.js('Object.values(localStorage).join()')
def test_connection_test_reports_result(b):
    a = app(b); settings(a); a.page.fill('#usdaKey', 'GOOD'); a.page.click('#testKey'); a.page.wait_for_timeout(300)
    assert 'works' in a.text('#keyStatus') and 'api_key=GOOD' in a.queries[-1]
    a.page.unroute('https://api.nal.usda.gov/**'); a.page.route('https://api.nal.usda.gov/**', lambda r: r.fulfill(status=403, body='{}'))
    a.page.click('#testKey'); a.page.wait_for_timeout(300); assert 'rejected' in a.text('#keyStatus')

def make(a, name='Oats', **kw):
    open_food(a); a.page.click('#newFood'); a.page.fill('#editName', name); a.page.fill('#editServing', '1 cup')
    a.page.fill('#editAmount', '40'); a.page.select_option('#editUnit', 'g')
    for k, v in {'Cal': 150, 'P': 5, 'C': 27, 'F': 3}.items(): a.page.fill('#edit' + k, str(v))
    a.page.click('#saveFood')
def log_oats(a):
    make(a); a.page.click('#showLibrary'); row(a, 'Oats').get_by_role('button', name='Select').click(); a.page.click('#addIngredient'); a.page.click('#logBuilder')
def edit(a): a.page.locator('#meals').get_by_role('button', name='Edit Oats').first.click()
def test_edit_quantity_and_unit_in_existing_meal(b):
    a = app(b); log_oats(a); edit(a); a.page.fill('#ingredientList input', '2'); assert '300 kcal' in a.text('#builderTotal')
    a.page.select_option('#ingredientList select', 'g'); assert a.page.input_value('#ingredientList input') == '80' and '300 kcal' in a.text('#builderTotal')
    a.page.fill('#ingredientList input', '20'); a.page.click('#logBuilder'); m = today_meals(a)
    assert len(m) == 1 and m[0]['cal'] == 75 and m[0]['ingredients'][0]['amount'] == '20 g'
def test_library_change_does_not_alter_history(b):
    a = app(b); log_oats(a); open_food(a); a.page.click('#showLibrary'); row(a, 'Oats').get_by_role('button', name='Edit').click()
    a.page.fill('#editCal', '999'); a.page.click('#saveFood'); a.page.click('#closeFood'); assert today_meals(a)[0]['cal'] == 150
    edit(a); a.page.fill('#ingredientList input', '2'); assert '300 kcal' in a.text('#builderTotal')
def test_old_ingredient_without_basis_can_be_scaled(b):
    old = state(); m = old['logs']['2026-01-02']['meals'][0]; m.update(name='Oats', ingredients=[{'name': 'Oats', 'amount': '80 g', 'cal': 500, 'p': 1, 'c': 1, 'f': 1}])
    a = app(b, json.dumps(old)); a.page.fill('#date', '2026-01-02'); edit(a); assert a.page.input_value('#ingredientList input') == '80'
    a.page.fill('#ingredientList input', '40'); a.page.click('#logBuilder'); assert saved(a)['logs']['2026-01-02']['meals'][0]['cal'] == 250
def test_bad_quantity_blocks_saving(b):
    a = app(b); log_oats(a); edit(a)
    for bad in ['0', '-1', '1000000', '']:
        a.page.fill('#ingredientList input', bad); assert a.page.is_disabled('#logBuilder'), bad
    a.page.fill('#ingredientList input', '1'); assert not a.page.is_disabled('#logBuilder')

def test_copy_meal_keeps_original_and_undoes(b):
    a = app(b); a.page.fill('#date', '2026-01-02'); a.page.get_by_role('button', name='Copy KEEPME').click(); a.page.click('#confirmCopy')
    logs = saved(a)['logs']; assert len(logs['2026-01-02']['meals']) == 1 and today_meals(a)[0]['name'] == 'KEEPME'
    a.page.click('#undoBar >> text=Undo'); assert today_meals(a) == [] and len(saved(a)['logs']['2026-01-02']['meals']) == 1
def test_quick_add_one_tap_offline_with_last_amount(b):
    a = app(b); make(a); a.page.click('#showLibrary'); row(a, 'Oats').get_by_role('button', name='Favorite').click()
    row(a, 'Oats').get_by_role('button', name='Select').click(); a.page.fill('#portionQty', '1.5'); a.page.click('#addIngredient'); a.page.click('#logBuilder')
    a.page.reload(); a.page.route('https://**', lambda r: r.abort()); a.page.click('#quickAdd >> text=Oats')
    m = today_meals(a); assert len(m) == 2 and m[1]['cal'] == 225 and m[1]['ingredients'][0]['foodId']
    a.page.click('#undoBar >> text=Undo'); assert len(today_meals(a)) == 1
def test_deletions_can_be_undone(b):
    a = app(b); manual(a, name='x', Cal=1); a.answers = [True]; a.page.locator('#meals').get_by_role('button', name='Remove').click()
    assert today_meals(a) == []; a.page.click('#undoBar >> text=Undo'); assert today_meals(a)[0]['name'] == 'x'
    make(a); a.page.click('#showLibrary'); a.answers = [True]; row(a, 'Oats').get_by_role('button', name='Delete').click()
    a.page.click('#dialogUndo >> text=Undo'); assert saved(a)['library'][0]['name'] == 'Oats'
def test_undo_respects_data_protection(b):
    a = app(b); manual(a, name='x', Cal=1); a.answers = [True]; a.page.locator('#meals').get_by_role('button', name='Remove').click()
    a.js(f"localStorage.setItem('{KEY}',{json.dumps(V1)})"); a.page.click('#undoBar >> text=Undo'); assert a.stored() == V1

def test_unrealistic_numbers_are_refused(b):
    a = app(b)
    for v in [dict(Cal='1e300'), dict(P=5000)]:
        manual(a, **v); assert saved(a)['logs'].get(__import__('datetime').date.today().isoformat()) is None and a.text('#mealError')
    open_food(a); a.page.click('#showStaples'); a.page.locator('#foodResults .food-result').first.get_by_role('button', name='Select').click()
    a.page.fill('#portionQty', '1e9'); assert a.page.is_disabled('#addIngredient')
    a.page.click('#newFood'); a.page.fill('#editName', 'n'); a.page.fill('#editCal', '999999'); a.page.click('#saveFood'); assert a.text('#editError')
def test_open_food_facts_values(b):
    a = app(b)
    def off(**kw): return a.page.evaluate('p=>convertOFF(p)', dict(code=CODE, product_name='x', **kw))
    f = off(serving_size='2 tbsp (32 g)', nutriments={'energy-kcal_100g': 594, 'energy-kcal_serving': 190, 'proteins_100g': 22, 'proteins_serving': 7})
    assert f['grams'] == 32 and f['values']['cal'] == 190 and f['values']['p'] == 7
    f = off(serving_quantity=100, serving_quantity_unit='g', nutriments={'energy_100g': 418.4}); assert f['values']['cal'] == 100
    f = off(serving_quantity=100, serving_quantity_unit='g', nutriments={'energy-kcal_100g': 9000, 'proteins_100g': 250, 'fat_100g': 3}); assert sorted(f['unknown']) == ['c', 'cal', 'p']
def test_versions_and_offline_decoder(b):
    sw = (ROOT / 'sw.js').read_text(); assert 'performance-v2-4' in sw and 'vendor/zxing' in sw and 'V2.3' in (ROOT / 'index.html').read_text()

def test_favoriting_after_use_keeps_last_amount(b):
    a = app(b); make(a); a.page.click('#showLibrary'); row(a, 'Oats').get_by_role('button', name='Select').click(); a.page.fill('#portionQty', '2'); a.page.click('#addIngredient'); a.page.click('#logBuilder')
    open_food(a); a.page.click('#showLibrary'); row(a, 'Oats').get_by_role('button', name='Favorite').click(); a.page.click('#closeFood')
    assert '★ Oats · 2 × 1 cup' in a.text('#quickAdd')
def test_barcode_kept_on_custom_ingredient(b):
    a = app(b); lookup(a, CODE); a.page.click('#foodResults >> text=Create custom ingredient'); a.page.fill('#editName', 'Mine'); a.page.fill('#editCal', '5'); a.page.click('#saveFood')
    a.page.click('#closeFood'); n = len(a.queries); lookup(a, '036000291452'); assert 'Mine' in a.text('#portionName') and len(a.queries) == n
def recipe(a, name):
    a.page.click('#showStaples'); a.page.locator('#foodResults .food-result').first.get_by_role('button', name='Select').click(); a.page.click('#addIngredient')
    a.page.fill('#builderName', name); a.page.click('#saveRecipe')
def test_saved_meal_undo_keeps_newer_meals(b):
    a = app(b); open_food(a); recipe(a, 'first'); a.page.click('#showRecipes'); a.answers = [True]; a.page.locator('#foodResults').get_by_role('button', name='Remove').click()
    a.page.fill('#builderName', 'second'); a.page.click('#saveRecipe'); a.page.click('#dialogUndo >> text=Undo')
    assert sorted(r['name'] for r in saved(a)['recipes']) == ['first', 'second']
def test_ingredient_undo_ends_with_the_draft(b):
    a = app(b); open_food(a); add_staple(a); a.page.locator('#ingredientList').get_by_role('button', name='Remove').click(); assert a.page.is_visible('#dialogUndo')
    a.answers = [True]; a.page.click('#closeFood'); assert not a.page.is_visible('#undoBar')

def test_editing_opens_at_the_ingredients(b):
    a = app(b); log_oats(a); a.page.click('#quickAdd >> text=Oats'); edit(a); a.page.wait_for_timeout(100)
    assert not a.page.is_visible('#dialogUndo')
    assert a.js("(()=>{const r=document.querySelector('#ingredientList input').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight})()")

# --- Review fixes: honest key deletion, cancelled scans, bounds on estimated calories ---
def remembered(a):
    settings(a); a.page.fill('#usdaKey', 'SECRET123'); a.page.check('#rememberKey')
def stored_key(a): return a.js("localStorage.getItem('dp-usda-key')")
BREAK = {'throws': "Storage.prototype.removeItem=()=>{throw new Error('denied')}", 'does nothing': "Storage.prototype.removeItem=()=>{}"}
def test_clear_key_never_reports_false_success(b):
    for how, code in BREAK.items():
        a = app(b); remembered(a); a.js(f'(()=>{{{code}}})()'); a.page.click('#clearKey'); note = a.text('#keyStatus')
        assert stored_key(a) == 'SECRET123' and 'cleared' not in note and 'could not be deleted' in note and a.page.is_checked('#rememberKey'), (how, note)
def test_unchecking_remember_reports_failed_deletion(b):
    a = app(b); remembered(a); a.js(f"(()=>{{{BREAK['throws']}}})()"); a.page.click('#rememberKey')
    assert stored_key(a) == 'SECRET123' and a.page.is_checked('#rememberKey') and 'could not be deleted' in a.text('#keyStatus')
def test_clear_key_success_is_confirmed(b):
    a = app(b); remembered(a); a.page.click('#clearKey'); assert stored_key(a) is None and 'cleared' in a.text('#keyStatus') and not a.page.is_checked('#rememberKey')

def held_photo(b):
    """A photo scan paused while the decoder is still loading."""
    a = app(b, usda={'foods': [nutr('Late bar')]}); held = []
    a.page.route('**/vendor/zxing*', lambda route: held.append(route))
    png = a.page.evaluate(f"({BARS})('{CODE}').toDataURL().split(',')[1]"); scan(a)
    a.page.set_input_files('#barcodePhoto', files=[{'name': 'p.png', 'mimeType': 'image/png', 'buffer': base64.b64decode(png)}])
    for _ in range(50):
        if held: break
        a.page.wait_for_timeout(50)
    assert held, 'decoder was not requested'
    return a, held[0]
def release(a, route):
    route.fulfill(path=str(ROOT / 'vendor' / 'zxing-0.23.0.min.js'), content_type='text/javascript'); a.page.wait_for_timeout(1200)
def assert_cancelled(a):
    assert not a.queries, a.queries
    assert not a.js("document.getElementById('foodDialog').open"), 'meal builder was opened'
def test_closed_photo_scan_does_nothing(b):
    for how in ['button', 'escape']:
        a, route = held_photo(b)
        a.page.click('#closeScan') if how == 'button' else a.page.keyboard.press('Escape')
        release(a, route); assert_cancelled(a)
def test_photo_scan_cancelled_then_reopened_stays_cancelled(b):
    a, route = held_photo(b); a.page.click('#closeScan'); scan(a); release(a, route); assert_cancelled(a); assert a.text('#scanStatus') == ''
def test_photo_scan_survives_app_being_backgrounded(b):
    a, route = held_photo(b)
    a.js("(()=>{Object.defineProperty(document,'hidden',{get:()=>true,configurable:true});document.dispatchEvent(new Event('visibilitychange'));delete document.hidden})()")
    release(a, route); assert a.queries and 'Late bar' in a.text('#portionName')
def test_closed_camera_start_does_nothing(b):
    a = app(b, usda={'foods': [nutr('Late bar')]})
    a.js(f"(()=>{{const c=({BARS})('{CODE}');setInterval(barDraw,50);navigator.mediaDevices.getUserMedia=()=>new Promise(done=>window.grant=()=>{{window.fake=c.captureStream(20);done(window.fake)}})}})()")
    scan(a); a.page.click('#startCamera'); a.page.click('#closeScan'); a.js('(()=>{grant()})()'); a.page.wait_for_timeout(800)
    assert_cancelled(a); assert a.js("fake.getTracks().every(t=>t.readyState==='ended')")

def today_logged(a): return saved(a)['logs'].get(a.js('iso(new Date())'), {}).get('meals', [])
def test_estimated_calories_are_bounded(b):
    a = app(b); manual(a, P=2000, C=2000, F=445); assert today_logged(a) == [] and '20000' in a.text('#mealError')
    open_food(a); a.page.click('#newFood'); a.page.fill('#editName', 'n')
    for k in 'P C F'.split(): a.page.fill('#edit' + k, '2000')
    a.page.click('#saveFood'); assert not saved(a).get('library') and '20000' in a.text('#editError')
def test_estimate_exactly_at_limit_is_accepted(b):
    a = app(b); manual(a, P=2000, C=1875, F=500); assert today_logged(a)[0]['cal'] == 20000 and today_logged(a)[0]['estimated']

if __name__ == '__main__':
    failed = []
    with sync_playwright() as p:
        exe = shutil.which('chromium')
        browser = p.chromium.launch(args=['--no-sandbox'], **({'executable_path': exe} if exe else {}))
        tests = [(n, f) for n, f in list(globals().items()) if n.startswith('test_')]
        for name, fn in tests:
            reset_site()
            try: fn(browser); print('PASS', name)
            except Exception: failed.append(name); print('FAIL', name, '|', traceback.format_exc().splitlines()[-1][:150])
            for c in browser.contexts: c.close()
        browser.close()
    server.shutdown()
    print(f'{len(tests) - len(failed)}/{len(tests)} passed')
    raise SystemExit(bool(failed))
