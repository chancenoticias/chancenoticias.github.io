"""Teste rápido do OpenRouter (modelos grátis)."""
from pipeline.ai import Gemini
ai = Gemini({})
print(ai._ask_openrouter('Responda em JSON {"capital": ...}: qual é a capital do Brasil?', "", True, 0.1))
