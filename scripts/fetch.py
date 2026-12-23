#!/usr/bin/env python3
"""羊毛情报局 · 每小时抓取脚本（24 小时滚动搜集）。

设计：
- 多来源：公开 RSS（SOURCES_RSS）、公开网页（SOURCES_WEB，预留）、
  搜索 API（环境变量 SEARCH_API_KEY / SEARCH_API_URL 预留，无密钥时跳过）。
- 去重：按归一化标题+链接哈希去重。
- 分级：规则打分 -> S/A/B/C（见 grade()）。
- 标注：关键词判断是否绑卡/实名（见 flags()）。
- 容错：任一来源失败只跳过该来源；全部失败或结果为空时保留旧 data.json，
  绝不清空、不伪造数据。
用法：python3 scripts/fetch.py
"""
import hashlib, json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.json")
CST = timezone(timedelta(hours=8))

# 公开 RSS 来源：在此增删即可扩展（填真实可用的公开订阅地址）
SOURCES_RSS = [
    # {"name": "示例来源", "url": "https://example.com/feed.xml", "zone": "other-limited"},
]
# 公开网页来源（预留）：需按站点结构写解析，默认不启用，避免乱抓
SOURCES_WEB = []
# 搜索 API（预留）：在 GitHub Secrets 配置 SEARCH_API_KEY 后启用
SEARCH_QUERIES = ["免费额度 新用户", "立减金 活动", "会员 首月优惠", "外卖 满减券"]

ZONE_KEYWORDS = {
    "ai-cloud": ["AI", "大模型", "云服务器", "API额度", "token"],
    "pay-bank": ["银行", "信用卡", "支付", "立减金", "红包"],
    "shop-food": ["外卖", "电商", "满减", "优惠券", "购物"],
    "media-member": ["会员", "视频", "音乐", "影音"],
    "travel-local": ["打车", "机票", "酒店", "出行", "门票"],
}
BIND_WORDS = ["绑卡", "绑定银行卡", "开通自动续费", "首月"]
REAL_WORDS = ["实名", "身份证", "实名认证"]

def guess_zone(text, default="other-limited"):
    for zone, words in ZONE_KEYWORDS.items():
        if any(w.lower() in text.lower() for w in words):
            return zone
    return default

def flags(text):
    return (any(w in text for w in BIND_WORDS),
            any(w in text for w in REAL_WORDS))

def grade(text, bind, real):
    """分级规则：价值词加分，门槛（绑卡/实名）扣分。"""
    score = 0
    for word, pts in [("免费", 3), ("立减", 2), ("大额", 2), ("新用户", 1),
                      ("限时", 1), ("抽奖", -1), ("首月", -1)]:
        if word in text:
            score += pts
    if bind: score -= 1
    if real: score -= 1
    return "S" if score >= 4 else "A" if score >= 2 else "B" if score >= 0 else "C"

def make_item(title, desc, url, source, zone=None):
    text = title + " " + desc
    bind, real = flags(text)
    uid = hashlib.sha1((title.strip() + url.strip()).encode()).hexdigest()[:12]
    return {"id": uid, "zone": zone or guess_zone(text),
            "grade": grade(text, bind, real), "title": title.strip(),
            "desc": desc.strip()[:200], "platform": source,
            "bindCard": bind, "realName": real, "expires": "",
            "source": source, "url": url.strip(), "example": False,
            "updatedAt": datetime.now(CST).isoformat(timespec="seconds")}

def fetch_rss(src):
    req = urllib.request.Request(src["url"], headers={"User-Agent": "yangmao-qingbaoju/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        root = ET.fromstring(r.read())
    items = []
    for node in root.iter("item"):
        t = node.findtext("title") or ""
        d = re.sub(r"<[^>]+>", "", node.findtext("description") or "")
        link = node.findtext("link") or ""
        if t:
            items.append(make_item(t, d, link, src["name"], src.get("zone")))
    return items

def fetch_search_api():
    """搜索 API 预留接口：无密钥直接跳过，不伪造。"""
    key, url = os.environ.get("SEARCH_API_KEY"), os.environ.get("SEARCH_API_URL")
    if not key or not url:
        print("搜索 API 未配置密钥，跳过（不伪造数据）")
        return []
    items = []
    for q in SEARCH_QUERIES:
        req = urllib.request.Request(
            url + "?q=" + urllib.request.quote(q),
            headers={"Authorization": "Bearer " + key})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
        for hit in data.get("results", []):
            items.append(make_item(hit.get("title", ""), hit.get("snippet", ""),
                                   hit.get("url", ""), "搜索API"))
    return items

def main():
    collected, errors = [], []
    for src in SOURCES_RSS:
        try:
            collected += fetch_rss(src)
        except Exception as e:
            errors.append(f"RSS {src.get('name')}: {e}")
    try:
        collected += fetch_search_api()
    except Exception as e:
        errors.append(f"搜索API: {e}")
    # 去重
    seen, items = set(), []
    for it in collected:
        if it["id"] not in seen:
            seen.add(it["id"]); items.append(it)
    if not items:
        print("本轮无新数据（来源未配置或全部失败），保留旧 data.json 不清空。")
        for e in errors: print(" -", e)
        return 0
    order = {"S": 0, "A": 1, "B": 2, "C": 3}
    # 区内展示顺序与前端一致：等级 S>A>B>C，同级更新时间新->旧
    items.sort(key=lambda x: x.get("updatedAt", ""), reverse=True)
    items.sort(key=lambda x: order.get(x["grade"], 9))
    payload = {"updatedAt": datetime.now(CST).strftime("%Y-%m-%d %H:%M 北京时间"),
               "note": f"每小时自动更新 · 本轮 {len(items)} 条",
               "items": items}
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print(f"已更新 data.json：{len(items)} 条")
    return 0

if __name__ == "__main__":
    sys.exit(main())
