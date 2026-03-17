# config.py
from dotenv import load_dotenv
import os

# 让项目根目录的 .env 覆盖系统环境（很关键）
load_dotenv(override=True)

class Settings:
    # LLM
    MY_API_KEY  = os.getenv("MY_API_KEY", "")
    MY_API_BASE = os.getenv("MY_API_BASE", "https://oneapi.hkgai.net/v1")

    # Google CSE
    GOOGLE_CSE_API_KEY = os.getenv("GOOGLE_CSE_API_KEY", "")
    GOOGLE_CSE_CX      = os.getenv("GOOGLE_CSE_CX", "")
    
    # Web 搜索
    WEB_TOPK     = int(os.getenv("WEB_TOPK", "5"))
    SEARXNG_URL  = os.getenv("SEARXNG_URL", "").rstrip("/")

    # RAG 阈值
    RAG_MIN_SCORE   = float(os.getenv("RAG_MIN_SCORE", "0.05"))
    RAG_TOPK = 5

    # 路由阈值（新鲜度/重叠）
    FRESHNESS_DAYS  = int(os.getenv("FRESHNESS_DAYS", "14"))
    LOW_OVERLAP     = float(os.getenv("LOW_OVERLAP", "0.2"))

    # 如需代理：.env 里写 HTTP_PROXY/HTTPS_PROXY 即可；httpx 已 trust_env=True
    HTTP_PROXY  = os.getenv("HTTP_PROXY", "")
    HTTPS_PROXY = os.getenv("HTTPS_PROXY", "")

    #DOUBAO
    DOUBAO_API_BASE = os.getenv("DOUBAO_API_BASE", "").rstrip("/")
    DOUBAO_API_KEY  = os.getenv("DOUBAO_API_KEY", "")
    DOUBAO_MODEL    = os.getenv("DOUBAO_MODEL", "doubao-seed-1-6-flash-250828")

    # 专业API配置
    # TheSportsDB API (体育数据)
    THESPORTSDB_API_KEY = os.getenv("THESPORTSDB_API_KEY", "123")

    #  OpenRouteService API (交通路线)
    OPENROUTE_API_KEY = os.getenv("OPENROUTE_API_KEY",
                                  "")

 # Weather API (天气数据)
    WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "")
    WEATHER_API_BASE = os.getenv("WEATHER_API_BASE", "https://api.weatherapi.com/v1")

    # Alpha Vantage (金融)
    ALPHAVANTAGE_API_KEY = os.getenv("ALPHAVANTAGE_API_KEY", "")
    ALPHAVANTAGE_BASE_URL = os.getenv("ALPHAVANTAGE_BASE_URL", "https://www.alphavantage.co/query")

settings = Settings()

# 兼容老代码中的模块级变量用法
WEB_TOPK       = settings.WEB_TOPK
RAG_MIN_SCORE  = settings.RAG_MIN_SCORE
SEARXNG_URL    = settings.SEARXNG_URL

THESPORTSDB_API_KEY = settings.THESPORTSDB_API_KEY
OPENROUTE_API_KEY = settings.OPENROUTE_API_KEY

WEATHER_API_KEY  = settings.WEATHER_API_KEY
WEATHER_API_BASE = settings.WEATHER_API_BASE
ALPHAVANTAGE_API_KEY = settings.ALPHAVANTAGE_API_KEY
ALPHAVANTAGE_BASE_URL = settings.ALPHAVANTAGE_BASE_URL