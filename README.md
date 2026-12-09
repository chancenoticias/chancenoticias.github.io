# Chance — Checagem Apurada de Notícias, Contexto e Economia

Agregador automático de notícias de política, economia e finanças (Brasil e mundo), com checagem em até 3 níveis,
textos próprios em português e inglês, matérias afins e comentário do editor aprovado pelo Telegram.
Roda de graça: GitHub Actions (a cada 30 min) + Gemini (cota gratuita) + GitHub Pages.

## Passos para colocar no ar (uma vez só)

1. **Chave do Gemini** — em https://aistudio.google.com/apikey crie uma chave (de preferência num *projeto novo*,
   para não dividir a cota gratuita com o Radar B3).
   No repositório: *Settings → Secrets and variables → Actions → New repository secret*
   - Nome: `GEMINI_API_KEY` — Valor: a chave.
2. **Ativar o site** — *Settings → Pages → Build and deployment → Source: **GitHub Actions***.
3. **Chave do Tavily** (busca para a checagem, 1.000 buscas/mês grátis) — em https://app.tavily.com,
   crie o secret `TAVILY_API_KEY`.
4. **Primeira rodada** — aba *Actions → Atualizar Chance → Run workflow*.
   O site fica em `https://chancenoticias.github.io/`.

### Opcional: comentário do editor pelo Telegram
Recomendo um **bot novo** (no @BotFather, `/newbot`), porque dois sistemas lendo o mesmo bot disputam as mensagens.
Depois, mande um "oi" para o bot novo e crie os secrets:
- `TELEGRAM_BOT_TOKEN` — token do bot novo
- `TELEGRAM_CHAT_ID` — o seu chat id (o mesmo do Radar)

Fluxo: o bot manda a matéria → você **responde** à mensagem com a sua opinião → ele devolve a versão sóbria e
aponta o que ajustou → você responde **OK** (publica), com ajustes, ou **DESCARTAR**. Respostas são lidas a cada ciclo.

### Opcional: reserva de IA (Groq)
Se a cota gratuita do Gemini acabar, o sistema usa o Groq (grátis, sem cartão) se existir o secret `GROQ_API_KEY`
(crie a chave em https://console.groq.com/keys).

### Ajustes finos (Settings → Secrets and variables → Actions → aba *Variables*)
| Variável | Padrão | Para quê |
|---|---|---|
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | modelo usado |
| `GEMINI_DAILY_BUDGET` | `400` | teto de chamadas/dia (confira a cota real no AI Studio) |
| `MAX_STORIES_PER_RUN` | `4` | matérias novas por ciclo |
| `SITE_URL` | endereço do GitHub Pages | se mudar de domínio |
| `ADSENSE_CLIENT` | vazio | ativa os espaços de anúncio quando o AdSense aprovar |

## Como funciona
1. **Coleta** (`config/sources.yaml`): agências, órgãos oficiais e grandes veículos. Status dos feeds em `data/feeds_status.json`.
2. **Triagem**: agrupa notícias do mesmo fato, descarta o irrelevante, deixa "aguardando" o que ainda tem fonte fraca.
3. **Checagem**: nível 1 cruza com outros veículos pelo Google Notícias (grátis, toda notícia); níveis 2 (documento
   original) e 3 (contexto histórico) usam o Tavily, com a cota mensal repartida pelos dias do mês. Não confirmado após o nível 3 = não publica, exceto boato que já circula muito,
   que vira matéria de checagem ("o que se sabe / o que não se confirmou"). Rejeitados ficam em `data/state.json`.
4. **Redação** PT/EN com palavras próprias, todas as fontes listadas.
5. **Imagens**: capas desenhadas por tema (nunca erram o assunto). Fotos só da lista `config/fotos_aprovadas.yaml`,
   genéricas e marcadas como ilustrativas.
6. **Site** estático com filtros (tema, região, checagens, busca) e "Leia também" por assunto e cadeia de efeitos.

Teste visual local: `python -m pipeline.run --mock` (gera matérias de EXEMPLO em `public/`).
