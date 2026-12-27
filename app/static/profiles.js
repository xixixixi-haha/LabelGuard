import {state,uid,profileKey,syncProfiles} from './state.js';
import {valid} from './validation.js';
import {$,el,button,modal} from './render.js';

export const selfKey=profileKey+'.self';
export function selfId() {
  try { return localStorage.getItem(selfKey); } catch { return null; }
}

export function profileManager(paint,select) {
  function save(list,me,feedback) {
    if (list.some(p => !valid('Profile',p)) || new Set(list.map(p=>p.profile_id)).size!==list.length) {
      feedback.textContent='请核对昵称、关注项数量和长度。';
      return false;
    }
    try {
      const old=localStorage.getItem(profileKey);
      if (old!==null && JSON.stringify(JSON.parse(old))!==JSON.stringify(state.profiles)) {
        feedback.textContent='档案已变化，请重新打开后操作。';
        return false;
      }
      localStorage.setItem(profileKey,JSON.stringify(list));
      localStorage.setItem(profileKey+'.initialized','1');
      if (me) localStorage.setItem(selfKey,me);
      else localStorage.removeItem(selfKey);
    } catch {
      feedback.textContent='无法保存，请检查浏览器本地存储权限。';
      return false;
    }
    syncProfiles(list);
    paint();
    return true;
  }

  function manage() {
    const body=el('div','','library'), feedback=el('p','','error');
    feedback.setAttribute('role','alert');
    for (const p of state.profiles) {
      const row=el('div','','row');
      const name=el('strong',p.nickname);
      if (p.profile_id===selfId()) name.append(el('small',' 本人'));
      if (p.is_demo) name.append(el('small',' 演示'));
      const tools=el('div','','tools');
      tools.append(button('编辑',()=>edit(p)),button('删除',()=>{
        modal('删除档案？',el('p','删除“'+p.nickname+'”会使相关会话的分析失效。'),feedback,
          button('取消',manage),button('确认删除',()=>{
            const me=selfId()===p.profile_id?null:selfId();
            if (save(state.profiles.filter(x=>x.profile_id!==p.profile_id),me,feedback)) manage();
          },'danger'));
      },'danger'));
      row.append(name,tools);
      body.append(row);
    }
    if (!state.profiles.length) body.append(el('p','尚无档案，可继续使用速查。'));
    const restore=button('恢复演示档案',()=>{
      const custom=state.profiles.filter(p=>!p.is_demo);
      const demos=state.catalog.demo_profiles.filter(d=>!custom.some(c=>c.profile_id===d.profile_id));
      if (save([...custom,...demos],selfId(),feedback)) manage();
    });
    restore.disabled=!state.catalog;
    body.append(feedback,restore,button('新建档案',()=>edit(),'primary'));
    modal('档案管理',el('p','档案保存在当前浏览器。只填写昵称与关注项即可。'),body);
  }

  function edit(existing,choose=false) {
    if (!state.catalog) return modal('档案暂不可用',el('p','请先重新加载目录，再编辑关注项。'));
    const draft=existing?structuredClone(existing):{profile_id:'user_'+uid(),nickname:'',is_demo:false,
      allergen_focus:[],ingredient_focus:[],nutrition_focus:[]};
    const form=el('form','','profileForm'), error=el('p','','error');
    error.setAttribute('role','alert');
    const label=el('label','成员昵称'), nickname=el('input');
    nickname.name='nickname';
    nickname.autocomplete='off';
    nickname.required=true;
    nickname.value=draft.nickname;
    label.append(nickname);
    const self=el('input'), selfLabel=el('label','设为本人','check');
    self.name='self';
    self.type='checkbox';
    self.checked=draft.profile_id===selfId();
    selfLabel.prepend(self);
    form.append(label,selfLabel,el('small','按关注顺序选择，可用上移、下移调整。'));
    function group(title,key,options) {
      const section=el('fieldset'), choices=el('div','','options'), order=el('div');
      const selected=draft[key];
      const name=id=>options?.find(o=>o.id===id)?.label || id;
      section.append(el('legend',title),choices,order);
      function update() {
        order.replaceChildren();
        selected.forEach((id,index)=>{
          const row=el('div','','rank');
          const move=step=>{
            selected.splice(index,1);
            selected.splice(index+step,0,id);
            update();
            order.children[index+step].querySelector('button:not(:disabled)')?.focus();
          };
          const up=button('↑',()=>move(-1)),down=button('↓',()=>move(1));
          up.disabled=index===0;
          down.disabled=index===selected.length-1;
          up.setAttribute('aria-label','上移'+name(id));
          down.setAttribute('aria-label','下移'+name(id));
          row.append(el('span',name(id)),up,down);
          if (!options) row.append(button('移除',()=>{ selected.splice(index,1); update(); }));
          order.append(row);
        });
      }
      for (const option of options || []) {
        const b=button(option.label,()=>{
          const index=selected.indexOf(option.id);
          if (index<0) selected.push(option.id);
          else selected.splice(index,1);
          b.setAttribute('aria-pressed',index<0);
          update();
        });
        b.setAttribute('aria-pressed',selected.includes(option.id));
        choices.append(b);
      }
      if (!options) {
        const term=el('input'), add=button('添加',()=>{
          const value=term.value.trim();
          if (!value || [...value].length>100 || selected.length>=20 || selected.includes(value)) {
            error.textContent='请添加不重复的成分，每项 1–100 字，最多 20 项。';
            term.focus();
            return;
          }
          selected.push(value);
          term.value=error.textContent='';
          update();
        });
        term.name='ingredient';
        term.placeholder='输入一种成分…';
        term.autocomplete='off';
        term.setAttribute('aria-label',title);
        term.onkeydown=e=>{
          if (e.key==='Enter' && !e.isComposing) { e.preventDefault(); add.click(); }
        };
        choices.append(term,add);
      }
      update();
      form.append(section);
    }
    group('过敏原关注','allergen_focus',state.catalog.allergen_options);
    group('自定义关注成分','ingredient_focus');
    group('营养关注','nutrition_focus',state.catalog.nutrition_options);
    const row=el('div','','row');
    row.append(button('取消',manage),el('button','保存档案','primary'));
    form.append(error,row);
    form.onsubmit=e=>{
      e.preventDefault();
      draft.nickname=nickname.value.trim();
      if (!draft.nickname || [...draft.nickname].length>40) {
        error.textContent='昵称需为 1–40 字。';
        nickname.focus();
        return;
      }
      if (form.elements.ingredient.value.trim()) {
        error.textContent='请先添加输入的成分或清空输入框。';
        form.elements.ingredient.focus();
        return;
      }
      const me=self.checked?draft.profile_id:selfId()===draft.profile_id?null:selfId();
      const list=existing?state.profiles.map(p=>p.profile_id===draft.profile_id?draft:p):[...state.profiles,draft];
      if (save(list,me,error)) {
        if (choose) select([draft.profile_id]);
        else manage();
      }
    };
    modal(existing?'编辑档案':'新建档案',form);
  }
  return {manage,create:()=>edit(null,true)};
}
