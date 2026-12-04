"""Alertas no Telegram (Bot API, gratuita). Precisa de TELEGRAM_TOKEN e TELEGRAM_CHAT_ID.

As mensagens vão para o usuário final: diretas, sem citar o blog de onde a promoção foi lida.
"""
import html
import json
import os
import urllib.error
import urllib.parse
import urllib.request

from . import config

SITE = "https://hugolyra.github.io/milhas-facilitadas/"

NOMES = {"smiles": "Smiles", "azul": "Azul Fidelidade", "latam": "LATAM Pass", "livelo": "Livelo",
         "esfera": "Esfera", "accor": "ALL Accor", "todos": "todos os parceiros", "inter": "Inter Loop",
         "premmia": "Premmia", "c6": "C6 Bank", "itau": "Itaú", "bb": "Banco do Brasil", "kmv": "KM de Vantagens",
         "bradesco": "Bradesco", "caixa": "Caixa", "porto": "Porto Bank", "xp": "XP", "btg": "BTG",
         "qatar": "Qatar Privilege Club", "iberia": "Iberia (Avios)", "tap": "TAP Miles&Go",
         "flyingblue": "Flying Blue", "aeroplan": "Aeroplan", "lifemiles": "LifeMiles", "picpay": "PicPay",
         "nubank": "Nubank", "sicredi": "Sicredi",
         "american": "AAdvantage", "united": "United MileagePlus", "turkish": "Turkish Miles&Smiles",
         "alaska": "Alaska Mileage Plan", "virginatlantic": "Virgin Atlantic", "etihad": "Etihad Guest",
         "emirates": "Emirates Skywards", "delta": "Delta SkyMiles"}

# Site oficial de cada programa: é para lá que o usuário vai, não para o blog.
SITES = {"smiles": "https://www.smiles.com.br/", "azul": "https://www.voeazul.com.br/br/pt/programa-fidelidade",
         "latam": "https://latampass.latam.com/pt_br/", "livelo": "https://www.livelo.com.br/",
         "esfera": "https://www.esfera.com.vc/", "accor": "https://all.accor.com/",
         "iberia": "https://www.iberia.com/br/iberiaclub/"}


def chave(p: dict) -> tuple:
    """Mesma promoção publicada por blogs diferentes tem a mesma chave."""
    return (p["tipo"], p.get("programa"), p.get("origem"), p.get("percentual"))


def _reais(v: float) -> str:
    return f"R$ {v:.2f}".replace(".", ",")


def formatar(p: dict, ref: dict | None = None, fontes: list[dict] | None = None) -> str:
    """fontes: todas as publicações da mesma promoção (usadas só para completar prazo e CPM)."""
    fontes = fontes or [p]
    prazo = p.get("prazo") or next((f["prazo"] for f in fontes if f.get("prazo")), None)
    cpm = p.get("cpm") or next((f["cpm"] for f in fontes if f.get("cpm")), None)
    e = html.escape
    prog = NOMES.get(p.get("programa"), p.get("programa") or "?")

    if p["tipo"] == "transferencia":
        linhas = [f"✈️ <b>{e(prog)}: +{p['percentual']}% de bônus</b>"]
        if p.get("origem") and p["origem"] != "todos":
            linhas.append(f"Transferindo de {e(NOMES.get(p['origem'], p['origem']))}")
        else:
            linhas.append("Transferindo de bancos e parceiros")
        custo = (ref or {}).get("custo_origem", {}).get(p.get("origem"))
        paridade = config.TRANSFERENCIAS.get(p.get("programa"), {}).get(p.get("origem"), 1.0)
        unidade = "1.000 Avios" if p.get("programa") == "iberia" else "Milheiro"
        if cpm:
            linhas.append(f"{unidade} a partir de {_reais(cpm)}")
        elif custo and p.get("percentual") is not None:
            valor = custo["valor"] / (1 + p["percentual"] / 100) / paridade
            linhas.append(f"{unidade} {'saem' if unidade.startswith('1.000') else 'sai'} por ~{_reais(valor)}"
                          + (f" (paridade {1 / paridade:g}:1)".replace(".", ",") if paridade != 1 else ""))
            mercado = (ref or {}).get("programas", {}).get(p.get("programa"), {}).get("mercado")
            if mercado and valor < mercado["valor"]:
                linhas.append(f"Abaixo do preço de mercado (~{_reais(mercado['valor'])}): bom momento")
    else:
        desc = f" com até {p['percentual']}% de desconto" if p.get("percentual") else ""
        linhas = [f"🛒 <b>{e(prog)}: compra de pontos{desc}</b>"]
        if p.get("milheiro"):
            linhas.append(f"Milheiro a partir de {_reais(p['milheiro'])}")

    if prazo:
        _, m, d = prazo.split("-")
        linhas.append(f"Válida até {d}/{m}")
    if p["tipo"] == "transferencia":
        linhas.append("Cadastre o CPF na página da promoção antes de transferir.")

    acoes = []
    if (u := SITES.get(p.get("programa"))):
        acoes.append(f'<a href="{e(u)}">Abrir {e(prog)}</a>')
    acoes.append(f'<a href="{SITE}">Ver todas</a>')
    linhas.append(" · ".join(acoes))
    return "\n".join(linhas)


def enviar(texto: str) -> bool:
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat:
        print("[telegram] sem TELEGRAM_TOKEN/TELEGRAM_CHAT_ID; mensagem não enviada:\n" + texto)
        return False
    dados = urllib.parse.urlencode({"chat_id": chat, "text": texto, "parse_mode": "HTML",
                                    "disable_web_page_preview": "true"}).encode()
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", dados, timeout=20) as r:
            return json.load(r).get("ok", False)
    except urllib.error.HTTPError as e:
        # Ex.: 400 "chat not found" (ID errado) ou 403 (bot bloqueado ou sem permissão)
        print(f"[telegram] erro {e.code}: {e.read().decode('utf-8', 'replace')[:300]}")
    except (urllib.error.URLError, TimeoutError) as e:
        print(f"[telegram] falha de rede: {e}")
    return False


def formatar_emissao(e: dict) -> str:
    """Alerta de passagem em milhas, no formato curto: rota, custo, cabine, datas."""
    esc = html.escape
    prog = NOMES.get(e.get("programa"), e.get("programa_texto") or "?")
    linhas = [f"✈️ <b>{esc(e['origem']['cidade'])} ({e['origem']['iata']}) → "
              f"{esc(e['destino']['cidade'])} ({e['destino']['iata']})</b>"]
    if e.get("milhas"):
        mil = f"{e['milhas'] / 1000:g}".replace(".", ",")
        linhas.append(f"{mil} mil milhas {esc(prog)}{' o trecho' if e.get('por_trecho') else ''} + taxas")
    elif e.get("custo_texto"):
        linhas.append(f"{esc(e['custo_texto'])} ({esc(prog)})")
    extra = " · ".join(x for x in [e.get("trajeto"), e.get("cabine"), e.get("companhia")] if x)
    if extra:
        linhas.append(esc(extra))
    if e.get("datas"):
        datas = e["datas"] if len(e["datas"]) <= 300 else e["datas"][:300].rsplit("\n", 1)[0] + "\n…"
        linhas.append(f"Datas: {esc(datas)}")
    linhas.append("Disponibilidade muda rápido: confira antes de transferir.")
    acoes = []
    if (u := SITES.get(e.get("programa"))):
        acoes.append(f'<a href="{esc(u)}">Abrir {esc(prog)}</a>')
    acoes.append(f'<a href="{SITE}#passagens">Ver todas</a>')
    linhas.append(" · ".join(acoes))
    return "\n".join(linhas)


CABINE = {"economica": "econômica", "premium": "premium", "executiva": "executiva", "primeira": "primeira classe"}
SITE_PREMIO = {"smiles": "https://www.smiles.com.br", "azul": "https://www.voeazul.com.br",
               "qatar": "https://www.qatarairways.com/pt-br/privilege-club.html",
               "american": "https://www.aa.com", "flyingblue": "https://www.flyingblue.com",
               "aeroplan": "https://www.aircanada.com/aeroplan", "united": "https://www.united.com",
               "lifemiles": "https://www.lifemiles.com", "turkish": "https://www.turkishairlines.com"}


def _data_br(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"


def formatar_premio(o: dict, titulo: str = "Passagem em milhas") -> str:
    prog = NOMES.get(o["programa"], o["programa"].title())
    linhas = [f"🎫 <b>{titulo}: {o['origem']} → {o['destino']}</b>",
              f"{_data_br(o['data'])} · {CABINE.get(o['cabine'], o['cabine'])}"
              + (" · voo direto" if o.get("direto") else "")
              + (f" · {o['assentos']} assento(s)" if o.get("assentos") else ""),
              f"{o['milhas']:,}".replace(",", ".") + f" milhas {prog}"
              + (f" + taxas de {o['moeda_taxas']} {o['taxas']:.0f}" if o.get("taxas") else "")]
    if o.get("custo_reais"):
        linhas.append(f"Custo estimado das milhas: ~{_reais(o['custo_reais'])}")
    if o.get("cias"):
        linhas.append(f"Operado por: {o['cias']}")
    linhas.append("Disponibilidade muda rápido: confira no site antes de transferir pontos.")
    if SITE_PREMIO.get(o["programa"]):
        linhas.append(f'<a href="{SITE_PREMIO[o["programa"]]}">Abrir {html.escape(prog)}</a> · <a href="{SITE}">Ver todas</a>')
    return "\n".join(linhas)
