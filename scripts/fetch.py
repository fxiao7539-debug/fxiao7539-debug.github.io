#!/usr/bin/env python3
"""羊毛情报局 · 抓取脚本（24 小时滚动搜集，只推送最近 3 小时）。

设计：
- 多来源：公开 RSS（SOURCES_RSS）、公开网页（SOURCES_WEB，预留）、
  搜索 API（环境变量 SEARCH_API_KEY / SEARCH_API_URL 预留，无密钥时跳过）。
- 去重：按归一化标题+链接哈希去重。
- 分级：规则打分 -> S/A/B/C（见 grade()）。
- 标注：关键词判断是否绑卡/实名（见 flags()）。
- 时间：以来源发布时间（链接对应条目的时间字段）为准，只保留最近 3 小时，
  超时或时间解析不了的条目直接丢弃（宁缺毋滥）。
- 容错：任一来源失败只跳过该来源；全部来源失败时保留旧 data.json
  （前端另有 3 小时过滤兜底），不伪造数据。
用法：python3 scripts/fetch.py
"""
import hashlib, json, os, re, sys, urllib.request, xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data.json")
CST = timezone(timedelta(hours=8))
WINDOW = timedelta(hours=3)          # 只推送最近 3 小时
FUTURE_SKEW = timedelta(minutes=10)  # 容忍来源时钟略快，超出视为异常丢弃

def parse_time(value):
    """把各来源的时间字段解析为带时区 datetime；解析不了返回 None。

    兼容：ISO 8601（含 Z / +08:00 / 无时区按北京时间）、
    'YYYY-MM-DD HH:MM[:SS]'、'YYYY/MM/DD HH:MM'、RFC 2822（RSS pubDate）、
    epoch 秒/毫秒、相对时间（x分钟前 / x小时前 / 刚刚）。
    只有日期没有时刻的无法判断是否在 3 小时内，按解析失败处理。
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = value / 1000 if value > 1e11 else value
        try:
            return datetime.fromtimestamp(ts, CST)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return parse_time(int(text))
    now = datetime.now(CST)
    if text in ("刚刚", "刚才"):
        return now
    m = re.fullmatch(r"(\d+)\s*(分钟|小时|天)前", text)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        return now - {"分钟": timedelta(minutes=n), "小时": timedelta(hours=n),
                      "天": timedelta(days=n)}[unit]
    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", text):
        return None  # 只有日期没时刻，无法判断是否在 3 小时内
    # ISO 8601
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00").replace("/", "-"))
        return dt.replace(tzinfo=CST) if dt.tzinfo is None else dt.astimezone(CST)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y年%m月%d日 %H:%M"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=CST)
        except ValueError:
            continue
    try:  # RFC 2822，如 RSS pubDate
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(text)
        if dt is not None:
            return dt.replace(tzinfo=CST) if dt.tzinfo is None else dt.astimezone(CST)
    except (TypeError, ValueError):
        pass
    return None

def is_recent(dt, now=None):
    """发布时间是否在最近 3 小时内（按链接对应条目的时间算）。"""
    if dt is None:
        return False
    now = now or datetime.now(CST)
    return now - WINDOW <= dt <= now + FUTURE_SKEW

# 公开 RSS 来源：在此增删即可扩展（填真实可用的公开订阅地址）
# 羊毛雷达公开开放接口（订阅页明示 RSS/JSON 可用于自建应用，CORS 开放）：
# http://icb.qd.je/subscribe.php ；其数据聚合线报酷/什么值得买/0818团等公开线报，
# 每条带活动直达 url。按分类抓取并映射到本站六专区。
ICB = "http://icb.qd.je/api.php?action=deals&limit=40"
SOURCES_RSS = []  # 同源 RSS 与 JSON 重复，实测 JSON 字段更全（价格/分类/发布时间），故只用 JSON
# 公开 JSON 来源（type: icb=羊毛雷达 deals 接口 / v2ex=V2EX 官方节点接口）
SOURCES_WEB = [
    {"name": "线报酷·最新流", "type": "xianbao", "url": "https://new.xianbao.fun/api/v1/feed"},
    {"name": "羊毛雷达·银行支付", "type": "icb", "url": ICB + "&cat=bank", "zone": "pay-bank"},
    {"name": "羊毛雷达·会员影音", "type": "icb", "url": ICB + "&cat=vip", "zone": "media-member"},
    {"name": "羊毛雷达·全部线报", "type": "icb", "url": ICB.replace("limit=40", "limit=60")},
    {"name": "羊毛雷达·京东", "type": "icb", "url": ICB + "&cat=jd", "zone": "shop-food"},
    {"name": "羊毛雷达·淘宝天猫", "type": "icb", "url": ICB + "&cat=taobao", "zone": "shop-food"},
    {"name": "羊毛雷达·拼多多", "type": "icb", "url": ICB + "&cat=pdd", "zone": "shop-food"},
    {"name": "羊毛雷达·外卖出行", "type": "icb", "url": ICB + "&cat=food", "zone": "shop-food"},
    {"name": "羊毛雷达·免费实物", "type": "icb", "url": ICB + "&cat=free", "zone": "other-limited"},
    {"name": "羊毛雷达·话费流量", "type": "icb", "url": ICB + "&cat=phone", "zone": "other-limited"},
    {"name": "羊毛雷达·大模型", "type": "icb", "url": ICB + "&q=" + urllib.request.quote("大模型"), "zone": "ai-cloud"},
    {"name": "羊毛雷达·打车", "type": "icb", "url": ICB + "&q=" + urllib.request.quote("打车"), "zone": "travel-local"},
    {"name": "羊毛雷达·机票", "type": "icb", "url": ICB + "&q=" + urllib.request.quote("机票"), "zone": "travel-local"},
    {"name": "羊毛雷达·酒店", "type": "icb", "url": ICB + "&q=" + urllib.request.quote("酒店"), "zone": "travel-local"},
    {"name": "V2EX·免费赠送", "type": "v2ex", "url": "https://www.v2ex.com/api/topics/show.json?node_name=free"},
    {"name": "V2EX·deals", "type": "v2ex", "url": "https://www.v2ex.com/api/topics/show.json?node_name=deals"},
]
CAT_ZONE = {"bank": "pay-bank", "vip": "media-member", "game": "media-member",
            "jd": "shop-food", "taobao": "shop-food", "pdd": "shop-food",
            "food": "shop-food", "free": "other-limited", "phone": "other-limited",
            "other": "other-limited"}
# 搜索 API（预留）：在 GitHub Secrets 配置 SEARCH_API_KEY 后启用
SEARCH_QUERIES = ["免费额度 新用户", "立减金 活动", "会员 首月优惠", "外卖 满减券"]

ZONE_KEYWORDS = {
    "ai-cloud": ["大模型", "云服务器", "API额度", "token", "AI会员", "AI工具"],
    "travel-local": ["打车", "机票", "酒店", "火车票", "门票", "出行券"],
    "pay-bank": ["银行", "信用卡", "立减金", "支付红包", "云闪付"],
    "media-member": ["会员", "视频", "音乐", "影音", "黑胶"],
    "shop-food": ["外卖", "满减", "优惠券", "京东", "淘宝", "拼多多"],
}
BIND_WORDS = ["绑卡", "绑定银行卡", "开通自动续费", "首月", "储蓄卡", "信用卡", "银行卡", "建行", "工行", "农行", "中行", "交行", "招行", "浦发", "民生", "云闪付"]
REAL_WORDS = ["实名", "身份证", "实名认证", "储蓄卡", "信用卡", "开户"]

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
    for word, pts in [("免费", 3), ("立减", 2), ("大额", 2), ("0元", 3), ("白嫖", 3), ("红包", 1), ("新用户", 1), ("受邀", 1), ("领", 1),
                      ("限时", 1), ("抽奖", -1), ("首月", -1)]:
        if word in text:
            score += pts
    if bind: score -= 1
    if real: score -= 1
    return "S" if score >= 4 else "A" if score >= 2 else "B" if score >= 0 else "C"

def valid_url(url):
    """只保留真实可点的活动/领取直达链接：http(s) 且不是站点首页/搜索页。"""
    url = (url or "").strip()
    if not re.match(r"https?://[^/\s]+", url):
        return False
    rest = re.sub(r"https?://[^/]+", "", url)
    if rest in ("", "/"):
        return False
    if re.search(r"/(search|so|s)([/?#]|$)", rest):
        return False
    return True

def make_item(title, desc, url, source, zone=None, published=None, platform=None):
    pub_dt = parse_time(published)
    if not is_recent(pub_dt):
        return None  # 超过 3 小时或时间解析不了：不推送
    text = title + " " + desc
    bind, real = flags(text)
    uid = hashlib.sha1((title.strip() + url.strip()).encode()).hexdigest()[:12]
    return {"id": uid, "zone": zone or guess_zone(text),
            "grade": grade(title, bind, real), "title": title.strip(),
            "desc": re.sub(r"\s+", " ", desc).strip()[:200],
            "platform": platform or source,
            "bindCard": bind, "realName": real, "expires": "",
            "source": source, "url": url.strip(), "example": False,
            "updatedAt": pub_dt.isoformat(timespec="seconds")}

def fetch_rss(src):
    req = urllib.request.Request(src["url"], headers={"User-Agent": "yangmao-qingbaoju/1.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        root = ET.fromstring(r.read())
    items = []
    for node in root.iter("item"):
        t = node.findtext("title") or ""
        d = re.sub(r"<[^>]+>", "", node.findtext("description") or "")
        link = node.findtext("link") or ""
        if t and valid_url(link):
            pub = node.findtext("pubDate") or node.findtext("date") or None
            it = make_item(t, d, link, src["name"], src.get("zone"), pub)
            if it:
                items.append(it)
    return items

def fetch_json(src):
    req = urllib.request.Request(src["url"], headers={"User-Agent": "yangmao-qingbaoju/1.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.load(r)
    items = []
    if src["type"] == "icb":
        for it in data.get("items", []):
            url = it.get("url", "")
            if not it.get("title") or not valid_url(url):
                continue  # 抓不到直达链接的条目丢弃
            cat = (it.get("category") or {}).get("slug", "")
            zone = src.get("zone") or guess_zone(it["title"] + " " + (it.get("content") or ""),
                                                 CAT_ZONE.get(cat, "other-limited"))
            desc = it.get("content") or ""
            if it.get("price"):
                desc = f"价格 {it['price']} 元。" + desc
            origin = (it.get("source") or {}).get("name", "")
            item = make_item(it["title"], desc, url,
                             f"羊毛雷达·{origin}" if origin else "羊毛雷达",
                             zone, it.get("published") or it.get("time") or it.get("created"),
                             platform=origin or "羊毛雷达")
            if item:
                items.append(item)
    elif src["type"] == "v2ex":
        for it in data:
            url = it.get("url", "")
            if not it.get("title") or not valid_url(url):
                continue
            item = make_item(it["title"], it.get("content", ""), url,
                             src["name"], src.get("zone"), it.get("created"),
                             platform="V2EX")
            if item:
                items.append(item)
    return items

def fetch_xianbao(src):
    """线报酷官方开放接口：feed 最新20条，逐条详情抽直达链接，无则丢弃。"""
    req = urllib.request.Request(src["url"], headers={"User-Agent": "yangmao-qingbaoju/1.0"})
    with urllib.request.urlopen(req, timeout=25) as r:
        data = json.load(r)
    items = []
    for it in (data.get("data") or {}).get("items", []):
        if not it.get("title") or not is_recent(parse_time(it.get("published_text") or it.get("published_at"))):
            continue
        direct = ""
        try:
            areq = urllib.request.Request(f"https://new.xianbao.fun/api/v1/article?id={it['id']}",
                                          headers={"User-Agent": "yangmao-qingbaoju/1.0"})
            with urllib.request.urlopen(areq, timeout=20) as r:
                art = (json.load(r).get("data") or {}).get("article") or {}
            content = art.get("content") or art.get("excerpt") or ""
            for u in re.findall(r"https?://[A-Za-z0-9\-._~:/?#@!$&()*+,;=%]+", content):
                u = u.rstrip(".,;")
                if "xianbao.fun" not in u and valid_url(u):
                    direct = u; break
        except Exception:
            continue
        if not direct:
            continue  # 抓不到直达链接丢弃
        cat = (it.get("category") or {}).get("name", "")
        desc = it.get("content") or ""
        if it.get("price") is not None:
            desc = f"价格 {it['price']} 元。" + desc
        zone = guess_zone(it["title"] + " " + desc + " " + cat,
                          "shop-food" if any(k in cat for k in ("京东","淘宝","拼多多","好单","食品","服饰")) else "other-limited")
        item = make_item(it["title"], desc, direct, "线报酷", zone,
                         it.get("published_text") or it.get("published_at"),
                         platform=cat.split("-")[-1] if cat else "线报酷")
        if item:
            items.append(item)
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
            item = make_item(hit.get("title", ""), hit.get("snippet", ""),
                             hit.get("url", ""), "搜索API",
                             published=hit.get("published") or hit.get("date") or hit.get("time"))
            if item:
                items.append(item)
    return items

def main():
    collected, errors, ok_sources = [], [], 0
    for src in SOURCES_RSS:
        try:
            collected += fetch_rss(src); ok_sources += 1
        except Exception as e:
            errors.append(f"RSS {src.get('name')}: {e}")
    for src in SOURCES_WEB:
        try:
            got = fetch_xianbao(src) if src["type"] == "xianbao" else fetch_json(src)
            print(f"{src['name']}: {len(got)} 条（最近3小时内）")
            collected += got; ok_sources += 1
        except Exception as e:
            errors.append(f"JSON {src.get('name')}: {e}")
    try:
        collected += fetch_search_api()
    except Exception as e:
        errors.append(f"搜索API: {e}")
    # 并入上一轮仍在3小时内的条目（线报酷feed只给最新20条，靠累积覆盖3小时）
    try:
        with open(DATA, encoding="utf-8") as f:
            for old in json.load(f).get("items", []):
                if is_recent(parse_time(old.get("updatedAt"))) and valid_url(old.get("url","")):
                    collected.append(old)
    except Exception:
        pass
    # 去重
    seen, items = set(), []
    for it in collected:
        key = it["title"].strip()
        if key not in seen:
            seen.add(key); items.append(it)
    # 再过滤一遍（抓取到写入之间也可能跨过 3 小时线）
    items = [it for it in items if is_recent(parse_time(it.get("updatedAt")))]
    if not items and not ok_sources:
        print("全部来源失败，保留旧 data.json（前端 3 小时过滤兜底）。")
        for e in errors: print(" -", e)
        return 0
    # 每专区最多保留 25 条（按时间新->旧截断），避免单区刷屏
    items.sort(key=lambda x: x.get("updatedAt", ""), reverse=True)
    capped, per_zone = [], {}
    for it in items:
        if per_zone.get(it["zone"], 0) < 25:
            capped.append(it); per_zone[it["zone"]] = per_zone.get(it["zone"], 0) + 1
    items = capped
    order = {"S": 0, "A": 1, "B": 2, "C": 3}
    # 区内展示顺序与前端一致：等级 S>A>B>C，同级更新时间新->旧
    items.sort(key=lambda x: x.get("updatedAt", ""), reverse=True)
    items.sort(key=lambda x: order.get(x["grade"], 9))
    payload = {"updatedAt": datetime.now(CST).strftime("%Y-%m-%d %H:%M 北京时间"),
               "note": f"只展示最近3小时 · 本轮 {len(items)} 条 · 来源：线报酷官方接口/羊毛雷达公开接口/V2EX 官方接口，领取前以活动页为准",
               "items": items}
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    for e in errors: print("来源失败:", e)
    print(f"已更新 data.json：{len(items)} 条（只含最近3小时）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
