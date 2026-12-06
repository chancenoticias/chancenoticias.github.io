"""Cliente mínimo da API do Gemini (REST), com busca do Google opcional e controle de cota diária."""
import json
import os
import re
import time

import requests

from .util import log, now_utc

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class AIUnavailable(Exception):
    pass


class Gemini:
    def __init__(self, state: dict):
        self.key = os.environ.get("GEMINI_API_KEY", "")
        self.model = os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        self.daily_budget = int(os.environ.get("GEMINI_DAILY_BUDGET") or "400")
        today = now_utc().strftime("%Y-%m-%d")
        uso = state.setdefault("uso_ia", {})
        if uso.get("dia") != today:
            uso.clear()
            uso.update({"dia": today, "chamadas": 0, "com_busca": 0})
        self.uso = uso

    def remaining(self) -> int:
        return self.daily_budget - self.uso["chamadas"]

    def ask(self, prompt: str, system: str = "", search: bool = False, want_json: bool = True,
            temperature: float = 0.2):
        """Retorna (resposta, fontes_da_busca). resposta é dict/list se want_json."""
        if not self.key:
            raise AIUnavailable("GEMINI_API_KEY não configurada")
        if self.remaining() <= 0:
            raise AIUnavailable("cota diária configurada esgotada")
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if search:
            body["tools"] = [{"google_search": {}}]
        elif want_json:
            body["generationConfig"]["responseMimeType"] = "application/json"

        for attempt in range(4):
            r = requests.post(API.format(model=self.model), json=body, timeout=120,
                              headers={"x-goog-api-key": self.key})
            if r.status_code in (429, 500, 502, 503, 504):
                wait = 15 * (attempt + 1)
                log(f"Gemini {r.status_code}; nova tentativa em {wait}s")
                time.sleep(wait)
                continue
            break
        self.uso["chamadas"] += 1
        if search:
            self.uso["com_busca"] += 1
        if r.status_code != 200:
            raise AIUnavailable(f"Gemini HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
        fontes = []
        for ch in (cand.get("groundingMetadata") or {}).get("groundingChunks", []) or []:
            web = ch.get("web") or {}
            if web.get("uri"):
                fontes.append({"titulo": web.get("title", ""), "url": web["uri"]})
        if not want_json:
            return text, fontes
        return extract_json(text), fontes


def extract_json(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        pass
    for open_c, close_c in (("{", "}"), ("[", "]")):
        a, b = t.find(open_c), t.rfind(close_c)
        if a != -1 and b > a:
            try:
                return json.loads(t[a:b + 1])
            except Exception:
                continue
    raise AIUnavailable("resposta da IA não veio em JSON válido: " + t[:200])


def resolve_redirect(url: str) -> str:
    """Links da busca do Gemini vêm como redirecionamento; tenta obter o endereço final."""
    if "grounding-api-redirect" not in url and "vertexaisearch" not in url:
        return url
    try:
        r = requests.head(url, allow_redirects=False, timeout=10)
        loc = r.headers.get("Location")
        if loc:
            return loc
        r = requests.get(url, allow_redirects=True, timeout=10, stream=True)
        return r.url
    except Exception:
        return url
