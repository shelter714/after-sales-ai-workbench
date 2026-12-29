# 真实 RAG 服务联调记录（v0.7 采集，v0.8 沿用）

> 联调时间：2026-12-29 22:09–22:10（Asia/Shanghai）  
> 联调对象：独立 RAG 仓库 `after-sales-rag-assistant`（GitHub `shelter714/after-sales-rag-assistant`，本地 `/tmp/rag_repo`，commit `6bc0984`）启动的 FastAPI 服务 `http://127.0.0.1:8001`  
> 工作台：`index.html` v0.8（沿用 v0.7 采集的真实 RAG 接口联调记录；本地文件，Chromium 1480×1080），知识服务切到「真实 RAG 接口」，endpoint `http://127.0.0.1:8001`  
> 统一表述：完成工作台与独立 RAG 服务的接口联调，验证检索、引用展示、拒答及失败重试流程，模型生成环节使用本地模拟服务。真实模型接入后，再补充回答质量和延迟数据。

## 0. 先看边界（很重要）

- 本机（vm 与 Windows）**没有 `DEEPSEEK_API_KEY`**。独立 RAG 服务的 `/api/health` 如实返回 `api_key_configured: false`；不配置 key 直接调用 `/api/ask` 会返回 HTTP 500 `没有找到 DEEPSEEK_API_KEY…`。
- 本次联调**真实启动并调用了独立 RAG 服务**：`GET /api/health`、`POST /api/ask`、jieba + TF-IDF 检索、命中片段、引用白名单过滤、数字/条件后校验、拒答/人工确认字段、`citation_details`、`latency_ms`、`query_id` 与日志写入均由真实 RAG 服务执行。
- 因为无 key，**正常回答与“上门维修”拒答的 LLM JSON 由本地 DeepSeek 兼容 HTTP 占位服务（`127.0.0.1:8010`）返回**；占位服务根据真实检索资料返回受控 JSON。它只用于验证“工作台 ↔ 独立 RAG 服务接口 ↔ 展示”的链路与一致性，**不是真实 DeepSeek 模型输出，不能当作真实模型回答质量或引用准确率证据**。
- 服务不可用（端口 8002）为真实连接失败；重试成功后返回的仍是真实 RAG 服务接口响应（LLM 仍为上述本地占位）。

## 1. 联调结果总览

| # | 验证项 | 实际结果 | 耗时 | 证据 |
|---|---|---|---|---|
| 1 | 独立 RAG `/api/health` | HTTP 200，`ok=true`，名称为“售后知识库 RAG 问答助手”，知识库 13 篇文档 / 68 个切片，`api_key_configured=false`，`min_score=0.05` | 请求总耗时 5.6 ms | `health.json`、`screenshots/00_rag_health.png` |
| 2 | 碎屏维修正常回答 | `refused=false`，`need_human=true`，`citations=["KB-009-01","KB-012-06"]`，`top_score=0.468`；引用原文/版本/生效日期完整返回；工作台展示“建议人工确认” | RAG `latency_ms=155`；浏览器从点击到成功态等待 205.6 ms；同问题直接重放 HTTP 159.5 ms（服务 `latency_ms=153`） | `ask_screen_workbench.json`、`ask_screen_direct.json`、`display_match_screen.json`、`screenshots/01_rag_live_success.png` |
| 3 | 知识不足拒答 | 问题“你们支持上门维修吗？”返回 `refused=true`、`need_human=true`、`citations=[]`、`top_score=0.223`、`reason=llm`；工作台进入“知识不足 · 拒答”，展示拒答话术与“已记录知识缺口” | RAG `latency_ms=154` | `ask_refused_workbench.json`、`display_match_refused.json`、`screenshots/02_rag_live_refused.png` |
| 4 | 服务不可用保留会话 + 重试 | endpoint 指向 `127.0.0.1:8002` 时工作台显示“RAG 接口失败：无法连接 RAG 接口：Failed to fetch…”，会话 ID `S-INT-20261229-03` 与 3 条消息保留；改回 8001 点“重试”成功，3 条消息与 session 不变 | 重试浏览器等待 223.3 ms；RAG `latency_ms=157`；重试 `top_score=0.5039` | `service_down_workbench.json`、`retry_success_workbench.json`、`screenshots/03_rag_service_down.png`、`screenshots/04_rag_retry_success.png` |

## 2. 正常回答：碎屏维修

- 会话：repair 示例 `S-20261223-001`；工作台提取的待回答问题为：  
  `我的学伴 S6 学习机屏幕碎了，换屏多少钱？；买了大概半年吧，订单号我找一下，屏幕是孩子摔的。`
- 真实接口返回（摘录）：
  - `refused: false`，`need_human: true`，`citation_ok: true`，`grounding_warnings: []`，`condition_warnings: []`
  - `citations: ["KB-009-01", "KB-012-06"]`
  - `citation_details`：
    - `KB-009-01` · 保外维修价格表 / S6 维修参考价 · 版本 2026.1 · 生效日期 2026-01-01
    - `KB-012-06` · 常见问题 FAQ / 屏幕碎了能只换屏幕吗 · 版本 2026.1 · 生效日期 2026-01-01
  - `top_score: 0.468`，`latency_ms: 155`，`query_id: 20261229-221001-a3bb6830`
- 工作台展示：
  - 话术：学伴 S6 更换屏幕保外维修参考价 399 元（含配件费和人工费），屏幕碎裂属于人为损坏，不在免费保修范围，最终以售后检测结论为准，并索要购买时间和订单号。
  - 内部依据：KB-009-01 与 KB-012-06；引用原文、版本日期、最高相似度 0.47、RAG 耗时 155 ms、标签「RAG 真实接口」与“建议人工确认”均可见。
- 展示一致性核对（`display_match_screen.json`）全部为 `true`：模式标签、待回答问题、话术全文、内部依据全文、引用 ID、引用标题/章节/全文、`need_human` 提示、耗时数字、最高相似度、引用数量标签；同问题直接重放响应与工作台捕获响应逐字段一致（`direct_replay_matches_workbench: true`）。

![碎屏维修真实 RAG 接口成功态](screenshots/01_rag_live_success.png)

## 3. 知识不足：拒答

- 会话：`S-INT-20261229-02`，客户消息：`你们支持上门维修吗？`
- 真实接口返回（摘录）：`refused: true`，`need_human: true`，`citations: []`，`citation_details: []`，`top_score: 0.223`，`latency_ms: 154`，`reason: llm`，`query_id: 20261229-221005-a5efcb1e`。
- 工作台展示：进入“知识不足 · 拒答”状态，隐藏引用区，展示拒答话术与内部依据，显示“已记录知识缺口”，提供复制拒答话术、转人工、手动建单入口。
- 展示一致性核对（`display_match_refused.json`）全部为 `true`：模式标签、拒答态、拒答话术全文、内部依据全文、知识缺口提示，以及接口 `refused=true`、`need_human=true`、`citations=[]`。

![知识不足拒答态](screenshots/02_rag_live_refused.png)

> 说明：`reason=llm` 表示检索命中超过阈值（0.223 ≥ 0.05），由 LLM 占位服务返回拒答 JSON；不是 `low_retrieval_score` 路径。低分直接拒答路径可另用完全无关问题（如“今天天气怎么样”）触发，本次未作为主要场景。

## 4. 服务不可用与重试

- 初始状态：session `S-INT-20261229-03`，3 条消息，endpoint 改为 `http://127.0.0.1:8002`（无服务监听）。
- 点击生成：工作台显示“RAG 接口失败 / 无法连接 RAG 接口：Failed to fetch。请确认已启动独立 RAG 仓库服务并检查地址。”；`state.messages.length` 点击前 3、失败后 3，会话时间线与客户消息仍在页面中；提供“重试”按钮。
- 将 endpoint 改回 `http://127.0.0.1:8001`，点击“重试”：成功返回真实 RAG 服务响应，`latency_ms=157`，`top_score=0.5039`，引用 `KB-009-01`、`KB-012-06`，`need_human=true`；session ID 仍为 `S-INT-20261229-03`，消息数仍为 3。
- 控制台：仅出现一条预期中的 `Failed to load resource: net::ERR_CONNECTION_REFUSED`（来自 8002 不可用测试），没有 `pageerror` 或 JS 报错。

![服务不可用：会话保留，可重试](screenshots/03_rag_service_down.png)

![改回 endpoint 后重试成功](screenshots/04_rag_retry_success.png)

## 5. 如何复跑 / 日后换成真实 DeepSeek 模型

**本次（无 key，本地兼容占位）复跑：**

```bash
# 1) 准备独立 RAG 仓库（commit 6bc0984）与本机 Python 依赖
cd /path/to/after-sales-rag-assistant
pip install jieba   # 本机原先缺 jieba；fastapi/uvicorn/numpy/requests 已有

# 2) 启动本地 DeepSeek 兼容占位 8010（仅联调用，不是真模型）
nohup python3 integration/scripts/local_llm_compat_stub.py > /tmp/deepseek_stub.log 2>&1 &

# 3) 启动真实 RAG 服务 8001；仅把 LLM API 地址指到本地占位
nohup python3 integration/scripts/run_rag_with_stub_llm.py > /tmp/rag_stub_server.log 2>&1 &

# 4) 重新截图/采集响应与一致性核对
python3 integration/scripts/capture_rag_integration.py
```

**有 key 后跑真实模型：**

1. 停掉本地占位与 wrapper，在独立 RAG 仓库配置 `DEEPSEEK_API_KEY`（环境变量或 `.env`）。
2. 直接启动原服务：`python3 -m uvicorn app.server:app --host 127.0.0.1 --port 8001`。
3. 确认 `/api/health` 返回 `api_key_configured: true` 后，用 `capture_rag_integration.py` 重新采集；替换本记录中的模型返回/耗时/引用结果，并移除“LLM 为本地占位”的限制说明。

## 6. 文件索引

| 文件 | 说明 |
|---|---|
| `health.json` | `/api/health` 原始响应、HTTP 状态与耗时 |
| `ask_screen_workbench.json` | 工作台碎屏场景捕获的完整响应、问题、UI 等待时间与渲染文本 |
| `ask_screen_direct.json` | 同问题直接调用 `/api/ask` 的原始响应与耗时（用于重放一致性核对） |
| `ask_refused_workbench.json` | 上门维修拒答场景响应与渲染文本 |
| `display_match_screen.json` / `display_match_refused.json` | 接口响应字段与工作台 DOM 展示逐项核对结果 |
| `service_down_workbench.json` / `retry_success_workbench.json` | 服务不可用与重试恢复记录 |
| `integration_summary.json` | 本次联调整体汇总（环境、边界、结果、控制台输出） |
| `screenshots/00–04*.png` | health 页面截图 + 四张工作台实拍截图 |
| `scripts/` | 本地联调用占位 LLM、RAG wrapper 与 Playwright 采集脚本（占位脚本非真实模型） |