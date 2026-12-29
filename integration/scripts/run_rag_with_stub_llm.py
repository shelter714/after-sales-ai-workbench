# 启动独立 RAG 仓库真实 FastAPI 服务（127.0.0.1:8001），仅将 LLM HTTP 地址指向本地兼容占位。
# /api/health 仍如实显示 api_key_configured=false；/api/ask 的检索、后校验、拒答、耗时均由真实 RAG 服务执行。
import sys
sys.path.insert(0, '/tmp/rag_repo')
import app.rag as rag
rag.API_URL = 'http://127.0.0.1:8010/chat/completions'
from app.server import app
# health 的 get_api_key 保留原始实现（显示 false）；仅 /api/ask 的 call_llm 使用本地兼容占位
rag.get_api_key = lambda: 'local-stub-key'
import uvicorn
uvicorn.run(app, host='127.0.0.1', port=8001)
