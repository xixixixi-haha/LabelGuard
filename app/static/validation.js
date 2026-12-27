import {references} from './references.js';
import {definitions} from './schema.js';

// Only the keywords used in the frozen client contracts.
function matches(rule, value) {
  if (rule.$ref) return matches(definitions[rule.$ref.split('/').pop()], value);
  if (rule.anyOf) return rule.anyOf.some(option => matches(option, value));
  if (rule.enum) return rule.enum.includes(value);
  switch (rule.type) {
    case 'null': return value === null;
    case 'boolean': return typeof value === 'boolean';
    case 'integer': return Number.isSafeInteger(value) && value >= (rule.minimum ?? -Infinity);
    case 'number': return Number.isFinite(value) && value >= (rule.minimum ?? -Infinity);
    case 'string': {
      if (typeof value !== 'string') return false;
      if (rule.pattern) return new RegExp(rule.pattern).test(value);
      const length = [...value].length;
      return length >= rule.minLength && length <= rule.maxLength;
    }
    case 'array': return Array.isArray(value) && value.length >= rule.minItems &&
      value.length <= rule.maxItems && value.every(item => matches(rule.items, item));
    case 'object': return value !== null && typeof value === 'object' && !Array.isArray(value) &&
      Object.keys(value).length === rule.required.length &&
      rule.required.every(k => Object.hasOwn(value, k) && matches(rule.properties[k], value[k]));
    default: return false;
  }
}

export function valid(type, value) {
  return matches(definitions[type], value);
}

export function validLabel(label) {
  if (!valid('Label', label)) return false;
  const ids = new Set(label.sources.map(s => s.source_id));
  const refs = list => new Set(list).size === list.length && list.every(id => ids.has(id));
  return ids.size === label.sources.length &&
    new Set(label.sources.map(s => s.sha256)).size === ids.size &&
    new Set(label.fields.map(f => f.field_id)).size === label.fields.length &&
    label.issues.every(i => refs(i.source_ids)) &&
    label.fields.every(({origin, observation: o}) => {
      if (!refs(o.source_ids) || (origin === 'image' && !o.source_ids.length)) return false;
      if ((o.section === 'declarations') !== (o.declaration_kind !== null)) return false;
      if (o.section === 'nutrition') return o.nutrient !== null && o.basis !== null;
      return [o.nutrient, o.amount, o.unit, o.basis, o.serving_amount, o.serving_unit, o.nrv_percent]
        .every(v => v === null);
    });
}

export function bound(response, snapshot) {
  if (!valid('ParseResponse', response) || response.request_id !== snapshot.id) return false;
  const {label} = response;
  const prior = snapshot.previous?.sources ?? [];
  const hashes = new Set([...prior.map(s => s.sha256), ...snapshot.images.map(i => i.hash)]);
  return validLabel(label) && label.product_id === snapshot.productId &&
    label.revision === snapshot.revision + Number(hashes.size > prior.length) &&
    label.sources.length === hashes.size && label.sources.every(s => hashes.has(s.sha256)) &&
    prior.every(p => label.sources.some(s => s.source_id === p.source_id && s.sha256 === p.sha256));
}

export function boundAnalysis(result, req) {
  if (!valid('AnalysisResult',result) || result.request_id!==req.request_id ||
      result.mode!==req.mode || result.task!==req.task) return false;
  const {labels,profiles}=req;
  const pid=id => labels.find(l => l.product_id===id);
  const member=id => profiles.find(p => p.profile_id===id);
  const field=(id,f) => pid(id)?.fields.find(item => item.field_id===f)?.observation;
  const known=rules => rules.every(id => Object.hasOwn(references.rules,id));
  const refs=(id,fields,rules) => pid(id) && fields.every(f => field(id,f)) && known(rules);
  const claims=list => list.every(c => c.evidence.every(e =>
    (e.field_ids.length || e.rule_ids.length) && refs(e.product_id,e.field_ids,e.rule_ids)));
  const unique=(list,key) => new Set(list.map(key)).size===list.length;
  if (result.label_versions.length!==labels.length || !result.label_versions.every((v,i) =>
      v.product_id===labels[i].product_id && v.revision===labels[i].revision) ||
      !claims(result.claims) || !result.clarifications.every(q => pid(q.product_id))) return false;
  if (!unique(result.product_reports,r => r.product_id) ||
      !unique(result.profile_reports,r => r.product_id+':'+r.profile_id)) return false;
  if (result.status==='complete' && (result.product_reports.length!==labels.length ||
      (req.task!=='follow_up' && result.profile_reports.length!==labels.length*profiles.length))) return false;
  for (const r of result.product_reports) {
    const id=r.product_id;
    if (!pid(id) || !r.ingredient_notes.every(n => refs(id,[n.field_id],n.rule_ids) &&
        field(id,n.field_id).section!=='nutrition')) return false;
    for (const v of r.nutrition_values) {
      if (!known(v.rule_ids) || field(id,v.field_id)?.nutrient!==v.nutrient ||
          (v.value_status==='available' ? v.value===null || !v.unit || v.basis==='unknown' : v.value!==null)) return false;
    }
  }
  for (const r of result.profile_reports) {
    const m=member(r.profile_id);
    if (!m || !pid(r.product_id) || !r.nutrition_field_ids.every(f =>
        m.nutrition_focus.includes(field(r.product_id,f)?.nutrient))) return false;
    if (!r.screening.every(i => refs(r.product_id,i.field_ids,i.rule_ids) &&
        m[i.focus_type+'_focus'].includes(i.focus_value))) return false;
  }
  const c=result.comparison;
  if (!c) return req.task!=='compare' || result.status!=='complete';
  if (labels.length!==2 || c.product_a_id!==labels[0].product_id || c.product_b_id!==labels[1].product_id ||
      !claims(c.claims) || !unique(c.member_summaries,m => m.profile_id) ||
      !c.member_summaries.every(m => member(m.profile_id) && claims(m.claims))) return false;
  return c.differences.every(d => {
    if ((d.field_a_id && field(c.product_a_id,d.field_a_id)?.nutrient!==d.nutrient) ||
        (d.field_b_id && field(c.product_b_id,d.field_b_id)?.nutrient!==d.nutrient)) return false;
    return d.status==='unavailable' ? d.delta_b_minus_a===null :
      d.field_a_id && d.field_b_id && d.unit && d.basis!=='unknown' &&
      [d.value_a,d.value_b,d.delta_b_minus_a].every(Number.isFinite);
  });
}
