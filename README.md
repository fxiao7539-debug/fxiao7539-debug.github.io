# 羊毛情报局

24 小时滚动搜集全网羊毛的静态站，部署目标：`xiao.abc.sd`（替换原测速站，老大已确认）。
GitHub Pages 地址：`fxiao7539-debug.github.io`。

## 功能
- 卡片布局，六个专区：🤖 AI/云服务、💳 支付/银行、🛒 电商/外卖、🎬 影音/会员、✈️ 出行/本地、⏰ 其他/限时
- 搜索 + 按等级/专区筛选 + 「不绑卡」「不实名」过滤 + 隐藏已领取
- 标记已领取（localStorage，存在浏览器本地）
- 每条按 S/A/B/C 分级，标注是否需绑卡 / 需实名
- `data.json` 当前为示例占位（已标注「示例」），不是真实羊毛

## 实时更新（前端每秒刷新 + 后台每 5 分钟抓取）
- 前端 `index.html` 每秒自动拉取 `data.json`（带时间戳防缓存），有新数据无刷新更新列表，显示「最后更新 HH:MM:SS · 每秒刷新」，并保留筛选/已领取状态与滚动位置。
- `.github/workflows/update.yml`：GitHub Actions cron `*/5 * * * *`（GitHub 定时任务最短间隔为 5 分钟，无法每秒抓取），每 5 分钟跑一次，
  执行 `scripts/fetch.py` 更新 `data.json`，有变化才提交，Pages 随之刷新。
  也可在 Actions 页面手动 `workflow_dispatch` 触发。
- 抓取脚本 `scripts/fetch.py` 多来源设计：
  - 已接入真实公开来源：羊毛雷达开放 JSON 接口（http://icb.qd.je/subscribe.php，聚合线报酷/0818团等公开线报，按银行/会员/京东/淘宝/拼多多/外卖出行/免费/话费分类及大模型/打车/机票/酒店关键词抓取）+ V2EX 官方节点接口（free/deals）；每条保留活动直达 url，无直达链接丢弃
  - 公开 RSS：在 `SOURCES_RSS` 列表增删 `{name, url, zone}` 即可扩展
  - 公开网页：`SOURCES_WEB` 预留，需按站点结构写解析后启用
  - 搜索 API：`SEARCH_API_KEY` / `SEARCH_API_URL` 预留接口，
    在仓库 Settings → Secrets 配置后自动启用；无密钥时跳过，不伪造数据
- 处理规则：标题+链接哈希去重；关键词猜专区；价值词打分定 S/A/B/C
  （免费/立减/大额加分，绑卡/实名/抽奖扣分）；关键词标注绑卡/实名。
- 容错：单个来源失败只跳过该来源；全部失败或无数据时保留旧 `data.json`，不清空。

## 部署到 GitHub Pages（还差老大操作的部分）
1. 在 GitHub（fxiao7539-debug）新建仓库，把本目录全部文件推上去
   （含 `.github/workflows/update.yml` 和 `CNAME`）。
2. 仓库 Settings → Pages → Source 选 `main` 分支根目录，保存。
3. Custom domain 已由 `CNAME` 文件设为 `xiao.abc.sd`；
   到域名 DNS 处把 `xiao.abc.sd` 的记录改指向 `fxiao7539-debug.github.io`
   （CNAME 记录），这一步会替换掉原测速站。
4. 等 DNS 生效后在 Pages 设置里勾选 Enforce HTTPS。
5. （可选）配置搜索 API 密钥到 Secrets，并在 `fetch.py` 的 `SOURCES_RSS`
   数据已为真实抓取（示例已去除）。

## 本地预览
```bash
cd yangmao-qingbaoju && python3 -m http.server 8000
# 打开 http://localhost:8000
```
