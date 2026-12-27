"""Loopback-only fixture for workbench_offline.cjs. Never load dotenv or a provider."""
import json
import os
import re
import socket
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conftest  # noqa: F401 - install the existing offline settings before importing main
from test_labels import FakeModel, ModelReply, create_app, draft


def vision(images, call):
    data = draft([source for source, _ in images], amount=call,
                 name='<img src=x onerror="window.unsafe=true">')
    if call == 1 or os.environ.get("PARTIAL_LABEL") or os.environ.get("DAY4_CAPTURE") or os.environ.get("NATURAL_CAPTURE"):
        data["name"] = "离线样品 · 谷物脆片"
        ids = data["ingredients"][0]["source_ids"]
        data["ingredients"].append(dict(name="谷氨酸钠", text="谷氨酸钠", source_ids=ids))
        data["ingredients"].append(dict(name="小麦粉", text="小麦粉", source_ids=ids))
        data["declarations"][0].update(name="含乳", text="含乳", declaration_kind="contains")
        data["nutrition"] = [
            dict(data["nutrition"][0], nutrient=key, name=name, amount=value, unit=unit,
                 text=f"{name} {value} {unit}", nrv_percent=percent)
            for key, name, value, unit, percent in [
                ("protein", "蛋白质", 12, "g", 20), ("fat", "脂肪", 9, "g", 15),
                ("sodium", "钠", 640, "mg", 32), ("energy", "能量", 1680, "kJ", 20),
            ]
        ]
    if os.environ.get("DAY4_CAPTURE"):
        data["name"] = "离线样品 · " + ("谷物脆片" if call == 1 else "燕麦脆片")
        data["ingredients"][0].update(name="燕麦片", text="燕麦片")
        data["declarations"][0].update(name="含乳", text="含乳", declaration_kind="contains")
        data["nutrition"] = [
            dict(data["nutrition"][0], nutrient=key, name=name, amount=value, unit=unit,
                 text=f"{name} {value} {unit}", nrv_percent=percent)
            for key,name,value,unit,percent in [
                ("energy","能量",1680 if call==1 else 1512,"kJ",20 if call==1 else 18),
                ("protein","蛋白质",12,"g",20),("fat","脂肪",9,"g",15),
                ("sodium","钠",640,"mg",32),("sugar","糖",4,"g",None)]
        ]
        if call == 1:
            data["name"] = "离线样品 · 方便面"
            data["ingredients"][0].update(name="棕榈油",text="棕榈油")
            data["nutrition"] = [
                dict(data["nutrition"][0], nutrient=key, name=name, amount=value, unit=unit,
                     text=f"{name} {value} {unit}", basis="per_serving", serving_amount=76,
                     serving_unit="g", nrv_percent=percent)
                for key,name,value,unit,percent in [
                    ("energy","能量",1527,"kJ",18),("protein","蛋白质",7.8,"g",13),
                    ("fat","脂肪",15,"g",25),("saturated_fat","饱和脂肪",8.3,"g",42),
                    ("sodium","钠",1322,"mg",66),("sugar","糖",3.1,"g",None)]
            ]
    if os.environ.get("NATURAL_CAPTURE"):
        data["name"] = "离线样品 · " + ("谷物脆片" if call == 1 else "燕麦脆片")
        data["ingredients"][0].update(name="燕麦片", text="燕麦片")
        data["declarations"][0].update(name="含乳", text="含乳", declaration_kind="contains")
        data["nutrition"] = [
            dict(data["nutrition"][0], nutrient=key, name=name, amount=value, unit=unit,
                 text=f"{name} {value} {unit}", nrv_percent=percent)
            for key,name,value,unit,percent in [
                ("energy","能量",1680 if call==1 else 1512,"kJ",20 if call==1 else 18),
                ("protein","蛋白质",12,"g",20),("fat","脂肪",9,"g",15),
                ("sodium","钠",640,"mg",32),("sugar","糖",4,"g",None)]
        ]
        if call == 1:
            data["nutrition"] = [
                dict(data["nutrition"][0], nutrient=key, name=name, amount=value, unit=unit,
                     text=f"{name} {value} {unit}", nrv_percent=percent)
                for key,name,value,unit,percent in [
                    ("energy","能量",1736,"kJ",21),("protein","蛋白质",6.5,"g",None),
                    ("fat","脂肪",5.3,"g",None),("saturated_fat","饱和脂肪",1.7,"g",None),
                    ("carbohydrate","碳水化合物",84.1,"g",None),("sugar","糖",37.9,"g",None)]
            ]
    if os.environ.get("PARTIAL_LABEL"):
        data["name"] = None
        data["issues"] = [dict(section="name",code="missing",
            message="Product name not visible on this label panel.",
            source_ids=data["nutrition"][0]["source_ids"])]
    return ModelReply(json.dumps(data), "test-only")


def paraphrases(options):
    """Rendering fixture only. Transform actual tool readings, retaining their refs."""
    by_rule = {r:c for c in options for e in c["evidence"] for r in e["rule_ids"]}
    energy = by_rule.get("LG_READ_ENERGY")
    if "LG_READ_MSG" in by_rule and not energy:
        msg = by_rule["LG_READ_MSG"]
        return [dict(msg,text="谷氨酸钠一般用于**增味**，可以用来提鲜。")]
    if not energy:
        return options[:1]
    fact, *tail = energy["text"].split("。")
    fact = fact.split(" ",2)[-1].replace("的能量为","提供").replace("（","（**").replace("）","**）")
    if "LG_ENERGY_SPLIT" not in by_rule:
        return [dict(energy,text=fact.split("，")[0]+"。")]
    split = by_rule["LG_ENERGY_SPLIT"]
    main = split["text"].split("。")[1].removeprefix("其中")
    facts, refs = {}, list(split["evidence"])
    for c in options:
        m = re.search(r"每100 g的(.+?)为 ([0-9.]+ g)。",c["text"])
        if m:
            facts[m[1]] = m[2]
            refs.extend(c["evidence"])
    lines = []
    for name,sub in (("碳水化合物","糖"),("脂肪","饱和脂肪"),("蛋白质",None)):
        if name in facts:
            lines.append(name+" "+facts[name]+("，其中"+sub+" "+facts[sub] if sub in facts else ""))
    return [dict(energy,text="**热量参考**\n"+fact+"。判断热量高低需要同类参照。"),
            dict(evidence=refs,text="**供能结构**\n"+main+"。每100克"+"；".join(lines)+"。估算可能与标签略有差异。"),
            dict(energy,text="**食用参考**\n减脂时可以把实际吃下的热量计入全天的总能量。"+tail[-1])]


class OfflineModel(FakeModel):
    async def text(self, messages, tools, timeout):
        # Pick only candidates from the real orchestrator, never invent an answer.
        allowed = json.loads(messages[-1]["content"]).get("allowed", {})
        options = allowed.get("claims", [])
        current = json.loads(messages[1]["content"])["current"]
        claims = options[:1]
        if os.environ.get("NATURAL_CAPTURE") and current["question"] and len(current["labels"])==1 and options:
            claims = paraphrases(options)
        return ModelReply(json.dumps({"claims": claims,
                                      "clarifications": []}), "test-only")


if __name__ == "__main__":
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        app = create_app(model_client=OfflineModel(vision))
        # The isolated mock suite intentionally issues >10 local requests per run.
        from app.main import admit
        app.dependency_overrides[admit] = lambda: None
        print(sock.getsockname()[1], flush=True)
        uvicorn.Server(uvicorn.Config(app, log_level="error")).run(sockets=[sock])
