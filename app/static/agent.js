import {state,uid,invalidate,routeFor,busy} from './state.js';
import {analyze,RequestProblem} from './api.js';

function history(t,turn) {
  return t.messages.filter(m => m!==turn && m.result).slice(-3).flatMap(m => {
    const answer=m.result.claims[0]?.text || m.result.clarifications[0]?.question;
    const records=[];
    if (m.text) records.push({role:'user',content:m.text});
    if (answer) records.push({role:'assistant',content:answer});
    return records;
  });
}

function context(id) {
  const p=state.profiles.find(p => p.profile_id===id);
  if (!p) throw new RequestProblem('成员档案已变化，请重新选择。');
  const {profile_id,allergen_focus,ingredient_focus,nutrition_focus}=p;
  return {profile_id,allergen_focus,ingredient_focus,nutrition_focus};
}

export async function runAgent(paint,turn={}) {
  const t=state.task;
  if (busy()) return;
  const route=routeFor(t,turn.text || '');
  if (!route) { t.error='请先点＋添加食品标签，再发送问题。'; paint(); return; }
  invalidate(t);
  t.route=route;
  if (!t.messages.includes(turn)) t.messages.push(turn);
  t.retry=null;
  delete turn.failure;
  t.error=t.note='';
  const labels=[t.products.A.label];
  const job={session_id:t.session_id,id:uid(),generation:t.generation,controller:new AbortController(),turn};
  job.started=turn.parseInfo?.started ?? performance.now();
  t.analysis=job;
  const live=() => state.task.session_id===job.session_id && t.generation===job.generation &&
    t.analysis===job && route.label_versions.every(({product_id,revision}) => {
      const p=t.products.A;
      return p?.productId===product_id && p.revision===revision;
    });
  paint();
  try {
    const req={request_id:job.id,task:route.task,mode:t.mode,labels,
      profiles:t.selected.map(context),question:route.question,messages:history(t,turn)};
    const result=await analyze(req,job.controller);
    if (!live()) return;
    turn.elapsed=performance.now()-job.started;
    t.result=turn.result=result;
    t.stale=false;
    t.traces.push({request_id:job.id,task:route.task,trace:result.trace});
  } catch(e) {
    if (!live()) return;
    const stage=e instanceof RequestProblem?e.stage:'客户端处理';
    t.error=e instanceof RequestProblem?e.message:'客户端未能完成分析，请重试。';
    turn.failure=stage+' · '+t.error;
    // Local diagnostic only. No synthetic server events, provider text or label data.
    t.traces.push({request_id:job.id,task:route.task,trace:[],failure:turn.failure});
    turn.parseInfo=null;
    t.retry=turn;
  } finally {
    if (t.analysis===job) { t.analysis=null; paint(); }
  }
}
