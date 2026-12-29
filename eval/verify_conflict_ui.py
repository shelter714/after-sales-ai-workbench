#!/usr/bin/env python3
"""v0.8 冲突处理 UI 验证：明确纠正/未确认矛盾的来源展示、确认前拦截、确认后可提交；诉求冲突提示。"""
import asyncio, json, os
from pathlib import Path
from playwright.async_api import async_playwright
ROOT = Path(__file__).resolve().parents[1]
URL = (ROOT / 'index.html').as_uri()

async def import_text(page, text):
    await page.get_by_role('button', name='重新导入').click()
    await page.wait_for_timeout(200)
    await page.locator('#paste-text').fill(text)
    await page.get_by_role('button', name='解析导入').click()
    await page.wait_for_timeout(350)

async def open_draft(page):
    if await page.locator('#draft-btn').count() and await page.locator('#draft-btn').is_disabled():
        await page.locator('#gen-btn').click()
        await page.wait_for_timeout(1100)
    if await page.locator('#draft-btn').count() and not await page.locator('#draft-btn').is_disabled():
        await page.locator('#draft-btn').click()
    else:
        manual = page.get_by_role('button', name=re.compile('手动建单'))
        await manual.first.click()
    await page.wait_for_timeout(350)

import re
async def main():
    exe = '/usr/local/bin/chromium' if os.path.exists('/usr/local/bin/chromium') else None
    report = {'steps': [], 'allPassed': False}
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=exe, args=['--no-sandbox'])
        page = await browser.new_page(viewport={'width': 1440, 'height': 1000})
        await page.goto(URL); await page.wait_for_timeout(300)
        def ck(name, ok, actual=''):
            report['steps'].append({'step': name, 'pass': bool(ok), 'actual': actual})
        # case 1 explicit correction
        await page.locator('.import-card').first.click(); await page.wait_for_timeout(200)
        await page.locator('#paste-text').fill('客户：学伴 S6 开不了机，2026年6月18日买的，订单号 DD202606180099，想检测。\n客服：购买日期是 2026 年 6 月 18 日吗？\n客户：不对，是 2026年5月20日。')
        await page.get_by_role('button', name='解析导入').click(); await page.wait_for_timeout(350)
        await open_draft(page)
        row = page.locator('.field-row').filter(has_text='购买时间').first
        txt = await row.inner_text()
        ck('明确纠正：类型标注', '明确纠正' in txt, txt[:220])
        ck('明确纠正：展示原值', '2026年6月18日' in txt)
        ck('明确纠正：展示新值与来源消息', '2026年5月20日' in txt and '第 1 条' in txt and '第 3 条' in txt)
        ck('明确纠正：存在冲突徽标', '存在冲突' in txt)
        ck('明确纠正：确认前禁止提交', await page.locator('#draft-submit').is_disabled())
        cb = row.locator('.confirm-box input')
        await cb.check(); await page.wait_for_timeout(180)
        txt2 = await row.inner_text()
        ck('明确纠正：确认后徽标变为已确认（冲突已核对）', '已确认（冲突已核对）' in txt2, txt2[:220])
        # check remaining confirm boxes
        for i in range(await page.locator('.field-row .confirm-box input').count()):
            el = page.locator('.field-row .confirm-box input').nth(i)
            if not await el.is_checked(): await el.check()
        await page.wait_for_timeout(150)
        ck('明确纠正：核对冲突并确认其他字段后可提交', not await page.locator('#draft-submit').is_disabled())
        # case 2 unconfirmed conflict
        await page.locator('#ticket-drawer button', has_text='收起').click(); await page.wait_for_timeout(150)
        await import_text(page, '客户：学伴 S6 开不了机，2026年6月18日买的，订单号 DD202606180199，想寄修。\n客服：购买日期是 2026 年 6 月 18 日吗？\n客户：记录里显示的是 2026年5月20日，你按记录核对一下。')
        await open_draft(page)
        row = page.locator('.field-row').filter(has_text='购买时间').first
        txt = await row.inner_text()
        ck('未确认矛盾：类型标注', '未确认矛盾' in txt, txt[:220])
        ck('未确认矛盾：展示原值/新值/来源', '2026年6月18日' in txt and '2026年5月20日' in txt and '第 1 条' in txt and '第 3 条' in txt)
        ck('未确认矛盾：确认前禁止提交', await page.locator('#draft-submit').is_disabled())
        # case 3 intent conflict
        await page.locator('#ticket-drawer button', has_text='收起').click(); await page.wait_for_timeout(150)
        await import_text(page, '客户：学伴 S6 屏幕碎了，我要退货，也要换货。')
        await open_draft(page)
        dec = await page.locator('#decision-card').inner_text()
        ck('诉求冲突：提示客服确认最终诉求', '诉求冲突' in dec and '同时识别到“退货、换货”' in dec, dec[:220])
        ck('诉求冲突：默认未确认建单', await page.locator('#draft-submit').is_disabled())
        cb2 = page.locator('#decision-card .confirm-box input')
        ck('诉求冲突：提供人工确认勾选框', await cb2.count() == 1)
        report['allPassed'] = all(s['pass'] for s in report['steps'])
        await browser.close()
    out = ROOT / 'eval' / 'report_conflict_ui_verification.json'
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'allPassed': report['allPassed'], 'passed': sum(1 for s in report['steps'] if s['pass']), 'total': len(report['steps'])}, ensure_ascii=False))
    for s in report['steps']:
        if not s['pass']: print('FAIL', s)
asyncio.run(main())
