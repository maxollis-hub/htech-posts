# -*- coding: utf-8 -*-
"""Cria, para cada carrossel ou reel da fila, a cópia que sai no LinkedIn PESSOAL do Max, 4 h depois.

Decisão do Max (30/11/2026): perfil pessoal publica no mesmo dia, depois do perfil da HTECH. Stories não.
Uso: python fila_pessoal.py            # rodar depois do preparar.py (a mídia precisa estar preparada)
     python preparar.py && python preparar.py --push
Idempotente: não recria o que já está na fila nem o que já saiu.
"""
import datetime as dt
import json
from pathlib import Path

AUT = Path(__file__).resolve().parent
AG = AUT / "fila" / "agendados"
ATRASO = dt.timedelta(hours=4)


def copia(post, quando):
    novo = {"id": post["id"] + "P", "titulo": post["titulo"], "quando": quando,
            "destinos": ["linkedin_pessoal"], "legendas": {"linkedin": post["legendas"]["linkedin"]},
            "midia": post["midia"]}
    for k in ("tipo", "capa"):
        if post.get(k):
            novo[k] = post[k]
    return novo


def main():
    feitos = {f.stem for p in (AG, AUT / "fila" / "publicados", AUT / "logs" / "_publicados-locais")
              for f in p.glob("*.json")}
    criados = []
    for f in sorted(AG.glob("*.json")):
        post = json.loads(f.read_text(encoding="utf-8"))
        if post.get("tipo") == "story" or "linkedin_perfil" not in post.get("destinos", []):
            continue
        if not post.get("midia") or post.get("midia_origem") or post.get("video_origem"):
            print(f"{post['id']}: rode o preparar.py antes (mídia não preparada)")
            continue
        quando = (dt.datetime.fromisoformat(post["quando"]) + ATRASO).isoformat()
        nome = f"{quando[:10]}-{post['id']}P"
        if nome in feitos:
            continue
        (AG / f"{nome}.json").write_text(json.dumps(copia(post, quando), indent=2, ensure_ascii=False),
                                         encoding="utf-8")
        criados.append(f"{post['id']}P {quando[8:10]}/{quando[5:7]} {quando[11:16]}")
    print(f"{len(criados)} criada(s):", "; ".join(criados))


if __name__ == "__main__":
    main()
