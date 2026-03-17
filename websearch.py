# websearch.py 必联网 + 多领域无Key兜底 + 强日志
import googletrans
import httpx, re, time, math, datetime as dt
from typing import List, Dict
import inspect
from langchain_classic.agents.agent_toolkits import pandas
from external_api import intention_route
from config import settings

def _clean(s: str) -> str:
    if not s: return ""
    s = re.sub(r"<[^>]+>", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s

def _site(url: str) -> str:
    if not url: return ""
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]

async def get_route(q: str) -> str:
    q = (q or "").lower()
    res = intention_route(q)
    ans = await res if inspect.isawaitable(res) else res
    ans = ans.lower()
    return ans

#the transportation is rigorous, and railway or flight will cause nothing in reply
def _is_transportation(q: str) -> bool:
    q = (q or "").lower()
    keys = ["路线","导航","交通","出行","距离","时间","地铁","公交","路况","拥堵","高速","怎么走","怎么去","如何走","如何去","怎样走","怎样去"
            "taxi","uber","route","directions","travel","distance","duration","how to go"
            "transport","navigation","subway","bus","metro","congestion","road"]
    return any(k in q for k in keys)

# 通用请求
async def _get_json(client: httpx.AsyncClient, url: str, **kw):
    tries, err = 2, None
    for i in range(tries):
        try:
            r = await client.get(url, **kw)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}: {r.text[:160]}"
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        time.sleep(0.3 * (i + 1))
    raise RuntimeError(err or "unknown error")

# google（通用）

def _extract_date_from_metatags(pagemap: dict) -> str | None:
    """
    尝试从 pagemap.metatags 提取发布时间（article:published_time / datePublished / ...）
    返回 ISO 日期字符串或 None
    """
    try:
        metas = (pagemap or {}).get("metatags") or []
        candidates = []
        for m in metas:
            for k in ["article:published_time", "og:updated_time", "date", "dc.date", "datepublished", "lastmod"]:
                v = m.get(k)
                if not v:
                    continue
                s = str(v).split("T")[0].strip()
                # 粗糙合法性校验
                if len(s) >= 8 and s[:4].isdigit():
                    candidates.append(s)
        # 取最“新”的一个
        if candidates:
            # 尝试 todate 排序；失败就字符串排序
            def _to_date(x):
                try:
                    return pandas.tslibs.timestamps.date.fromisoformat(x)
                except Exception:
                    return pandas.core.arrays.datetimes.date(1970,1,1)
            return max(candidates, key=_to_date)
    except Exception:
        pass
    return None

async def _google_cse(query: str, topk: int) -> list[dict]:
    """
    使用 Google Custom Search v1 进行通用联网搜索。
    读取 config.settings.GOOGLE_CSE_API_KEY / GOOGLE_CSE_CX
    """
    from config import settings
    key = settings.GOOGLE_CSE_API_KEY
    cx  = settings.GOOGLE_CSE_CX
    if not key or not cx:
        print("[gcs] missing GOOGLE_CSE_API_KEY/GOOGLE_CSE_CX; return []")
        return []

    url = "https://www.googleapis.com/customsearch/v1"
    params = {
        "key": key,
        "cx": cx,
        "q": query,
        "num": min(10, max(1, topk)),   # Google num<=10
        "safe": "active",
        "lr": "lang_zh",                # 优先中文
        "hl": "zh-CN",
    }
    print(f"[gcs] GET q={query!r}")
    async with httpx.AsyncClient(timeout=15, headers={"User-Agent": "SearchX/1.0"}, trust_env=True) as client:
        r = await client.get(url, params=params)
        if r.status_code != 200:
            print(f"[gcs] fail: HTTP {r.status_code} {r.text[:160]}")
            return []
        data = r.json()

    out = []
    for it in (data.get("items") or [])[:topk]:
        title   = it.get("title") or ""
        url_i   = it.get("link") or ""
        snippet = _clean(it.get("snippet") or "")
        pagemap = it.get("pagemap") or {}
        date_i  = _extract_date_from_metatags(pagemap)
        out.append({
            "title": title or url_i,
            "url": url_i,
            "snippet": snippet,
            "date": date_i,
            "site": _site(url_i),
            "rt": "General"
        })
    print(f"[gcs] ok: {len(out)} hits")
    return out

# 专业API（Sport & Transportation）
async def _thesportsdb_search(query: str, topk: int) -> list[dict]:
    """
    使用TheSportsDB API进行体育相关搜索
    免费API，提供体育赛事、球队、球员信息
    """
    api_key = settings.THESPORTSDB_API_KEY
    if not api_key:
        print("[sports] missing THESPORTSDB_API_KEY; return []")
        return []
    t = googletrans.Translator()
    trans = await t.translate(query, src="auto", dest="english")
    transquery = trans.text
    print(transquery)  # 这个API仅接受英文query
    # 尝试多种查询方式
    endpoints = [
        f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchteams.php?t={transquery}",
        f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchplayers.php?p={transquery}",
        f"https://www.thesportsdb.com/api/v1/json/{api_key}/searchevents.php?e={transquery}"
    ]

    results = []
    print(f"[sports] searching for: {query!r}")

    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "SearchX/1.0"}, trust_env=True) as client:
        for url in endpoints:
            try:
                r = await client.get(url)
                if r.status_code == 200:
                    data = r.json()
                    # 处理球队搜索结果
                    teams = data.get("teams") or []
                    for team in teams[:2]:
                        if team:
                            results.append({
                                "title": f"球队: {team.get('strTeam', '')}",
                                "url": f"https://www.thesportsdb.com/team/{team.get('idTeam', '')}",
                                "snippet": f"联赛: {team.get('strLeague', '')}, 运动: {team.get('strSport', '')}, 国家: {team.get('strCountry', '')}",
                                "date": None,
                                "site": "thesportsdb.com",
                                "rt": "Sports"
                            })

                    # 处理球员搜索结果
                    players = data.get("player") or []
                    for player in players[:2]:
                        if player:
                            results.append({
                                "title": f"球员: {player.get('strPlayer', '')}",
                                "url": f"https://www.thesportsdb.com/player/{player.get('idPlayer', '')}",
                                "snippet": f"位置: {player.get('strPosition', '')}, 球队: {player.get('strTeam', '')}, 运动: {player.get('strSport', '')}",
                                "date": player.get("dateBorn"),
                                "site": "thesportsdb.com",
                                "rt": "Sports"
                            })

                    # 处理赛事搜索结果
                    events = data.get("event") or []
                    for event in events[:2]:
                        if event:
                            results.append({
                                "title": f"赛事: {event.get('strEvent', '')}",
                                "url": f"https://www.thesportsdb.com/event/{event.get('idEvent', '')}",
                                "snippet": f"联赛: {event.get('strLeague', '')}, 日期: {event.get('dateEvent', '')}, 比分: {event.get('intHomeScore', '')}-{event.get('intAwayScore', '')}",
                                "date": event.get("dateEvent"),
                                "site": "thesportsdb.com",
                                "rt": "Sports"
                            })

                    if results:
                        break  # 有结果就不继续查其他endpoint
            except Exception as e:
                print(f"[sports] endpoint error: {e}")
                continue

    print(f"[sports] found {len(results)} results")
    return results[:topk]

async def _openroute_search(query: str, topk: int) -> list[dict]:
    """
    使用OpenRouteService API进行交通路线搜索
    提供路线规划、地理编码等服务
    """
    api_key = settings.OPENROUTE_API_KEY
    if not api_key:
        print("[transport] missing OPENROUTE_API_KEY; return []")
        return []

    results = []
    print(f"[transport] searching for: {query!r}")

    # 尝试地理编码搜索
    geocode_url = f"https://api.openrouteservice.org/geocode/search"
    headers = {"Authorization": api_key, "Content-Type": "application/json"}
    t = googletrans.Translator()
    trans = await t.translate(query, src="auto", dest="english")
    transquery = trans.text
    print(transquery)#这个API仅接受英文query
    params = {"text": transquery, "size": topk}

    async with httpx.AsyncClient(timeout=10, headers=headers, trust_env=True) as client:
        try:
            r = await client.get(geocode_url, params=params)
            if r.status_code == 200:
                data = r.json()
                features = data.get("features") or []
                for feature in features:
                    props = feature.get("properties") or {}
                    geom = feature.get("geometry") or {}
                    coords = geom.get("coordinates") or []

                    results.append({
                        "title": f"地点: {props.get('label', '')}",
                        "url": f"https://maps.openrouteservice.org/#/place/@{coords[1] if len(coords) > 1 else 0},{coords[0] if coords else 0},15",
                        "snippet": f"地址: {props.get('name', '')}, 地区: {props.get('region', '')}, 国家: {props.get('country', '')}, 坐标: {coords[1] if len(coords) > 1 else 'N/A'},{coords[0] if coords else 'N/A'}",
                        "date": None,
                        "site": "openrouteservice.org",
                        "rt": "Transport"
                    })
        except Exception as e:
            print(f"[transport] geocoding error: {e}")

    # 如果查询包含"from"和"to"，尝试路线搜索
    if ("to" or "到" or "去") in query.lower() or ("from" or "从") in query.lower():
        try:
            # 简化的路线查询演示（实际使用需要坐标）
            results.append({
                "title": f"路线查询: {query}",
                "url": "https://maps.openrouteservice.org/",
                "snippet": "请使用OpenRouteService网站进行详细路线规划，支持多种交通方式包括驾车、步行、骑行和公共交通",
                "date": None,
                "site": "openrouteservice.org",
                "rt": "Transport"
            })
        except Exception as e:
            print(f"[transport] routing error: {e}")

    print(f"[transport] found {len(results)} results")
    return results[:topk]

# 专业API（Weather & Finance）
async def _weather_search(query: str, topk: int) -> list[dict]:
    """
    使用 WeatherAPI.com 查询天气
    会自动从query中提取城市，未匹配成功则直接用原query查询
    """
    api_key = settings.WEATHER_API_KEY
    base = settings.WEATHER_API_BASE
    if not api_key:
        print("[weather] missing WEATHER_API_KEY; return []")
        return []

    print(f"[weather] searching for: {query!r}")

    # 从查询中粗略抽取城市名
    city = query
    city = city.replace("天气", "").replace("温度", "").replace("气温", "").strip()

    url = f"{base}/current.json?key={api_key}&q={city}"

    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "SearchX/1.0"}, trust_env=True) as client:
        try:
            r = await client.get(url)
            if r.status_code != 200:
                print(f"[weather] HTTP {r.status_code}: {r.text[:120]}")
                return []
            data = r.json()
        except Exception as e:
            print(f"[weather] err: {e}")
            return []

    loc = data.get("location") or {}
    cur = data.get("current") or {}

    result = {
        "title": f"{loc.get('name','未知地点')} 的天气",
        "url": "https://www.weatherapi.com/",
        "snippet": (
            f"温度: {cur.get('temp_c','?')}°C, "
            f"体感: {cur.get('feelslike_c','?')}°C, "
            f"天气: {cur.get('condition',{}).get('text','')}, "
            f"湿度: {cur.get('humidity','?')}%, "
            f"风速: {cur.get('wind_kph','?')} kph"
        ),
        "date": loc.get("localtime"),
        "site": "weatherapi.com",
        "rt": "Weather"
    }
    return [result]

# 常见公司 -> 股票代码映射表
TICKER_MAP = {
    "tesla": "TSLA",
    "apple": "AAPL",
    "google": "GOOGL",
    "alphabet": "GOOGL",
    "meta": "META",
    "facebook": "META",
    "amazon": "AMZN",
    "microsoft": "MSFT",
    "nvidia": "NVDA",
    "netflix": "NFLX",
    "intel": "INTC",
    "amd": "AMD",
    "uber": "UBER",
}

#rephrase query
import re
from typing import Dict

# 公司映射表
# key: 可识别的名称（含简体、繁体、英文、股票代码）
# value: 统一输出的英文公司名
COMPANY_MAP = {
    # === Tesla ===
    "tesla": "TSLA", "Tesla": "TSLA", "TSLA": "TSLA",
    "特斯拉": "TSLA", "特斯拉汽车": "TSLA", "特斯拉公司": "TSLA",

    # === Apple ===
    "apple": "AAPL", "Apple": "AAPL", "AAPL": "AAPL",
    "苹果": "AAPL", "苹果公司": "AAPL",
    "蘋果": "AAPL", "蘋果公司": "AAPL",

    # === Google / Alphabet ===
    "google": "GOOGL", "Google": "GOOGL", "GOOGL": "GOOGL",
    "alphabet": "GOOGL", "Alphabet": "GOOGL",
    "谷歌": "GOOGL", "谷歌公司": "GOOGL",

    # === Meta / Facebook ===
    "meta": "META", "Meta": "META",
    "facebook": "META", "Facebook": "META",
    "脸书": "META", "臉書": "META",

    # === Amazon ===
    "amazon": "AMZN", "Amazon": "AMZN", "AMZN": "AMZN",
    "亚马逊": "AMZN", "亞馬遜": "AMZN",

    # === Microsoft ===
    "microsoft": "MSFT", "Microsoft": "MSFT", "MSFT": "MSFT",
    "微软": "MSFT", "微軟": "MSFT",

    # === NVIDIA ===
    "nvidia": "NVDA", "NVIDIA": "NVDA", "NVDA": "NVDA",
    "英伟达": "NVDA", "輝達": "NVDA",

    # === Netflix ===
    "netflix": "NFLX", "Netflix": "NFLX", "NFLX": "NFLX",
    "网飞": "NFLX", "網飛": "NFLX",

    # === Intel ===
    "intel": "INTC", "Intel": "INTC", "INTC": "INTC",
    "英特尔": "INTC", "英特爾": "INTC",

    # === AMD ===
    "amd": "AMD", "AMD": "AMD",
    "超微": "AMD", "超微半导体": "AMD", "超微半導體": "AMD",

    # === Uber ===
    "uber": "UBER", "Uber": "UBER", "UBER": "UBER",
    "优步": "UBER", "優步": "UBER",
}
# 关键：长词优先匹配（如 "特斯拉汽车" > "特斯拉"）
patterns = sorted(COMPANY_MAP.keys(), key=len, reverse=True)
# 转义特殊字符 + 构造正则组
regex_patterns = [re.escape(p) for p in patterns]
# 合并为一个大正则 | 分隔
big_regex = re.compile('|'.join(regex_patterns), flags=re.IGNORECASE)
def replace_company(match):
    name = match.group(0)
    # 精确匹配
    if name in COMPANY_MAP:
        return f" {COMPANY_MAP[name]} "
    # 忽略大小写匹配（英文）
    for k, v in COMPANY_MAP.items():
        if name.lower() == k.lower():
            return f" {v} "
    return name  # 兜底
def rewritecomp(text: str) -> str:
    """
    将句子中的公司名称（中/英/繁/股票代码）替换为英文官方公司名
    """
    return big_regex.sub(replace_company, text)

def extract_symbol(query: str) -> str | None:
    """从自然语言中提取可能的股票代码"""
    # 1) 先匹配已出现的股票代码，例如 TSLA、AAPL
    print(rewritecomp(query))
    m = re.search(r"\b([A-Z]{2,6})\b", rewritecomp(query))
    if m:
        print("aaaaaa")
        return m.group(1).upper()

    # 2) 文本公司名映射成 symbol
    q = (query or "").lower()
    for name, ticker in TICKER_MAP.items():
        if name in q:
            return ticker
    return None

async def _stock_search(query: str, topk: int = 1) -> list[dict]:
    """
    使用 Alpha Vantage 查询股票实时行情
    返回统一 snippets 结构
    """
    api_key = settings.ALPHAVANTAGE_API_KEY
    base_url = settings.ALPHAVANTAGE_BASE_URL

    if not api_key:
        print("[stock] missing ALPHAVANTAGE_API_KEY; return []")
        return []

    # 使用 extract_symbol 提取股票代码
    symbol = extract_symbol(query)
    if not symbol:
        print(f"[stock] cannot extract symbol from query: {query!r}")
        return []

    params = {
        "function": "GLOBAL_QUOTE",
        "symbol": symbol,
        "apikey": api_key,
    }
    print(f"[stock] searching for symbol: {symbol}")

    async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "SearchX/1.0"}, trust_env=True) as client:
        try:
            r = await client.get(base_url, params=params)
            data = r.json()
        except Exception as e:
            print(f"[stock] err: {e}")
            return []

    if "Global Quote" not in data or not data["Global Quote"]:
        print(f"[stock] no quote in response: {data}")
        return []

    q = data["Global Quote"]

    result = {
        "title": f"{symbol} 股票实时行情",
        "url": "https://www.alphavantage.co/",
        "site": "alphavantage",
        "snippet": (
            f"价格: {q.get('05. price', '?')}, "
            f"涨跌: {q.get('09. change', '?')} "
            f"({q.get('10. change percent', '?')}), "
            f"开盘: {q.get('02. open', '?')}, "
            f"最高: {q.get('03. high', '?')}, "
            f"最低: {q.get('04. low', '?')}, "
            f"成交量: {q.get('06. volume','?')}"
        ),
        "date": q.get("07. latest trading day", None),
        "rt": "Stock"
    }
    return [result]

CRYPTO_MAP = {
    "比特币": "BTC",
    "以太坊": "ETH",
    "btc": "BTC",
    "eth": "ETH"
}

def extract_crypto_symbol(query: str) -> str | None:
    q = query.lower()
    for k, v in CRYPTO_MAP.items():
        if k in q:
            return v
    return None

async def _crypto_search(query: str) -> list[dict]:
    symbol = extract_crypto_symbol(query)
    if not symbol:
        return []

    api_key = settings.ALPHAVANTAGE_API_KEY
    base_url = settings.ALPHAVANTAGE_BASE_URL

    params = {
        "function": "CURRENCY_EXCHANGE_RATE",
        "from_currency": symbol,
        "to_currency": "USD",
        "apikey": api_key
    }

    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get(base_url, params=params)
            data = r.json()
        except Exception as e:
            print(f"[crypto] err: {e}")
            return []

    rate_info = data.get("Realtime Currency Exchange Rate", {})
    if not rate_info:
        return []

    result = {
        "title": f"{symbol} 实时价格",
        "url": "https://www.alphavantage.co/",
        "site": "alphavantage",
        "snippet": f"{symbol} 对 USD: {rate_info.get('5. Exchange Rate', '?')}, "
                   f"涨跌: {rate_info.get('9. Last Refreshed', '?')}",
        "date": rate_info.get("6. Last Refreshed"),
        "rt": "Cryptocurrency"
    }
    return [result]

# 统一入口（必联网、必返回）
async def fetch_snippets(query: str, topk: int | None = None) -> List[Dict]:
    topk = topk or getattr(settings, "WEB_TOPK", 5)
    results: List[Dict] = []
    prof_searched = 0 #开关，节省hkgai调用
    # 1) 优先尝试专业API（领域特化搜索）
    topic = await get_route(query)
    if topic == "sports":
        try:
            print("[fetch] detected sport query, trying specialized API")
            specialist_results = await _thesportsdb_search(query, topk)
            results += specialist_results
            print("Sport hits.")
            prof_searched = 1
        except Exception as e:
            print(f"[fetch] sport API err: {e}")

    elif _is_transportation(query) & (prof_searched == 0):
        try:
            print("[fetch] detected transportation query, trying specialized API")
            specialist_results = await _openroute_search(query, topk)
            results += specialist_results
            print("Transportation hits.")
            prof_searched = 1
        except Exception as e:
            print(f"[fetch] transportation API err: {e}")

    elif (topic == "weather") & (prof_searched == 0):
        try:
            print("[fetch] detected weather query, trying weather API")
            specialist_results = await _weather_search(query, 1)
            results += specialist_results
            print("Weather hits.")
            prof_searched = 1
        except Exception as e:
            print(f"[fetch] weather API err: {e}")

    elif (topic == "stock") & (prof_searched == 0):
        try:
            print("[fetch] detected stock query, trying stock API")
            specialist_results = await _stock_search(query, 1)
            results += specialist_results
            print("Stock hits.")
            prof_searched = 1
        except Exception as e:
            print(f"[fetch] stock API err: {e}")

    elif (topic == "cryptocurrency") & (prof_searched == 0):
        try:
            print("[fetch] detected crypto query, trying crypto API")
            specialist_results = await _crypto_search(query)
            results += specialist_results
            print("Cryptocurrency hits.")
        except Exception as e:
            print(f"[fetch] crypto API err: {e}")

    # 2) 补充通用搜索到总共5个为止
    current_count = len(results)
    remaining_needed = max(0, topk - current_count)

    if remaining_needed > 0:
        try:
            general_results = await _google_cse(query, remaining_needed)
            results += general_results
        except Exception as e:
            print(f"[fetch] google cse err: {e}")

    # 3) 去重（按 URL/标题），并裁剪 topk
    seen, out = set(), []
    for r in results:
        key = (r.get("url") or r.get("title") or "").strip()
        if not key or key in seen: continue
        seen.add(key); out.append(r)
        if len(out) >= topk: break

    # 4) 至少返回 1 条（失败兜底）
    if not out:
        print("[fetch] no results; emit failure stub")
        return [{"title": "(搜索失败)", "url": "", "snippet": "SearXNG 与兜底接口均无结果（可能被限流/被代理拦截）。",
                 "date": None, "site": ""}]
    print(f"[fetch] final {len(out)} hits")
    return out
