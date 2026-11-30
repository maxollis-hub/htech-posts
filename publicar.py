#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
publicar.py — publica os posts da fila cujo horario ja chegou.

Roda no GitHub Actions (a cada 10 min) e tambem na mao, para teste.
Nao depende do computador do Max ligado, nem de nenhuma assinatura.

Regra central: publica TUDO que esta vencido, nao so o do minuto exato.
Se uma execucao atrasar ou falhar, a proxima recupera. Nada se perde.

Credenciais, via variaveis de ambiente (GitHub Secrets):
    META_TOKEN        token de pagina do Facebook (nao expira)
    FB_PAGE_ID        id da pagina do Facebook
    IG_USER_ID        id da conta Instagram Business
    LI_TOKEN          access token do LinkedIn (perfil do Max, 60 dias)
    LI_PERSON_URN     urn:li:person:xxxx
    LI_ORG_URN        urn:li:organization:xxxx  (opcional, so quando sair a aprovacao)
    MEDIA_BASE_URL    base publica da midia, ex.: https://raw.githubusercontent.com/user/repo/main
"""

import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent
AGENDADOS = RAIZ / "fila" / "agendados"
PUBLICADOS = RAIZ / "fila" / "publicados"
GRAPH = "https://graph.facebook.com/v23.0"
LI = "https://api.linkedin.com"
TZ = dt.timezone(dt.timedelta(hours=-3))  # America/Sao_Paulo


def env(nome, obrigatorio=True):
    v = os.environ.get(nome, "").strip()
    if obrigatorio and not v:
        raise RuntimeError(f"variavel de ambiente ausente: {nome}")
    return v


def log(msg):
    print(f"[{dt.datetime.now(TZ):%d/%m %H:%M:%S}] {msg}", flush=True)


def url_midia(arquivo):
    return f"{env('MEDIA_BASE_URL').rstrip('/')}/midia/{arquivo}"


# ------------------------------------------------------------------ Instagram

def publicar_instagram(post):
    if post.get("tipo") == "story":
        return publicar_instagram_story(post)
    if post.get("tipo") == "reel":
        return publicar_instagram_reel(post)
    ig = env("IG_USER_ID")
    tok = env("META_TOKEN")
    arquivos = post["midia"]
    legenda = post["legendas"]["instagram"]

    if len(arquivos) == 1:
        r = requests.post(f"{GRAPH}/{ig}/media",
                          data={"image_url": url_midia(arquivos[0]),
                                "caption": legenda, "access_token": tok}, timeout=90)
        r.raise_for_status()
        container = r.json()["id"]
    else:
        filhos = []
        for arq in arquivos:
            r = requests.post(f"{GRAPH}/{ig}/media",
                              data={"image_url": url_midia(arq),
                                    "is_carousel_item": "true",
                                    "access_token": tok}, timeout=90)
            r.raise_for_status()
            filhos.append(r.json()["id"])
            time.sleep(1)
        r = requests.post(f"{GRAPH}/{ig}/media",
                          data={"media_type": "CAROUSEL",
                                "children": ",".join(filhos),
                                "caption": legenda,
                                "access_token": tok}, timeout=90)
        r.raise_for_status()
        container = r.json()["id"]

    # espera o container ficar pronto antes de publicar
    for _ in range(20):
        s = requests.get(f"{GRAPH}/{container}",
                         params={"fields": "status_code", "access_token": tok}, timeout=30)
        estado = s.json().get("status_code", "")
        if estado == "FINISHED":
            break
        if estado == "ERROR":
            raise RuntimeError(f"container do Instagram falhou: {s.text[:300]}")
        time.sleep(5)

    r = requests.post(f"{GRAPH}/{ig}/media_publish",
                      data={"creation_id": container, "access_token": tok}, timeout=90)
    r.raise_for_status()
    return {"id": r.json().get("id"), "permalink": None}


# ------------------------------------------------------------------ Facebook

def publicar_facebook(post):
    if post.get("tipo") == "story":
        raise RuntimeError("story: so Instagram")
    if post.get("tipo") == "reel":
        return publicar_facebook_reel(post)
    page = env("FB_PAGE_ID")
    tok = env("META_TOKEN")
    legenda = post["legendas"].get("facebook") or post["legendas"]["instagram"]

    ids = []
    for arq in post["midia"]:
        r = requests.post(f"{GRAPH}/{page}/photos",
                          data={"url": url_midia(arq), "published": "false",
                                "access_token": tok}, timeout=90)
        r.raise_for_status()
        ids.append(r.json()["id"])
        time.sleep(1)

    dados = {"message": legenda, "access_token": tok}
    for i, mid in enumerate(ids):
        dados[f"attached_media[{i}]"] = json.dumps({"media_fbid": mid})
    r = requests.post(f"{GRAPH}/{page}/feed", data=dados, timeout=90)
    r.raise_for_status()
    return {"id": r.json().get("id")}


# ------------------------------------------------------------------ LinkedIn

def li_person_urn():
    """Descobre o URN do Max a partir do proprio token.

    Evita manter um secret a mais e evita que ele fique desatualizado. O
    resultado e cacheado por execucao.
    """
    if getattr(li_person_urn, "_cache", None):
        return li_person_urn._cache
    fixo = os.environ.get("LI_PERSON_URN", "").strip()
    if fixo:
        li_person_urn._cache = fixo
        return fixo
    r = requests.get(f"{LI}/v2/userinfo",
                     headers={"Authorization": f"Bearer {env('LI_TOKEN')}"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"nao consegui descobrir o URN do LinkedIn: {r.status_code} {r.text[:200]}")
    sub = r.json().get("sub")
    if not sub:
        raise RuntimeError("resposta do LinkedIn sem campo 'sub'")
    li_person_urn._cache = f"urn:li:person:{sub}"
    return li_person_urn._cache


def li_versoes_candidatas():
    """Versoes da API do LinkedIn, da mais nova para a mais velha (AAAAMM)."""
    hoje = dt.datetime.now(TZ)
    ano, mes = hoje.year, hoje.month
    saida = []
    for _ in range(18):
        saida.append(f"{ano:04d}{mes:02d}")
        mes -= 1
        if mes == 0:
            ano, mes = ano - 1, 12
    return saida


def li_versao():
    """Descobre a versao ativa da API do LinkedIn.

    O LinkedIn desativa versoes antigas sem aviso: em 08/09/2026 a versao fixa
    que estava no codigo (202506) passou a devolver 426 NONEXISTENT_VERSION e o
    canal ficou parado uma semana sem ninguem ver. Agora o robo testa as versoes
    do mais novo para o mais velho e usa a primeira que o app aceitar. Da para
    fixar uma versao pelo secret LI_VERSION, se algum dia for preciso.
    """
    if getattr(li_versao, "_cache", None):
        return li_versao._cache
    fixa = os.environ.get("LI_VERSION", "").strip()
    if fixa:
        li_versao._cache = fixa
        return fixa
    for v in li_versoes_candidatas():
        r = requests.post(f"{LI}/rest/images?action=initializeUpload",
                          headers={"Authorization": f"Bearer {env('LI_TOKEN')}",
                                   "X-Restli-Protocol-Version": "2.0.0",
                                   "LinkedIn-Version": v,
                                   "Content-Type": "application/json"},
                          json={"initializeUploadRequest": {"owner": li_person_urn()}},
                          timeout=30)
        if r.status_code in (200, 201):
            li_versao._cache = v
            log(f"  LinkedIn: usando a versao de API {v}")
            return v
        if r.status_code == 426:
            continue
        raise RuntimeError(f"LinkedIn recusou ao detectar a versao: {r.status_code} {r.text[:250]}")
    raise RuntimeError("nenhuma versao da API do LinkedIn foi aceita — conferir os produtos do app")


def li_texto(texto):
    """Formato "little text" do LinkedIn: caractere reservado sem barra pode cortar a legenda.

    Escapa todos os reservados da documentacao; o "#" de hashtag (seguido de letra ou numero) fica.
    """
    texto = re.sub(r"([\\|{}@\[\]()<>*_~])", r"\\\1", texto)
    return re.sub(r"#(?!\w)", r"\\#", texto)


def _li_headers():
    return {"Authorization": f"Bearer {env('LI_TOKEN')}",
            "X-Restli-Protocol-Version": "2.0.0",
            "LinkedIn-Version": li_versao(),
            "Content-Type": "application/json"}


def _li_subir_imagem(owner_urn, arquivo):
    r = requests.post(f"{LI}/rest/images?action=initializeUpload",
                      headers=_li_headers(),
                      json={"initializeUploadRequest": {"owner": owner_urn}}, timeout=60)
    r.raise_for_status()
    v = r.json()["value"]
    caminho = RAIZ / "midia" / arquivo
    up = requests.put(v["uploadUrl"], data=caminho.read_bytes(),
                      headers={"Authorization": f"Bearer {env('LI_TOKEN')}"}, timeout=120)
    if up.status_code not in (200, 201):
        raise RuntimeError(f"upload de imagem no LinkedIn falhou: {up.status_code} {up.text[:200]}")
    return v["image"]


def publicar_linkedin(post, owner_urn):
    if post.get("tipo") == "story":
        raise RuntimeError("story: so Instagram")
    if post.get("tipo") == "reel":
        return publicar_linkedin_video(post, owner_urn)
    texto = post["legendas"]["linkedin"]
    arquivos = post["midia"]

    urns = []
    for arq in arquivos:
        urns.append(_li_subir_imagem(owner_urn, arq))
        time.sleep(1)

    corpo = {
        "author": owner_urn,
        "commentary": li_texto(texto),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED",
                         "targetEntities": [], "thirdPartyDistributionChannels": []},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if len(urns) == 1:
        corpo["content"] = {"media": {"id": urns[0], "title": post.get("titulo", "")[:200]}}
    else:
        corpo["content"] = {"multiImage": {
            "images": [{"id": u, "altText": post.get("titulo", "")[:200]} for u in urns]}}

    r = requests.post(f"{LI}/rest/posts", headers=_li_headers(), json=corpo, timeout=120)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"LinkedIn recusou: {r.status_code} {r.text[:400]}")
    return {"id": r.headers.get("x-restli-id") or r.headers.get("X-RestLi-Id")}


# ------------------------------------------------------------------ Reels / video (30/11/2026)
# post["tipo"] == "reel": midia = [video.mp4], capa = capa.jpg (opcional), ia = true marca o
# rotulo de conteudo de IA (Instagram e Facebook; o LinkedIn nao tem esse campo na API).
# publicar=False e o ensaio: sobe e processa o video, mas NAO publica nada.

GRAPH_REEL = "https://graph.facebook.com/v27.0"
RUPLOAD_FB = "https://rupload.facebook.com/video-upload/v27.0"


def _exigir(r, onde):
    if r.status_code not in (200, 201):
        raise RuntimeError(f"{onde}: {r.status_code} {r.text[:400]}")
    return r


def publicar_instagram_reel(post, publicar=True):
    ig = env("IG_USER_ID")
    tok = env("META_TOKEN")
    dados = {"media_type": "REELS", "video_url": url_midia(post["midia"][0]),
             "caption": post["legendas"]["instagram"], "share_to_feed": "true",
             "access_token": tok}
    if post.get("capa"):
        dados["cover_url"] = url_midia(post["capa"])
    if post.get("ia"):
        dados["is_ai_generated"] = "true"
    container = _exigir(requests.post(f"{GRAPH_REEL}/{ig}/media", data=dados, timeout=120),
                        "Instagram (criar reel)").json()["id"]

    # video demora: ate 5 min. Sem FINISHED nao publica (a proxima rodada tenta de novo)
    for _ in range(30):
        s = requests.get(f"{GRAPH_REEL}/{container}",
                         params={"fields": "status_code,status", "access_token": tok}, timeout=30)
        estado = s.json().get("status_code", "")
        if estado == "FINISHED":
            break
        if estado in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram recusou o video: {s.text[:400]}")
        time.sleep(10)
    else:
        raise RuntimeError(f"Instagram nao terminou de processar o video em 5 min: {s.text[:300]}")
    if not publicar:
        return {"id": container, "ensaio": "processado, nao publicado"}

    r = _exigir(requests.post(f"{GRAPH_REEL}/{ig}/media_publish",
                              data={"creation_id": container, "access_token": tok}, timeout=120),
                "Instagram (publicar reel)")
    return {"id": r.json().get("id"), "permalink": None}


def publicar_instagram_story(post, publicar=True):
    """Story (imagem ou video). A API nao aceita adesivos (link, enquete, perguntas)."""
    ig = env("IG_USER_ID")
    tok = env("META_TOKEN")
    arq = post["midia"][0]
    dados = {"media_type": "STORIES", "access_token": tok}
    dados["video_url" if arq.lower().endswith(".mp4") else "image_url"] = url_midia(arq)
    if post.get("ia"):
        dados["is_ai_generated"] = "true"
    container = _exigir(requests.post(f"{GRAPH_REEL}/{ig}/media", data=dados, timeout=120),
                        "Instagram (criar story)").json()["id"]
    for _ in range(30):
        s = requests.get(f"{GRAPH_REEL}/{container}",
                         params={"fields": "status_code,status", "access_token": tok}, timeout=30)
        estado = s.json().get("status_code", "")
        if estado == "FINISHED":
            break
        if estado in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram recusou o story: {s.text[:400]}")
        time.sleep(10)
    else:
        raise RuntimeError(f"Instagram nao terminou de processar o story em 5 min: {s.text[:300]}")
    if not publicar:
        return {"id": container, "ensaio": "processado, nao publicado"}
    r = _exigir(requests.post(f"{GRAPH_REEL}/{ig}/media_publish",
                              data={"creation_id": container, "access_token": tok}, timeout=120),
                "Instagram (publicar story)")
    return {"id": r.json().get("id"), "permalink": None}


def publicar_facebook_reel(post, publicar=True):
    page = env("FB_PAGE_ID")
    tok = env("META_TOKEN")
    caminho = RAIZ / "midia" / post["midia"][0]
    ini = _exigir(requests.post(f"{GRAPH_REEL}/{page}/video_reels",
                                json={"upload_phase": "start", "access_token": tok}, timeout=60),
                  "Facebook (iniciar reel)").json()
    vid = ini["video_id"]
    up = _exigir(requests.post(ini.get("upload_url") or f"{RUPLOAD_FB}/{vid}",
                               headers={"Authorization": f"OAuth {tok}", "offset": "0",
                                        "file_size": str(caminho.stat().st_size)},
                               data=caminho.read_bytes(), timeout=600),
                 "Facebook (enviar video)")
    if not up.json().get("success"):
        raise RuntimeError(f"Facebook nao confirmou o envio: {up.text[:300]}")
    if not publicar:
        return {"id": vid, "ensaio": "enviado, nao publicado"}

    dados = {"video_id": vid, "upload_phase": "finish", "video_state": "PUBLISHED",
             "description": post["legendas"].get("facebook") or post["legendas"]["instagram"],
             "access_token": tok}
    if post.get("ia"):
        dados["is_ai_generated"] = "true"
    _exigir(requests.post(f"{GRAPH_REEL}/{page}/video_reels", data=dados, timeout=120),
            "Facebook (publicar reel)")

    # depois do "finish" so ha erro se o proprio Facebook disser; demora nao e falha (evita repetir)
    for _ in range(30):
        s = requests.get(f"{GRAPH_REEL}/{vid}",
                         params={"fields": "status", "access_token": tok}, timeout=30).json()
        st = s.get("status", {})
        if st.get("video_status") in ("error", "upload_failed"):
            raise RuntimeError(f"Facebook falhou ao processar o reel: {json.dumps(st)[:400]}")
        if st.get("publishing_phase", {}).get("status") == "completed":
            break
        time.sleep(10)
    else:
        log("  aviso: Facebook ainda processando o reel; conferir na pagina")
    return {"id": vid}


def publicar_linkedin_video(post, owner_urn, publicar=True):
    caminho = RAIZ / "midia" / post["midia"][0]
    dados = caminho.read_bytes()
    r = _exigir(requests.post(f"{LI}/rest/videos?action=initializeUpload", headers=_li_headers(),
                              json={"initializeUploadRequest": {
                                  "owner": owner_urn, "fileSizeBytes": len(dados),
                                  "uploadCaptions": False, "uploadThumbnail": bool(post.get("capa"))}},
                              timeout=60), "LinkedIn (iniciar video)")
    v = r.json()["value"]
    etags = []
    for parte in v["uploadInstructions"]:
        up = _exigir(requests.put(parte["uploadUrl"],
                                  data=dados[parte["firstByte"]:parte["lastByte"] + 1],
                                  headers={"Content-Type": "application/octet-stream"}, timeout=300),
                     "LinkedIn (enviar parte do video)")
        etags.append(up.headers.get("etag", "").strip('"'))
    if post.get("capa") and v.get("thumbnailUploadUrl"):
        _exigir(requests.put(v["thumbnailUploadUrl"], data=(RAIZ / "midia" / post["capa"]).read_bytes(),
                             headers={"Authorization": f"Bearer {env('LI_TOKEN')}",
                                      "media-type-family": "STILLIMAGE",
                                      "Content-Type": "application/octet-stream"}, timeout=120),
                "LinkedIn (enviar capa)")
    _exigir(requests.post(f"{LI}/rest/videos?action=finalizeUpload", headers=_li_headers(),
                          json={"finalizeUploadRequest": {"video": v["video"],
                                                          "uploadToken": v.get("uploadToken", ""),
                                                          "uploadedPartIds": etags}}, timeout=120),
            "LinkedIn (finalizar video)")
    urn = v["video"]
    for _ in range(30):
        s = requests.get(f"{LI}/rest/videos/{urn.replace(':', '%3A')}", headers=_li_headers(), timeout=30)
        estado = s.json().get("status", "") if s.status_code == 200 else ""
        if estado == "AVAILABLE":
            break
        if estado == "PROCESSING_FAILED":
            raise RuntimeError(f"LinkedIn falhou ao processar o video: {s.text[:300]}")
        time.sleep(10)
    else:
        raise RuntimeError(f"LinkedIn nao liberou o video em 5 min: {s.status_code} {s.text[:300]}")
    if not publicar:
        return {"id": urn, "ensaio": "processado, nao publicado"}

    corpo = {
        "author": owner_urn,
        "commentary": li_texto(post["legendas"]["linkedin"]),
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED",
                         "targetEntities": [], "thirdPartyDistributionChannels": []},
        "content": {"media": {"id": urn, "title": post.get("titulo", "")[:200]}},
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    r = _exigir(requests.post(f"{LI}/rest/posts", headers=_li_headers(), json=corpo, timeout=120),
                "LinkedIn (publicar video)")
    return {"id": r.headers.get("x-restli-id") or r.headers.get("X-RestLi-Id")}


def ensaiar(arquivo):
    """Testa o caminho do reel com as credenciais reais, SEM publicar."""
    post = json.loads(Path(arquivo).read_text(encoding="utf-8"))
    r = requests.get(f"{GRAPH_REEL}/{env('IG_USER_ID')}/media",
                     params={"fields": "timestamp,media_product_type,caption", "limit": 5,
                             "access_token": env("META_TOKEN")}, timeout=30)
    log("ultimas publicacoes do Instagram:")
    for m in r.json().get("data", []):
        log(f"  {m.get('timestamp')} {m.get('media_product_type')} | {(m.get('caption') or '')[:60]!r}")
    falhas = 0

    def pessoal():
        def testar(urn):
            log(f"  conta pessoal: {nome_linkedin()}")
            return publicar_linkedin_video(post, urn, publicar=False)
        return no_perfil_pessoal(testar)

    ig_fn = publicar_instagram_story if post.get("tipo") == "story" else publicar_instagram_reel
    testes = {"instagram": lambda: ig_fn(post, publicar=False),
              "facebook": lambda: publicar_facebook_reel(post, publicar=False),
              "linkedin_perfil": lambda: publicar_linkedin_video(post, li_person_urn(), publicar=False),
              "linkedin_pessoal": pessoal}
    for destino in post["destinos"]:
        try:
            log(f"  ENSAIO OK  {destino}: {testes[destino]()}")
        except Exception as e:
            falhas += 1
            log(f"  ENSAIO ERRO {destino}: {str(e)[:500]}")
    if falhas:
        sys.exit(1)


# ------------------------------------------------------------------ segundo perfil (pessoal do Max)

def no_perfil_pessoal(funcao):
    """Executa funcao(urn) com o token do perfil pessoal (secret LI_TOKEN_PESSOAL).

    Trava: se os dois tokens apontarem para a mesma conta, nao publica (sairia em dobro).
    """
    pessoal = env("LI_TOKEN_PESSOAL")
    empresa = li_person_urn()
    antes = {k: os.environ.get(k) for k in ("LI_TOKEN", "LI_PERSON_URN")}
    try:
        os.environ["LI_TOKEN"] = pessoal
        os.environ["LI_PERSON_URN"] = ""
        li_person_urn._cache = None
        urn = li_person_urn()
        if urn == empresa:
            raise RuntimeError("LI_TOKEN_PESSOAL e da mesma conta do LI_TOKEN; gerar logado no perfil pessoal")
        return funcao(urn)
    finally:
        for k, v in antes.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        li_person_urn._cache = None


def nome_linkedin():
    r = requests.get(f"{LI}/v2/userinfo", headers={"Authorization": f"Bearer {env('LI_TOKEN')}"}, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code} {r.text[:200]}")
    return r.json().get("name")


# ------------------------------------------------------------------ orquestrador

DESTINOS = {
    "instagram": lambda p: publicar_instagram(p),
    "facebook": lambda p: publicar_facebook(p),
    "linkedin_perfil": lambda p: publicar_linkedin(p, li_person_urn()),
    "linkedin_pagina": lambda p: publicar_linkedin(p, env("LI_ORG_URN")),
    "linkedin_pessoal": lambda p: no_perfil_pessoal(lambda urn: publicar_linkedin(p, urn)),
}


def vencidos(agora):
    AGENDADOS.mkdir(parents=True, exist_ok=True)
    PUBLICADOS.mkdir(parents=True, exist_ok=True)
    saida = []
    for f in sorted(AGENDADOS.glob("*.json")):
        post = json.loads(f.read_text(encoding="utf-8"))
        quando = dt.datetime.fromisoformat(post["quando"]).replace(tzinfo=TZ)
        if quando <= agora:
            saida.append((f, post, quando))
    return saida


def checar():
    """Check-up das credenciais dos tres canais. NAO publica nada."""
    ok = True

    print("== Instagram ==")
    try:
        r = requests.get(f"{GRAPH}/{env('IG_USER_ID')}",
                         params={"fields": "username,followers_count",
                                 "access_token": env("META_TOKEN")}, timeout=30)
        d = r.json()
        if r.status_code == 200:
            print(f"   OK  @{d.get('username')}")
        else:
            ok = False; print(f"   ERRO {d}")
    except Exception as e:
        ok = False; print(f"   ERRO {e}")

    print("== Facebook ==")
    try:
        r = requests.get(f"{GRAPH}/{env('FB_PAGE_ID')}",
                         params={"fields": "name,fan_count",
                                 "access_token": env("META_TOKEN")}, timeout=30)
        d = r.json()
        if r.status_code == 200:
            print(f"   OK  {d.get('name')}")
        else:
            ok = False; print(f"   ERRO {d}")
    except Exception as e:
        ok = False; print(f"   ERRO {e}")

    print("== LinkedIn (perfil) ==")
    try:
        r = requests.get(f"{LI}/v2/userinfo",
                         headers={"Authorization": f"Bearer {env('LI_TOKEN')}"}, timeout=30)
        d = r.json()
        if r.status_code == 200:
            print(f"   OK  {d.get('name')} — urn:li:person:{d.get('sub')}")
        else:
            ok = False; print(f"   ERRO {r.status_code} {str(d)[:200]}")
    except Exception as e:
        ok = False; print(f"   ERRO {e}")

    # /v2/userinfo responder nao significa que da para PUBLICAR: quem publica e a
    # API versionada. Sem este teste o check-up fica verde com o canal quebrado.
    print("== LinkedIn (envio de imagem — o que realmente publica) ==")
    try:
        print(f"   OK  versao de API ativa: {li_versao()}")
    except Exception as e:
        ok = False; print(f"   ERRO {e}")

    if os.environ.get("LI_TOKEN_PESSOAL", "").strip():
        print("== LinkedIn (perfil pessoal) ==")
        try:
            print(f"   OK  {no_perfil_pessoal(lambda urn: nome_linkedin())}")
        except Exception as e:
            ok = False; print(f"   ERRO {e}")

    print()
    print("todos os canais respondendo" if ok else "ALGUM CANAL FALHOU — ver acima")
    if not ok:
        sys.exit(1)


def main():
    if "--checar" in sys.argv:
        checar(); return
    if "--ensaio" in sys.argv:
        ensaiar(sys.argv[sys.argv.index("--ensaio") + 1]); return
    somente_listar = "--listar" in sys.argv
    forcar = "--forcar" in sys.argv
    agora = dt.datetime.now(TZ)
    fila = vencidos(agora) if not forcar else [
        (f, json.loads(f.read_text(encoding="utf-8")), None) for f in sorted(AGENDADOS.glob("*.json"))]

    if not fila:
        log("nada vencido na fila")
        return

    if somente_listar:
        for f, post, quando in fila:
            log(f"pendente: {post['id']} · {post['quando']} · {', '.join(post['destinos'])}")
        return

    houve_erro = False
    for arquivo, post, _ in fila:
        log(f"=== {post['id']} — {post.get('titulo','')}")
        resultado = {"publicado_em": agora.isoformat(), "destinos": {}}
        todos_ok = True

        for destino in post["destinos"]:
            if destino not in DESTINOS:
                log(f"  destino desconhecido, ignorado: {destino}")
                continue
            try:
                r = DESTINOS[destino](post)
                resultado["destinos"][destino] = {"ok": True, **r}
                log(f"  OK  {destino}")
            except Exception as e:
                todos_ok = False
                houve_erro = True
                resultado["destinos"][destino] = {"ok": False, "erro": str(e)[:500]}
                log(f"  ERRO {destino}: {str(e)[:300]}")

        post["resultado"] = resultado
        if todos_ok:
            destino_final = PUBLICADOS / arquivo.name
            destino_final.write_text(json.dumps(post, indent=2, ensure_ascii=False), encoding="utf-8")
            arquivo.unlink()
            log(f"  movido para publicados/")
        else:
            # mantem na fila para a proxima rodada tentar de novo os que falharam
            post["destinos"] = [d for d, v in resultado["destinos"].items() if not v["ok"]]
            arquivo.write_text(json.dumps(post, indent=2, ensure_ascii=False), encoding="utf-8")
            log(f"  mantido na fila com os destinos que falharam: {post['destinos']}")

    if houve_erro:
        sys.exit(1)


if __name__ == "__main__":
    main()
