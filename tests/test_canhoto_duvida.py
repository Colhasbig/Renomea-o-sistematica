"""
Canhotos (NF emitida pela FIC) e "dúvida sobre a empresa".
Textos fictícios no formato que o OCR devolve.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import leitor  # noqa: E402
from test_leitor import DANFE, PEDIDO, VAZIO, fazer_chave  # noqa: E402

CNPJ_FIC = "26674783000182"

CANHOTO = leitor.normalizar(f"""RECEBEMOSDEFICCOMLELETEINSTEIRELIEPPOSPRODUTOSCONSTANTESDANOTAFISCAL NF-E
DATADERECEBIMENTO IDENTIFICACAOEASSINATURADORECEBEDOR NRO.:000.028.135
FICCOMLELETEINSTEIRELI-EPP DANFE
CHAVE DEACESSO {fazer_chave(CNPJ_FIC, 28135)}
INSCRICAO ESTADUAL CNPJ
796.529.468.116 26.674.783/0001-82
DESTINATARIO/REMETENTE
NOME/RAZAOSOCIAL CNPJ/CPF DATADAEMISSAO
CLIENTEFICTICIOLTDA 11.222.333/0001-81 03/11/2026
ENDERECO BAIRRO/DISTRITO CEP""")


# ------------------------------------------------------------------- canhoto
def test_canhoto_vira_CANHOTO_NF():
    r = leitor.extrair([CANHOTO], Path("scan.pdf"), VAZIO)
    assert r.tipo == "canhoto"
    assert r.novo_nome() == "CANHOTO_NF_28135.pdf"
    assert r.cliente == "CLIENTEFICTICIOLTDA"
    assert not r.erro and not r.duvida


def test_canhoto_sem_chave_legivel_usa_o_cabecalho():
    sem_chave = "\n".join(l for l in CANHOTO.splitlines() if "CHAVE" not in l)
    r = leitor.extrair([sem_chave], Path("scan.pdf"), VAZIO)
    assert r.novo_nome() == "CANHOTO_NF_28135.pdf"


def test_pedido_de_compra_nao_e_canhoto():
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), VAZIO)
    assert r.tipo == "pedido" and r.novo_nome().startswith("ARICANDUVA_NF_914315")


def test_nf_de_fornecedor_nao_e_canhoto():
    assert not leitor.eh_canhoto([DANFE])


def test_nome_digitado_de_canhoto():
    assert leitor.interpretar_nome("CANHOTO_NF_28135.pdf") == {"marca": "CANHOTO", "nf": "28135", "pedido": ""}


# ---------------------------------------------------------- dúvida na empresa
def test_sem_duvida_quando_a_nota_confirma_o_nome():
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), VAZIO)
    assert r.marca == "ARICANDUVA" and r.duvida == ""


def test_duvida_quando_so_o_pedido_tem_o_nome():
    danfe_sem_nome = DANFE.replace("ARICANDUVA", "XXXXXXXXXX")
    r = leitor.extrair([danfe_sem_nome, PEDIDO], Path("x.pdf"), VAZIO)
    assert "só foi lido no pedido" in r.duvida


def test_duvida_quando_nao_ha_nota_fiscal():
    r = leitor.extrair([PEDIDO], Path("x.pdf"), VAZIO)
    assert r.duvida  # nome lido de um lugar só


def test_aprendido_tira_a_duvida():
    marcas = {"por_cnpj": {"11222333000181": "ARIC"}, "por_nome": {}}
    r = leitor.extrair([PEDIDO], Path("x.pdf"), marcas)
    assert (r.marca, r.duvida) == ("ARIC", "")


def test_reaplicar_aprendizado_resolve_a_duvida():
    r = leitor.extrair([PEDIDO], Path("x.pdf"), VAZIO)
    assert r.duvida
    marcas = {"por_cnpj": {"11222333000181": "ARICANDUVA"}, "por_nome": {}}
    assert leitor.aplicar_aprendizado(r, marcas)  # mesma marca, mas a dúvida some
    assert r.duvida == "" and r.fonte_marca == "aprendida"


def test_duvida_quando_nao_acha_empresa():
    r = leitor.extrair(["PEDIDODECOMPRANR:4659701\nSEM NOME NENHUM"], Path("x.pdf"), VAZIO)
    assert r.duvida == "Não identifiquei a empresa"
