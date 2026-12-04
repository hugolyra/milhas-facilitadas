"""Passagens-prêmio com disponibilidade real, via API de parceiro do Seats.aero (plano Pro).

- Busca em cache (/search): não gasta créditos de atualização, só chamadas (Pro: 1.000/dia).
- Roda no máximo uma vez por dia (o cache do Seats.aero também atualiza ~1x ao dia por rota).
- Sem a chave SEATS_AERO_KEY no ambiente, não faz nada.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

from . import config

BASE = "https://seats.aero/partnerapi/"
CABINES = {"Y": "economica", "W": "premium", "J": "executiva", "F": "primeira"}

# Programa do Seats.aero -> programa do nosso milheiro (para estimar o custo em R$)
PROGRAMA_REF = {"smiles": "smiles", "azul": "azul", "qatar": "iberia", "iberia": "iberia",
                "british": "iberia", "aerlingus": "iberia", "finnair": "iberia"}


def _get(caminho: str, params: dict | None, chave: str) -> dict | None:
    url = caminho if caminho.startswith("http") else BASE + caminho
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Partner-Authorization": chave, "accept": "application/json",
                                               "User-Agent": config.USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print(f"[seats.aero] HTTP {e.code} em {caminho}: {e.read()[:200]!r}")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
        print(f"[seats.aero] falha em {caminho}: {e}")
    return None


def _int(v) -> int:
    try:
        return int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return 0


def _rota(item: dict) -> tuple[str, str]:
    r = item.get("Route") or {}
    return (r.get("OriginAirport") or item.get("OriginAirport") or "",
            r.get("DestinationAirport") or item.get("DestinationAirport") or "")


def normalizar(item: dict) -> list[dict]:
    """Uma linha do /search -> uma oferta por cabine disponível."""
    org, dst = _rota(item)
    saida = []
    for letra, cabine in CABINES.items():
        if not item.get(f"{letra}Available"):
            continue
        milhas = _int(item.get(f"{letra}MileageCostRaw") or item.get(f"{letra}MileageCost"))
        if milhas <= 0:
            continue
        taxas = item.get(f"{letra}TotalTaxesRaw", item.get(f"{letra}TotalTaxes"))
        saida.append({
            "id": f"{item.get('ID')}-{letra}",
            "origem": org, "destino": dst, "data": (item.get("Date") or "")[:10],
            "programa": (item.get("Source") or (item.get("Route") or {}).get("Source") or "").lower(),
            "cabine": cabine, "milhas": milhas,
            "assentos": _int(item.get(f"{letra}RemainingSeats")) or None,
            "direto": bool(item.get(f"{letra}Direct")),
            "cias": item.get(f"{letra}Airlines") or "",
            "taxas": round(_int(taxas) / 100, 2) if taxas not in (None, "") else None,
            "moeda_taxas": item.get("TaxesCurrency") or None,
            "atualizado": item.get("UpdatedAt") or item.get("ComputedLastSeen") or "",
        })
    return saida


def buscar(chave: str, origens: list[str], destinos: list[str], inicio: date, fim: date,
           cabines="economy,business", max_paginas=5) -> list[dict]:
    params = {"origin_airport": ",".join(origens), "destination_airport": ",".join(destinos),
              "start_date": inicio.isoformat(), "end_date": fim.isoformat(), "cabins": cabines,
              "take": 1000, "order_by": "lowest_mileage"}
    vistos, linhas = set(), []
    pagina = _get("search", params, chave)
    for _ in range(max_paginas):
        if not pagina:
            break
        for item in pagina.get("data") or []:
            if item.get("ID") in vistos:
                continue
            vistos.add(item.get("ID"))
            linhas.extend(normalizar(item))
        if not pagina.get("hasMore") or not pagina.get("moreURL"):
            break
        time.sleep(1)
        pagina = _get(pagina["moreURL"], None, chave)
    return linhas


def custo_reais(oferta: dict, ref: dict | None) -> float | None:
    """Milhas x milheiro de aquisição de hoje (o mais barato para conseguir essas milhas)."""
    prog = PROGRAMA_REF.get(oferta["programa"])
    info = ((ref or {}).get("programas") or {}).get(prog or "")
    if not info:
        return None
    return round(oferta["milhas"] / 1000 * info["aquisicao"]["valor"], 2)


def melhores(ofertas: list[dict], ref: dict | None) -> list[dict]:
    """Guarda a mais barata por (rota, data, cabine, programa) e calcula o custo em R$."""
    por: dict[tuple, dict] = {}
    for o in ofertas:
        k = (o["origem"], o["destino"], o["data"], o["cabine"], o["programa"])
        if k not in por or o["milhas"] < por[k]["milhas"]:
            por[k] = o
    saida = []
    for o in por.values():
        o["custo_reais"] = custo_reais(o, ref)
        saida.append(o)
    return sorted(saida, key=lambda o: (o["origem"], o["destino"], o["cabine"], o["milhas"], o["data"]))


def resumo_por_rota(ofertas: list[dict]) -> list[dict]:
    """A menor tarifa por rota e cabine — é o que o site e o bot mostram primeiro."""
    por: dict[tuple, dict] = {}
    for o in ofertas:
        k = (o["origem"], o["destino"], o["cabine"])
        atual = por.get(k)
        if atual is None or (o["custo_reais"] or 9e9, o["milhas"]) < (atual["custo_reais"] or 9e9, atual["milhas"]):
            por[k] = o
    return sorted(por.values(), key=lambda o: (o["destino"], o["cabine"], o["origem"]))


def vigiar(ofertas: list[dict], alvos: list[dict]) -> list[dict]:
    """Voos específicos que queremos acompanhar (ex.: executiva da viagem ao Japão)."""
    achados = []
    for a in alvos:
        for o in ofertas:
            if (o["origem"], o["destino"], o["data"]) == (a["origem"], a["destino"], a["data"]) \
                    and o["cabine"] == a["cabine"] and (not a.get("programa") or o["programa"] == a["programa"]):
                achados.append({**o, "alvo": a.get("nome", "")})
    return achados


def coletar(hoje: date, ref: dict | None, ultimo: str | None) -> dict | None:
    chave = os.environ.get("SEATS_AERO_KEY")
    if not chave:
        print("[seats.aero] sem SEATS_AERO_KEY, pulando")
        return None
    if ultimo == hoje.isoformat() and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
        print("[seats.aero] já consultado hoje")
        return None
    fim = hoje + timedelta(days=config.PREMIOS_DIAS)
    todas = []
    for busca in config.PREMIOS_BUSCAS:
        linhas = buscar(chave, busca["origens"], busca["destinos"], hoje, fim, busca.get("cabines", "economy,business"))
        print(f"[seats.aero] {busca['nome']}: {len(linhas)} ofertas")
        todas.extend(linhas)
    alvos = [a for a in config.PREMIOS_VIGIAR if a["data"] >= hoje.isoformat()]
    for d in sorted({a["data"] for a in alvos}):
        trechos = [a for a in alvos if a["data"] == d]
        todas.extend(buscar(chave, sorted({a["origem"] for a in trechos}), sorted({a["destino"] for a in trechos}),
                            date.fromisoformat(d), date.fromisoformat(d), "business"))
    ofertas = melhores(todas, ref)
    return {"gerado_em": hoje.isoformat(), "ofertas": ofertas, "resumo": resumo_por_rota(ofertas),
            "vigiados": vigiar(ofertas, alvos)}
