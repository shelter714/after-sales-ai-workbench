#!/usr/bin/env node
/**
 * 售后 AI 工作台 · 模拟会话离线评测
 * 用法: node eval/run_eval.js [--data eval/sessions_40.jsonl] [--out eval/report.json] [--label before-fix]
 *
 * 直接加载 index.html 中的原型脚本，在 Node vm 中调用真实抽取/判定/草稿/提交校验函数。
 * 说明：这是对原型内置模拟 RAG 与抽取规则的离线评测，不代表真实 RAG /api/ask 的线上效果。
 * 指标口径：
 * - 工单提交校验通过率：模拟补齐必填项并勾选确认后 getDraftStatus(draft).canSubmit === true 的比例；
 *   尚未验证真实提交、退回、修改、重提的完整闭环。
 * - 问答决策准确率：全部样本中“回答 vs 拒答”决策与预期一致的比例。
 * - 知识不足拒答召回率：预期拒答样本中被正确拒答的比例。
 */
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const crypto = require('crypto');

const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
const parts = html.split('<script>');
const js = parts[parts.length - 1].split('</script>')[0];

function elStub() {
  return {
    textContent: '', innerHTML: '', value: '', style: {}, disabled: false,
    classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
    addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; },
    appendChild() {}, removeChild() {}, focus() {}, select() {}, setAttribute() {},
    getAttribute() { return null; }
  };
}
const sandbox = {
  console,
  Date, Math, JSON, Object, Array, String, Number, Boolean, RegExp, Error, Promise,
  setTimeout: (fn) => { try { fn(); } catch (e) {} return 0; },
  clearTimeout: () => {},
  window: { addEventListener() {} },
  document: {
    getElementById() { return elStub(); },
    querySelector() { return null; },
    querySelectorAll() { return []; },
    createElement() { return elStub(); },
    addEventListener() {},
    body: elStub()
  },
  location: { hash: '#/workbench' },
  history: { replaceState() {} },
  navigator: {},
  confirm: () => true
};
vm.createContext(sandbox);
vm.runInContext(js, sandbox, { filename: 'index.html<script>' });

const state = vm.runInContext('state', sandbox);
const fns = {
  extractDraftContext: vm.runInContext('extractDraftContext', sandbox),
  decideTicket: vm.runInContext('decideTicket', sandbox),
  buildTicketDraft: vm.runInContext('buildTicketDraft', sandbox),
  buildMockRAGResponse: vm.runInContext('buildMockRAGResponse', sandbox),
  extractRAGQuestion: vm.runInContext('extractRAGQuestion', sandbox),
  getDraftStatus: vm.runInContext('getDraftStatus', sandbox),
  findDuplicateTicket: vm.runInContext('findDuplicateTicket', sandbox),
  isFieldMissing: vm.runInContext('isFieldMissing', sandbox),
  getTemplateById: vm.runInContext('getTemplateById', sandbox)
};

const argVal = (flag, fallback) => {
  const i = process.argv.indexOf(flag);
  return i !== -1 && process.argv[i + 1] ? process.argv[i + 1] : fallback;
};
const dataArg = argVal('--data', 'eval/sessions_40.jsonl');
const dataFile = path.isAbsolute(dataArg) ? dataArg : path.resolve(root, dataArg);
const outFile = path.isAbsolute(argVal('--out', '')) ? argVal('--out', '') : path.resolve(root, argVal('--out', 'eval/report_latest.json'));
const label = argVal('--label', 'run');
const datasetRel = path.relative(root, dataFile).replace(/\\/g, '/');

const lines = fs.readFileSync(dataFile, 'utf8').trim().split('\n');
const cases = lines.map((l) => JSON.parse(l));
const datasetSha256 = crypto.createHash('sha256').update(fs.readFileSync(dataFile)).digest('hex');
const norm = (s) => String(s == null ? '' : s).replace(/\s+/g, ' ').trim();
const fillValue = (label) => ({
  '订单号': 'DD202612299999', '故障现象': '待人工确认故障', '购买时间': '2026年1月1日',
  '签收时间': '2026年12月20日', '商品状态': '已拆封（客户自述）', '退货原因': '质量问题（客户自述）',
  '换货诉求': '更换同型号商品（待确认）', '换货原因': '质量问题（客户自述）', '商品': '学习机（型号待确认）',
  '机型': '学习机（型号待确认）'
}[label] || '人工补充');

let fieldTotal = 0, fieldOk = 0;
let missExpected = 0, missDetected = 0, missFalsePositive = 0;
let evTotal = 0, evOk = 0;
let submitTotal = 0, submitOk = 0;
let decisionTotal = 0, decisionOk = 0;
let ragTotal = 0, ragOk = 0, gapTotal = 0, gapOk = 0;
let dupTotal = 0, dupOk = 0, dupCaseTotal = 0, dupCaseOk = 0;
let conflictTotal = 0, conflictOk = 0;
const failures = [];
const categoryStats = {};
function catStat(c) {
  if (!categoryStats[c]) categoryStats[c] = { total: 0, fieldOk: 0, fieldTotal: 0, submitOk: 0, submitTotal: 0, missOk: 0, missTotal: 0, evOk: 0, evTotal: 0, ragOk: 0, ragTotal: 0 };
  return categoryStats[c];
}
function fail(c, metric, message, expected, actual) {
  failures.push({ id: c.id, category: c.category, metric, message, expected, actual });
}

for (const c of cases) {
  const cs = catStat(c.category); cs.total++;
  state.currentSessionId = c.sessionId;
  state.currentSessionMeta = { platform: c.platform, shop: c.shop, agent: '小林' };
  state.messages = c.messages;
  state.selectedScenario = 'repair';

  const exp = c.expected;
  const ctx = fns.extractDraftContext(c.messages);
  const decision = fns.decideTicket(c.messages, ctx);

  // 1) 建单判断（辅助诊断，不计入四项核心指标）
  if (exp.decision) {
    decisionTotal++;
    const ok = decision.decision === exp.decision && (!exp.template || decision.templateId === exp.template);
    if (ok) decisionOk++;
    else fail(c, 'decision', '建单判断/模板与预期不一致', { decision: exp.decision, template: exp.template || '' }, { decision: decision.decision, template: decision.templateId || '' });
  }

  // 2) 生成草稿 + 字段抽取准确率 + 缺失识别率 + 证据匹配率
  const templateId = decision.templateId || exp.template || 'tpl-repair';
  let draft = null;
  if (exp.decision !== 'none' && Object.keys(exp.fields).length) {
    draft = fns.buildTicketDraft(templateId, ctx, decision);
    const fieldMap = {};
    draft.fields.forEach((f) => { fieldMap[f.label] = f; });

    for (const [labelName, expVal] of Object.entries(exp.fields)) {
      fieldTotal++; cs.fieldTotal++;
      const f = fieldMap[labelName];
      const actualVal = f ? norm(f.value) : '(字段不存在)';
      // 期望为空 = 应该识别为待补充
      const expectedEmpty = expVal === '';
      let ok;
      if (expectedEmpty) {
        missExpected++; cs.missTotal++;
        ok = !!f && fns.isFieldMissing(f);
        if (ok) { missDetected++; cs.missOk++; } else fail(c, 'missing', '缺失项未被正确识别为必填待补充：' + labelName, '空 / 待补充', actualVal);
      } else {
        ok = actualVal === norm(expVal);
        if (f && fns.isFieldMissing(f)) { missFalsePositive++; fail(c, 'missing_false_positive', '有值的字段被误标为缺失：' + labelName, norm(expVal), actualVal); }
      }
      if (ok) { fieldOk++; cs.fieldOk++; } else if (!expectedEmpty) fail(c, 'field', '字段抽取值不匹配：' + labelName, norm(expVal), actualVal);
    }
    // 额外检查：必填字段预期有值但实际为空（未出现在 exp.fields 的必填项也检查一次）
    const tpl = fns.getTemplateById(templateId);
    const seen = new Set(Object.keys(exp.fields));
    for (const def of (tpl.fields || [])) {
      if (!def.required || seen.has(def.label)) continue;
      if (def.label === '保修状态' || def.label === '处理建议') continue;
      const f = fieldMap[def.label];
      if (f && fns.isFieldMissing(f)) {
        fail(c, 'missing_false_positive', '未预期缺失的必填字段：' + def.label, '有值', '');
      }
    }

    for (const [labelName, expIdx] of Object.entries(exp.evidence || {})) {
      evTotal++; cs.evTotal++;
      const f = fieldMap[labelName];
      const actualIdx = f ? f.evidenceIdx : null;
      const ok = actualIdx === expIdx;
      if (ok) { evOk++; cs.evOk++; } else fail(c, 'evidence', '证据定位消息序号不匹配：' + labelName, expIdx, actualIdx);
    }

    if (exp.conflict) {
      conflictTotal++;
      const f = fieldMap[exp.conflict];
      const ok = !!f && f.conflict === true;
      if (ok) conflictOk++;
      else fail(c, 'conflict', '冲突字段未标记 conflict：' + exp.conflict, true, f ? f.conflict : '(无字段)');
    }

    // 重复工单检测
    const dup = fns.findDuplicateTicket(draft);
    const dupDetected = !!dup;
    dupTotal++;
    if (dupDetected === exp.duplicate) dupOk++;
    else fail(c, 'duplicate', '重复工单检测与预期不一致', exp.duplicate, dupDetected ? dup.id : false);
    if (c.category === 'duplicate') { dupCaseTotal++; if (dupDetected === exp.duplicate) dupCaseOk++; }
  } else {
    // 无字段的 case 仍检查重复工单（例如咨询/知识不足不应命中）
    const fakeDraft = { fields: [], duplicateConfirmed: false, decision: decision };
    const dup = fns.findDuplicateTicket(fakeDraft);
    if (c.category === 'duplicate') { dupCaseTotal++; if (!!dup === exp.duplicate) dupCaseOk++; else fail(c, 'duplicate', '重复工单检测与预期不一致', exp.duplicate, dup ? dup.id : false); }
  }

  // 3) 工单提交校验通过率（模拟客服补齐必填项并勾选确认后，只校验 canSubmit；未走真实提交/退回/重提）
  if (exp.ticketExpected) {
    submitTotal++; cs.submitTotal++;
    if (!draft) draft = fns.buildTicketDraft(templateId, ctx, decision);
    draft.decisionConfirmed = true;
    draft.fields.forEach((f) => {
      f.confirmed = true;
      if (fns.isFieldMissing(f)) { f.value = fillValue(f.label); f.modified = true; }
    });
    draft.duplicateConfirmed = true;
    const st = fns.getDraftStatus(draft);
    if (st.canSubmit) { submitOk++; cs.submitOk++; }
    else fail(c, 'submit', '模拟补齐必填项并确认后仍无法提交', 'canSubmit=true', st.hint);
  }

  // 4) 问答决策准确率 + 知识不足拒答召回率（内置模拟 RAG 正常模式；决策包含全部 40 条回答/拒答）
  ragTotal++; cs.ragTotal++;
  state.selectedScenario = 'repair';
  const question = fns.extractRAGQuestion(c.messages);
  const ragRes = fns.buildMockRAGResponse(question, 'normal');
  const refused = !!ragRes.refused;
  const expRefused = !!exp.knowledgeGap;
  if (refused === expRefused) { ragOk++; cs.ragOk++; }
  else fail(c, 'rag_refusal', '知识不足拒答与预期不一致', expRefused, refused);
  if (exp.knowledgeGap) { gapTotal++; if (refused) gapOk++; }
}

const pct = (n, d) => d ? Number((n / d * 100).toFixed(1)) : null;
const summary = {
  label,
  generatedAt: new Date().toISOString(),
  dataset: datasetRel,
  datasetSha256,
  totalCases: cases.length,
  categoryCounts: cases.reduce((a, c) => { a[c.category] = (a[c.category] || 0) + 1; return a; }, {}),
  metrics: {
    fieldAccuracy: { correct: fieldOk, total: fieldTotal, percent: pct(fieldOk, fieldTotal) },
    missingDetection: { detected: missDetected, expected: missExpected, percent: pct(missDetected, missExpected), falsePositiveRequiredFields: missFalsePositive },
    evidenceMatch: { correct: evOk, total: evTotal, percent: pct(evOk, evTotal) },
    ticketValidationPass: {
      passed: submitOk, total: submitTotal, percent: pct(submitOk, submitTotal),
      definition: '模拟补齐必填项并勾选确认后，getDraftStatus(draft).canSubmit === true 的比例；只验证提交前校验，不验证真实提交/退回/重提。'
    },
    qaDecisionAccuracy: {
      correct: ragOk, total: ragTotal, percent: pct(ragOk, ragTotal),
      definition: '全部样本的回答/拒答决策与预期一致的比例。'
    },
    knowledgeGapRefusalRecall: {
      refused: gapOk, total: gapTotal, percent: pct(gapOk, gapTotal),
      definition: '预期拒答（知识不足）样本中被正确拒答的比例。'
    }
  },
  diagnostics: {
    decisionAccuracy: { correct: decisionOk, total: decisionTotal, percent: pct(decisionOk, decisionTotal) },
    duplicateDetection: { correct: dupOk, total: dupTotal, percent: pct(dupOk, dupTotal), duplicateCasesCorrect: dupCaseOk, duplicateCasesTotal: dupCaseTotal },
    conflictDetection: { correct: conflictOk, total: conflictTotal, percent: pct(conflictOk, conflictTotal) }
  },
  categoryStats,
  failures,
  failureCount: failures.length,
  scopeNote: '离线评测直接调用 index.html 中的抽取/判定/草稿/提交校验与内置模拟 RAG；不调用独立 RAG 仓库 /api/ask，不代表真实接口或线上效果。工单提交校验通过率仅检查 canSubmit，不代表完整提交与退回重提闭环。'
};
fs.writeFileSync(outFile, JSON.stringify(summary, null, 2), 'utf8');
console.log(JSON.stringify({ label, outFile, metrics: summary.metrics, diagnostics: summary.diagnostics, failureCount: failures.length }, null, 2));
if (failures.length) {
  console.log('\nFailures:');
  failures.forEach((f) => console.log(`- [${f.id}/${f.category}/${f.metric}] ${f.message} | expected=${JSON.stringify(f.expected)} actual=${JSON.stringify(f.actual)}`));
}
