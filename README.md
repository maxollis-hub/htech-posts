# O padrão de publicação da HTECH

Processo validado em 26/08/2026. Substitui a automação por navegador (Meta Business
Suite e Canva Planner), que quebrava toda semana. **Custo zero.**

Se você é o Claude de uma sessão futura: leia este arquivo inteiro antes de
publicar qualquer coisa. Ele existe para você não reconstruir o caminho do zero
nem repetir os erros já mapeados.

---

## Como funciona, em uma frase

Eu preparo as peças e ponho na fila do GitHub; um robô do próprio GitHub publica
no horário, sozinho, sem depender do computador do Max estar ligado.

## Divisão de trabalho

| Etapa | Quem | Esforço |
|---|---|---|
| Pauta, roteiro, slides, legendas | Claude | — |
| Converter mídia, montar e validar a fila, enviar | Claude | 1 comando |
| Publicar Instagram, Facebook e LinkedIn do Max no horário | robô do GitHub | automático |
| Publicar na **página** do LinkedIn | **Max** | 2 min, 2× por semana* |
| Story com link e Reel | **Max** | no celular |
| Colar token novo do LinkedIn | **Max** | 2 min a cada 60 dias |

\* até a aprovação da Community Management API sair. Depois disso, some da lista.

---

## O ritual de cada ciclo

### 1. Produzir (como sempre)
Slides em PNG 1080×1350 pelo script de PIL, legendas no `_legenda-e-instrucoes.md`
da peça. Nada muda aqui.

### 2. Montar a fila
Um arquivo JSON por peça em `fila/agendados/`, nomeado `AAAA-MM-DD-Pn.json`:

```json
{
  "id": "P9",
  "titulo": "Motorredutor superaquecendo",
  "quando": "2026-09-01T08:30:00",
  "destinos": ["instagram", "facebook", "linkedin_perfil"],
  "midia_origem": [
    "criacoes/2026-09-01-nord/slides/01.png",
    "criacoes/2026-09-01-nord/slides/02.png"
  ],
  "legendas": {
    "instagram": "texto com hashtags",
    "linkedin": "texto do LinkedIn"
  }
}
```

Caminhos em `midia_origem` são relativos à raiz do projeto. Se `legendas.facebook`
não existir, o Facebook herda a do Instagram.

### 3. Preparar e enviar
```bash
cd automacao
python3 preparar.py            # converte, valida e mostra os erros
python3 preparar.py --push     # só depois que estiver limpo
```
`preparar.py` converte PNG→JPEG, grava em `midia/`, troca `midia_origem` por
`midia` e barra o envio se qualquer validação falhar.

### 4. Avisar o Max
Um resumo do que foi agendado, com data, hora e canais. **Janela de 24 h para
vetar** — decisão dele em 26/08. Silêncio significa aprovado.

### 4b. Drive (automático, regra do Max de 22/11/2026)
`preparar.py --push` já chama `sincronizar_drive.py` no fim. Ele copia cada peça para
`G:\Meu Drive\HTECH\Marketing\DIVULGAÇÃO NAS REDES\2026\HTECH_2026\<mês><aa>\`, uma pasta por
peça e por tipo (`AAAA-MM-DD_DIA_<COD>-<slug>` para carrossel, `..._<COD>-reel-<slug>` para reel), com
`_COMO-POSTAR.md`. Idempotente; nunca apaga. Manual: `python sincronizar_drive.py [--pasta criacoes/...]
[--desde AAAA-MM-DD] [--dry-run]`.

### 5. Conferir depois
- Fila: os arquivos saem de `fila/agendados/` e aparecem em `fila/publicados/`
  com o resultado de cada canal.
- Execuções: aba **Actions** do repositório `htech-posts`.
- Falha: o GitHub manda e-mail automático para o Max, e o post **fica na fila**
  com só os canais que falharam — a próxima rodada tenta de novo.

---

## Armadilhas já pagas — não descobrir de novo

- **O relógio desta máquina está em UTC, 3 h à frente de Brasília.** Ao montar o
  campo `quando`, usar sempre `datetime.now(timezone(timedelta(hours=-3)))`.
  Com `datetime.now()` puro o post fica 3 h no futuro e a execução passa **verde
  sem publicar nada**. `preparar.py` já acusa isso quando o post é `"imediato"`.
- **Execução verde não prova publicação.** A prova é a peça sair de
  `fila/agendados/` e aparecer em `fila/publicados/` com o id de cada canal.
- **Para publicar na hora**, pôr `"imediato": true` no JSON — pula a folga
  mínima de 15 min.
- **Antes de publicar, checar se a peça já não está agendada em outro lugar**
  (Canva Planner, Meta Business Suite). Publicar por aqui não cancela nada lá.

- **O Instagram só aceita JPEG.** PNG é recusado. `preparar.py` converte; nunca
  colocar PNG em `midia/` na mão.
- **Carrossel: no máximo 10 itens**, e todos são cortados na proporção do primeiro.
  Os nossos são 1080×1350 — manter assim.
- **Limites de texto:** Instagram 2.200, LinkedIn 3.000, Facebook 16.192 caracteres.
  `preparar.py` checa.
- **Deixe pelo menos 15 min de folga** entre o envio e o horário do post. O cron do
  GitHub roda a cada 10 min e costuma atrasar alguns minutos.
- **Atraso é normal, perda não.** O robô publica tudo que já venceu, não só o do
  minuto. Se uma execução falhar, a seguinte recupera.
- **Token do LinkedIn morre em 60 dias.** É limite deles. O do Facebook, se gerado
  com os cinco escopos certos, não expira (`expires_at: 0` no debug_token).
- **Nunca usar automação de navegador no LinkedIn.** Proteção anti-bot ativa; já
  causou logout forçado e há risco real de restrição da conta do Max.
- **Facebook LIBERADO em 26/08/2026.** `pages_manage_posts` está no token e foi
  testada com publicação real (rascunho, depois apagado). Pode usar `facebook`
  nos destinos normalmente.
- **Nada é reportado como publicado sem conferir** o arquivo em `fila/publicados/`
  ou a aba Actions. "Parece que funcionou" foi o que gerou o retrabalho de agosto.

## Quando algo falha

1. Abrir a aba **Actions** no GitHub e ler o log da execução vermelha.
2. Erro de token → gerar de novo (seção 2 ou 3 do `SETUP-UMA-VEZ.md`) e atualizar
   o secret.
3. Erro de mídia → quase sempre a URL não está pública: conferir se o `midia/`
   foi mesmo enviado no push.
4. Erro em `linkedin_pagina` → a aprovação ainda não saiu. Tirar esse destino da
   fila e publicar à mão.

---

## Reels e vídeos (desde 30/11/2026)

O robô publica reel no Instagram (aba Reels e feed), Facebook (Reel) e LinkedIn (vídeo no perfil), com o
**rótulo de conteúdo de IA** no Instagram e no Facebook quando `"ia": true` (o LinkedIn não tem esse campo).
Continuam manuais: **story** (a API não põe o adesivo de link), página do LinkedIn e primeiro comentário.

```bash
cd automacao
python fila_reel.py AV03 2027-01-06T08:30:00 --ia   # lê o vídeo final aprovado no Drive
python preparar.py                                  # confere (3 a 90 s, H.264/AAC, 9:16, < 95 MB)
python preparar.py --push
```
Só entra peça aprovada em `revisao-status.json`. Para testar sem publicar:
`python fila_reel.py AV03 --ensaio --ia`, `preparar.py --push` e
`gh workflow run ensaio-reel.yml -R maxollis-hub/htech-posts -f peca=AV03.json`.

### Stories (desde 30/11/2026)
`python fila_reel.py AV03 2027-01-06T12:00:00 --story --ia` (vídeo `AV03-story.mp4`) ou `KS4 ... --story --ia`
(`KS4_tela1.jpg`). Só Instagram. **A API não aceita adesivos**: story com enquete, caixa de perguntas ou adesivo
de link continua manual.

### LinkedIn pessoal do Max (desde 30/11/2026)
Destino `linkedin_pessoal` (secret `LI_TOKEN_PESSOAL`). Cada carrossel ou reel sai no perfil da HTECH e, **4 h depois**,
no pessoal (peça `<COD>P`). Ordem ao enfileirar: `preparar.py` → `fila_pessoal.py` → `preparar.py --push`.
Stories não. Se cancelar ou mudar a data de uma peça, fazer o mesmo com a cópia `<COD>P`.
