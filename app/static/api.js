import {uid} from './state.js';
import {bound, boundAnalysis, valid} from './validation.js';

const messages = {
  400: '请求无效，请核对图片和标签。',
  413: '图片大小、尺寸、来源数量或标签记录超限，请调整后重试。',
  422: '图片或标签格式无法处理，请检查后重试。',
  429: '请求受限，暂时无法确认具体原因。请稍后重试。',
  500: '服务内部错误，请稍后重试。',
  502: '模型服务未能返回有效结果，请稍后重试。',
  503: '服务暂不可用，请稍后重试。',
  504: '请求超时，可稍后重试。'
};
const limits=new Set([
  '本服务的模型请求额度已用完，请联系服务管理员。',
  '当前同时处理的请求已达上限，请稍后重试。',
  '服务的访问来源记录已满，请稍后重试。',
  '模型供应商暂时限制了请求，请稍后重试。',
  '短时间内请求次数已达上限，请稍后重试。'
]);
export class RequestProblem extends Error {
  constructor(message,stage='请求准备') {
    super(message);
    this.stage=stage;
  }
}

export async function request(path, controller, options = {}, binary = false, allowMissing = false) {
  const timer = setTimeout(() => controller.abort(), 90000);
  try {
    const response = await fetch(path, {...options, signal: controller.signal,
      mode: 'same-origin', redirect: 'error', cache: 'no-store'});
    if (allowMissing && response.status===404) return null;
    if (!response.ok) {
      let message=messages[response.status] || '服务请求失败，请稍后重试。';
      if (response.status===429) {
        const data=await response.json().catch(()=>null);
        if (data?.code==='rate_limited' && limits.has(data.message)) message=data.message;
      }
      throw new RequestProblem(message,'HTTP '+response.status);
    }
    return binary ? await response.blob() : await response.json();
  } catch (error) {
    if (controller.signal.aborted) throw new RequestProblem('等待服务响应超时，服务端可能仍在处理。','客户端超时');
    if (error instanceof RequestProblem) throw error;
    if (error instanceof SyntaxError) throw new RequestProblem('响应格式异常，请重试。','响应解析');
    throw new RequestProblem('网络连接失败，请检查网络后重试。','网络连接');
  } finally {
    clearTimeout(timer);
  }
}

export function snapshot(p, session) {
  return {id: uid(), productId: p.productId, session_id:session.session_id, generation:session.generation, revision: p.revision,
    images: [...p.pending], previous: p.label, controller: new AbortController()};
}

export async function parse(snap) {
  const body = new FormData();
  body.set('request_id', snap.id);
  body.set('product_id', snap.productId);
  body.set('previous_label', snap.previous ? JSON.stringify(snap.previous) : '');
  for (const {file} of snap.images) body.append('images', file, 'label.' + file.type.split('/')[1]);
  const data = await request('/api/v1/labels/parse', snap.controller, {method: 'POST', body});
  if (!bound(data, snap)) throw new RequestProblem('响应格式、商品修订或图片来源不匹配，已忽略结果。');
  return data;
}

export async function catalog() {
  const data = await request('/api/v1/catalog', new AbortController());
  if (!valid('Catalog', data)) throw new RequestProblem('样例目录格式异常。');
  return data;
}

export async function exampleFile(path, controller) {
  const url = new URL(path, location.origin);
  if (url.origin !== location.origin || !url.pathname.startsWith('/static/') ||
      url.search || url.hash || url.username || url.password) throw new RequestProblem('样例路径无效。');
  const blob = await request(url, controller, {}, true);
  return new File([blob], 'example', {type: blob.type});
}


export async function analyze(req,controller) {
  if (!valid('AnalyzeRequest',req)) throw new RequestProblem('请求未发送，请检查问题、档案及标签格式。','请求校验');
  const result=await request('/api/v1/analyze',controller,{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(req)
  });
  if (!boundAnalysis(result,req)) throw new RequestProblem('分析响应格式、请求标识、商品修订、档案或证据不匹配，已忽略结果。','响应校验');
  return result;
}

export async function evaluation() {
  return request('/api/v1/evaluation/latest',new AbortController(),{},false,true);
}
