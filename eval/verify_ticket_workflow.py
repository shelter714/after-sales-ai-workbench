#!/usr/bin/env python3
"""v0.8 工单完整流程验证：实际提交 → 主管退回 → 客服修改 → 重新提交。
用法: python3 eval/verify_ticket_workflow.py [--out eval/report_workflow_verification.json]
依赖: playwright + 本机 chromium（file:// 加载 index.html，不依赖外部服务）。
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
URL = (ROOT / 'index.html').as_uri()
DEFAULT_OUT = ROOT / 'eval' / 'report_workflow_verification.json'

def args():
    p = argparse.ArgumentParser()
    p.add_argument('--out', default=str(DEFAULT_OUT))
    return p.parse_args()

async def main():
    a = args()
    exe = '/usr/local/bin/chromium' if os.path.exists('/usr/local/bin/chromium') else None
    report = {'url': URL, 'steps': [], 'allPassed': False}
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=exe, args=['--no-sandbox'])
        page = await browser.new_page(viewport={'width': 1440, 'height': 1000})
        console_errors = []
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: console_errors.append(str(e)))
        await page.goto(URL)
        await page.wait_for_timeout(300)

        def check(name, expected, actual):
            ok = expected == actual
            report['steps'].append({'step': name, 'pass': ok, 'expected': expected, 'actual': actual})
            return ok

        # 1) 生成草稿并实际提交
        await page.select_option('#demo-scenario', 'repair')
        await page.get_by_role('button', name='加载场景并生成话术').click()
        await page.wait_for_timeout(1000)
        await page.get_by_role('button', name='生成工单草稿').click()
        await page.wait_for_timeout(300)
        check('草稿抽屉打开', True, await page.locator('#ticket-drawer').count() == 1)
        # 勾选所有需确认字段，并补齐缺失订单号
        cbs = page.locator('.field-row .confirm-box input')
        for i in range(await cbs.count()):
            if not await cbs.nth(i).is_checked():
                await cbs.nth(i).check()
        order_inp = page.locator('.field-row[data-idx="3"] input.input')
        check('订单号初始为空（必填缺失）', '', await order_inp.input_value())
        await order_inp.fill('DD202612230001')
        await page.wait_for_timeout(150)
        check('补齐确认后提交按钮可用', True, not await page.locator('#draft-submit').is_disabled())
        before_metrics = await page.evaluate('computeDashboardMetrics()')
        before_metrics = {'onceCount': before_metrics['onceCount'], 'submittedCount': before_metrics['submittedCount']}
        await page.locator('#draft-submit').click()
        await page.wait_for_timeout(450)
        ticket_id = await page.evaluate('state.lastTicket && state.lastTicket.id')
        t_submit = await page.evaluate("(id) => { const t = state.tickets.find(x => x.id === id); return t ? {id:t.id,status:t.status,agent:t.agent,fields:t.fields,history:t.history,modified:t.modified} : null; }", ticket_id)
        events_submit = await page.evaluate("state.events.filter(e => e.type === 'ticket_submitted' || e.type === 'session_ended').map(e => ({type:e.type,ticketId:e.ticketId,endedBy:e.endedBy}))")
        check('实际提交后生成工单', True, bool(ticket_id) and t_submit is not None)
        check('提交后工单状态=待处理', '待处理', t_submit and t_submit['status'])
        check('记录 ticket_submitted 事件', True, any(e['type'] == 'ticket_submitted' and e.get('ticketId') == ticket_id for e in events_submit))
        check('提交后自动结束会话', True, any(e['type'] == 'session_ended' and e.get('endedBy') == 'ticket_submitted' for e in events_submit))

        # 2) 主管退回
        await page.select_option('#role-select', 'supervisor')
        await page.wait_for_timeout(500)
        await page.evaluate("location.hash = '#/tickets'")
        await page.wait_for_timeout(350)
        await page.locator('tr', has_text=ticket_id).first.click()
        await page.wait_for_timeout(300)
        check('主管打开工单详情', True, await page.locator('.modal').count() == 1)
        await page.get_by_role('button', name='退回修改').click()
        await page.wait_for_timeout(250)
        await page.select_option('#return-reason-select', '处理方案与知识库政策不一致')
        await page.fill('#return-note', '请核对处理建议并补充检测说明')
        await page.get_by_role('button', name='确认退回').click()
        await page.wait_for_timeout(400)
        t_return = await page.evaluate("(id) => { const t = state.tickets.find(x => x.id === id); return {status:t.status,returnReason:t.returnReason,history:t.history}; }", ticket_id)
        events_return = await page.evaluate("state.events.filter(e => e.type === 'ticket_returned').map(e => ({ticketId:e.ticketId,reason:e.reason}))")
        check('退回后状态=已退回', '已退回', t_return['status'])
        check('退回原因已保存', '处理方案与知识库政策不一致：请核对处理建议并补充检测说明', t_return['returnReason'])
        check('退回后操作记录含退回工单', True, any('退回工单' in str(h.get('action', '')) for h in t_return['history']))
        check('记录 ticket_returned 事件', True, any(e.get('ticketId') == ticket_id for e in events_return))
        check('退回后详情页显示退回原因', True, '主管已退回' in await page.locator('.modal').inner_text())
        await page.locator('.modal-head button').last.click()
        await page.wait_for_timeout(200)

        # 3) 客服修改并重新提交
        await page.select_option('#role-select', 'agent')
        await page.wait_for_timeout(450)
        await page.evaluate("location.hash = '#/tickets'")
        await page.wait_for_timeout(350)
        await page.locator('tr', has_text=ticket_id).first.click()
        await page.wait_for_timeout(300)
        check('客服打开已退回工单可编辑', True, await page.locator('.ticket-edit').count() > 0)
        new_advice = '先核对购买凭证与检测结果；屏幕碎裂按保外维修处理，参考价 399 元（含人工费），最终以检测结论为准（已核对政策）。'
        await page.locator('.ticket-edit[data-field="处理建议"]').fill(new_advice)
        await page.get_by_role('button', name='修改并重新提交').click()
        await page.wait_for_timeout(450)
        t_resub = await page.evaluate("(id) => { const t = state.tickets.find(x => x.id === id); return {status:t.status,fields:t.fields,history:t.history,modified:t.modified,onceCorrect:isTicketOnceCorrect(t),hasReturn:ticketHasReturn(t)}; }", ticket_id)
        events_resub = await page.evaluate("state.events.filter(e => e.type === 'ticket_resubmitted').map(e => ({ticketId:e.ticketId,changedFields:e.changedFields}))")
        after_metrics = await page.evaluate('computeDashboardMetrics()')
        after_metrics = {'onceCount': after_metrics['onceCount'], 'submittedCount': after_metrics['submittedCount']}
        check('重提后状态回到待处理', '待处理', t_resub['status'])
        check('修改后的处理建议已保存', new_advice, t_resub['fields'].get('处理建议'))
        check('重提操作记录含修改字段', True, any('修改后重新提交' in str(h.get('action', '')) and '处理建议' in str(h.get('note', '')) for h in t_resub['history']))
        check('记录 ticket_resubmitted 事件且含 changedFields', True, any(e.get('ticketId') == ticket_id and '处理建议' in (e.get('changedFields') or []) for e in events_resub))
        check('重提工单不计入“一次填对”', True, t_resub['onceCorrect'] is False and t_resub['hasReturn'] is True)
        check('提交工单总数+1', before_metrics['submittedCount'] + 1, after_metrics['submittedCount'])
        check('一次填对数不因该退回重提工单增加', before_metrics['onceCount'], after_metrics['onceCount'])
        report['ticketId'] = ticket_id
        report['states'] = {
            'afterSubmit': {'status': t_submit['status'], 'agent': t_submit['agent'], 'fields': t_submit['fields'], 'history': t_submit['history']},
            'afterReturn': t_return,
            'afterResubmit': {'status': t_resub['status'], 'fields': t_resub['fields'], 'history': t_resub['history'], 'onceCorrect': t_resub['onceCorrect']},
            'events': {'submit': events_submit, 'return': events_return, 'resubmit': events_resub},
            'metricsBefore': before_metrics, 'metricsAfter': after_metrics
        }
        report['consoleErrors'] = console_errors
        check('无控制台错误', [], console_errors)
        report['allPassed'] = all(s['pass'] for s in report['steps'])
        await browser.close()
    out = Path(a.out)
    if not out.is_absolute():
        out = ROOT / out
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'allPassed': report['allPassed'], 'passed': sum(1 for s in report['steps'] if s['pass']), 'total': len(report['steps']), 'ticketId': report.get('ticketId'), 'out': str(out)}, ensure_ascii=False))
    for s in report['steps']:
        if not s['pass']:
            print('FAIL', s)

if __name__ == '__main__':
    asyncio.run(main())
