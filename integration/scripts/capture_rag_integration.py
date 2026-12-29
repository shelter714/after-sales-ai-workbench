# 联调取证脚本：加载本地 index.html，调用真实 RAG 服务 127.0.0.1:8001，保存响应/截图/一致性核对到 integration/。
# 依赖：独立 RAG 服务与本地兼容 LLM 占位服务已启动；chromium 路径按本机环境调整。
import asyncio, json, time, re, sys
from pathlib import Path
import requests
from playwright.async_api import async_playwright

ROOT = Path('/home/user/Doubao/chats/38460653988988674/项目03-售后AI工作台')
OUT = ROOT / 'integration'
SHOTS = OUT / 'screenshots'
SHOTS.mkdir(parents=True, exist_ok=True)
URL = (ROOT / 'index.html').as_uri()
BASE = 'http://127.0.0.1:8001'

def norm(s):
    return re.sub(r'\s+', ' ', '' if s is None else str(s)).strip()

def save_json(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')

async def main():
    records = {}
    # 1) health via real endpoint
    t0 = time.perf_counter()
    r = requests.get(BASE + '/api/health', timeout=5)
    wall_ms = round((time.perf_counter() - t0) * 1000, 1)
    health = r.json()
    save_json('health.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'url': BASE + '/api/health', 'http_status': r.status_code, 'wall_ms': wall_ms, 'body': health})
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path='/usr/local/bin/chromium', args=['--no-sandbox'])
        page = await browser.new_page(viewport={'width': 1480, 'height': 1080})
        errs = []
        page.on('console', lambda m: errs.append('console:' + m.type + ':' + m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: errs.append('pageerror:' + str(e)))
        hp = await browser.new_page(viewport={'width': 900, 'height': 520})
        await hp.goto(BASE + '/api/health')
        await hp.wait_for_timeout(300)
        await hp.screenshot(path=str(SHOTS / '00_rag_health.png'))
        await hp.close()

        await page.goto(URL)
        await page.wait_for_timeout(300)
        await page.select_option('#rag-mode', 'live')
        await page.fill('#rag-endpoint', BASE)
        await page.locator('#rag-endpoint').dispatch_event('change')
        await page.wait_for_timeout(200)
        await page.wait_for_timeout(2350)
        await page.select_option('#demo-scenario', 'repair')
        await page.get_by_role('button', name='加载场景并生成话术').click()
        t0 = time.perf_counter()
        await page.wait_for_function("state.genState === 'success'", timeout=8000)
        ui_ms = round((time.perf_counter() - t0) * 1000, 1)
        await page.wait_for_timeout(200)
        resp = await page.evaluate('state.ragResponse')
        question = await page.evaluate('state.ragQuestion')
        body = await page.locator('#ai-body').inner_text()
        messages = await page.evaluate('state.messages')
        sid = await page.evaluate('state.currentSessionId')
        await page.wait_for_timeout(2350)
        await page.screenshot(path=str(SHOTS / '01_rag_live_success.png'))
        save_json('ask_screen_workbench.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'endpoint': BASE + '/api/ask', 'session_id': sid, 'question': question, 'ui_wait_ms': ui_ms, 'response': resp, 'ai_body_text': body})

        nb = norm(body)
        rb = resp
        matcher = {
            'mode_tag_live': 'RAG 真实接口' in nb,
            'question_shown': norm(question) in nb,
            'customer_reply_exact': norm(rb['customer_reply']) in nb,
            'internal_basis_exact': norm(rb['internal_basis']) in nb,
            'citation_ids_shown': all(c in nb for c in rb['citations']),
            'citation_texts_shown': all(norm(c.get('text', '').split('\n', 1)[-1]) in nb and norm(c.get('title', '')) in nb and norm(c.get('section', '')) in nb for c in rb.get('citation_details', [])),
            'need_human_tip': ('建议人工确认' in nb) == bool(rb['need_human']),
            'latency_shown': f"{rb['latency_ms']} ms" in nb,
            'top_score_shown': f"{rb['top_score']:.2f}" in nb,
            'citation_count_label': f"命中引用：{len(rb['citations'])} 条" in nb,
        }
        # direct API replay with exact question for wall-clock and reproducibility
        t0 = time.perf_counter()
        rr = requests.post(BASE + '/api/ask', json={'question': question, 'top_k': 5}, timeout=10)
        direct_wall = round((time.perf_counter() - t0) * 1000, 1)
        direct = rr.json()
        save_json('ask_screen_direct.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'url': BASE + '/api/ask', 'request': {'question': question, 'top_k': 5}, 'http_status': rr.status_code, 'wall_ms': direct_wall, 'response': direct})
        replay_same = all(norm(direct.get(k)) == norm(rb.get(k)) for k in ('question', 'customer_reply', 'internal_basis', 'refused', 'need_human', 'citations')) and [c['chunk_id'] for c in direct.get('citation_details', [])] == [c['chunk_id'] for c in rb.get('citation_details', [])]
        matcher['direct_replay_matches_workbench'] = bool(replay_same)
        records['screen_success'] = {'match': matcher, 'latency_ms': rb['latency_ms'], 'ui_wait_ms': ui_ms, 'direct_wall_ms': direct_wall, 'top_score': rb['top_score'], 'citations': rb['citations'], 'need_human': rb['need_human']}
        save_json('display_match_screen.json', {'expected_response': {k: rb.get(k) for k in ('question','refused','need_human','customer_reply','internal_basis','citations','latency_ms','top_score')}, 'workbench_dom_text': body, 'checks': matcher})

        # 2) refused via real endpoint + local compat LLM
        await page.evaluate("startSession([{sender:'customer', text:'你们支持上门维修吗？'}], {sessionId:'S-INT-20261229-02', platform:'抖音', shop:'学伴旗舰店', agent:'小林'}, 'consult'); render();")
        await page.wait_for_timeout(200)
        await page.locator('#gen-btn').click()
        await page.wait_for_function("state.genState === 'refused'", timeout=8000)
        await page.wait_for_timeout(200)
        rresp = await page.evaluate('state.ragResponse')
        rq = await page.evaluate('state.ragQuestion')
        rbody = await page.locator('#ai-body').inner_text()
        await page.wait_for_timeout(2350)
        await page.screenshot(path=str(SHOTS / '02_rag_live_refused.png'))
        save_json('ask_refused_workbench.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'endpoint': BASE + '/api/ask', 'session_id': 'S-INT-20261229-02', 'question': rq, 'response': rresp, 'ai_body_text': rbody})
        rn = norm(rbody)
        rmatch = {
            'mode_tag_live': 'RAG 真实接口' in rn,
            'refused_state_shown': '知识不足 · 拒答' in rn,
            'customer_reply_exact': norm(rresp['customer_reply']) in rn,
            'internal_basis_exact': norm(rresp['internal_basis']) in rn,
            'gap_recorded': '已记录知识缺口' in rn,
            'api_refused_true': bool(rresp['refused']),
            'api_need_human_true': bool(rresp['need_human']),
            'api_citations_empty': rresp['citations'] == [],
        }
        save_json('display_match_refused.json', {'expected_response': {k: rresp.get(k) for k in ('question','refused','need_human','customer_reply','internal_basis','citations','latency_ms','top_score')}, 'workbench_dom_text': rbody, 'checks': rmatch})
        records['refused'] = {'match': rmatch, 'latency_ms': rresp['latency_ms'], 'refused': rresp['refused'], 'need_human': rresp['need_human']}

        # 3) service unavailable -> session preserved -> retry succeeds
        await page.evaluate("startSession([{sender:'customer', text:'我的学伴 S6 学习机屏幕碎了，换屏多少钱？'},{sender:'agent', text:'请问是什么原因造成的？'},{sender:'customer', text:'买了大概半年，屏幕是孩子摔的。'}], {sessionId:'S-INT-20261229-03', platform:'抖音', shop:'学伴旗舰店', agent:'小林'}, 'repair'); render();")
        await page.wait_for_timeout(200)
        await page.fill('#rag-endpoint', 'http://127.0.0.1:8002')
        await page.locator('#rag-endpoint').dispatch_event('change')
        await page.wait_for_timeout(200)
        msg_before = await page.evaluate('state.messages.length')
        await page.locator('#gen-btn').click()
        await page.wait_for_function("state.genState === 'error'", timeout=8000)
        await page.wait_for_timeout(200)
        err_text = await page.locator('#ai-body').inner_text()
        await page.wait_for_timeout(2350)
        await page.screenshot(path=str(SHOTS / '03_rag_service_down.png'))
        msg_after_err = await page.evaluate('state.messages.length')
        save_json('service_down_workbench.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'endpoint_used': 'http://127.0.0.1:8002', 'session_id': 'S-INT-20261229-03', 'messages_before': msg_before, 'messages_after_error': msg_after_err, 'error_text': err_text, 'rag_error': await page.evaluate('state.ragError')})
        # retry after restoring endpoint
        await page.fill('#rag-endpoint', BASE)
        await page.locator('#rag-endpoint').dispatch_event('change')
        await page.wait_for_timeout(200)
        t0 = time.perf_counter()
        await page.get_by_role('button', name='重试').click()
        await page.wait_for_function("state.genState === 'success'", timeout=8000)
        retry_wait = round((time.perf_counter() - t0) * 1000, 1)
        await page.wait_for_timeout(200)
        retry_resp = await page.evaluate('state.ragResponse')
        retry_body = await page.locator('#ai-body').inner_text()
        msg_after_retry = await page.evaluate('state.messages.length')
        sid_after = await page.evaluate('state.currentSessionId')
        await page.wait_for_timeout(2350)
        await page.screenshot(path=str(SHOTS / '04_rag_retry_success.png'))
        rnb = norm(retry_body)
        retry_checks = {
            'session_id_preserved': sid_after == 'S-INT-20261229-03',
            'messages_preserved': msg_before == msg_after_err == msg_after_retry,
            'retry_success': bool(retry_resp and not retry_resp.get('refused')),
            'reply_shown': norm(retry_resp['customer_reply']) in rnb,
            'need_human_tip': '建议人工确认' in rnb,
        }
        save_json('retry_success_workbench.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'endpoint': BASE + '/api/ask', 'session_id': sid_after, 'messages_before': msg_before, 'messages_after_error': msg_after_err, 'messages_after_retry': msg_after_retry, 'ui_wait_ms': retry_wait, 'response': retry_resp, 'ai_body_text': retry_body, 'checks': retry_checks})
        records['retry'] = {'checks': retry_checks, 'latency_ms': retry_resp['latency_ms']}
        records['console_errors'] = errs
        save_json('integration_summary.json', {'captured_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'service': '独立 RAG 服务 /tmp/rag_repo（commit 6bc0984）FastAPI 127.0.0.1:8001', 'llm_boundary': '本机无 DEEPSEEK_API_KEY；/api/ask 的检索、后校验、HTTP 响应由真实 RAG 服务执行，LLM 返回由本地 DeepSeek 兼容占位 127.0.0.1:8010 提供，非真实 DeepSeek 模型生成。', 'health': health, 'records': records})
        await browser.close()
    print(json.dumps(records, ensure_ascii=False, indent=2))

asyncio.run(main())
