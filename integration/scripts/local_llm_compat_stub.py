# 仅用于联调的本地 DeepSeek 兼容 HTTP 占位服务：返回受控 JSON，不是真实 DeepSeek 模型。
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class H(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(n).decode('utf-8'))
        user = body['messages'][-1]['content']
        q = user.split('【客服问题】', 1)[-1].split('【检索资料】', 1)[0].strip()
        if '上门维修' in q:
            data = {
                "refused": True,
                "need_human": True,
                "customer_reply": "抱歉，知识库目前没有关于上门维修的明确说明，无法确认是否支持。我帮您转接售后专员进一步确认，请稍等。",
                "internal_basis": "知识库仅说明上门取件与寄修流程，未覆盖上门维修，按规则拒答并转人工。",
                "citations": []
            }
        elif '屏' in q:
            data = {
                "refused": False,
                "need_human": True,
                "customer_reply": "您好，学伴 S6 更换屏幕的保外维修参考价是 399 元，价格已包含配件费和人工费；屏幕碎裂属于人为损坏，不在免费保修范围内，最终以售后检测结论为准。请问方便提供一下购买时间和订单号吗？",
                "internal_basis": "依据 KB-009-01 保外维修价格表（S6 换屏 399 元）与 KB-012-06 屏幕碎裂 FAQ；涉及保外费用，按规则标记 need_human=true，由客服人工确认后发送。",
                "citations": ["KB-009-01", "KB-012-06"]
            }
        else:
            data = {
                "refused": True,
                "need_human": True,
                "customer_reply": "抱歉，当前知识库没有覆盖这个问题，我帮您转接售后专员进一步确认。",
                "internal_basis": "本地联调占位模型：该问题未配置受控回复，按拒答处理。",
                "citations": []
            }
        time.sleep(0.15)
        out = {
            "id": "chatcmpl-local-compat",
            "object": "chat.completion",
            "model": "deepseek-flash",
            "choices": [{"index": 0, "message": {"role": "assistant", "content": json.dumps(data, ensure_ascii=False)}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        }
        b = json.dumps(out, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)
    def log_message(self, *args):
        pass

if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 8010), H).serve_forever()
