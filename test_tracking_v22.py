"""V2.2 regression tests: decimals, date rollover, units, unknown values, search, personal foods."""
import datetime, json, shutil, subprocess, traceback
from pathlib import Path
from playwright.sync_api import sync_playwright
from test_data_protection import App, KEY, V1, V2, ROOT, reset_site, server, state

def app(b, stored=V1, usda=None, off=None, init=''):
    a = App(b, stored, init, service_workers='block')
    a.queries = []
    def reply(route, body):
        a.queries.append(route.request.url)
        route.fulfill(json=body(route.request.url) if callable(body) else body)
    a.page.route('https://api.nal.usda.gov/**', lambda r: reply(r, usda if usda is not None else {'foods': []}))
    a.page.route('https://world.openfoodfacts.org/**', lambda r: reply(r, off if off is not None else {'products': []}))
    return a

def food(desc='Test drink', unit='g', size=40, nutrients=(400, 10, 80, 5), fid=1, **kw):
    ids = [(1008, 'KCAL'), (1003, 'G'), (1005, 'G'), (1004, 'G')]
    return dict(fdcId=fid, description=desc, dataType='Branded', servingSize=size, servingSizeUnit=unit,
                foodNutrients=[{'nutrientId': i, 'unitName': u, 'value': v} for (i, u), v in zip(ids, nutrients) if v is not None], **kw)

def open_food(a, query=None):
    if not a.page.is_visible('#foodDialog'): a.page.click('#openFood')
    if query:
        a.page.fill('#foodQuery', query); a.page.click('#foodSearchForm button')
        a.page.wait_for_function("!document.getElementById('searchStatus').textContent.startsWith('Searching')")

def row(a, text): return a.page.locator('#foodResults .food-result').filter(has_text=text).first
def manual(a, **v):
    if not a.page.locator('#mealName').is_visible(): a.page.get_by_text('Enter nutrition manually').click()
    a.page.fill('#mealName', v.pop('name', 'm'))
    for k, val in v.items(): a.page.fill('#meal' + k, str(val))
    a.page.click('#addMeal')
def saved(a): return json.loads(a.stored())
TODAY = datetime.date.today().isoformat()
def today_meals(a): return saved(a)['logs'][TODAY]['meals']

def create(a, name, **v):
    open_food(a); a.page.click('#newFood'); a.page.fill('#editName', name); a.page.fill('#editServing', '1 scoop')
    for k, val in v.items(): a.page.fill('#edit' + k, str(val))
    a.page.click('#saveFood')

# H1
def test_decimal_checkins(b):
    a = app(b)
    for field, value in [('weight', '147.25'), ('sleep', '7.25')]:
        a.page.fill('#' + field, value); a.page.locator('#' + field).blur(); a.page.reload(); assert a.page.input_value('#' + field) == value
    a.page.fill('#sleep', '30'); a.page.locator('#sleep').blur()
    assert a.page.is_visible('#checkinError') and saved(a)['logs'][TODAY]['sleep'] == '7.25'

# H2
def clocked(b):
    a = app(b); a.page.clock.install(time=datetime.datetime(2027, 1, 1, 23, 58)); a.page.reload(); return a
def midnight(a): a.page.clock.fast_forward('05:00'); a.page.wait_for_timeout(100)
def test_rollover_follows_today(b):
    a = clocked(b); midnight(a); assert a.page.input_value('#date') == '2027-01-02'
    manual(a, Cal=1); assert '2027-01-02' in saved(a)['logs']
def test_rollover_keeps_historical_date(b):
    a = clocked(b); a.page.fill('#date', '2026-12-20'); midnight(a); assert a.page.input_value('#date') == '2026-12-20'
def test_rollover_does_not_move_typed_entry(b):
    a = clocked(b); a.page.get_by_text('Enter nutrition manually').click(); a.page.fill('#mealName', 'late snack'); midnight(a)
    assert a.page.input_value('#date') == '2027-01-01' and a.page.is_visible('#dayNotice')
    a.page.click('#dayNotice >> text=Go to today'); assert a.page.input_value('#date') == '2027-01-02'
def test_open_dialog_keeps_its_date(b):
    a = clocked(b); open_food(a); midnight(a); assert '2027-01-01' in a.text('#foodDate')

# H3
def test_serving_units(b):
    a = app(b)
    for unit in ['g', 'GRM', 'gm', 'ml', 'MLT', 'IU']:
        f = a.page.evaluate('f=>convertUSDA(f)', food(unit=unit))
        if unit.lower() in ('g', 'grm', 'gm'): assert f['grams'] == 40 and f['values']['cal'] == 160, unit
        elif unit.lower() in ('ml', 'mlt'): assert f['ml'] == 40 and f['grams'] is None and f['values']['cal'] == 160 and 'ml' in f['serving'], (unit, f)
        else: assert f['grams'] is None and not f.get('ml') and f['values']['cal'] == 400, (unit, f)
def test_volume_units_offered(b):
    a = app(b, usda={'foods': [food(unit='MLT', size=240)]}); open_food(a, 'drink'); row(a, 'Test drink').get_by_role('button', name='Select').click()
    assert a.page.locator('#portionUnit option').evaluate_all('o=>o.map(x=>x.value)') == ['serving', 'ml', 'floz']
    a.page.select_option('#portionUnit', 'ml'); a.page.fill('#portionQty', '120'); assert '480 kcal' in a.text('#portionMacros')

# M3
def test_blank_is_unknown_and_zero_is_zero(b):
    a = app(b, None); manual(a, Cal=600)
    assert sorted(today_meals(a)[0]['unknown']) == ['c', 'f', 'p'] and '?' in a.text('#meals') and 'Incomplete' in a.text('#metrics')
    a = app(b, None); manual(a, Cal=100, P=0, C=25, F=0); assert not today_meals(a)[0].get('unknown') and 'Incomplete' not in a.text('#metrics')
def test_estimated_calories_are_labeled(b):
    a = app(b, None); manual(a, P=10, C=10, F=1); m = today_meals(a)[0]
    assert m['cal'] == 89 and m['estimated'] and 'est.' in a.text('#meals')
    a = app(b, None); manual(a, P=30); assert 'cal' in today_meals(a)[0]['unknown'] and not today_meals(a)[0].get('estimated')
def test_incomplete_online_food_is_kept(b):
    a = app(b, usda={'foods': [food(nutrients=(400, None, 80, 0))]}); open_food(a, 'drink'); row(a, 'Test drink').get_by_role('button', name='Select').click()
    assert '?' in a.text('#portionMacros'); a.page.click('#addIngredient'); a.page.click('#logBuilder')
    assert today_meals(a)[0]['unknown'] == ['p'] and today_meals(a)[0]['ingredients'][0]['unknown'] == ['p']

# Search
def test_peanut_butter_powder_synonyms(b):
    a = app(b, None); create(a, 'PB2 powdered peanut butter', Cal=60, P=6, C=5, F=1.5); a.page.click('#closeFood'); open_food(a)
    for q in ['dehydrated peanut butter', 'powdered peanut butter', 'peanut butter powder', 'PB2', 'PBfit', 'powderd peanut buter']:
        open_food(a, q); assert row(a, 'PB2 powdered').count() == 1, q
def test_original_query_sent_then_synonym(b):
    a = app(b); open_food(a, 'Ben & Jerry\u2019s 2%'); assert 'query=Ben+%26+Jerry%E2%80%99s+2%25' in a.queries[0]
    a = app(b, usda=lambda u: {'foods': [food('Peanut butter powder')] if 'powdered' in u else []})
    open_food(a, 'dehydrated peanut butter'); assert 'dehydrated' in a.queries[0] and len(a.queries) == 2 and row(a, 'Peanut butter powder').count() == 1
def test_ranking(b):
    a = app(b, usda={'foods': [food('Cookies with banana flavor', fid=1), food('Banana', fid=2)]}); open_food(a, 'banana')
    names = a.page.locator('#foodResults .food-result strong').all_inner_texts()
    assert names[0] == 'Banana, raw' and names.index('Banana') < names.index('Cookies with banana flavor'), names
def test_no_results_suggestions(b):
    a = app(b); open_food(a, 'zzqx'); assert a.page.is_visible('#foodResults >> text=Create custom ingredient') and a.page.is_visible('#offSearch')
def test_open_food_facts_is_opt_in(b):
    off = {'products': [{'code': '1', 'product_name': 'Peanut powder', 'brands': 'X', 'serving_size': '12 g', 'serving_quantity': 12,
                         'serving_quantity_unit': 'g', 'nutriments': {'energy-kcal_100g': 400, 'proteins_100g': 50}}]}
    a = app(b, off=off); open_food(a, 'peanut powder'); assert not any('openfoodfacts' in q for q in a.queries)
    a.page.click('#offSearch'); a.page.wait_for_selector('#foodResults >> text=Open Food Facts')
    r = row(a, 'Peanut powder').inner_text(); assert '48 kcal' in r and '?' in r and 'unverified' in r.lower(), r

# Personal foods
def test_create_validates_and_distinguishes_unknown(b):
    a = app(b); create(a, '', Cal=1); assert a.page.is_visible('#editError') and not saved(a).get('library')
    a.page.click('#cancelEdit'); create(a, 'Mystery', P=0); f = saved(a)['library'][0]
    assert sorted(f['unknown']) == ['c', 'cal', 'f'] and f['values']['p'] == 0 and 'Entered by you' in f['source']
def test_save_online_result_offline_with_attribution(b):
    a = app(b, usda={'foods': [food('Keeper bar', unit='GRM')]}); open_food(a, 'keeper'); row(a, 'Keeper bar').get_by_role('button', name='Save', exact=True).click()
    f = saved(a)['library'][0]; assert 'USDA' in f['source'] and f['url'].startswith('https://fdc.nal.usda.gov')
    a.page.unroute('https://api.nal.usda.gov/**'); a.page.route('https://api.nal.usda.gov/**', lambda r: r.abort())
    a.page.reload(); open_food(a, 'keeper'); assert row(a, 'Keeper bar').count() == 1
def test_favorite_edit_delete_preserve_history(b):
    a = app(b); create(a, 'Alpha', Cal=100, P=1, C=1, F=1); create(a, 'Zulu', Cal=100, P=1, C=1, F=1); a.page.click('#showLibrary')
    row(a, 'Zulu').get_by_role('button', name='Favorite').click(); assert 'Zulu' in a.page.locator('#foodResults .food-result').first.inner_text()
    a.page.fill('#foodQuery', 'alp'); assert a.page.locator('#foodResults .food-result').count() == 1; a.page.fill('#foodQuery', '')
    row(a, 'Alpha').get_by_role('button', name='Select').click(); a.page.click('#addIngredient'); a.page.fill('#builderName', 'r'); a.page.click('#saveRecipe')
    a.page.click('#logBuilder'); before = saved(a)
    open_food(a); a.page.click('#showLibrary'); row(a, 'Alpha').get_by_role('button', name='Edit').click(); a.page.fill('#editCal', '999'); a.page.click('#saveFood')
    after = saved(a); assert after['logs'] == before['logs'] and after['recipes'] == before['recipes']
    assert [f['values']['cal'] for f in after['library'] if f['name'] == 'Alpha'] == [999] and len(after['library']) == 2
    assert all(f['values']['cal'] == 999 for f in after['recentFoods'] if f['name'] == 'Alpha')
    a.page.click('#showLibrary'); a.answers = [False, True]
    row(a, 'Alpha').get_by_role('button', name='Delete').click(); assert len(saved(a)['library']) == 2
    row(a, 'Alpha').get_by_role('button', name='Delete').click(); end = saved(a)
    assert [f['name'] for f in end['library']] == ['Zulu'] and end['logs'] == before['logs'] and not any(f['name'] == 'Alpha' for f in end['recentFoods'])
def test_library_backup_restore(b):
    a = app(b); create(a, 'Backed up', Cal=5); a.page.click('#closeFood'); backup = a.stored()
    n = app(b); n.answers = [True]; n.restore(backup); assert '1 saved ingredients' in n.asked[0] and saved(n)['library'][0]['name'] == 'Backed up'
def test_invalid_library_is_protected(b):
    raw = json.dumps(state(library=[{'id': 'x'}])); a = app(b, raw)
    assert a.stored() == raw and raw in a.js('Object.values(localStorage)') and a.page.is_visible('#alert')
    n = app(b); n.answers = [True]; n.restore(raw); assert n.stored() == V1
def test_editor_uses_data_protection(b):
    a = app(b); open_food(a); a.page.click('#newFood'); a.page.fill('#editName', 'half'); a.page.click('#closeFood')
    assert a.asked and a.page.is_visible('#foodEditor') and a.js('pendingWork().length') == 1
    a.js(f"localStorage.setItem('{KEY}',{json.dumps(V2)})"); a.page.fill('#editCal', '1'); a.page.click('#saveFood')
    assert a.stored() == V2 and 'Not saved' in a.text('#builderStatus')
def test_old_data_still_loads(b):
    for raw in [V1, V2]:
        a = app(b, raw); assert a.stored() == raw and not a.page.is_visible('#alert')
def test_versions(b):
    assert "performance-v2-3" in (ROOT / 'sw.js').read_text() and 'V2.2' in (ROOT / 'index.html').read_text()

def test_stale_recent_does_not_hide_corrected_result(b):
    old = {'id': 'usda-1', 'name': 'Test drink', 'category': '', 'grams': 100, 'serving': '100 g reference', 'source': 'USDA FoodData Central · Branded',
           'url': '', 'aliases': '', 'values': {'cal': 400, 'p': 10, 'c': 80, 'f': 5}}
    a = app(b, json.dumps(state(recentFoods=[old])), usda={'foods': [food(unit='MLT', size=240)]}); open_food(a, 'drink')
    assert a.page.locator('#foodResults .food-result').filter(has_text='240 ml').count() == 1
def test_changing_serving_amount_marks_food_edited(b):
    a = app(b, usda={'foods': [food('Keeper bar')]}); open_food(a, 'keeper'); row(a, 'Keeper bar').get_by_role('button', name='Save', exact=True).click()
    a.page.click('#showLibrary'); row(a, 'Keeper bar').get_by_role('button', name='Edit').click(); a.page.fill('#editAmount', '80'); a.page.click('#saveFood')
    assert saved(a)['library'][0]['source'].endswith('edited by you')
def test_checkin_error_clears_on_date_change(b):
    a = app(b); a.page.fill('#sleep', '30'); a.page.locator('#sleep').blur(); a.page.click('#prev'); assert not a.page.is_visible('#checkinError')

# Meal editing (V2.1.1) together with unknown values
def edit_first(a): a.page.get_by_role('button', name='Edit').first.click()
def add_staple(a):
    a.page.click('#showStaples'); a.page.locator('#foodResults .food-result').first.get_by_role('button', name='Select').click(); a.page.click('#addIngredient')
def test_editing_keeps_unknown_values(b):
    a = app(b, None); manual(a, Cal=600); edit_first(a); a.page.click('#logBuilder'); m = today_meals(a)
    assert len(m) == 1 and sorted(m[0]['unknown']) == ['c', 'f', 'p'] and m[0]['ingredients'][0]['unknown']
def test_editing_clears_flags_once_resolved(b):
    a = app(b, None); manual(a, P=10, C=10, F=1); edit_first(a); a.page.locator('#ingredientList button').first.click(); add_staple(a); a.page.click('#logBuilder')
    m = today_meals(a)[0]; assert 'estimated' not in m and 'unknown' not in m
    a = app(b, None); manual(a, Cal=600); edit_first(a); a.page.locator('#ingredientList button').first.click(); add_staple(a); a.page.click('#logBuilder')
    assert 'unknown' not in today_meals(a)[0]

def test_published_label_is_tagged(b):
    a = app(b); open_food(a, 'mixed berries'); assert 'Manufacturer label' in row(a, 'Wyman').inner_text()

if __name__ == '__main__':
    failed = []
    with sync_playwright() as p:
        exe = shutil.which('chromium')
        browser = p.chromium.launch(args=['--no-sandbox'], **({'executable_path': exe} if exe else {}))
        tests = [(n, f) for n, f in list(globals().items()) if n.startswith('test_')]
        for name, fn in tests:
            reset_site()
            try: fn(browser); print('PASS', name)
            except Exception as e:
                failed.append(name); print('FAIL', name, '|', traceback.format_exc().splitlines()[-1][:150])
            for c in browser.contexts: c.close()
        browser.close()
    server.shutdown()
    print(f'{len(tests) - len(failed)}/{len(tests)} passed')
    raise SystemExit(bool(failed))
