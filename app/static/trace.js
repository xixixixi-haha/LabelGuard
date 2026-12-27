import {state} from './state.js';
import {evaluation} from './api.js';
import {el,modal} from './render.js';

function fold(title) {
  const d=el('details');
  d.append(el('summary',title));
  return d;
}
const tasks={parse:'标签解析',analyze:'单品分析',follow_up:'追问'};
const types={route:'路由',model:'模型',tool:'工具',verify:'核验',fallback:'降级',reuse:'复用'};
const statuses={ok:'完成',skipped:'跳过',error:'失败'};
export async function diagnostics() {
  const log=el('div','','log'), report=el('div');
  for (const run of state.task.traces) {
    const group=fold(tasks[run.task]+' · '+run.request_id);
    if (run.failure) group.append(el('p','客户端记录 · '+run.failure,'error'));
    for (const e of run.trace) {
      const row=el('div');
      row.append(el('strong',types[e.kind]+' · '+e.name),el('p',statuses[e.status]+' · '+e.duration_ms+' ms'));
      if (['program','model'].includes(e.origin)) row.append(el('small','来源 · '+(e.origin==='model'?'模型':'程序')));
      if (e.kind==='verify' && e.status==='error') {
        const reasons=new Set(['invalid_draft','empty_evidence','field_binding','unknown_rule',
          'unsupported_statement','inapplicable_evidence','unsupported_clarification',
          'missing_checks','empty_correction']);
        const [codes,positions='']=(e.detail||'').split(';');
        const safe=codes.split(',').filter(k=>reasons.has(k));
        for (const pair of positions.split(',')) {
          const [n,reason]=pair.split('=');
          if (/^([1-9]|1[0-9]|20)$/.test(n) && reasons.has(reason))
            row.append(el('small','第 '+n+' 条 · '+reason));
        }
        if(safe.length) row.append(el('small','拒绝类别 · '+safe.join('、')));
      }
      if (e.model) row.append(el('small','模型 · '+e.model));
      if (e.usage) {
        const u=e.usage;
        const cost=u.cost===null || u.cost_kind==='unavailable'?'未知':
          (u.cost_kind==='estimated'?'估算 ':'上报 ')+u.cost+' '+(u.currency??'');
        row.append(el('p','输入 '+(u.input_tokens??'未知')+' / 输出 '+(u.output_tokens??'未知')+' Token，费用'+cost));
      }
      group.append(row);
    }
    log.append(group);
  }
  if (!log.children.length) log.append(el('p','当前会话暂无运行记录。'));
  report.textContent='正在读取评测记录…';
  modal('调试与评测',el('h3','当前会话 Trace'),log,el('h3','最近评测'),report);
  try {
    const result=await evaluation();
    if (result===null) report.textContent='尚未评测。';
    else if (result.eval_id && Number.isInteger(result.pair_count)) {
      const details=fold('评测 '+result.eval_id+' · '+result.pair_count+' 对');
      details.append(el('pre',JSON.stringify(result,null,2)));
      report.replaceChildren(details);
    } else report.textContent='评测记录格式异常。';
  } catch { report.textContent='评测记录读取失败，请稍后重试。'; }
}
