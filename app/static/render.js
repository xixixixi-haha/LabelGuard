import {conversation} from './reports.js';
import {current, state} from './state.js';

export const $ = id => document.getElementById(id);
export function el(tag, text = '', cls = '') {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
export function button(text, onClick, cls) {
  const b = el('button', text, cls);
  b.type = 'button';
  b.onclick = onClick;
  return b;
}
export function modal(title, ...children) {
  $('heading').textContent = title;
  $('content').replaceChildren(...children);
  if (!$('panel').open) $('panel').showModal();
  $('panel').scrollTop = 0;
  $('close').focus({preventScroll:true});
}
export function preview(image, title) {
  const img = el('img');
  img.width=image.width;
  img.height=image.height;
  img.src = image.url;
  img.alt = title;
  const b = button('', () => {
    const large = img.cloneNode();
    const zoom = button('原始尺寸', () => {
      zoom.textContent = large.classList.toggle('full') ? '适应窗口' : '原始尺寸';
    });
    const frame = el('div', '', 'viewer');
    frame.append(large);
    modal(title, zoom, frame);
  }, 'preview');
  b.append(img);
  return b;
}
const statuses = {complete:'解析成功', partial:'部分结果', needs_input:'需要补充信息'};
const sections = {ingredients:'配料表', declarations:'致敏声明', nutrition:'营养成分'};
const readable = {readable:'可读', partial:'部分可读', missing:'缺失'};
const issueTypes = {conflict:'冲突', missing:'缺失', unclear:'不清晰', missing_unit:'缺少单位', unsupported:'不支持', other:'待核对'};
export const basis = {unknown:'基准未知', per_100g:'每 100 g', per_100ml:'每 100 mL', per_serving:'每份'};
const kinds = {contains:'含有', may_contain:'可能含有', other:'其他'};
export const nutrients = {energy:'能量', protein:'蛋白质', fat:'脂肪', saturated_fat:'饱和脂肪',
  carbohydrate:'碳水化合物', sugar:'糖', sodium:'钠', fiber:'膳食纤维', other:'其他'};

// Vision issue prose is untrusted and can be in any language. Keep it in the
// original Label for evidence checks, but render only known section/code text.
export function issueText(i) {
  const region=sections[i.section] || (i.section==='name'?'商品名称':'其他标签信息');
  return region+' · '+issueTypes[i.code];
}

export function parsedStatus(response) { return statuses[response.status]; }

export function details(p, edit) {
  const l = p.label, body = el('div');
  const source = ids => ids.map(id => '图片 ' + (p.uploaded.findIndex(i => i.sourceId === id)+1)).join('、');
  body.append(el('strong', l.name || '商品名称缺失'), button('修改名称', () => edit('name')),
    el('p','可读性仅指图片。未见声明不能推断不含过敏原。手动更正不代表原图实证。'));
  for (const i of l.issues) body.append(el('p', issueText(i)+' '+source(i.source_ids), 'warning'));
  for (const [key,title] of Object.entries(sections)) {
    const section = el('section');
    const head = el('div', '', 'row');
    head.append(el('h3', title + ' · ' + readable[l.sections[key]]), button('补充' + title, () => edit(key)));
    section.append(head);
    for (const f of l.fields.filter(f => f.observation.section === key)) {
      const row = el('article'), o = f.observation;
      row.append(el('strong',o.name), button('纠正', () => edit(key, f)), el('p',o.text));
      if (o.declaration_kind) row.append(el('p', kinds[o.declaration_kind]));
      if (o.nutrient) row.append(el('p', [nutrients[o.nutrient], basis[o.basis],
        (o.amount ?? '数值缺失') + ' ' + (o.unit ?? '单位缺失'),
        '每份量 ' + (o.serving_amount ?? '未知') + (o.serving_unit ?? ''),
        'NRV ' + (o.nrv_percent === null ? '未知' : o.nrv_percent + '%')].join(' · ')));
      row.append(el('small', (f.origin === 'user_edit' ? '手动更正' : '图片识别') + ' · ' +
        (source(o.source_ids) || '无图片来源') + ' · 原文 ' + (f.original_text ?? '无')));
      section.append(row);
    }
    body.append(section);
  }
  modal('商品 ' + p.slot + ' · 标签核对 · 修订 ' + l.revision, body);
}

export function editor(p, key, field, save, back) {
  const form = el('form'), error = el('p', '', 'wide error');
  error.setAttribute('role','alert');
  const o = field?.observation;
  function control(k, title, value, options, required = false) {
    const label = el('label',title);
    const input = el(options ? 'select' : k === 'text' ? 'textarea' : 'input');
    if (options) for (const [v, text] of Object.entries(options)) input.add(new Option(text, v));
    if (['amount','serving_amount','nrv_percent'].includes(k)) {
      input.type = 'number'; input.min = '0'; input.step = 'any';
    }
    if (k === 'text') { label.className = 'wide'; input.rows = 3; }
    input.name = k;
    input.autocomplete = 'off';
    input.required = required;
    input.value = value ?? '';
    label.append(input);
    form.append(label);
  }
  control('name', key === 'name' ? '商品名称' : '字段名称', key === 'name' ? p.label.name : o?.name, null, true);
  if (key !== 'name') control('text','标签内容',o?.text,null,true);
  if (key === 'declarations') control('declaration_kind','声明类型',o?.declaration_kind,{'':'请选择', ...kinds},true);
  if (key === 'nutrition') {
    control('nutrient','营养素',o?.nutrient,{'':'请选择', ...nutrients},true);
    control('basis','原始计量基准',o?.basis ?? 'unknown',basis);
    control('amount','数值',o?.amount);
    control('unit','单位',o?.unit);
    control('serving_amount','每份量',o?.serving_amount);
    control('serving_unit','每份单位',o?.serving_unit,{'':'未知',g:'g',mL:'mL'});
    control('nrv_percent','NRV %',o?.nrv_percent);
  }
  const submit = el('button','保存纠正','primary');
  form.append(el('small','请按包装填写，未知数值留空。保存后保留原始图片问题供核对。','wide'),error,button('取消',back),submit);
  form.onsubmit = e => {
    e.preventDefault();
    const values = {};
    for (const [k,v] of new FormData(form)) {
      values[k] = v.trim() || null;
      if (values[k] !== null && ['amount','serving_amount','nrv_percent'].includes(k)) values[k] = Number(v);
    }
    error.textContent = save(values) || '';
  };
  modal('商品 ' + p.slot + ' · ' + (sections[key] || '商品名称'),form);
}
const paths = {
  check:'M4 12L10 18L20 6',
  document:'M6 2H14L20 8V22H4V2ZM14 2V8H20M8 12H16M8 16H14',
  layers:'M2 8 12 3 22 8 12 13ZM2 12 12 17 22 12M2 16 12 21 22 16',
  panel:'M5 4H19Q21 4 21 6V18Q21 20 19 20H5Q3 20 3 18V6Q3 4 5 4ZM9 4V20',
  plus:'M5 12H19M12 5V19', menu:'M3 6H21M3 12H21M3 18H17',
  bolt:'M14 2 4 14H11L10 22 20 10H13Z',
  up:'M12 20V4M5 11L12 4 19 11', stop:'M6 6H18V18H6Z',
  people:'M3 20V18Q3 14 9 14T15 18V20M9 4A4 4 0 1 0 9.01 4M16 5Q22 8 16 11M18 14Q22 15 21 20',
  settings:'M10 3H14L15 5 18 6 20 6 22 10 20 12 22 15 20 18 17 18 15 19 14 22H10L9 19 6 18 4 18 2 15 4 12 2 10 4 6 7 6 9 5ZM12 9A3.5 3.5 0 1 0 12.01 9',
  chat:'M5 4H19Q21 4 21 6V16Q21 18 19 18H10L4 21V18Q3 18 3 16V6Q3 4 5 4Z',
  image:'M3 4H21V20H3ZM3 17 9 11 14 16 17 13 21 17M16 8A1 1 0 1 0 16.1 8',
  camera:'M3 7H7L9 4H15L17 7H21V20H3ZM12 10A3.5 3.5 0 1 0 12.01 10',
  leaf:'M20 3C20 8 23 20 9 19C1 17 2 5 20 3ZM3 22L15 10',
  table:'M3 4H21V20H3ZM3 10H21M3 15H21M10 10V20',
  close:'M5 5L19 19M19 5L5 19'
};
export function icon(name) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg','svg');
  const path = document.createElementNS(svg.namespaceURI,'path');
  path.setAttribute('d',paths[name]);
  svg.setAttribute('viewBox','0 0 24 24');
  svg.setAttribute('aria-hidden','true');
  svg.append(path);
  return svg;
}
export function choice(text,fn,symbol,cls='') {
  const b = button('',fn,cls);
  if (symbol) b.append(icon(symbol));
  b.append(el('span',text));
  b.title = text;
  return b;
}

export function tiles(items, actions) {
  const list = el('div','','gallery');
  items.forEach((img,i) => {
    const tile = el('div','','tile');
    tile.append(preview(img,'图片 ' + (i+1)),el('small',actions.describe(img)));
    const row = el('div','','tools');
    row.append(button('裁剪',() => actions.crop(img)));
    if (img.original.file !== img.file) row.append(button('恢复原图',() => actions.restore(img)));
    row.append(button('移除',() => actions.remove(i)));
    tile.append(row);
    list.append(tile);
  });
  return list;
}

export function render(a) {
  const t = state.task, p = current();
  $('sessions').replaceChildren(...state.sessions.map(s => {
    const item = el('div','','session');
    const open = choice(s.title,() => a.activate(s),'chat');
    open.setAttribute('aria-label',s.title);
    open.setAttribute('aria-current',t===s);
    const more = button('•••',() => a.manage(s),'icon');
    more.setAttribute('aria-label','管理会话 '+s.title);
    item.append(open,more);
    return item;
  }));
  $('quick').setAttribute('aria-pressed',t.mode==='general');
  const person = state.profiles.find(p => p.profile_id === t.selected[0]);
  $('audience').querySelector('span').textContent = t.mode==='family' ? '家庭·'+t.selected.length+'人' :
    person?.nickname || '分析对象';
  $('audience').classList.toggle('soft',t.mode!=='general');
  $('stale').hidden = !t.stale;
  const result=$('result');
  const nodes=conversation(t,a);
  const changed=result.dataset.session!==t.session_id || result.dataset.turn!==String(t.messages.length) ||
    result.dataset.request!==(t.result?.request_id || '') || result.dataset.busy!==String(a.busy);
  const top=result.scrollTop;
  result.replaceChildren(...nodes);
  result.dataset.session=t.session_id;
  result.dataset.turn=t.messages.length;
  result.dataset.request=t.result?.request_id || '';
  result.dataset.busy=a.busy;
  result.hidden=!nodes.length;
  document.querySelector('main').classList.toggle('chatting',!!nodes.length);
  $('intro').hidden=!!nodes.length;
  $('question').rows=nodes.length?1:2;
  $('question').placeholder=nodes.length?'继续提问…':'例如，这款食品的配料有哪些…';
  if (changed) {
    const last=result.lastElementChild;
    const anchor=last?.previousElementSibling?.classList.contains('userMessage') ? last.previousElementSibling : last;
    result.scrollTop=anchor?.offsetTop || 0;
  } else result.scrollTop=top;
  $('samples').hidden = !!nodes.length || !!t.products.A.label || !!p.pending.length || a.busy;
  $('pending').replaceChildren();
  if (p.pending.length && !p.request) {
    $('pending').append(el('strong',a.target),tiles(p.pending,a));
    $('pending').inert = a.busy;
  }
  $('privacy').hidden = !p.pending.length;
  $('add').disabled = a.busy || p.pending.length>=3;
  $('question').readOnly = a.busy;
  const draft=p.request?'':t.draft;
  if ($('question').value !== draft) $('question').value = draft;
  $('confirm').replaceChildren(icon(p.request || t.analysis?'stop':'up'));
  $('confirm').title = p.request || t.analysis ? '取消等待' : '发送';
  $('confirm').setAttribute('aria-label',$('confirm').title);
  $('status').className = t.error ? 'error' : '';
  $('status').textContent = t.checking ? '正在检查图片…' : t.error || t.note;
  a.input();
}

const samplePrompts = {
  'weight-control-yogurt': {
    name:'益生菌莓莓酸奶块',
    description:'从营养成分表估算热量和食用量。',
    prompt:'我正在减肥，这款食品热量高吗？可以吃多少？'
  },
  'allergen-noodles': {
    name:'双面块黑胡椒牛肉味意大利快熟面',
    description:'核对配料和致敏声明中的乳成分。',
    prompt:'我对乳制品过敏，这款食品能吃吗？请结合配料表和致敏声明判断。'
  }
};

export function examples(entries,prepare,reload) {
  const list=$('examples');
  list.replaceChildren();
  if (!entries) return list.append(button('重试加载目录',reload));
  for (const {example_id,title,products} of entries) {
    if (!Object.hasOwn(samplePrompts,example_id) || products.length!==1 || products[0].slot!=='A') continue;
    const [path]=products[0].image_paths;
    if (path!=='/static/examples/'+example_id+'.webp') continue;
    const {name,description,prompt}=samplePrompts[example_id];
    const card=el('div','','sample');
    const photo=el('img');
    photo.alt=name+'标签';
    photo.src=path;
    const copy=el('div');
    copy.append(el('h3',title),el('strong',name),el('p',description));
    card.append(photo,copy,el('p',prompt),button('使用此示例',()=>prepare({path,prompt})));
    list.append(card);
  }
}
