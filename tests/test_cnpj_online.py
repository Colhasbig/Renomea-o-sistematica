"""
Testes da consulta de CNPJ. Usam respostas simuladas (não precisam de internet),
menos o último, que só roda com RODAR_TESTES_ONLINE=1 (o GitHub Actions faz isso).
"""
import os
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cnpj_online  # noqa: E402
import leitor  # noqa: E402
from test_leitor import DANFE, PEDIDO, CNPJ_FORNECEDOR, VAZIO  # noqa: E402


@pytest.fixture(autouse=True)
def cache_temporario(tmp_path, monkeypatch):
    monkeypatch.setattr(cnpj_online, "ARQUIVO_CACHE", tmp_path / "cnpj_cache.json")
    monkeypatch.setattr(cnpj_online, "_cache", None)
    monkeypatch.setattr(cnpj_online, "_sem_internet_ate", 0.0)


BRASILAPI = {"cnpj": "11222333000181", "razao_social": "JOINING COMERCIO ELETRO-ELETRICOS LTDA",
             "nome_fantasia": "JNG"}
CNPJWS = {"razao_social": "JOINING COMERCIO ELETRO-ELETRICOS LTDA",
          "estabelecimento": {"nome_fantasia": "JNG"}}
RECEITAWS = {"status": "OK", "nome": "JOINING COMERCIO ELETRO-ELETRICOS LTDA", "fantasia": "JNG"}


@pytest.mark.parametrize("resposta", [BRASILAPI, CNPJWS, RECEITAWS])
def test_entende_os_tres_servicos(resposta):
    assert cnpj_online.interpretar_resposta(resposta) == {
        "razao_social": "JOINING COMERCIO ELETRO-ELETRICOS LTDA", "nome_fantasia": "JNG"}


def test_erro_da_receitaws():
    assert cnpj_online.interpretar_resposta({"status": "ERROR", "message": "CNPJ inválido"}) is None


def test_usa_o_reserva_e_guarda_no_cache(monkeypatch):
    chamadas = []

    def baixar(url):
        chamadas.append(url)
        if "brasilapi" in url:
            raise urllib.error.HTTPError(url, 429, "limite", None, None)
        return CNPJWS

    monkeypatch.setattr(cnpj_online, "_baixar", baixar)
    info = cnpj_online.consultar("11.222.333/0001-81")
    assert info["nome_fantasia"] == "JNG" and info["fonte"] == "CNPJ.ws"
    assert len(chamadas) == 2

    # Segunda vez: vem do cache, sem internet
    monkeypatch.setattr(cnpj_online, "_baixar", lambda url: pytest.fail("não devia consultar"))
    assert cnpj_online.consultar("11222333000181")["razao_social"].startswith("JOINING")


def test_sem_internet_nao_quebra(monkeypatch):
    def sem_rede(url):
        raise urllib.error.URLError("sem internet")

    monkeypatch.setattr(cnpj_online, "_baixar", sem_rede)
    assert cnpj_online.consultar("11222333000181") is None
    # e não fica tentando a cada PDF
    monkeypatch.setattr(cnpj_online, "_baixar", lambda url: pytest.fail("devia esperar"))
    assert cnpj_online.consultar("11222333000181") is None


# --------------------------------------------- escolha da marca pela Receita
def test_marca_pelo_nome_fantasia():
    assert leitor.marca_pela_receita(BRASILAPI) == "JNG"


def test_marca_pela_razao_social():
    assert leitor.marca_pela_receita(BRASILAPI, "razao") == "JOINING"


def test_fantasia_inutil_usa_razao():
    info = {"razao_social": "COMERCIAL ELETRICA ARICANDUVA LTDA", "nome_fantasia": "MATRIZ"}
    assert leitor.marca_pela_receita(info) == "ARICANDUVA"
    info["nome_fantasia"] = ""
    assert leitor.marca_pela_receita(info) == "ARICANDUVA"


PEDIDO_JNG = PEDIDO.replace("COMERCIALELETRICAARICANDUVA", "JOININGCOMERCIOELETRO-ELETRICOSLTDA")
DANFE_JNG = DANFE.replace("COMERCIALELETRICAARICANDUVALTDA", "JOININGCOMERCIOELETRO")


def test_extrair_com_consulta(monkeypatch):
    monkeypatch.setattr(cnpj_online, "consultar", lambda cnpj: dict(BRASILAPI, fonte="BrasilAPI"))
    r = leitor.extrair([DANFE_JNG, PEDIDO_JNG], Path("x.pdf"), VAZIO, consultar_online=True)
    assert r.receita_confirmada and not r.duvida
    assert (r.marca, r.fonte_marca) == ("JNG", "receita")
    assert r.receita_razao.startswith("JOINING")
    assert r.novo_nome() == "JNG_NF_914315_PD_4659701.pdf"


def test_aprendido_ganha_da_receita(monkeypatch):
    monkeypatch.setattr(cnpj_online, "consultar", lambda cnpj: dict(BRASILAPI, fonte="BrasilAPI"))
    marcas = {"por_cnpj": {CNPJ_FORNECEDOR: "MINHAMARCA"}, "por_nome": {}}
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), marcas, consultar_online=True)
    assert (r.marca, r.fonte_marca) == ("MINHAMARCA", "aprendida")
    assert r.receita_fantasia == "JNG"  # mesmo assim mostra o dado oficial


def test_receita_que_nao_bate_com_o_pdf_nao_e_usada(monkeypatch):
    """CNPJ lido errado / consulta trouxe outra empresa: mantém o nome do PDF e avisa."""
    outra = {"razao_social": "PADARIA PAO QUENTE LTDA", "nome_fantasia": "PAO QUENTE", "fonte": "BrasilAPI"}
    monkeypatch.setattr(cnpj_online, "consultar", lambda cnpj: outra)
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), VAZIO, consultar_online=True)
    assert (r.marca, r.fonte_marca) == ("ARICANDUVA", "pdf")
    assert not r.receita_confirmada
    assert "PADARIA PAO QUENTE" in r.duvida


def test_tolera_erro_de_ocr_na_conferencia():
    assert leitor.aparece_no_texto("ARICANDUVA", "CLIENTECOMERCIALARICANDUUALTDA", 2)
    assert leitor.aparece_no_texto("ELETROLESTE", "XXLETROLESTECOM", 2)
    assert not leitor.aparece_no_texto("ARICANDUVA", "CLIENTEPADARIAPAOQUENTE", 2)
    assert not leitor.aparece_no_texto("JNG", "JOINGCOMERCIO", 0)


def test_sem_internet_usa_o_nome_do_pdf(monkeypatch):
    monkeypatch.setattr(cnpj_online, "consultar", lambda cnpj: None)
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), VAZIO, consultar_online=True)
    assert (r.marca, r.fonte_marca) == ("ARICANDUVA", "pdf")


# ------------------------------------------------------------ consulta real
@pytest.mark.skipif(os.environ.get("RODAR_TESTES_ONLINE") != "1",
                    reason="consulta real só com RODAR_TESTES_ONLINE=1")
def test_consulta_real():
    info = cnpj_online.consultar("00000000000191")  # Banco do Brasil
    if info is None:
        pytest.skip("serviços de CNPJ não responderam agora")
    print("\nResposta real:", info)
    assert "BANCO DO BRASIL" in leitor.normalizar(info["razao_social"])
