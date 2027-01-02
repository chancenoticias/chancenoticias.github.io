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
        self.or_key = os.environ.get("OPENROUTER_API_KEY", "")
        self.cf_token = os.environ.get("CF_AI_TOKEN", "")
        self.cf_conta = os.environ.get("CF_ACCOUNT_ID", "")
        self.cf_modelo = os.environ.get("CF_AI_MODEL", "@cf/openai/gpt-oss-120b")
        self.groq_model = os.environ.get("GROQ_MODEL") or "openai/gpt-oss-120b"
        self.estado_fora = state.setdefault("ia_fora", {})
        # GitHub Models: em 28/12/2026 a API respondia só "OK" (sem modelo) para esta conta; fica desligado até voltar
        # Mistral: desde dez/2026 o modo grátis não inclui uso da API (HTTP 402); fica desligada até haver plano
        self.mistral_key = (os.environ.get("MISTRAL_API_KEY") or "") if os.environ.get("MISTRAL_ATIVO") == "1" else ""
        self.gh_token = (os.environ.get("GH_MODELS_TOKEN") or "") if os.environ.get("GH_MODELS_ATIVO") == "1" else ""

    def remaining(self) -> int:
        return self.daily_budget - self.uso["chamadas"]

    # ---------- protocolo de uso das IAs (docs/protocolo-ia.md) ----------
    # Cada tarefa tem a sua fila de provedores, do melhor custo-benefício para o reserva.
    # "flash" = Gemini mais forte (cota própria, reservada à revisão); "lite" = Gemini leve; "cf" = Cloudflare; "groq".
    ROTAS = {
        # gh41 = GPT-4.1 e gh4o = GPT-4o (GitHub Models, ~50 pedidos/dia cada); gh41m = GPT-4.1 mini (~150/dia).
        # O GitHub Models é grátis pelo próprio token do GitHub Actions, mas aceita só ~8 mil tokens de entrada.
        # ml = Mistral Large e ms = Mistral Small (plano grátis Experiment: contexto grande, ~1 pedido/s)
        "revisar":   ["flash", "or", "ml", "lite", "cf", "gh41", "groqf"],   # qualidade acima de tudo
        "realidade": ["flash", "lite"],                               # busca do Google só existe no Gemini
        "redigir":   ["lite", "ml", "cf", "or", "gh41m", "groqf"],
        "ampliar":   ["lite", "ml", "cf", "or"],
        "atualizar": ["lite", "ml", "cf", "groqf"],
        "verificar": ["lite", "ms", "cf", "groq"],
        "triagem":   ["ms", "groq", "lite", "cf"],                    # classificação: Mistral Small poupa os demais
        "mesmo_fato": ["ms", "groq", "lite", "cf"],
        "moderacao": ["ms", "groq", "lite"],
        "traducao":  ["ms", "cf", "lite", "groq"],
        "geral":     ["lite", "ml", "cf", "groq"],
    }

    def _fora(self, prov):
        """Provedor fora: neste ciclo (limite por minuto, erro) ou até a cota diária renovar (gravado no estado)."""
        if prov in getattr(self, "_fora_ciclo", set()):
            return True
        ate = self.estado_fora.get(prov)
        return bool(ate and now_utc().isoformat() < ate)

    def _marcar_fora(self, prov, erro):
        from datetime import timedelta
        e = str(erro).lower()
        diaria = ("exceeded your current quota" in e and "per minute" not in e and "perminute" not in e and "[cota por minuto]" not in e) or "per day" in e or "per-day" in e or "daily" in e or "neurons" in e
        if diaria:
            agora = now_utc()
            # Gemini renova à meia-noite do Pacífico (~08h UTC); Cloudflare e Groq à meia-noite UTC
            h = 8 if prov in ("flash", "lite") else 0  # GitHub Models: janela de 24h; marca até 0h UTC, por segurança
            prox = agora.replace(hour=h, minute=0, second=0, microsecond=0)
            if prox <= agora:
                prox += timedelta(days=1)
            self.estado_fora[prov] = prox.isoformat()
            log(f"IA {prov}: cota diária esgotada; fora até {prox.strftime('%d/%m %H:%M')} UTC — {str(erro)[:300]}")
        else:
            self._fora_ciclo = getattr(self, "_fora_ciclo", set()) | {prov}
            log(f"IA {prov}: indisponível no resto do ciclo: {str(erro)[:500]}")
        if prov in ("flash", "lite") and self._fora("flash") and self._fora("lite"):
            self._gemini_fora = True
        if prov == "cf":
            self._cf_fora = True

    def disponivel(self, tarefa):
        """Há algum provedor da rota desta tarefa disponível agora?"""
        return any(not self._fora(p) and self._configurado(p) for p in self.ROTAS.get(tarefa, self.ROTAS["geral"]))

    def _configurado(self, p):
        return {"flash": bool(self.key), "lite": bool(self.key), "cf": bool(self.cf_token and self.cf_conta),
                "groq": bool(self.groq_key), "groqf": bool(self.groq_key),
                "ml": bool(self.mistral_key), "ms": bool(self.mistral_key), "or": bool(self.or_key)}.get(p, bool(self.gh_token))

    PEQUENOS = ("groq", "groqf", "gh41", "gh41m", "gh4o")  # aceitam pouca entrada: material precisa ir enxuto

    def compacto(self, tarefa):
        """O provedor que vai atender esta tarefa agora aceita pouca entrada?"""
        for p in self.ROTAS.get(tarefa, self.ROTAS["geral"]):
            if not self._fora(p) and self._configurado(p):
                return p in self.PEQUENOS
        return False

    def _ask_mistral(self, prompt, system, want_json, temperature, prov):
        modelo = os.environ.get("MISTRAL_MODEL_GRANDE" if prov == "ml" else "MISTRAL_MODEL_PEQUENO") or \
            ("mistral-large-latest" if prov == "ml" else "mistral-small-latest")
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": modelo, "messages": msgs, "temperature": temperature}
        if want_json:
            body["response_format"] = {"type": "json_object"}
        for tentativa in range(3):
            espera = 1.1 - (time.time() - getattr(self, "_ultima_mistral", 0))  # plano grátis: ~1 pedido por segundo
            if espera > 0:
                time.sleep(espera)
            self._ultima_mistral = time.time()
            try:
                r = requests.post("https://api.mistral.ai/v1/chat/completions", json=body, timeout=180,
                                  headers={"Authorization": f"Bearer {self.mistral_key}"})
            except requests.exceptions.RequestException as e:
                if tentativa == 2:
                    raise AIUnavailable(f"Mistral sem resposta: {e.__class__.__name__}")
                time.sleep(10)
                continue
            if r.status_code == 429 and tentativa < 2 and "month" not in r.text.lower():
                time.sleep(20 * (tentativa + 1))  # limite por segundo/minuto: espera e tenta de novo
                continue
            break
        if r.status_code == 429:
            raise AIUnavailable(f"Mistral {prov}: limite " + ("per day" if "month" in r.text.lower() else "") + f" {r.text[:150]}")
        if r.status_code != 200:
            raise AIUnavailable(f"Mistral {prov} HTTP {r.status_code}: {r.text[:200]}")
        self.uso["chamadas"] += 1
        try:
            text = r.json()["choices"][0]["message"]["content"]
        except Exception:
            raise AIUnavailable(f"Mistral {prov}: resposta em formato inesperado: {r.text[:150]}")
        return como_objeto(extract_json(text)) if want_json else text

    GH_MODELOS = {"gh41": "openai/gpt-4.1", "gh4o": "openai/gpt-4o", "gh41m": "openai/gpt-4.1-mini"}

    def _ask_gh(self, prompt, system, want_json, temperature, prov):
        if len(prompt) + len(system) > 30000:
            raise AIUnavailable("GitHub Models: pedido too large para o limite de 8 mil tokens")
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        body = {"model": self.GH_MODELOS[prov], "messages": msgs, "temperature": temperature}
        if want_json:
            body["response_format"] = {"type": "json_object"}
        try:
            r = requests.post("https://models.github.ai/inference/chat/completions", json=body, timeout=120,
                              headers={"Authorization": f"Bearer {self.gh_token}", "Content-Type": "application/json"})
        except requests.exceptions.RequestException as e:
            raise AIUnavailable(f"GitHub Models sem resposta: {e.__class__.__name__}")
        if r.status_code == 429 and ("86400" in r.text or "per day" in r.text.lower() or "UserByModelByDay" in r.text):
            raise AIUnavailable(f"GitHub Models {prov}: limite per day: {r.text[:150]}")
        if r.status_code == 413:
            raise AIUnavailable(f"GitHub Models {prov}: 413 too large")
        if r.status_code != 200:
            raise AIUnavailable(f"GitHub Models {prov} HTTP {r.status_code}: {r.text[:150]}")
        self.uso["chamadas"] += 1
        try:
            text = r.json()["choices"][0]["message"]["content"]
        except Exception:
            raise AIUnavailable(f"GitHub Models {prov}: resposta fora do formato inesperado: {r.headers.get('content-type')} {r.text[:200]!r}")
        return como_objeto(extract_json(text)) if want_json else text

    def _registrar(self, tarefa, prov, prompt, resposta):
        por = self.uso.setdefault("por", {})
        k = f"{tarefa}|{prov}"
        reg = por.setdefault(k, [0, 0, 0])  # chamadas, caracteres enviados, caracteres recebidos
        reg[0] += 1
        reg[1] += len(prompt)
        reg[2] += len(json.dumps(resposta, ensure_ascii=False)) if not isinstance(resposta, str) else len(resposta)

    def ask(self, prompt: str, system: str = "", search: bool = False, want_json: bool = True,
            temperature: float = 0.2, modelo: str = None, tarefa: str = "geral"):
        if search:
            tarefa = "realidade"
        rota = self.ROTAS.get(tarefa, self.ROTAS["geral"])
        ultimo = "nenhuma IA disponível"
        for prov in rota:
            if self._fora(prov) or not self._configurado(prov):
                continue
            try:
                if prov in ("flash", "lite"):
                    m = (modelo or self.reserva) if prov == "flash" else self.model
                    r = self._ask_gemini(prompt, system, search, want_json, temperature, m)
                elif prov == "cf":
                    r = (self._ask_cf(prompt, system, want_json, temperature), [])
                elif prov in ("ml", "ms"):
                    r = (self._ask_mistral(prompt, system, want_json, temperature, prov), [])
                elif prov == "or":
                    r = (self._ask_openrouter(prompt, system, want_json, temperature), [])
                elif prov in self.GH_MODELOS:
                    r = (self._ask_gh(prompt, system, want_json, temperature, prov), [])
                else:  # groq (qualquer modelo, tarefas curtas) ou groqf (só os fortes, para redigir e revisar)
                    r = (self._ask_groq(prompt, system, want_json, temperature, forte=(prov == "groqf")), [])
                self._registrar(tarefa, prov, system + prompt, r[0])
                return r
            except Exception as e:
                if not isinstance(e, AIUnavailable):  # erro inesperado de um provedor não derruba o ciclo
                    log(f"IA {prov}: erro inesperado {e.__class__.__name__}: {str(e)[:150]}")
                    self._fora_ciclo = getattr(self, "_fora_ciclo", set()) | {prov}
                    ultimo = f"{prov}: {e.__class__.__name__}"
                    continue
                ultimo = f"{prov}: {e}"
                if "GEMINI_API_KEY" in str(e) or "cota diária configurada" in str(e):
                    raise
                if any(x in str(e) for x in ("JSON", "formato inesperado", "413", "too large", "reduce the length")):
                    continue  # resposta ruim deste provedor nesta chamada; tenta o próximo sem tirá-lo do ciclo
                self._marcar_fora(prov, e)
        raise AIUnavailable(ultimo)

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

    FORTES_GROQ = ("gpt-oss-120b", "kimi-k2", "llama-3.3-70b", "qwen3-32b")

    # OpenRouter: só modelos ":free" (50 pedidos/dia na conta, 20/min). Ordem de preferência por qualidade.
    PREF_OR = ("deepseek", "qwen3", "kimi", "glm", "gpt-oss-120b", "llama-4", "llama-3.3-70b", "gemma-3-27b", "mistral")

    def _or_modelos(self):
        if getattr(self, "_or_lista", None) is None:
            lista = []
            try:
                r = requests.get("https://openrouter.ai/api/v1/models", timeout=30)
                ids = [m["id"] for m in r.json().get("data", []) if m["id"].endswith(":free")]
                for pref in self.PREF_OR:
                    lista += [i for i in ids if pref in i and i not in lista and "vl" not in i and "coder" not in i]
            except Exception as e:
                log("OpenRouter: lista de modelos indisponível:", str(e)[:100])
            self._or_lista = lista[:3]
            log("OpenRouter: modelos grátis em uso:", ", ".join(self._or_lista) or "roteador openrouter/free")
        return self._or_lista

    def _ask_openrouter(self, prompt, system, want_json, temperature):
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        mods = self._or_modelos()
        body = {"messages": msgs, "temperature": temperature, "max_tokens": 8192}
        if mods:
            body["models"] = mods  # o próprio OpenRouter tenta o seguinte se um falhar
        else:
            body["model"] = "openrouter/free"
        try:
            r = requests.post("https://openrouter.ai/api/v1/chat/completions", json=body, timeout=180,
                              headers={"Authorization": f"Bearer {self.or_key}", "X-Title": "Chance Noticias",
                                       "HTTP-Referer": "https://chancenoticias.com.br"})
        except requests.exceptions.RequestException as e:
            raise AIUnavailable(f"OpenRouter sem resposta: {e.__class__.__name__}")
        if r.status_code != 200:
            raise AIUnavailable(f"OpenRouter HTTP {r.status_code}: {r.text[:300]}")
        self.uso["chamadas"] += 1
        try:
            d = r.json()
            if "error" in d:
                raise AIUnavailable(f"OpenRouter: {str(d['error'])[:300]}")
            text = d["choices"][0]["message"]["content"] or ""
        except AIUnavailable:
            raise
        except Exception:
            raise AIUnavailable(f"OpenRouter: resposta em formato inesperado: {r.text[:200]}")
        log("OpenRouter respondeu com", d.get("model", "?"))
        return extract_json(text) if want_json else text

    def _ask_groq(self, prompt, system, want_json, temperature, forte=False):
        """Tenta o modelo principal do Groq e, se o pedido passar do limite por minuto (413/429) ou o modelo
        não existir, os reservas — o plano gratuito limita tokens por minuto de forma diferente em cada modelo."""
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
        modelos = [self.groq_model] + [m for m in self._groq_disponiveis() if m != self.groq_model][:3]
        if forte:  # redação e revisão: nunca os modelos pequenos de reserva
            modelos = [m for m in dict.fromkeys([self.groq_model] + self._groq_disponiveis()) if any(f in m for f in self.FORTES_GROQ)][:3]
        ultimo = ""
        for modelo in modelos:
            body = {"model": modelo, "messages": msgs, "temperature": temperature, "max_completion_tokens": 8192}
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
            if r.status_code == 400 and "json_validate_failed" in r.text and "response_format" in body:
                body.pop("response_format")  # o modo JSON do Groq falha à toa: pede de novo e extrai o JSON do texto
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
        try:
            text = r.json()["choices"][0]["message"]["content"]
        except Exception:
            raise AIUnavailable(f"GitHub Models {prov}: resposta fora do formato inesperado: {r.headers.get('content-type')} {r.text[:200]!r}")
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
        for attempt in range(3):
            self._ultima = time.time()
            try:
                r = requests.post(API.format(model=principal), json=body, timeout=120,
                                  headers={"x-goog-api-key": self.key})
            except requests.exceptions.RequestException as e:
                log(f"Gemini sem resposta ({e.__class__.__name__}); nova tentativa")
                if attempt == 2:
                    raise AIUnavailable(f"Gemini sem resposta: {e.__class__.__name__}")
                time.sleep(15 * (attempt + 1))
                continue
            if r.status_code == 429 and "exceeded your current quota" in r.text and "PerMinute" not in r.text:
                break  # cota do dia acabou: insistir só gasta tempo (o protocolo tira este modelo até renovar)
            if r.status_code in (429, 500, 502, 503, 504):
                wait = 15 * (attempt + 1)
                log(f"Gemini {r.status_code} em {principal}; nova tentativa em {wait}s")
                time.sleep(wait)
                continue
            break
        self.uso["chamadas"] += 1
        if search:
            self.uso["com_busca"] += 1
        if r.status_code != 200:
            q = re.findall(r'"quotaId": "([^"]+)"', r.text)
            try:
                msg = r.json().get("error", {}).get("message", "")
            except Exception:
                msg = r.text[:300]
            msg = " ".join(msg.split())[:400]
            # Sem quotaId PerDay, não dá para afirmar que é cota diária: trata como limite do ciclo.
            sufixo = " exceeded your current quota per day" if q and any("PerDay" in x for x in q) else (" [cota por minuto]" if r.status_code == 429 else "")
            raise AIUnavailable(f"Gemini HTTP {r.status_code} {principal} {q[:3]}: {msg}{sufixo}")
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
                return self._ask_gemini(prompt, system, search, want_json, max(0.0, temperature - 0.1), modelo_pedido)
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
