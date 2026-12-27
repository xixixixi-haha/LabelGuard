"""Conservative scope for a current-label question. Never evidence."""
import re

USES = {"棕榈油": "LG_READ_PALM", "谷氨酸钠": "LG_READ_MSG"}
WEIGHT = re.compile("热量|能量|减肥|减脂|控制体重|千卡|大卡|千焦|kcal|kJ", re.I)


def detailed(q):
    return bool(re.search(r"(完整|详细|全面|展开)(的|地|一下)?(分析|比较|对比|报告)",q))


def structure(q):
    return bool(re.search("减肥|减脂|控制体重|为什么.*(?:热量|能量)|供能|营养结构|热量.*来源|能量.*来源", q))


def terminology(req):
    q = (req.question or "").strip().rstrip("?？。")
    if not q or re.search("过敏|冲突|接触|差异|含量|风险|比较|致敏|不耐受|能吃|减肥|减脂", q):
        return None
    for label in req.labels:
        for field in label.fields:
            row = field.observation
            term = row.name.strip()
            if row.section != "ingredients" or not 0 < len(term) <= 100:
                continue
            token = re.escape(term)
            if re.fullmatch(
                rf"(?:什么是|解释一下|解释|为什么(?:配料(?:表)?里)?(?:会有|添加|加了|有)){token}"
                rf"|{token}(?:是什么(?:[，, ]*有什么作用)?|是什么意思|有什么作用|的作用|有什么用)", q
            ):
                return term
    return None


def nutrient_targets(question, kb):
    q = question.replace("乳糖", "").replace("谷氨酸钠", "").replace("无蔗糖", "糖")
    targets = set()
    if WEIGHT.search(q) or structure(q) or re.fullmatch(r"(?:那|如果)?(?:吃|喝|食用)(?:了)?\s*[\d.]+\s*(?:克|毫升|g|ml)(?:呢)?[?？]?", q, re.I):
        targets.add("energy")
    for item in sorted(kb.nutrition_options, key=lambda x: -len(x["label"])):
        if item["label"] in q:
            targets.add(item["id"])
            q = q.replace(item["label"], "")
    return targets


def simple_nutrition(q, targets):
    # An ingredient or safety sub-question must retain exploration.
    return bool(targets and not re.search(
        "过敏|不耐|配料|成分冲突|花生|牛奶|小麦|鸡蛋|大豆|含不含|有没有|能不能喝|交叉|风险|用药|疾病|含有|比较|对比|区别|以及|并且|为什么|作用|蔗糖|乳糖|棕榈油|谷氨酸钠", q
    ) and len(targets) == 1 and len(q) <= 60)
