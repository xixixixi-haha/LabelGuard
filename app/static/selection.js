import {el,button,icon} from './render.js';
import {rectangle,validateArea} from './images.js';

const clamp=(x,min,max)=>Math.max(min,Math.min(x,max));
function adjust(area,edge,dx,dy,{width,height}) {
  if (edge==='move') return {...area,left:clamp(area.left+dx,0,width-area.width),
    top:clamp(area.top+dy,0,height-area.height)};
  let {left,top}=area;
  let right=left+area.width, bottom=top+area.height;
  if (edge.includes('w')) left=clamp(left+dx,0,right-1);
  if (edge.includes('e')) right=clamp(right+dx,left+1,width);
  if (edge.includes('n')) top=clamp(top+dy,0,bottom-1);
  if (edge.includes('s')) bottom=clamp(bottom+dy,top+1,height);
  return {left,top,width:right-left,height:bottom-top};
}

export function selection(stage,image,original,initial,onChange,onConfirm) {
  const box=el('div','','selection');
  const check=button('',()=>{
    if (!area) return;
    check.setAttribute('aria-pressed','true');
    onConfirm(area);
  },'cropCheck primary icon');
  check.append(icon('check'));
  check.title='确认选区';
  check.setAttribute('aria-label',check.title);
  const frame=el('div','','cropFrame');
  const keys=el('div','','cropKeys');
  const all=button('选择整图',()=>set({left:0,top:0,width:original.width,height:original.height}));
  const arrows=el('div','','nudges');
  let area,drag,mode='move';
  for (const [edge,name] of Object.entries({move:'移动选区',nw:'左上角',n:'上边',ne:'右上角',
      e:'右边',se:'右下角',s:'下边',sw:'左下角',w:'左边'})) {
    const handle=button('',()=>{},'handle '+edge);
    handle.dataset.edge=edge;
    handle.setAttribute('aria-label',name);
    handle.title=name+'，方向键微调';
    handle.onfocus=()=>{ mode=edge; };
    handle.onclick=()=>{ mode=edge; };
    box.append(handle);
  }
  const directions={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
  function nudge(key,step) {
    if (!area) return;
    const [x,y]=directions[key];
    set(adjust(area,mode,x*step,y*step,original));
  }
  for (const [i,key] of Object.keys(directions).entries()) {
    const b=button('←→↑↓'[i],()=>nudge(key,1),'icon');
    b.setAttribute('aria-label','向'+'左右上下'[i]+'微调');
    arrows.append(b);
  }
  stage.onkeydown=e=>{
    if (!Object.hasOwn(directions,e.key)) return;
    e.preventDefault();
    nudge(e.key,e.shiftKey?10:1);
  };
  box.hidden=check.hidden=arrows.hidden=true;
  keys.append(all,arrows);
  stage.append(image,box);
  frame.append(stage,check);
  function set(next) {
    validateArea(next,original);
    area=next;
    box.hidden=check.hidden=arrows.hidden=false;
    check.setAttribute('aria-pressed','false');
    for (const [key,n] of Object.entries(area))
      box.style[key]=100*n/(['left','width'].includes(key)?original.width:original.height)+'%';
    check.style.left='clamp(22px,'+100*(area.left+area.width/2)/original.width+'%,calc(100% - 22px))';
    check.style.top='calc('+100*area.top/original.height+'% - 52px)';
    onChange(area);
  }
  stage.onpointerdown=e=>{
    if (drag || !e.isPrimary || e.button!==0) return;
    const edge=e.target.dataset.edge;
    if (area && !edge) return;
    mode=edge || 'move';
    const target=edge?e.target:stage;
    target.setPointerCapture(e.pointerId);
    drag={id:e.pointerId,x:e.clientX,y:e.clientY,area,bounds:image.getBoundingClientRect()};
  };
  function update(e) {
    if (drag?.id!==e.pointerId) return;
    const r=drag.bounds;
    const x=clamp(e.clientX,r.left,r.right),y=clamp(e.clientY,r.top,r.bottom);
    if (!drag.area) {
      if (Math.abs(x-drag.x)<1 || Math.abs(y-drag.y)<1) return;
      try { set(rectangle(drag,{x,y},r,original)); } catch { /* no full pixel selected yet */ }
    } else {
      const dx=Math.round((x-drag.x)*original.width/r.width);
      const dy=Math.round((y-drag.y)*original.height/r.height);
      const next=adjust(drag.area,mode,dx,dy,original);
      if (Object.keys(next).some(k=>next[k]!==area[k])) set(next);
    }
  }
  stage.onpointermove=update;
  stage.onpointerup=e=>{ if (drag?.id===e.pointerId) { update(e); drag=null; } };
  stage.onpointercancel=()=>{ drag=null; };
  if (initial) set(initial);
  return {frame,keys};
}
