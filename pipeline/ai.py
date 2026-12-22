"""Cliente mínimo da API do Gemini (REST), com busca do Google opcional e controle de cota diária."""
import json
import os
import re
import time

import requests

from .util import log, now_utc

MIN_INTERVALO = float(os.environ.get("GEMINI_MIN_INTERVAL") or "6")  # segundos entre chamadas (limite por minuto)
GROQ_API = "https://api.groq.com/openai/v1/chat/completions"
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class AIUnavailable(Exception):
    pass


class Gemini:
    def __init__(self, state: dict):
        self.key = os.environ.get("GEMINI_API_KEY", "")
        self.model = os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite"
        # modelo reserva quando o principal está sobrecarregado (503) — ex.: 6h17 de 10/12 não publicou nada
        self.reserva = os.environ.get("GEMINI_FALLBACK") or "gemini-flash-latest"
        self.daily_budget = int(os.environ.get("GEMINI_DAILY_BUDGET") or "400")
        today = now_utc().strftime("%Y-%m-%d")
        uso = state.setdefault("uso_ia", {})
        if uso.get("dia") != today:
            uso.clear()
            uso.update({"dia": today, "chamadas": 0, "com_busca": 0})
        self.uso = uso
        self._ultima = 0.0
        self.groq_key = os.environ.get("GROQ_API_KEY", "")
        self.cf_token = os.environ.get("CF_AI_TOKEN", "")
        self.cf_conta = os.environ.get("CF_ACCOUNT_ID", "")
        self.cf_modelo = os.environ.get("CF_AI_MODEL", "@cf/openai/gpt-oss-120b")
        self.groq_model = os.environ.get("GROQ_MODEL") or "openai/gpt-oss-120b"

    def remaining(self) -> int:
        return self.daily_budget - self.uso["chamadas"]

    def ask(self, prompt: str, system: str = "", search: bool = False, want_json: bool = True,
            temperature: float = 0.2, modelo: str = None):
        # fila: Gemini → Cloudflare Workers AI → Groq. Quem cai fica de fora até o fim do ciclo
        # (não perde minutos de novas tentativas a cada chamada).
        if not getattr(self, "_gemini_fora", False):
            try:
                return self._ask_gemini(prompt, system, search, want_json, temperature, modelo)
            except AIUnavailable as e:
                if search or "GEMINI_API_KEY" in str(e) or "cota diária configurada" in str(e) or not (self.cf_token or self.groq_key):
                    raise
                log("Gemini indisponível no resto do ciclo:", str(e)[:120])
                self._gemini_fora = True
        elif search:
            raise AIUnavailable("Gemini fora neste ciclo")
        if self.cf_token and self.cf_conta and not getattr(self, "_cf_fora", False):
            try:
                return self._ask_cf(prompt, system, want_json, temperature), []
            except AIUnavailable as e:
                log("Cloudflare indisponível no resto do ciclo:", str(e)[:160])
                self._cf_fora = True
        if not self.groq_key:
            raise AIUnavailable("nenhuma IA disponível")
        self._compacto = True  # Groq gratuito: ~8 mil tokens por minuto, material precisa ser enxuto
        return self._ask_groq(prompt, system, want_json, temperature), []

    def _ask_cf(self, prompt, system, want_json, temperature):
        """Cloudflare Workers AI (endpoint compatível com OpenAI). Grátis até 10 mil 'neurons' por dia."""
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        url = f"https://api.cloudflare.com/client/v4/accounts/{self.cf_conta}/ai/v1/chat/completions"
        body = {"model": self.cf_modelo, "messages": msgs, "temperature": temperature, "max_tokens": 8192}
        if want_json:
            body["response_format"] = {"type": "json_object"}
        for tentativa in range(2):
            try:
                r = requests.post(url, json=body, timeout=180, headers={"Authorization": f"Bearer {self.cf_token}"})
            except requests.exceptions.RequestException as e:
                raise AIUnavailable(f"Cloudflare sem resposta: {e.__class__.__name__}")
            if r.status_code == 400 and want_json and "response_format" in body and tentativa == 0:
                body.pop("response_format")  # alguns modelos não aceitam o modo JSON; o prompt já pede JSON
                continue
            break
        if r.status_code != 200:
            raise AIUnavailable(f"Cloudflare HTTP {r.status_code}: {r.text[:200]}")
        self.uso["chamadas"] += 1
        msg = r.json()["choices"][0]["message"]
        text = msg.get("content") or ""
        if not text.strip():
            raise AIUnavailable("Cloudflare: resposta vazia")
        return como_objeto(extract_json(text)) if want_json else text

    def _groq_disponiveis(self):
        """Modelos de texto que a conta do Groq oferece hoje (a lista muda; nomes fixos ficam velhos)."""
        if getattr(self, "_groq_lista", None) is None:
            try:
                r = requests.get("https://api.groq.com/openai/v1/models", timeout=20, headers={"Authorization": f"Bearer {self.groq_key}"})
                ids = [m["id"] for m in r.json().get("data", []) if m.get("active", True)]
                ruim = ("whisper", "tts", "guard", "playai", "orpheus", "distil", "compound", "prompt")
                self._groq_lista = sorted([i for i in ids if not any(x in i.lower() for x in ruim)],
                                          key=lambda i: (("120b" not in i and "70b" not in i and "maverick" not in i and "scout" not in i and "qwen" not in i and "kimi" not in i), i))
                log("Groq: modelos disponíveis:", ", ".join(self._groq_lista[:8]))
            except Exception as e:
                log("Groq: não listou modelos:", repr(e)[:100])
                self._groq_lista = []
        return self._groq_lista

    def _ask_groq(self, prompt, system, want_json, temperature):
        """Tenta o modelo principal do Groq e, se o pedido passar do limite por minuto (413/429) ou o modelo
        não existir, os reservas — o plano gratuito limita tokens por minuto de forma diferente em cada modelo."""
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        modelos = [self.groq_model] + [m for m in self._groq_disponiveis() if m != self.groq_model][:3]
        ultimo = ""
        for modelo in modelos:
            body = {"model": modelo, "messages": msgs, "temperature": temperature}
            if want_json:
                body["response_format"] = {"type": "json_object"}
            try:
                r = requests.post(GROQ_API, json=body, timeout=120, headers={"Authorization": f"Bearer {self.groq_key}"})
            except requests.exceptions.RequestException as e:
                ultimo = f"Groq sem resposta: {e.__class__.__name__}"
                continue
            if r.status_code == 429 and "per minute" in r.text and not body.get("_esperou"):
                log("Groq: limite por minuto; esperando 30s")
                time.sleep(30)
                r = requests.post(GROQ_API, json=body, timeout=120, headers={"Authorization": f"Bearer {self.groq_key}"})
            if r.status_code == 200:
                break
            ultimo = f"Groq HTTP {r.status_code} ({modelo}): {r.text[:200]}"
            if r.status_code in (413, 429, 404, 400):
                log("Groq:", ultimo[:140], "— tentando próximo modelo")
                continue
            raise AIUnavailable(ultimo)
        else:
            raise AIUnavailable(ultimo)
        self.uso["chamadas"] += 1
        text = r.json()["choices"][0]["message"]["content"]
        return como_objeto(extract_json(text)) if want_json else text

    def _ask_gemini(self, prompt: str, system: str = "", search: bool = False, want_json: bool = True,
                    temperature: float = 0.2, modelo_pedido: str = None):
        """Retorna (resposta, fontes_da_busca). resposta é dict/list se want_json."""
        if not self.key:
            raise AIUnavailable("GEMINI_API_KEY não configurada")
        if self.remaining() <= 0:
            raise AIUnavailable("cota diária configurada esgotada")
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": temperature, "maxOutputTokens": 16384},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if search:
            body["tools"] = [{"google_search": {}}]
        elif want_json:
            body["generationConfig"]["responseMimeType"] = "application/json"

        espera = MIN_INTERVALO - (time.time() - self._ultima)
        if espera > 0:
            time.sleep(espera)
        principal = modelo_pedido or self.model
        for attempt in range(4):
            self._ultima = time.time()
            modelo = principal if attempt < 2 else self.reserva
            try:
                r = requests.post(API.format(model=modelo), json=body, timeout=120,
                                  headers={"x-goog-api-key": self.key})
            except requests.exceptions.RequestException as e:
                # tempo esgotado ou queda de conexão: trata como sobrecarga (antes derrubava o ciclo inteiro)
                log(f"Gemini sem resposta ({e.__class__.__name__}); nova tentativa")
                if attempt == 3:
                    raise AIUnavailable(f"Gemini sem resposta: {e.__class__.__name__}")
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code in (429, 404) and principal != self.model:
                # modelo pedido (ex.: o do revisor) sem cota ou indisponível: segue com o modelo padrão
                log(f"Gemini {r.status_code} em {principal}; usando {self.model}")
                principal = self.model
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                if attempt == 1 and r.status_code != 429:
                    log(f"Gemini {r.status_code} em {self.model}; tentando o modelo reserva {self.reserva}")
                    continue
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
        try:
            return como_objeto(extract_json(text)), fontes
        except AIUnavailable as e:
            if getattr(self, "_retentando", False):
                raise
            # JSON quebrado (às vezes cortado no meio): tenta mais uma vez antes de desistir
            log("JSON inválido da IA (fim:", cand.get("finishReason"), "); nova tentativa")
            self._retentando = True
            try:
                return self._ask_gemini(prompt, system, search, want_json, max(0.0, temperature - 0.1))
            finally:
                self._retentando = False


def como_objeto(v):
    """A IA às vezes embrulha o objeto numa lista; desembrulha."""
    if isinstance(v, list):
        objs = [x for x in v if isinstance(x, dict)]
        if len(objs) == 1:
            return objs[0]
        return {"itens": v}
    if not isinstance(v, dict):
        raise AIUnavailable("resposta da IA em formato inesperado")
    return v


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
