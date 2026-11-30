# -*- coding: utf-8 -*-
"""Testa o token da PAGINA do LinkedIn (secret LI_TOKEN_PAGINA). So faz leituras; nao publica nada."""
import os
import re
import sys

import requests

LI = "https://api.linkedin.com"
tok = os.environ.get("LI_TOKEN_PAGINA", "").strip()
if not tok:
    sys.exit("secret LI_TOKEN_PAGINA ausente")
print("token com", len(tok), "caracteres")


def get(caminho, versao=None):
    h = {"Authorization": f"Bearer {tok}", "X-Restli-Protocol-Version": "2.0.0"}
    if versao:
        h["LinkedIn-Version"] = versao
    r = requests.get(LI + caminho, headers=h, timeout=30)
    print(f"[{r.status_code}] {caminho} (versao {versao}) :: {r.text[:400]}")
    return r


print("--- outras consultas (so leitura)")
for caminho, versao in (("/v2/organizationalEntityAcls?q=roleAssignee", None), ("/v2/me", None),
                        ("/rest/me", "202611"), ("/v2/organizations?q=vanityName&vanityName=htech-motion-solutions", None),
                        ("/rest/organizations?q=vanityName&vanityName=htech-motion-solutions", "202611"),
                        ("/rest/organizationAcls?q=roleAssignee", "202506"), ("/rest/organizationAcls?q=roleAssignee", "202511")):
    get(caminho, versao)
r = requests.get(LI + "/rest/organizationAcls?q=roleAssignee", headers={"Authorization": f"Bearer {tok}", "LinkedIn-Version": "202611", "X-Restli-Protocol-Version": "2.0.0"}, timeout=30)
print("cabecalhos:", {k: v for k, v in r.headers.items() if k.lower() in ("www-authenticate", "x-li-uuid", "x-restli-error-response", "x-li-fabric")})
print("---")

orgs = []
for caminho, versao in (("/rest/organizationAcls?q=roleAssignee", "202611"),
                        ("/rest/organizationAcls?q=roleAssignee", "202610"),
                        ("/rest/organizationAcls?q=roleAssignee&role=ADMINISTRATOR&state=APPROVED", "202609"),
                        ("/v2/organizationAcls?q=roleAssignee", None)):
    r = get(caminho, versao)
    if r.status_code == 200:
        orgs = sorted(set(re.findall(r"urn:li:organization(?:Brand)?:\d+", r.text)))
        break

for urn in orgs:
    r = get("/rest/organizations/" + urn.rsplit(":", 1)[-1], "202611")
    if r.status_code == 200:
        d = r.json()
        print("ORGANIZACAO", urn, "|", d.get("localizedName"), "| linkedin.com/company/" + str(d.get("vanityName")))
if not orgs:
    print("nenhuma organizacao obtida")
    sys.exit(1)
