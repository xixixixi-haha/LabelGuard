import {state,activate,discard,createSession,audience,profileKey,syncProfiles} from './state.js';
import {$,modal,el,button,choice,icon} from './render.js';
import {valid} from './validation.js';

import {profileManager,selfId,selfKey} from './profiles.js';
import {diagnostics} from './trace.js';

export function navigation(paint,refresh) {
  const library=profileManager(paint,select);
  const mobile=matchMedia('(max-width:800px)');
  const side=$('sidebar'), drawer=$('drawer'), fold=$('fold');
  $('mobileBrand').append(document.querySelector('.brand__mark').cloneNode(true));
  for (const b of document.querySelectorAll('[data-icon]')) b.prepend(icon(b.dataset.icon));
  function show(open) {
    const visible=mobile.matches && open;
    document.body.classList.toggle('drawerOpen',visible);
    $('shade').hidden=!visible;
    document.querySelector('main').inert=visible;
    document.querySelector('.skip').inert=visible;
    side.inert=mobile.matches && !visible;
    drawer.setAttribute('aria-expanded',visible);
    if (visible) fold.focus();
    else if (mobile.matches && side.contains(document.activeElement)) drawer.focus();
    fold.title=mobile.matches?'关闭侧栏':side.classList.contains('compact')?'展开侧栏':'收起侧栏';
    fold.setAttribute('aria-label',fold.title);
    fold.setAttribute('aria-expanded',mobile.matches?visible:!side.classList.contains('compact'));
  }
  show(false);
  mobile.onchange=() => show(false);
  drawer.onclick=() => show(true);
  $('shade').onclick=() => show(false);
  fold.onclick=() => {
    if (!mobile.matches) side.classList.toggle('compact');
    show(false);
    if (mobile.matches) drawer.focus();
  };
  const pairs=[['audience','peopleMenu'],['add','attachmentMenu']];
  function closeMenus(restore=false) {
    for (const [id,menu] of pairs) {
      if (restore && !$(menu).hidden) $(id).focus();
      $(menu).hidden=true;
      $(id).setAttribute('aria-expanded','false');
    }
  }
  function toggle(id,menu,...items) {
    const open=$(menu).hidden;
    closeMenus();
    if (!open) return;
    $(id).setAttribute('aria-expanded','true');
    $(menu).replaceChildren(...items);
    $(menu).hidden=false;
    if (menu==='attachmentMenu') {
      const r=$(id).getBoundingClientRect();
      const below=innerHeight-r.bottom;
      const above=r.top;
      $(menu).classList.toggle('below',below>180 && items.length===3 || below>above);
      $(menu).style.maxHeight=Math.min(410,($(menu).classList.contains('below')?below:above)-16)+'px';
    }
    $(menu).querySelector('button:not(:disabled)')?.focus({preventScroll:true});
  }
  document.addEventListener('click',e => {
    if (!e.composedPath().some(n => n===$('add') || n===$('audience'))) closeMenus();
  });
  document.addEventListener('focusin',e => {
    if (!pairs.some(([id,menu]) => $(id)===e.target || $(menu).contains(e.target))) closeMenus();
  });
  document.addEventListener('keydown',e => {
    if (e.key!=='Escape' || document.querySelector('dialog[open]')) return;
    closeMenus(true);
    if (!$('shade').hidden) { show(false); drawer.focus(); }
  });
  const close=() => $('panel').close();
  $('close').onclick=close;
  $('panel').addEventListener('close',() => $('content').replaceChildren());
  $('reset').onclick=() => {
    show(false);
    if (!createSession()) {
      modal('本页已有 3 个会话',el('p','请先通过会话旁的更多操作删除一个会话，再新建分析。'));
      return;
    }
    paint();
    $('question').focus();
  };
  function manage(t) {
    show(false);
    const name=el('input'), label=el('label','会话名称'), form=el('form');
    name.name='title';
    name.autocomplete='off';
    name.required=true;
    name.value=t.title;
    label.className='wide';
    label.append(name);
    const del=button('删除会话',() => {
      modal('删除会话？',el('p','将清除“'+t.title+'”的商品、附件和对话，无法恢复。'),
        button('取消',close),button('确认删除',() => { discard(t); close(); paint(); },'danger'));
    },'danger');
    const submit=el('button','保存名称','primary');
    form.append(label,del,submit);
    form.onsubmit=e => {
      e.preventDefault();
      if (!name.value.trim()) { name.focus(); return; }
      t.title=name.value.trim();
      t.manual=true;
      close();
      paint();
    };
    modal('管理会话',form);
    name.select();
  }
  $('settings').onclick=() => {
    show(false);
    modal('设置',el('h3','使用说明'),el('p','点＋上传图片或拍照，确认选图后点击箭头发送。每批最多 3 张，每张最多 6 MiB。Enter 发送，Shift+Enter 换行。'),
      el('h3','隐私说明'),el('p','本页最多保留 3 个会话，刷新即清空。档案保存在本机。发送图片后模型服务可能处理和计费，请避开个人信息。结果仅辅助理解标签，不提供医疗建议或安全保证。'),
      button('调试与评测',diagnostics,'soft'));
  };
  $('profiles').onclick=()=>{ show(false); library.manage(); };
  function select(ids) {
    close();
    if (JSON.stringify(state.task.selected)===JSON.stringify(ids) && !state.task.stale) return;
    audience(state.task,ids);
    paint();
    if (state.task.products.A.label) refresh();
  }
  $('quick').onclick=() => select([]);
  function members(family) {
    const list=el('div','','members'), feedback=el('p','','error');
    feedback.setAttribute('role','status');
    if (!state.profiles.length) list.append(el('p','请先新建成员档案。'));
    for (const p of state.profiles) {
      if (!family) {
        list.append(button(p.nickname,() => {
          try { localStorage.setItem(selfKey,p.profile_id); }
          catch { feedback.textContent='无法保存本人设置。'; return; }
          select([p.profile_id]);
        }));
        continue;
      }
      const input=el('input'), label=el('label',p.nickname);
      input.type='checkbox';
      input.name='member';
      input.value=p.profile_id;
      input.checked=state.task.selected.includes(p.profile_id);
      label.prepend(input);
      list.append(label);
    }
    if (!family) list.append(feedback);
    if (family) list.append(feedback,button('确认成员',() => {
      const ids=Array.from(list.querySelectorAll(':checked'),i => i.value);
      if (ids.length<2 || ids.length>5) feedback.textContent='请选择 2 至 5 名成员。';
      else select(ids);
    },'primary'));
    modal(family?'家庭分析（2–5 人）':'选择代表本人的档案',list);
  }
  $('audience').onclick=() => toggle('audience','peopleMenu',button('本人',() => {
    const me=state.profiles.find(p=>p.profile_id===selfId());
    if (me) select([me.profile_id]);
    else members(false);
  }),
    ...state.profiles.map(p => button(p.nickname,() => select([p.profile_id]))),
    choice('家庭分析',() => members(true),'people'),choice('新建档案',library.create,'plus'));

  function readProfiles(raw) {
    try {
      const data=JSON.parse(raw ?? '[]');
      if (Array.isArray(data) && data.every(p => valid('Profile',p)) && syncProfiles(data)) return;
    } catch { /* Invalid local data must never select a demo in its place. */ }
    syncProfiles([]);
    state.task.error='本地档案不可用，请使用速查。';
  }
  window.addEventListener('storage',e => {
    if (e.key!==profileKey && e.key!==null) return;
    closeMenus();
    if ($('panel').open) close();
    readProfiles(e.newValue);
    paint();
  });
  function initialize(demos) {
    try {
      const raw=localStorage.getItem(profileKey);
      if (raw!==null) readProfiles(raw);
      else if (demos && !localStorage.getItem(profileKey+'.initialized')) {
        syncProfiles(demos);
        localStorage.setItem(profileKey,JSON.stringify(demos));
        localStorage.setItem(profileKey+'.initialized','1');
      }
    } catch { state.task.error='无法访问本地档案，可继续速查。'; }
  }
  return {manage,initialize, toggle, closeMenus, activate:t => {
    show(false);
    activate(t);
    paint();
    $('question').focus();
  }};
}
