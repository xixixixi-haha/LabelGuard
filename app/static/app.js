import {state,current,invalidate,uid,applyLabel,busy} from './state.js';
import {snapshot,parse,RequestProblem,catalog,exampleFile} from './api.js';
import {validLabel} from './validation.js';
import {inspect,checkBatch,uploadable,sizeText,ImageProblem} from './images.js';
import {$,el,button,choice,render,details,editor,tiles,examples,parsedStatus} from './render.js';
import {navigation} from './navigation.js';
import {openCrop} from './crop.js';

import {runAgent} from './agent.js';

function showDetails(p) {
  if (busy()) return;
  details(p, (key,field) => editor(p,key,field, values => {
    const label = structuredClone(p.label);
    if (key === 'name') label.name = values.name;
    else {
      const target = label.fields.find(f => f.field_id === field?.field_id);
      if (target) {
        Object.assign(target.observation,values);
        if (JSON.stringify(target.observation) === JSON.stringify(field.observation)) return '内容没有变化。';
        target.original_text ??= field.observation.text;
        target.origin = 'user_edit';
      } else {
        label.fields.push({field_id:'fld_' + uid(), origin:'user_edit', original_text:null,
          observation:{section:key, source_ids:[], declaration_kind:null, nutrient:null, amount:null,
            unit:null, basis:null, serving_amount:null, serving_unit:null, nrv_percent:null, ...values}});
      }
    }
    if (!values.name || (key !== 'name' && !values.text)) return '名称或内容不能为空。';
    if (key === 'name' && label.name === p.label.name) return '内容没有变化。';
    label.revision++;
    if (!validLabel(label)) return '请检查字段格式和长度。名称最多 200 字，内容最多 1500 字，单位最多 24 字，记录最多 300 条。';
    invalidate();
    applyLabel(p,label);
    p.status = '已手动更正';
    state.task.note = state.task.error = '';
    paint();
    showDetails(p);
    runAgent(paint);
  }, () => showDetails(p)));
}

const nav=navigation(paint,() => runAgent(paint));
const question=$('question');
const errorText=e => e instanceof ImageProblem || e instanceof RequestProblem ? e.message :
  '图片无法读取，请检查格式或重新选图。';
function target(p) {
  return p.label?'补拍标签':'标签图片';
}
function input() {
  const t=state.task;
  const n=[...question.value].length;
  $('count').textContent=n ? n+' / 800' : '';
  question.style.height='auto';
  question.style.height=question.scrollHeight+'px';
  $('confirm').disabled=t.checking || (!t.analysis && !current().request && !current().pending.length && !t.draft.trim());
}
let composing=false;
question.addEventListener('compositionstart',() => { composing=true; });
question.addEventListener('compositionend',() => { composing=false; question.oninput(); });
question.oninput=() => {
  if (composing) return;
  const t=state.task;
  const chars=[...question.value];
  if (chars.length>800) question.value=chars.slice(0,800).join('');
  t.draft=question.value;
  t.error=chars.length>800?'问题最多 800 字符，已保留前 800 字。':'';
  t.note='';
  $('status').textContent=t.error;
  input();
};
question.onkeydown=e => {
  if (e.key==='Enter' && !e.shiftKey && !composing && !e.isComposing && e.keyCode!==229) {
    e.preventDefault();
    if (!busy()) send();
  }
};
function view(info) { return {...info,original:info,url:URL.createObjectURL(info.file)}; }
function controls(items,refresh) {
  function replace(img,info,area) {
    URL.revokeObjectURL(img.url);
    Object.assign(img,info,{url:URL.createObjectURL(info.file),area});
    refresh();
  }
  return {
    describe:img => sizeText(img.file)+(uploadable(img)?'':' · 请裁剪'),
    crop:img => openCrop(img,(info,area) => replace(img,info,area)),
    restore:img => replace(img,img.original,null),
    remove:i => {
      URL.revokeObjectURL(items.splice(i,1)[0].url);
      refresh();
    }
  };
}
function paint() {
  const p=current();
  render({stop:send,...nav,...controls(p.pending,() => {
    state.task.error=state.task.note='';
    paint();
  }),target:target(p),supplement:() => pick(),
    full:() => runAgent(paint,{}),retry:() => runAgent(paint,state.task.retry || {}),details:showDetails,busy:busy(),input});
}

function checkSources(p,items) {
  if (new Set([...p.uploaded,...items].map(i => i.hash)).size>6)
    throw new ImageProblem('每款商品最多 6 个不同图片来源。');
}
function attach(p,items) {
  const all=[...p.pending,...items];
  checkBatch(all.map(i => i.file));
  checkSources(p,all);
  p.pending=[...p.pending,...items.map(i=>i.url ? i : view(i))];
  state.task.note=state.task.error='';
}
function stage(p,items) {
  const dialog=el('dialog'), title=el('h2',target(p)+' · 确认选图');
  dialog.setAttribute('aria-label',title.textContent);
  dialog.className='picker';
  const list=el('div'), error=el('p','','error'), row=el('div','','row');
  error.setAttribute('role','alert');
  const refresh=() => {
    if (!items.length) return dialog.close();
    list.replaceChildren(tiles(items,controls(items,refresh)));
    error.textContent=items.some(i => !uploadable(i))?'上传单图最多 6 MiB、2000 万像素，单边最多 12000 像素。请先裁剪超限图片。':'';
  };
  row.append(button('取消',() => dialog.close()),button('确认选图',() => {
    try {
      if (items.some(i => !uploadable(i))) return refresh();
      attach(p,items);
      invalidate();
      items.length=0;
      dialog.close();
      paint();
      question.focus();
    } catch(e) { error.textContent=errorText(e); }
  },'primary'));
  dialog.append(title,el('p','确认后加入输入框，发送前不会上传。'),list,error,row);
  document.body.append(dialog);
  dialog.onclose=() => {
    for (const item of items) URL.revokeObjectURL(item.url);
    dialog.remove();
  };
  refresh();
  dialog.showModal();
}
async function select(files,{direct=false,example}={}) {
  if ((!example && !files.length) || busy()) return;
  const t=state.task, p=current();
  invalidate();
  const generation=t.generation;
  t.checking=true;
  t.note=t.error='';
  paint();
  try {
    if (example) {
      files=[await exampleFile(example.path,new AbortController())];
      if (generation!==t.generation) return;
    }
    if (p.pending.length+files.length>3) throw new ImageProblem('每批最多 3 张，请分批补拍。');
    const items=[];
    for (const file of files) {
      items.push(await inspect(file));
      if (t.generation!==generation) return;
    }
    if (direct && items.every(uploadable)) {
      const hashes=new Set([...p.uploaded,...p.pending].map(i=>i.hash));
      const fresh=items.filter(i=>{
        if (hashes.has(i.hash)) return false;
        hashes.add(i.hash);
        return true;
      });
      if (fresh.length) {
        attach(p,fresh);
        if (example) t.draft=example.prompt;
      }
      if (fresh.length!==items.length) t.note='已跳过重复图片。';
    } else {
      // Locally valid images above upload limits still need the crop dialog.
      stage(p,items.map(view));
    }
  } catch(e) {
    if (generation===t.generation) t.error=errorText(e);
  } finally {
    if (generation===t.generation) { t.checking=false; paint(); }
  }
}
question.addEventListener('paste',event=>{
  const data=event.clipboardData;
  if (!data || busy()) return;
  const isImage=file=>file?.type.startsWith('image/');
  const files=Array.from(data.items || [])
    .filter(item=>item.kind==='file' && isImage(item))
    .map(item=>item.getAsFile()).filter(isImage);
  const images=files.length ? files : Array.from(data.files || []).filter(isImage);
  if (!images.length) return;
  event.preventDefault();
  nav.closeMenus();
  select(images,{direct:true});
});
function pick(source='files') {
  const picker=$(source), t=state.task, generation=t.generation;
  picker.onchange=() => {
    const files=Array.from(picker.files);
    picker.value='';
    if (state.task===t && generation===t.generation) select(files);
  };
  picker.click();
}
$('add').onclick=() => {
  const options=[];
  if (current().label) options.push(el('small',target(current())));
  options.push(choice('上传图片',() => pick(),'image'),choice('拍照',() => pick('photo'),'camera'));
  options.push(el('small','本地单图 ≤ 25 MiB，可先裁剪'));
  nav.toggle('add','attachmentMenu',...options);
};
function handoff(t,images=[],parseInfo=null) {
  const text=t.draft.trim();
  if (!t.products.A.label) {
    t.error='请先点＋添加食品标签，再发送问题。';
    return;
  }
  t.draft='';
  if (!t.manual) t.title=t.products.A.label.name || text.slice(0,24) || '食品标签';
  runAgent(paint,{slot:'A',text,images,parseInfo});
}
async function send() {
  const t=state.task,p=current();
  if (p.request || t.analysis) { invalidate(); paint(); return; }
  if (busy() || composing || (!p.pending.length && !t.draft.trim())) return;
  t.note=t.error='';
  nav.closeMenus();
  if (t.draft.trim() && !/[\p{L}\p{N}]/u.test(t.draft)) {
    t.error='请输入包含文字或数字的问题。'; paint(); return;
  }
  if (!p.pending.length) { handoff(t); paint(); return; }
  try {
    if (!p.pending.every(uploadable)) throw new ImageProblem('请先裁剪超限图片。');
    checkBatch(p.pending.map(i => i.file));
    checkSources(p,p.pending);
  } catch(e) { t.error=errorText(e); paint(); return; }
  invalidate();
  const hashes=new Set(p.uploaded.map(img => img.hash));
  p.pending=p.pending.filter(img => {
    if (hashes.has(img.hash)) { URL.revokeObjectURL(img.url); return false; }
    hashes.add(img.hash);
    return true;
  });
  if (!p.pending.length) {
    if (t.draft.trim()) handoff(t);
    t.note='已跳过重复图片。'+t.note;
    paint();
    return;
  }
  const snap=snapshot(p,t);
  snap.started=performance.now();
  p.request=snap;
  const live=() => state.task.session_id===snap.session_id && current()===p && p.request===snap &&
    t.generation===snap.generation && p.productId===snap.productId && p.revision===snap.revision;
  paint();
  try {
    const response=await parse(snap);
    if (!live()) return;
    const {label}=response;
    const images=p.pending.map(({url,hash,width,height}) => ({
      url,hash,width,height,sourceId:label.sources.find(s => s.sha256===hash).source_id
    }));
    p.uploaded.push(...images);
    p.pending=[];
    t.traces.push({request_id:snap.id,task:'parse',trace:response.trace});
    p.status=parsedStatus(response);
    applyLabel(p,label);
    p.request=null;
    handoff(t,images,{started:snap.started,trace:response.trace});
  } catch(err) {
    if (!live()) return;
    const message=err instanceof RequestProblem?err.message:'结果无法读取，请重试。';
    const stage=err instanceof RequestProblem?err.stage:'客户端处理';
    t.error='请求失败 · '+message;
    t.traces.push({request_id:snap.id,task:'parse',trace:[],failure:stage+' · '+message});
  } finally {
    if (p.request===snap) { p.request=null; paint(); }
  }
}
$('confirm').onclick=send;

async function loadExamples() {
  let data;
  try { data=await catalog(); } catch { data=null; }
  state.catalog=data;
  nav.initialize(data?.demo_profiles);
  examples(data?.examples,async example => {
    await select([],{direct:true,example});
    if (current().pending.length) question.focus();
  },loadExamples);
  paint();
}
paint();
loadExamples();
