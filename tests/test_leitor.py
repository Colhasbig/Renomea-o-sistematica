"""
Testes da extração, usando textos parecidos com o que o OCR devolve.
Rodar:  python -m pytest tests
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import leitor  # noqa: E402

DANFE = """IDENTIFICACAODOEMITENTE
COMERCIALELETRICAARICANDUVALTDA DOCUMENTOAUXILIARDA
AVENIDAARICANDUVA,5.650 NOTAFISCALELETRONICA
CHAVE DEACESSO 35261100478805000145550010009143151010513978
N 000.914.315 SERIE 1
CNPJ/CPF 00.478.805/0001-45
NOS AUTOS DO PROCESSO N 0012633-76.2008.4.03.6100/SP"""

PEDIDO = """FIC COMERCIAL ELETRICA EINST EIRELI.
PEDIDODECOMPRANR:4659701
Cliente :COMERCIALELETRICAARICANDUVA Data Emissao :16/11/2026
Endereco:AVARICANDUVA,5650 Bairro:VILA CALIFORNIA"""

PEDIDO_COM_OBS = PEDIDO + "\nOBS: NF 913477"

# O programa sempre normaliza (maiúsculas, sem acento) antes de procurar
DANFE, PEDIDO, PEDIDO_COM_OBS = map(leitor.normalizar, (DANFE, PEDIDO, PEDIDO_COM_OBS))


def test_pedido():
    assert leitor.achar_pedido(PEDIDO) == "4659701"
    assert leitor.achar_pedido("PEDIDO DE COMPRA NR: 4653501") == "4653501"


def test_nf_da_danfe():
    assert leitor.achar_nf([DANFE, PEDIDO]) == "914315"


def test_nf_da_observacao_do_pedido():
    assert leitor.achar_nf([PEDIDO_COM_OBS]) == "913477"


def test_sem_nf():
    assert leitor.achar_nf([PEDIDO]) == ""


def test_marca():
    assert leitor.achar_marca([DANFE, PEDIDO], {}) == "ARICANDUVA"


def test_marca_razao_social_com_espacos():
    nome = "DISTRIBUIDORA DE MATERIAIS ELETRICOS SAO JOSE LTDA"
    assert leitor.limpar_para_nome(leitor._tirar_palavras_genericas(nome)) == "SAO_JOSE"


def test_marcas_json_tem_prioridade():
    assert leitor.achar_marca([PEDIDO], {"ARICANDUVA": "ARIC"}) == "ARIC"


def test_nome_final():
    r = leitor.Resultado(Path("x.pdf"), marca="ARICANDUVA", nf="913477", pedido="4653501")
    assert r.novo_nome() == "ARICANDUVA_NF_913477_PD_4653501.pdf"
    r.nf = ""
    assert r.novo_nome() == "ARICANDUVA_PD_4653501.pdf"
    r.pedido = ""
    assert r.novo_nome() == ""  # sem NF e sem pedido: não renomeia
