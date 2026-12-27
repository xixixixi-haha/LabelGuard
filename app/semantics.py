"""Bounded Chinese proposition parser. Reject any unparsed assertion.

Values are checked against the cited product and field, not the surrounding
conversation. A clause may inherit a basis, never a different product.
"""
import re
from unicodedata import normalize

from app.ingredient_rules import entries, unreliable
from app.nutrition import consumed, display_number, display_value, energy_split, exact, normalized_amount

NAMES = {"热量": "energy", "能量": "energy", "碳水化合物": "carbohydrate",
         "碳水": "carbohydrate", "脂肪": "fat", "总脂肪": "fat", "糖": "sugar",
         "蛋白质": "protein", "蛋白": "protein", "饱和脂肪": "saturated_fat",
         "饱和脂肪酸": "saturated_fat", "钠": "sodium", "膳食纤维": "fiber"}
NAME = "(?:" + "|".join(sorted(NAMES, key=len, reverse=True)) + ")"
NUMBER = r"\d+(?:\.\d+)?"
UNIT = r"(?:kcal|kJ|mg|g|%)"
QTY = rf"(?:约为|大约|约|近)?({NUMBER})({UNIT})"
BASE = r"每(?:100g|100mL|份(?:\(?\d+(?:\.\d+)?(?:g|mL)\)?)?)"
HEADINGS = {"热量参考", "能量参考", "热量", "食用参考", "减脂重点看结构", "供能结构",
            "能量从哪里来", "营养结构", "怎么看", "怎么吃", "份量参考", "配料用途", "实际份量"}
FILL = r"(?>按标签(?:标示)?|标签(?:显示|标示|上写着)?|从标签看|这款(?:食品|食物|产品)?|其中|它|相当于|也就是|换算后|约合|折合|含有|含|提供|可提供|约为|为|是|有|的|中|约|来看|按|计算|总共|大约|相当于|原标签|标注|计|算下来|从|换算成)*"


def clean(text):
    text = re.sub(r"[^\S\n]+", "", normalize("NFKC", text).replace("**", ""))
    text = re.sub(r"(?<=\d)ml", "mL", text, flags=re.I)
    for word, token in (("毫克","mg"), ("千克","kg"), ("克","g"), ("毫升","mL"),
                        ("千焦","kJ"), ("千卡路里","kcal"), ("千卡","kcal"), ("大卡","kcal")):
        text = text.replace(word, token)
    text = text.replace("营养素参考值(NRV)", "NRV").replace("NRV(营养素参考值)", "NRV")
    text = text.replace("约等于", "约为")
    text = text.replace("NRV百分比", "NRV").replace("NRV占比", "NRV")
    return text.replace("千卡", "kcal").replace("KJ", "kJ").replace("−", "-")


def shown(value, unit):
    return exact(display_number(value, unit).lstrip("约"))


def comparison(run, result, claim, text):
    report = result.comparison
    if not report or len(claim.evidence) != 2:
        return False
    # Both references and the direction must correspond to this one difference.
    for row in report.differences:
        if row.status != "comparable":
            continue
        if not all(ref.product_id == pid and ref.field_ids == [fid] and
                   set(ref.rule_ids) == {"LG_NORMALIZE","LG_COMPARE"}
                   for ref, pid, fid in zip(claim.evidence,
                       (report.product_a_id, report.product_b_id), (row.field_a_id, row.field_b_id))):
            continue
        base = "每100g" if row.basis == "per_100g" else "每100mL"
        if re.findall(BASE,text) != [base]:
            return False
        if any(f.origin=="user_edit" and f.field_id in ref.field_ids
               for ref in claim.evidence for label in run.req.labels if label.product_id==ref.product_id
               for f in label.fields):
            if not text.startswith(("按用户更正","根据用户更正")):
                return False
            text = re.sub(r"^(?:按用户更正|根据用户更正)(?:信息)?[,的]?","",text)
        names = re.findall(NAME, text)
        if not names or any(NAMES[n] != row.nutrient for n in names):
            return False
        s = re.sub(NAME, "", text.replace("商品", "").replace("款", ""))
        s = re.sub(r"按|同样|比较|相比|来看|计算|控制|[,:。;()]|"+base, "", s)
        direction = "A" if row.delta_b_minus_a > 0 else "B"
        other = "B" if direction == "A" else "A"
        lower, higher = (direction, other)
        seen = False
        for places in range(14):
            a,b = [exact(display_value(v,row.unit,row.basis,row.nutrient,run.knowledge,places).lstrip("约"))
                   for v in (row.value_a,row.value_b)]
            if a != b or not row.delta_b_minus_a:
                break
        for side, value in (("A", a), ("B", b)):
            def amount(m):
                return "" if exact(m[1]) == value else "!"
            s, count = re.subn(side + rf"(?:为|是|含|有|提供)?约?({NUMBER})"+row.unit, amount, s)
            seen |= bool(count)
        d = row.delta_b_minus_a
        if d:
            relation = rf"(?:{lower}(?:比{higher})?(?:更低|低|少)|{higher}(?:比{lower})?(?:更高|高|多))"
            m = re.fullmatch(relation + rf"(?:约?({NUMBER}){row.unit})?",s)
            if m:
                return not m[1] or exact(m[1]) == shown(abs(d),row.unit)
        elif s in {"两者相同","一样","相同"}:
            return True
        delta = re.fullmatch(rf"B-A(?:为|=)?约?([+-]?{NUMBER}){row.unit}",s)
        return exact(delta[1]) == shown(d,row.unit) if delta else seen and not s
    return False


# Each knowledge predicate has a specific rule and a complete positive or
# limiting meaning. A free suffix, changed polarity or causal claim fails.
READINGS = {
    "LG_READ_MSG": (
        r"谷氨酸钠(?:就是|是|属于)谷氨酸的?钠盐",
        r"(?:谷氨酸钠|它)?(?:在食品(?:加工)?中)?(?:的)?(?:常见|一般|主要|通常)?(?:作用|用途)?(?:是|可|可以|常|会)?(?:被)?(?:用来|用于|起到|作为)?(?:增味剂?|提鲜|增强鲜味|提升鲜味|增加鲜味|突出鲜味|让食物更鲜)(?:的作用)?",
    ),
    "LG_READ_PALM": (
        r"棕榈油(?=.*(?:方便面|面饼))(?:在方便面(?:生产|加工)?中)?(?:一般|通常|常见|主要)?(?:可以|常|可)?(?:用来|用于|作为|用作)(?:油炸|炸制)(?:方便面|面饼)?(?:的?用油)?",
        r"(?:油炸)?方便面(?:在)?(?:油炸|炸制|生产)?(?:时|中)?(?:常|可以|可)(?:使用|用)棕榈油",
    ),
    "LG_READ_SUCROSE": (
        r"[“「]?无蔗糖[”」]?(?:不等于|不代表|并不意味着|并非|并不等于)[“「]?(?:无糖|没有糖|不含糖)[”」]?",
        r"(?:比如|例如)果糖",
        r"(?:食品|这款食品|它)?(?:仍|还|也)?可能(?:含有|含|有)其他(?:种类的)?糖",
    ),
    "LG_READ_LACTOSE": (
        r"乳成分(?:表示|是|指)(?:一种)?来源类别",
        r"乳糖是(?:牛奶|乳|奶)中(?:的)?(?:一种)?糖",
        r"乳糖不耐受(?:和|与)(?:消化乳糖|乳糖消化|乳糖的消化)有关",
        r"(?:牛奶|乳|牛奶蛋白|乳蛋白)过敏(?:则)?(?:涉及|是|与)免疫(?:系统|反应)(?:有关)?",
        r"(?:仅凭|只看|单凭)?乳成分(?:标示|声明)?(?:无法|不能)(?:说明|判断|确定|推算)乳糖(?:的)?含量(?:或个人耐受情况)?",
    ),
    "LG_READ_FAT": (r"脂肪(?:也|能|可以|可)?(?:提供能量|供能|是必需脂肪酸的来源)",),
    "LG_READ_SATURATED": (r"饱和脂肪(?:酸)?(?:是|属于|包含在)(?:总)?脂肪(?:的一部分|中)?",),
    "LG_READ_ENERGY": (
        r"(?:判断|评价)(?:能量|热量)?高低(?:需要|要有|需要有)(?:同类|明确的|可比的)(?:参照|对照|比较对象)",
        r"(?:减脂|减肥|控制体重|控制热量)?(?:期间|时)?(?:可以|建议)?(?:把|将)(?:实际|这次|这一份|这部分|吃下的)*(?:热量|能量)(?:算进|计入|纳入)(?:一天|全天|当天)的?总(?:热量|能量|摄入量)",
        r"NRV(?:是|指)(?:营养素参考值|标签参考值)",
        r"(?:NRV|这个比例|它)(?:不是|不等于|不能当作|不代表)(?:你|个人|每天|的|每日)*(?:热量|能量|摄入)(?:预算|配额|目标|上限)",
        r"(?:如果|想要|想)?(?:控制热量|控制体重|减脂|减肥)?(?:时|期间|的话)?(?:可以|建议|要|重点|更要|先|关键是)*(?:关注|看|留意|考虑|结合)(?:实际|自己|每次|一共|吃的|吃了|吃下的|吃多少|食用|摄入|这一餐的|全天|的)*(?:量|份量|分量|g数|总能量|总热量|多少)",
        r"(?:你|这次|你这次|你一般|你一次)?(?:准备|想|打算|实际|会)?(?:吃|食用|喝)(?:了)?多少(?:g|毫升|mL)?(?:呢)?",
        r"(?:没有|缺少)(?:同类|明确的|可比的|同类食品的)?(?:比较对象|参照|对照|比较依据)",
        r"(?:仅凭标签|单看标签|单凭这个数值)?(?:还)?(?:无法|不能|不好)(?:直接)?(?:判断|判定)(?:热量|能量)?(?:的)?高低",
    ),
    "LG_ENERGY_SPLIT": (
        r"(?:这个|以上|三项)?估算(?:值|结果|合计)?(?:可能|会)?(?:因修约|因四舍五入)?(?:与|和)(?:包装|标签|标示)(?:的|标示|上|总|能量|热量)*(?:略有差异|不同|有差异|不完全一致|有出入)",
        r"(?:实际|换算时|总能量|热量)?(?:仍|请|应)?以(?:包装|标签)(?:标示|标注|的|总|能量|热量)*为准",
    )
}


def knowledge(clause, rules):
    if {"LG_READ_PALM","LG_READ_MSG"} <= rules and not clause.startswith(("谷氨酸钠","棕榈油")):
        return False
    if rules & {"LG_READ_PALM","LG_READ_MSG"} and re.fullmatch(
            r"(?:仅凭|单看)?(?:标签|配料表)?(?:无法|不能)(?:确定|判断|确认)(?:厂家|厂商|这款产品)?(?:的|实际|具体|添加)*(?:用途|用量|目的|添加量|用途和添加量)",clause):
        return True
    return any(re.fullmatch(pattern,clause) for rid in rules for pattern in READINGS.get(rid,()))


def supported(field, value, rules, basis, amount, unit, kb, approx):
    o = field.observation
    if unit == "%":
        ids = [r for r in rules & set(value.rule_ids) if r.startswith("N_NRV_")]
        if not ids or value.nutrient=="sugar" or "不一致" in (value.reference_note or ""):
            return False
        if basis==o.basis and o.nrv_percent is not None:
            return amount==exact(o.nrv_percent)
        denominator = kb.get_rule(ids[0])["value"]
        return (basis==value.basis and o.nrv_percent is None and denominator
                and amount==round(normalized_amount(value,o)*100/denominator))
    if unit == "kcal":
        if value.nutrient != "energy" or "LG_READ_ENERGY" not in rules:
            return False
        source = exact(o.amount) if basis == o.basis else normalized_amount(value,o) if basis == value.basis else None
        return (source is not None and shown(source/exact("4.184"),unit)==amount
                and (approx or source==amount*exact("4.184")))
    if basis == o.basis and o.unit == unit and exact(o.amount) == amount:
        return True
    if basis != value.basis or value.unit != unit:
        return False
    reading = display_value(normalized_amount(value,o),unit,basis,value.nutrient,kb)
    return (approx or not reading.startswith("约")) and amount == exact(reading.lstrip("约"))


def screening(run, result, ref, text):
    states = {
        "detected": r"(?:已|明确)?(?:检出冲突|检出相关成分|找到明确匹配)",
        "potential": r"(?:存在潜在风险|可能含有相关成分)(?:,实际情况未确认)?",
        "unknown": r"(?:目前|暂时)?(?:无法判断|无法确认|信息不足)",
        "not_detected": r"在当前可核对的标签范围及本知识词表内暂未检出相关匹配,不代表无该成分或可安全食用",
    }
    for report in result.profile_reports:
        if report.product_id != ref.product_id:
            continue
        n = run.members.index(report.profile_id)+1
        for i, item in enumerate(report.screening,1):
            if set(item.field_ids)!=set(ref.field_ids) or set(item.rule_ids)!=set(ref.rule_ids):
                continue
            subject = f"成员{n}的第{i}项(?:成分)?(?:筛查|关注项)?"
            if re.fullmatch(subject+"(?:为|结果为|:|,)?"+states[item.status]+"。?",text):
                return True
    return False


def verified_language(run, result, allowed, claim):
    text = clean(claim.text)
    if not text or any(x in text for x in ("<",">","http","绝对安全","放心吃","保证","治愈")):
        return "unsupported_statement"
    refs = claim.evidence
    if len(refs)>1 and len({r.product_id for r in refs})==1:
        refs = [refs[0].model_copy(update={
            "field_ids": list(dict.fromkeys(f for r in refs for f in r.field_ids)),
            "rule_ids": list(dict.fromkeys(k for r in refs for k in r.rule_ids))})]
    if len(refs) != 1:
        return None if comparison(run,result,claim,text) else "unsupported_statement"
    ref = refs[0]
    pid = ref.product_id
    slot = "AB"[run.products.index(pid)]
    if len(run.products)>1:
        if not re.match(rf"^(?:商品)?{slot}(?:款|,|:|每|的)",text):
            return "field_binding"
        text = re.sub(rf"^(?:商品)?{slot}款?[,：:]?", "",text)
    elif text.startswith("商品"+pid):
        text = text[len("商品"+pid):].lstrip(",:")
    fields, rules = set(ref.field_ids), set(ref.rule_ids)
    if len(fields)!=len(ref.field_ids) or len(rules)!=len(ref.rule_ids):
        return "inapplicable_evidence"
    if rules & {"LG_DETECTED","LG_UNKNOWN","LG_NOT_DETECTED","LG_POTENTIAL"}:
        return None if screening(run,result,ref,text) else "unsupported_statement"
    # A reference must be backed by current tool facts or a complete derived proof.
    proofs = [c.evidence[0] for c in allowed if len(c.evidence)==1 and
              c.evidence[0].product_id==pid and set(c.evidence[0].field_ids)<=fields
              and set(c.evidence[0].rule_ids)<=rules]
    label = next(l for l in run.req.labels if l.product_id==pid)
    report = next(p for p in result.product_reports if p.product_id==pid)
    source = {f.field_id:f for f in label.fields if f.field_id in fields}
    values = {v.field_id:v for v in report.nutrition_values if v.field_id in fields and
              v.value_status=="available" and "LG_NORMALIZE" in rules and "LG_NORMALIZE" in v.rule_ids}
    relevant = set().union(*(set(s.rule_ids) for s in proofs))
    relevant.update(r for v in values.values() for r in v.rule_ids if r.startswith("N_NRV_"))
    for c in allowed:
        e = c.evidence[0]
        if e.product_id == pid and set(e.field_ids) <= values.keys():
            relevant.update(r for r in e.rule_ids if r.startswith("LG_READ_"))
    if values:
        relevant.add("LG_NORMALIZE")
    if run.numeric_only and not run.structure and any(v.nutrient not in run.targets for v in values.values()):
        return "inapplicable_evidence"
    if not rules <= relevant or not fields <= set(values).union(*(s.field_ids for s in proofs)):
        return "inapplicable_evidence"
    split = energy_split(label,report.nutrition_values,run.knowledge) if "LG_ENERGY_SPLIT" in rules else None
    if "LG_ENERGY_SPLIT" in rules and (not split or not set(split.fields)<=fields):
        return "inapplicable_evidence"
    if any(f.origin=="user_edit" for f in source.values()):
        if not text.startswith(("按用户更正","根据用户更正","按手动录入")):
            return "field_binding"
        text = re.sub(r"^(?:按用户更正|根据用户更正|按手动录入)(?:信息)?[,的]?","",text)
    # Only rephrase explicit, known terms from actually retrieved fields.
    anchors = {}
    if any(f.observation.section != "nutrition" for f in source.values()):
        for entry in entries(label,run.knowledge):
            if entry.field.field_id not in fields or entry.broken or unreliable(label,entry.field):
                continue
            for term in entry.terms:
                if (term in {"谷氨酸钠","棕榈油"} or run.knowledge.match_term(term)):
                    anchors.setdefault(term,set()).add(entry.polarity)
    if len({(f.observation.serving_amount,f.observation.serving_unit) for f in source.values()
            if f.observation.basis=="per_serving"})>1 and "每份" in text:
        return "field_binding"
    return None if clauses(run, text, values, source, rules, split, anchors) else "unsupported_statement"


def clauses(run, text, values, source, rules, split, anchors):
    text = re.sub(r"每份\((" + NUMBER + r"(?:g|mL))\)",r"每份\1",text)
    basis = last = serving = intake = None
    pending_basis = False
    proved = False
    labels = {v.nutrient for v in values.values()}
    suffix = re.fullmatch(r"(.+?)\((" + BASE + r")\)。?", text)
    if suffix and not re.search(BASE,suffix[1]):
        text = suffix[2] + suffix[1]
    for part in re.split(r"[。;,:、!?()\n]+|(?<=g)(?:和|以及)(?="+NAME+")", text):
        if not part or part.strip("【】") in HEADINGS:
            continue
        named = re.fullmatch(r"(?:标签|配料表|包装)?(?:中|上)?(?:标示|声明|写着|注明|列出)?(可能含有|可能含|含有|含|列有)(.+)",part)
        if named and named[2] in anchors:
            polarity = "may_contain" if named[1].startswith("可能") else "contains"
            if anchors[named[2]] != {polarity}:
                return False
            proved=True
            continue
        if ("LG_READ_ENERGY" in rules and part in {
                "减脂期间可以按实际吃的份量折算热量", "再计入全天总摄入量",
                "减脂期间可以按实际吃的分量折算热量"}):
            proved = True
            continue
        if re.fullmatch(r"(?:减脂|减肥|控制体重)(?:期间|时)?", part) and "LG_READ_ENERGY" in rules:
            continue
        if knowledge(part,rules):
            proved = True
            continue
        if re.fullmatch(r"糖(?:已)?(?:包含在|属于|计入)(?:总)?碳水(?:化合物)?(?:里|中)?",part):
            if not {"sugar","carbohydrate"} <= labels or not split:
                return False
            proved = True
            continue
        if re.fullmatch(r"(?:糖和饱和脂肪|两者|这两项)?(?:无需|不用|不应|不)(?:再|另外)?重复(?:计算|计入|相加|计能)",part):
            if not split or not {"sugar","saturated_fat"} <= labels:
                return False
            continue
        if basis=="per_serving" and re.fullmatch(NUMBER+r"(?:g|mL)",part):
            if last or serving:
                return False
            serving=part
            continue
        base = re.search(BASE,part)
        if base:
            if pending_basis or len(re.findall(BASE,part))!=1:
                return False
            pending_basis=True
            raw=base[0]
            basis={"每100g":"per_100g","每100mL":"per_100ml"}.get(raw,"per_serving")
            serving=(raw[2:] or None) if basis=="per_serving" else None
            last=intake=None
            part=part[:base.start()]+part[base.end():]
            if not part or part in ("按","按算","按计算","以计","以计算","换算到","来看","按估算"):
                continue
        portion = re.match(r"(?:如果|按|假如)?(?:实际)?(?:吃|喝|食用|摄入)(?:了)?("+NUMBER+r")(g|mL)(?:估算|计算|的话)?",part)
        if portion:
            if pending_basis:
                return False
            pending_basis = True
            intake = next((a for v in values.values() if v.nutrient=="energy"
                           and (a:=consumed(run.req.question,v,source[v.field_id].observation)) and a[:2]==portion.groups()),None)
            if not intake:
                return False
            basis,last="intake","energy"
            part=part[portion.end():]
            if not part:
                continue
        main = re.fullmatch(r"(?:估算|从三项看|其中|这款食品)?(?:主要|大部分|最多的)?(?:能量|热量|供能)(?:主要)?(?:来自于|来自|来源是|由)("+NAME+")(?:提供)?",part)
        reverse = re.fullmatch(r"(?:其中|供能结构中)?("+NAME+r")(?:供能占比最高|是主要(?:的)?(?:供能|能量|热量)来源|贡献最多|供能最多)",part)
        if part.startswith("供能结构中") and part.endswith("占比最高"):
            reverse = re.fullmatch(r"供能结构中("+NAME+r")占比最高",part)
        if main or reverse:
            last=NAMES[(main or reverse)[1]]
            if not split or split.main!=last or (basis and basis!=split.basis):
                return False
            if "大部分" in part and 2*split.parts[last]<=sum(split.parts.values()):
                return False
            pending_basis = False
            proved=True
            continue
        ratio = re.fullmatch(r"(?:其中)?("+NAME+r")?(?:约)?占(?:这)?三项(?:估算)?(?:供能总量|供能|能量|总量|合计)(?:的)?约?("+NUMBER+r")%",part)
        if ratio:
            key=NAMES[ratio[1]] if ratio[1] else last
            if not split or (basis and basis != split.basis) or key not in split.parts:
                return False
            percent = exact(ratio[2])
            if percent != split.percent(key) or (
                    "约" not in part and percent * sum(split.parts.values()) != split.parts[key] * 100):
                return False
            pending_basis = False
            proved=True
            continue
        contribution = re.fullmatch(r"(?:其中)?("+NAME+r")(?:估算|预计|约)?(?:提供|供能|贡献)(?:能量|热量)?约?("+NUMBER+r")kJ",part)
        if contribution and NAMES[contribution[1]]!="energy":
            key=NAMES[contribution[1]]
            if (not split or key not in split.parts or basis!=split.basis or
                    exact(contribution[2])!=shown(split.parts[key],"kJ") or
                    ("约" not in part and exact(contribution[2])!=split.parts[key])):
                return False
            pending_basis=False
            proved,last=True,key
            continue
        quantities=list(re.finditer(QTY,part))
        names=re.findall(NAME,part)
        if not quantities or len(names)>1 or not basis:
            return False
        if names:
            if "其中" in part and (not last or {"sugar":"carbohydrate","saturated_fat":"fat"}.get(NAMES[names[0]]) != last
                                 or not split or split.basis!=basis):
                return False
            last=NAMES[names[0]]
        if not last and quantities[0][2] in ("kJ","kcal"):
            last="energy"
        if not last:
            return False
        nrv = "NRV" in part or "营养素参考值" in part
        rest = re.sub(QTY,"",part)
        rest = re.sub(NAME,"",rest)
        rest = re.sub(r"营养素参考值|NRV|含量|占|相当于|换算到|换算为|摄入|可提供|约合|折算|合计","",rest)
        if len(rest)>60 or not re.fullmatch(FILL,rest):
            return False
        if len(quantities)>1 and [t[2] for t in quantities]!=["kJ","kcal"]:
            return False
        previous_end = 0
        for token in quantities:
            amount,unit=exact(token[1]),token[2]
            qualifier = part[previous_end:token.start(1)]
            approx = "约" in qualifier or "估算" in qualifier or "近" in token[0]
            previous_end = token.end()
            if (unit=="%")!=nrv:
                return False
            if intake:
                if (last!="energy" or unit not in ("kJ","kcal") or "LG_READ_ENERGY" not in rules
                        or (not approx and amount*(exact("4.184") if unit=="kcal" else 1)!=intake[2])
                        or amount!=shown(intake[2]/(exact("4.184") if unit=="kcal" else 1),unit)):
                    return False
            elif not any(v.nutrient==last and
                    (not serving or serving==f"{source[fid].observation.serving_amount}{source[fid].observation.serving_unit}")
                    and supported(source[fid],v,rules,basis,amount,unit,run.knowledge,approx)
                    for fid,v in values.items()):
                return False
        pending_basis=False
        proved=True
    return proved and not pending_basis
