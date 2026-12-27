# Protocolo de uso das IAs do Chance

Versão de 27/12/2026. Este documento descreve como o Chance usa as inteligências artificiais gratuitas e em que ordem. O objetivo é publicar com qualidade e segurança gastando o mínimo de cota.

## 1. Princípios

1. **A revisão vem primeiro.** Nenhuma matéria vai ao ar sem passar por um revisor forte. Se não houver revisor bom disponível, a matéria espera.
2. **Cada tarefa recebe a IA mais barata que dá conta dela.** Classificar manchetes não precisa do mesmo modelo que revisa fatos.
3. **O que o código consegue checar, o código checa.** Números fora do material, datas passadas, ticker, "fechou" sem fechamento, cargos errados conhecidos e texto curto demais. Isso é grátis e não erra por cansaço.
4. **Cota esgotada não é tentada de novo.** Quando um provedor avisa que a cota do dia acabou, ele sai da fila até a cota renovar, sem tentativas inúteis a cada ciclo.
5. **Tudo é medido.** Cada chamada fica registrada por tarefa e por provedor. É assim que se ajustam limites e rotas com números, não com impressão.

## 2. Provedores (todos gratuitos)

| Código | Provedor | Força | Limite prático | Uso reservado |
|---|---|---|---|---|
| flash | Gemini (modelo mais forte) | Melhor raciocínio e busca no Google | Cota diária própria, pequena | Revisão e checagem de realidade |
| lite | Gemini leve | Bom e rápido | Cota diária própria | Redação e verificação |
| cf | Cloudflare Workers AI (gpt-oss-120b) | Bom | 10 mil "neurons" por dia | Reserva da redação e da revisão; tradução |
| groq | Groq (gpt-oss e outros) | Bom em pedidos curtos | ~8 mil tokens por minuto | Triagem, comparação de fatos, moderação |

No plano gratuito do Gemini, cada modelo tem a sua própria cota. Por isso o flash fica reservado para a revisão: a redação nunca gasta essa cota.

## 3. Rotas por tarefa

A primeira IA da fila é a preferida. Se ela estiver fora, entra a seguinte.

| Tarefa | Fila | Observação |
|---|---|---|
| Revisão | flash → lite → cf | Nunca o Groq. Sem nenhuma disponível, a matéria não sai. |
| Checagem de realidade (busca na web) | flash → lite | Só o Gemini tem busca. Roda nas matérias com relevância 8 ou mais. |
| Redação, ampliação, atualização | lite → cf | Nunca o Groq: material cortado leva a texto inventado. |
| Verificação de fontes | lite → cf → groq | |
| Triagem de manchetes | groq → lite → cf | Pedido curto. Poupa o Gemini para o que importa. |
| Mesmo fato (deduplicação) | groq → lite → cf | |
| Moderação do Instagram | groq → lite → cf | |
| Tradução de correções (EN) | cf → lite → groq | |

**Trava de segurança:** antes de redigir, o sistema confere se há IA disponível para a redação e também para a revisão. Se faltar qualquer uma, a notícia volta para a fila e espera o próximo ciclo.

## 4. Fluxo de uma notícia

1. **Coleta e triagem (Groq).** Manchetes agrupadas por fato, com nota de relevância. Só segue o que tiver relevância 7 ou mais.
2. **Deduplicação (código, depois Groq).** Palavras-chave primeiro; a IA só entra quando há suspeita de fato repetido.
3. **Verificação (Gemini leve).** O fato precisa estar confirmado por fontes.
4. **Material mínimo (código).** O sistema busca o texto completo das fontes: Tavily para as notícias mais relevantes, leitura direta das páginas (grátis) para as demais. Sem texto completo e com resumos curtos, a notícia espera, com até 3 tentativas.
5. **Redação (Gemini leve ou Cloudflare).** Só com dados do material, mais a referência fixa de cargos e as lições da auditoria.
6. **Checagens por código.** Números fora do material, datas passadas, "fechou" sem fechamento, ticker, erros conhecidos, texto com menos de 70 palavras.
7. **Revisão (Gemini forte).** Oito conferências obrigatórias. Se o problema for grave, a matéria é corrigida ou barrada.
8. **Checagem de realidade (Gemini com busca).** Nas notícias de relevância 8 ou mais: confere o fato central e a direção das cotações.
9. **Publicação.**

## 5. Auditoria e aprendizado

- **Auditoria das matérias antigas:** um dia por rodada. O Claude aplica as correções e confere as trocas de fato sugeridas pelo revisor, porque ele erra cargos atuais.
- **Lições:** todo erro novo encontrado entra em config/referencia.md (lições da auditoria) e, se der para detectar por padrão de texto, em config/erros_conhecidos.yaml. O sistema não repete o erro.
- **Correções públicas:** registradas em data/correcoes.json e mostradas na página de correções.

## 6. Medição e metas

- **Uso por tarefa:** fica em data/state.json, campo uso_ia.por (chamadas, caracteres enviados e recebidos, por tarefa e provedor).
- **Provedores fora até a renovação da cota:** campo ia_fora.
- **Qualidade:** porcentagem de matérias que a auditoria precisa corrigir ou barrar. A meta é cair semana a semana.
- **Volume:** matérias por dia. Se ficar abaixo de ~12 num dia útil, é sinal de cota curta demais, e as rotas devem ser revistas.

## 7. Próximos ajustes (depois de uma semana de medição)

1. Com os números reais da cota diária de cada modelo, definir uma reserva da cota do Gemini leve para a revisão, para o caso de o flash acabar.
2. Rever se a triagem pode agrupar mais manchetes por chamada.
3. Se a qualidade da tradução automática for boa, levar a parte em inglês da redação para uma chamada separada e mais barata.
