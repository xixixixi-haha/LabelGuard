import {state} from './state.js';
import {el,button,choice,icon,preview,basis,nutrients,issueText} from './render.js';
import {references} from './references.js';

const screening={detected:'检出冲突',potential:'潜在风险',unknown:'无法判断',not_detected:'暂未检出'};
const rank={detected:0,potential:1,unknown:2,not_detected:3};
const products=()=>[state.task.products.A].filter(p=>p.label);
const product=id=>products().find(p=>p.productId===id);
const member=id=>state.profiles.find(p=>p.profile_id===id);
const field=(p,id)=>p.label.fields.find(f=>f.field_id===id);
function display(text) {
  const items=products();
  // Substitute only trusted template slots, never process substituted names again.
  const line=text.replace(/^(?:商品 ([\w-]+)，|([AB])款?[，,:：]?)?成员\s*(\d+)\s*的第\s*(\d+)\s*项(?:成分)?(?:筛查|关注项)?/, (all,id,slot,n,k)=>{
    const person=member(state.task.selected[Number(n)-1]);
    if (!person) return all;
    const terms=person.allergen_focus.map(key=>state.catalog.allergen_options.find(x=>x.id===key)?.label);
    const term=[...terms,...person.ingredient_focus][Number(k)-1];
    return (id?'商品 '+id+'，':slot?slot+'，':'')+person.nickname+'的「'+(term||'关注成分')+'」筛查';
  });
  return line.replace(/^(按用户更正或录入信息，|请核对或补拍|请核对)?商品 ([\w-]+)/, (all,prefix,id)=>{
    const p=product(id);
    if (!p) return all;
    const name=p.label.name;
    return (prefix||'')+(items.length===1 ? name || '这款食品' : p.slot+'（'+(name||'商品')+'）');
  });
}

function normalized(v) {
  // Reuse the server-formatted number, including boundary precision.
  return v.reference_note?.split('。')[0] || basis[v.basis]+' '+v.value+' '+v.unit;
}

const actionNames={labels:'复用标签',parse_label_vision:'识别标签',lookup_ingredients:'查询配料',
  normalize_nutrition:'换算营养数据',screen_profile:'核对成员关注项',
  verify:'核验回答',reverify:'重新核验',correct:'修正回答',generate:'组织回答',
  select_tools:'协调分析',family_summary:'整理家庭摘要'};
function execution(m) {
  const d=fold('执行摘要 · '+(m.elapsed/1000).toFixed(1)+' 秒');
  for(const e of [...(m.parseInfo?.trace||[]),...m.result.trace]){
    if(e.kind==='route' && e.name!=='family_summary') continue;
    const label=Object.hasOwn(actionNames,e.name)?actionNames[e.name]:e.kind==='fallback'?'受控降级':'处理请求';
    const status=e.status==='error'?'未通过':e.status==='skipped'?'复用结果':'完成';
    d.append(el('p',label+' · '+status+' · '+e.duration_ms+' ms'));
  }
  return d;
}

let timer;
function waiting(job,parsing,follow,stop) {
  const box=el('div','','answer waiting'),head=el('div','','replyHead');
  head.append(document.querySelector('.brand__mark').cloneNode(true),el('strong','LabelGuard'));
  const row=el('div','','waitRow'),clock=el('span');
  const label=el('span',parsing?'正在识别食品标签…':follow?'正在结合标签信息思考…':'正在分析配料与营养信息…');
  label.setAttribute('role','status');
  const tick=()=>{clock.textContent=Math.floor((performance.now()-job.started)/1000)+' 秒';};
  tick();
  timer=setInterval(tick,500);
  row.append(label,clock,button('停止等待',stop,'soft'));
  box.append(head,row);
  return box;
}
const marked=(text,symbol)=>{
  const h=el('h3');
  h.append(icon(symbol),text);
  return h;
};
function fold(text,open=false) {
  const d=el('details');
  d.append(el('summary',text));
  d.open=open;
  return d;
}

function evidence(refs) {
  const block=el('div','','evidence');
  const fields=new Set(),rules=new Set();
  for (const ref of refs) {
    const p=product(ref.product_id);
    for (const id of ref.field_ids) {
      const f=field(p,id);
      if (!f || fields.has(f)) continue;
      fields.add(f);
      const line=el('div'),o=f.observation;
      const sources=o.source_ids.map(s=>'图 '+(p.uploaded.findIndex(i=>i.sourceId===s)+1));
      line.append(el('strong',(products().length===1?'':p.slot+' · ')+o.name),el('p',o.text),
        el('small',[f.origin==='image'?'图片识别':'手动更正',...sources].join(' · ')));
      if (f.origin==='user_edit' && f.original_text) line.append(el('p','识别原文：'+f.original_text));
      block.append(line);
    }
    for (const id of ref.rule_ids) rules.add(id);
  }
  for (const id of rules) {
    const r=references.rules[id];
    const labels={LG_NORMALIZE:'营养换算依据',LG_COMPARE:'同基准比较',LG_MATCH:'成分匹配依据',
      LG_ENERGY_SPLIT:'三大营养素供能估算',LG_COVERAGE:'标签覆盖范围',LG_AMBIGUITY:'来源不确定性',LG_DETECTED:'明确检出',
      LG_UNKNOWN:'信息不足',LG_POTENTIAL:'可能含有',LG_NOT_DETECTED:'暂未检出'};
    const title=labels[id] || (id.startsWith('LG_READ_')?r.locator.split(' · ').at(-1):
      id.startsWith('N_NRV_')?'营养素参考值':id.startsWith('N_')?'含量参考条件':'成分来源依据');
    const d=fold(title);
    d.append(el('small',id+' · '+r.locator));
    d.append(el('p',r.conditions.join(' ')));
    for (const sid of r.source_ids) {
      const src=references.sources[sid],link=el('a',src.title+' · '+src.locator);
      if (/^https?:\/\//.test(src.url)) {
        link.href=src.url;
        link.target='_blank';
        link.rel='noopener noreferrer';
      }
      d.append(link);
    }
    block.append(d);
  }
  return block;
}
const ref=(p,ids,rules)=>({product_id:p.productId,field_ids:ids,rule_ids:rules});
function proof(claims,title='判断依据',open=false) {
  const d=fold(title,open);
  d.append(evidence(claims.flatMap(c=>c.evidence)));
  return d;
}

function nutrition(p,report) {
  const region=el('section','','nutrition');
  const focus=state.task.selected.flatMap(id=>member(id).nutrition_focus);
  const priority=v=>focus.includes(v.nutrient)?focus.indexOf(v.nutrient):Infinity;
  const values=[...report.nutrition_values].sort((a,b)=>priority(a)-priority(b));
  const heading=marked('营养成分','layers');
  region.append(heading);
  let hasPercent=false;
  for (const v of values) {
    const f=field(p,v.field_id),o=f.observation;
    const d=fold(''),row=d.firstChild;
    row.className='metric';
    const name=el('span',o.name);
    const portion=o.basis==='per_serving' && o.serving_amount && o.serving_unit
      ? ' '+o.serving_amount+' '+o.serving_unit:'';
    name.append(el('small',basis[o.basis]+portion+(f.origin==='user_edit'?' · 手动更正':'')));
    const reliable=v.value_status==='available' && o.amount!==null && !!o.unit && o.basis!=='unknown';
    row.append(name,el('b',reliable?o.amount+' '+o.unit:'无法核对'));
    // NRV belongs to the original observation, never to a converted amount.
    const show=reliable && o.nrv_percent!==null && p.label.sections.nutrition==='readable' &&
      !p.label.issues.some(i=>i.section==='nutrition') && v.reference_note?.includes('NRV ') &&
      !v.reference_note.includes('不一致') && !v.reference_note.includes('无2011版 NRV');
    if (show) {
      const bar=el('span','','track '+v.nutrient);
      const fill=el('span');
      fill.style.width=Math.min(100,o.nrv_percent)+'%';
      bar.append(fill);
      bar.setAttribute('aria-hidden','true');
      row.append(bar,el('span',o.nrv_percent+'%','percent'));
      hasPercent=true;
    } else row.append(el('small','未显示 NRV%','noPercent'));
    if (v.reference_note) d.append(el('p',(reliable?'标准化结果 · ':'')+v.reference_note));
    d.append(evidence([ref(p,[v.field_id],v.rule_ids)]));
    region.append(d);
  }
  if (!values.length) {
    const ids=p.label.fields.filter(f=>f.observation.section==='nutrition').map(f=>f.field_id);
    if (ids.length) region.append(el('small','标签原文 · 本轮未归一化'),evidence([ref(p,ids,[])]));
    else region.append(el('p','本次未取得可展示的营养数据。'));
  }
  if (hasPercent) heading.append(el('small','原标签 NRV%'));
  return region;
}

function ingredients(p,report) {
  const region=el('section','','ingredients');
  region.append(marked('配料与过敏原','leaf'));
  const seen=new Set();
  for (const note of report.ingredient_notes) {
    const f=field(p,note.field_id),o=f.observation;
    seen.add(f);
    const d=fold(o.name);
    d.firstChild.append(el('small',f.origin==='user_edit'?'手动更正':o.section==='declarations'?'标签声明':'配料表'));
    d.append(el('p',note.text),evidence([ref(p,[note.field_id],note.rule_ids)]));
    region.append(d);
  }
  const extra=p.label.fields.filter(f=>f.observation.section!=='nutrition' && !seen.has(f));
  if (extra.length) {
    const d=fold('其他标签原文');
    d.append(evidence([ref(p,extra.map(f=>f.field_id),[])]));
    region.append(d);
  }
  if (!seen.size && !extra.length) region.append(el('p','未取得可核对的配料或声明。'));
  return region;
}

function screeningReport(p,r) {
  const body=el('div','','screening');
  const selected=member(r.profile_id);
  const order=[...selected.allergen_focus,...selected.ingredient_focus];
  const items=[...r.screening].sort((a,b)=>rank[a.status]-rank[b.status] ||
    order.indexOf(a.focus_value)-order.indexOf(b.focus_value));
  for (const i of items) {
    const title=i.focus_type==='allergen'?
      state.catalog?.allergen_options.find(o=>o.id===i.focus_value)?.label:i.focus_value;
    const d=fold(title || i.focus_value);
    d.firstChild.append(el('b',screening[i.status],i.status));
    d.append(el('p',i.explanation),evidence([ref(p,i.field_ids,i.rule_ids)]));
    body.append(d);
  }
  return body;
}

function profiles(p,result) {
  const region=el('div','','personal');
  if (result.mode==='general') return region;
  const priority=r=>Math.min(...r.screening.map(i=>rank[i.status]));
  const reports=result.profile_reports.filter(r=>r.product_id===p.productId).sort((a,b)=>priority(a)-priority(b));
  for (const r of reports) {
    if (!r.screening.length && result.mode!=='family') continue;
    const block=el('section');
    block.append(marked(member(r.profile_id).nickname+'的关注项','people'));
    if (r.screening.length) block.append(screeningReport(p,r));
    if (result.mode==='family') {
      const values=result.product_reports.find(x=>x.product_id===p.productId)?.nutrition_values || [];
      const rows=values.filter(v=>r.nutrition_field_ids.includes(v.field_id));
      for (const v of rows) block.append(el('p',nutrients[v.nutrient]+' · '+
        (v.value_status==='available'?normalized(v):'无法核对')));
      if (!rows.length && !r.screening.length) block.append(el('p','本次没有可展示的关注项结果。'));
    }
    region.append(block);
  }
  return region;
}


function productCard(p,result,a) {
  const card=el('div','','foodCard');
  const head=el('div','','row');
  const open=button('查看与纠正标签',()=>a.details(p));
  open.disabled=a.busy;
  head.append(marked((p.label.name||'这款食品'),'document'),open);
  card.append(head);
  const follow=result?.task==='follow_up';
  const refs=result?.claims.flatMap(c=>c.evidence.filter(e=>e.product_id===p.productId)) || [];
  const report=result?.product_reports.find(r=>r.product_id===p.productId);
  if (result) card.append(profiles(p,result));
  if (report) card.append(nutrition(p,report),ingredients(p,report));
  const qs=result?.clarifications.filter(q=>q.product_id===p.productId).map(q=>display(q.question)) || [];
  if (p.label.issues.some(i=>i.code==='conflict')) qs.unshift('存在冲突，请核对各图片原文。');
  if (!follow && !qs.length && (!result || result.status!=='complete')) {
    for (const i of p.label.issues) {
      if (i.section==='name' && i.code!=='conflict') continue;
      qs.push(issueText(i));
    }
  }
  if (qs.length && !a.compact) card.append(el('p',[...new Set(qs)].join(' '),'warning'));
  const foot=el('div','','row cardFoot');
  const version=el('small',p.status+' · 修订 '+p.revision);
  const info=fold(follow?'标签详情':'分析依据');
  if (follow) info.append(version);
  if (!follow) {
    info.append(version);
    if (refs.length) info.append(evidence(refs));
  }
  const tools=el('div','','tools');
  tools.append(choice('补拍标签',a.supplement,'camera','soft'));
  for (const b of tools.children) b.disabled=a.busy || p.pending.length>0;
  foot.append(info,tools);
  card.append(foot);
  return card;
}

function paragraphs(lead,text) {
  for (const line of display(text).split(/\r?\n/)) {
    if (!line.trim()) continue;
    const p=el('p');
    for (const token of line.split(/(\*\*[^*\n]+\*\*)/g)) {
      if (token.startsWith('**') && token.endsWith('**') && token.length>4)
        p.append(el('strong',token.slice(2,-2)));
      else p.append(document.createTextNode(token));
    }
    lead.append(p);
  }
}

function reply(m,a,latest) {
  const result=m.result;
  const box=el('div','','answer');
  const header=el('div','','replyHead');
  header.append(document.querySelector('.brand__mark').cloneNode(true),el('strong','LabelGuard'));
  if (result.status!=='complete') header.append(el('small',result.status==='partial'?'部分结果':'需要补充信息'));
  box.append(header);
  const follow=result.task==='follow_up';
  const claims=result.claims;
  const compact=follow && !/(完整|详细|全面|展开)(的|地|一下)?(分析|报告)/.test(m.text||'');
  const lead=el('div','','lead');
  if (claims.length) {
    for (const c of claims) paragraphs(lead,c.text);
  } else lead.append(el('p',result.status==='needs_input'?'标签信息不足，请补拍或核对。':
    follow?'本次未取得可核验的回答。':'请查看下方标签记录及核对提示。'));
  box.append(lead);
  if (follow && claims.length) box.append(proof(claims));
  const target=compact ? fold('查看完整分析') : box;
  if (!compact || m.images?.length) {
    for (const p of products()) target.append(productCard(p,result,{...a,compact}));
  }
  if (compact) {
    for (const q of result.clarifications) box.append(el('p',display(q.question),'warning'));
    if (target.childElementCount>1) {
      const missing=result.product_reports.some(r=>{
        const seen=new Set([...r.nutrition_values,...r.ingredient_notes].map(i=>i.field_id));
        return product(r.product_id).label.fields.some(f=>!seen.has(f.field_id));
      });
      if (missing && latest) {
        const full=button('复用标签发起完整分析',a.full,'soft');
        full.disabled=a.busy;
        target.append(full);
      }
      box.append(target);
    }
    const tools=el('div','','row');
    for (const p of products()) {
      const b=button('查看与纠正标签'+(products().length>1?' · '+p.slot:''),()=>a.details(p));
      b.disabled=a.busy;
      tools.append(b);
    }
    box.append(tools);
  }
  if (Number.isFinite(m.elapsed)) box.append(execution(m));
  if (latest) box.append(el('small',result.notice,'notice'));
  return box;
}

export function conversation(t,a) {
  clearInterval(timer);
  const nodes=[];
  const latest=t.messages.filter(m=>m.result).at(-1);
  function message(m) {
    if (m.text || m.images?.length) {
      const user=el('div','','userMessage');
      if (m.images?.length) {
        const group=el('div','','gallery sent');
        group.append(...m.images.map((img,i)=>preview(img,'商品 '+m.slot+' · 图片 '+(i+1))));
        user.append(group);
      }
      if (m.text) user.append(el('p',m.text));
      nodes.push(user);
    }
    if (m.result) nodes.push(reply(m,a,m===latest));
  }
  t.messages.forEach(message);
  const p=t.products.A;
  if (p.request) message({slot:p.slot,images:p.pending,text:t.draft});
  if (p.request || t.analysis) nodes.push(waiting(p.request||t.analysis,!!p.request,t.route?.task==='follow_up',a.stop));
  if (!t.result && !a.busy && !t.stale) for (const p of products()) nodes.push(productCard(p,null,a));
  if (!a.busy && (t.retry || (t.stale && t.products.A.label))) {
    const retry=button(t.retry?'重试分析':'更新分析',a.retry,'soft');
    retry.disabled=a.busy;
    if (t.retry?.failure) {
      const block=el('div','','analysisFailure');
      const reason=el('p','分析未完成 · '+t.retry.failure,'error');
      reason.setAttribute('role','alert');
      block.append(reason,el('small','已保留标签和原问题。重试仅重新分析，不会再次识别图片。'),retry);
      nodes.push(block);
    } else nodes.push(retry);
  }
  return nodes;
}
