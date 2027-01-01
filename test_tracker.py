"""Offline browser smoke test. pip install playwright; install Chromium or run playwright install chromium."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import os, shutil
with sync_playwright() as p:
    executable=os.environ.get('CHROMIUM_PATH') or shutil.which('chromium')
    browser=p.chromium.launch(headless=True, **({'executable_path':executable} if executable else {}), args=['--no-sandbox'])
    page=browser.new_page(viewport={'width':390,'height':844})
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    page.route('https://api.nal.usda.gov/**', lambda route: route.fulfill(json={'foods':[{'fdcId':123,'description':'Test cereal','brandOwner':'Test brand','dataType':'Branded','servingSize':40,'servingSizeUnit':'g','householdServingFullText':'1 cup','foodNutrients':[{'nutrientId':1008,'unitName':'KCAL','value':400},{'nutrientId':1003,'unitName':'G','value':10},{'nutrientId':1005,'unitName':'G','value':80},{'nutrientId':1004,'unitName':'G','value':5}]}]}))
    page.route('http://localhost:8765/', lambda route: route.fulfill(content_type='text/html',body=(Path(__file__).parent/'index.html').read_text()))
    page.goto('http://localhost:8765/')
    page.locator('#openFood').click(); page.locator('#builderName').fill('Test breakfast'); page.locator('#foodQuery').fill('fruit loops'); page.locator('#foodSearchForm button').click()
    page.get_by_text('USDA online matches').wait_for()
    assert page.get_by_text('Similar reference foods').count()==1
    page.locator('.food-result').filter(has_text='Froot Loops cereal').get_by_role('button',name='Select').click()
    page.locator('#portionQty').fill('2'); assert '260 kcal' in page.locator('#portionMacros').inner_text(); page.locator('#addIngredient').click()
    page.locator('.food-result').filter(has_text='Test brand').get_by_role('button',name='Select').click(); assert '160 kcal' in page.locator('#portionMacros').inner_text(); page.locator('#portionUnit').select_option('g'); page.locator('#portionQty').fill('50'); assert '200 kcal' in page.locator('#portionMacros').inner_text(); page.locator('#addIngredient').click()
    assert '460 kcal' in page.locator('#builderTotal').inner_text(); page.locator('#saveRecipe').click(); page.locator('#logBuilder').click(); assert '460 kcal' in page.locator('#meals').inner_text(); page.reload(); assert '460 kcal' in page.locator('#meals').inner_text(); page.locator('#openFood').click(); page.locator('#showRecipes').click(); page.get_by_role('button',name='Load',exact=True).click(); assert '460 kcal' in page.locator('#builderTotal').inner_text(); assert not errors, errors
    browser.close()
print('PASS: mobile-width browser, local search, related results, mocked USDA response, serving and gram math, logging, persistence, saved meal reuse.')
