import {valid} from './validation.js';

export const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  n => n.toString(16).padStart(2, '0')).join('');

export function product(slot) {
  return {slot, productId: uid(), revision: 0, label: null, pending: [], uploaded: [],
    status: '', request: null, traces: []};
}

function session() {
  return {session_id:uid(), generation:0, title:'新分析', manual:false,
    products:{A:product('A')}, draft:'', messages:[], mode:'general', selected:[],
    analysis:null, retry:null, traces:[], result:null, route:null, stale:false, note:'', error:'', checking:false};
}

const first = session();
export const state = {sessions:[first], task:first, profiles:[], catalog:null};
export const current = () => state.task.products.A;
export const busy = () => !!state.task.analysis || state.task.checking || !!current().request;

export function invalidate(t = state.task) {
  t.generation++;
  if (t.analysis) {
    t.analysis.controller.abort();
    t.retry=t.analysis.turn;
    t.retry.parseInfo=null;
    t.analysis=null;
    t.error='已取消等待，服务商仍可能处理和计费。';
  }
  t.checking = false;
  for (const p of Object.values(t.products)) {
    if (!p.request) continue;
    p.request.controller.abort();
    p.request = null;
    t.error = '已取消等待，服务商仍可能处理和计费。可重新发送。';
  }
}

export function activate(t) {
  if (state.task === t) return;
  invalidate();
  state.task = t;
  t.generation++;
}

export function createSession() {
  if (state.sessions.length >= 3) return false;
  const t = session();
  state.sessions.push(t);
  activate(t);
  return true;
}

export function discard(t) {
  invalidate(t);
  for (const p of Object.values(t.products))
    for (const img of [...p.pending,...p.uploaded]) URL.revokeObjectURL(img.url);
  state.sessions = state.sessions.filter(s => s !== t);
  if (!state.sessions.length) state.sessions.push(session());
  if (state.task === t) activate(state.sessions[0]);
}

function clearResults(t) {
  t.result=t.route=t.retry=null;
  for (const m of t.messages) delete m.result;
}

export function applyLabel(p, label) {
  p.revision = label.revision;
  p.label = label;
  clearResults(state.task);
}

export function audience(t, ids) {
  invalidate(t);
  t.selected = ids;
  t.mode = ids.length > 1 ? 'family' : ids.length ? 'personal' : 'general';
  clearResults(t);
  t.stale = !!t.products.A.label;
}

// Shared with the profile editor. Only complete, valid Profile objects enter the library.
export const profileKey = 'labelguard.profiles';
export function syncProfiles(profiles) {
  if (!Array.isArray(profiles) || profiles.some(p => !valid('Profile',p)) ||
      new Set(profiles.map(p => p.profile_id)).size !== profiles.length) return false;
  const byId = (list,id) => list.find(p => p.profile_id === id);
  for (const t of state.sessions) {
    if (t.selected.some(id => JSON.stringify(byId(state.profiles,id)) !== JSON.stringify(byId(profiles,id)))) {
      const ids = t.selected.filter(id => byId(profiles,id));
      audience(t, ids.length === t.selected.length ? ids : []);
      t.stale = true;
    }
  }
  state.profiles = structuredClone(profiles);
  return true;
}

// Follow-up and full reports are mutually exclusive for a single send.
export function routeFor(t, text) {
  const question = text.trim() || null;
  const label=t.products.A.label;
  if (!label) return null;
  const {product_id,revision}=label;
  return {task:question ? 'follow_up' : 'analyze',
    question, label_versions:[{product_id,revision}]};
}
