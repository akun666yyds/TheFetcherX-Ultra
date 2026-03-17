from http.client import HTTPException
import httpx
from uvicorn.loops import asyncio
import asyncio
from config import settings
from api import HKGAIClient

def ask(user_prompt: str) -> str:
    client = HKGAIClient()
    system_prompt = ("You are a helpful AI assistant providing concise and accurate responses. Importantly, you should follow a basic rules:"
                     "When asked about the Weather, Finance, Traffic and Sports, do not use local RAG.")
    result = client.chat(system_prompt, user_prompt)
    print(result)
    return result.get("content", " ")

def intention_route(user_prompt: str) -> str:
    client = HKGAIClient()
    system_prompt = ("You are a professional AI machine skilled in classifying 5 certain intentions from a query's topic. The 5 intentions are:"
                     "Weather, Sports, Stock, Cryptocurrency, and General (as the rest category except from the previous 4)."
                     "Your clear output is only one choice from these 5 categories's name."
                     "List:[\'Weather\', \'Sports\', \'Stock\', \'Cryptocurrency\', \'General\']"
                     "Do not reply anything except from the List.")
    result = client.chat(system_prompt, user_prompt)
    print(result)
    return result.get("content", " ")
