import {selection} from './selection.js';
import {crop,limit,sizeText,ImageProblem} from './images.js';
import {$,modal,el,button} from './render.js';

export function openCrop(img, apply) {
  const panel = $('panel'), original = img.original;
  const stage = el('div','','stage'), image = el('img');
  const feedback = el('p','','cropInfo');
  const preview = el('img','','jpegPreview'), actions = el('div','','row');
  const png = button('应用裁剪',() => encode(false),'primary');
  const jpeg = button('预览高清 JPEG',() => encode(true),'soft');
  const accept = button('确认采用 JPEG',() => save(candidate),'primary');
  const url = URL.createObjectURL(original.file);
  let area, candidate, active=true, working=false;
  feedback.setAttribute('role','status');
  image.width=original.width;
  image.height=original.height;
  image.src = url;
  image.alt = '待裁剪原图';
  image.draggable = false;
  preview.alt = '高清 JPEG 效果预览';
  preview.hidden = jpeg.hidden = accept.hidden = png.disabled = true;
  actions.append(button('取消裁剪',() => panel.close()),jpeg,png,accept);
  const {frame,keys}=selection(stage,image,original,img.area,next=>{
    clearPreview();
    area=null;
    png.disabled=true;
    feedback.textContent=next.width+' × '+next.height+' 像素，点击绿色勾选确认选区。';
  },next=>{
    area=next;
    png.disabled=false;
    feedback.textContent=next.width+' × '+next.height+' 像素，已确认。可应用无损 PNG 裁剪。';
  });
  function clearPreview() {
    if (candidate) URL.revokeObjectURL(preview.src);
    preview.removeAttribute('src');
    candidate=null;
    preview.hidden=accept.hidden=jpeg.hidden=true;
    png.hidden=false;
  }
  panel.addEventListener('close',() => {
    active=false;
    URL.revokeObjectURL(url);
    clearPreview();
  },{once:true});
  function save(info) {
    if (!active || !panel.open) return;
    apply(info,area);
    panel.close();
  }
  async function encode(lossy) {
    if (working || !area) return;
    working=frame.inert=keys.inert=png.disabled=jpeg.disabled=true;
    feedback.textContent='正在原始像素尺寸下导出…';
    try {
      const info=await crop(original,area,lossy);
      if (!active || !panel.open) return;
      feedback.dataset.bytes=info.file.size;
      if (info.file.size>limit) {
        feedback.textContent=(lossy?'JPEG ':'无损 PNG ')+sizeText(info.file)+'，超过 6 MiB。'+
          (lossy?'请缩小区域或分图。':'可缩小区域，或选择高清 JPEG（质量 0.95，轻微有损）。');
        jpeg.hidden=lossy;
        png.hidden=true;
      } else if (!lossy) save(info);
      else {
        candidate=info;
        preview.width=info.width;
        preview.height=info.height;
        preview.src=URL.createObjectURL(info.file);
        feedback.textContent='高清 JPEG · '+sizeText(info.file)+' · 质量 0.95，轻微有损。请核对文字清晰度。';
        preview.hidden=accept.hidden=false;
        jpeg.hidden=true;
        accept.focus();
      }
    } catch (e) {
      feedback.textContent=e instanceof ImageProblem?e.message:'导出失败，请重新框选。';
    } finally {
      working=frame.inert=keys.inert=png.disabled=jpeg.disabled=false;
    }
  }
  modal('手动裁剪',el('p','拖动框选，拖边角调整，拖内部移动。也可选择整图，用 Tab 选中边角，方向键微调，按住 Shift 每次调整 10 像素。'),
    frame,keys,feedback,preview,actions);
}
