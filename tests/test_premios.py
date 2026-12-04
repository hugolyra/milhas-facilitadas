import json
from datetime import date
from pathlib import Path

from coletor import premios, telegram

PAG = json.loads((Path(__file__).parent / "fixtures" / "seats_search.json").read_text())
REF = {"programas": {"smiles": {"aquisicao": {"valor": 15.0}}, "iberia": {"aquisicao": {"valor": 30.0}}}}


def test_normaliza_e_guarda_a_mais_barata(monkeypatch):
    chamadas = []

    def falso(caminho, params, chave):
        chamadas.append(caminho)
        return PAG if len(chamadas) == 1 else {"data": PAG["data"][:1], "hasMore": False}  # repete a1: deduplica

    monkeypatch.setattr(premios, "_get", falso)
    monkeypatch.setattr(premios.time, "sleep", lambda s: None)
    linhas = premios.buscar("k", ["REC"], ["LIS"], date(2026, 12, 4), date(2027, 3, 31))
    assert len(chamadas) == 2 and chamadas[1].startswith("https://seats.aero/partnerapi/search?cursor")
    assert len(linhas) == 4  # a1 Y, a2 Y, a2 J, a3 J (J de a1 com 0 milhas é ignorado)
    of = premios.melhores(linhas, REF)
    eco = [o for o in of if o["destino"] == "LIS" and o["cabine"] == "economica"]
    assert len(eco) == 1 and eco[0]["milhas"] == 45000 and eco[0]["custo_reais"] == 675.0
    assert eco[0]["taxas"] == 389.0 and eco[0]["direto"] and eco[0]["assentos"] == 4
    qr = [o for o in of if o["programa"] == "qatar"][0]
    assert qr["custo_reais"] == 2100.0  # Avios pelo milheiro de aquisição da Iberia
    res = premios.resumo_por_rota(of)
    assert {(o["destino"], o["cabine"]) for o in res} == {("LIS", "economica"), ("LIS", "executiva"), ("DOH", "executiva")}


def test_vigia_voo_especifico_e_mensagem():
    of = premios.melhores([x for i in PAG["data"] for x in premios.normalizar(i)], REF)
    alvo = [{"nome": "Japão ida 1", "origem": "GRU", "destino": "DOH", "data": "2027-01-18", "cabine": "executiva",
             "programa": "qatar"}]
    achados = premios.vigiar(of, alvo)
    assert len(achados) == 1 and achados[0]["alvo"] == "Japão ida 1"
    msg = telegram.formatar_premio(achados[0], "Executiva liberada")
    assert "GRU → DOH" in msg and "18/01/2027" in msg and "70.000 milhas Qatar" in msg and "2 assento" in msg
    assert "seats" not in msg.lower()


def test_sem_chave_nao_faz_nada(monkeypatch):
    monkeypatch.delenv("SEATS_AERO_KEY", raising=False)
    assert premios.coletar(date(2026, 12, 4), REF, None) is None
