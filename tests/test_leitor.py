"""
Testes da extração, usando textos parecidos com o que o OCR devolve.
Rodar:  python -m pytest tests
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import leitor  # noqa: E402

VAZIO = {"por_cnpj": {}, "por_nome": {}}


def fazer_chave(cnpj: str, numero_nf: int) -> str:
    """Monta uma chave de acesso de NF-e válida (com dígito verificador)."""
    base = f"352611{cnpj}55001{numero_nf:09d}112345678"
    assert len(base) == 43
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    soma = sum(int(d) * pesos[i % 8] for i, d in enumerate(reversed(base)))
    dv = 11 - soma % 11
    return base + str(0 if dv >= 10 else dv)


CNPJ_FORNECEDOR = "11222333000181"  # CNPJ fictício, mas com dígitos válidos

DANFE = leitor.normalizar(f"""IDENTIFICACAODOEMITENTE DANFE
COMERCIALELETRICAARICANDUVALTDA DOCUMENTOAUXILIARDA
AVENIDAARICANDUVA,5.650 NOTAFISCALELETRONICA
CHAVE DEACESSO {fazer_chave(CNPJ_FORNECEDOR, 914315)}
N 000.914.315 SERIE 1
NOS AUTOS DO PROCESSO N 0012633-76.2008.4.03.6100/SP""")

PEDIDO = leitor.normalizar("""FIC COMERCIAL ELETRICA EINST EIRELI.
PEDIDODECOMPRANR:4659701
Cliente :COMERCIALELETRICAARICANDUVA Data Emissao :16/11/2026
Endereco:AVARICANDUVA,5650 Bairro:VILA CALIFORNIA
CNPJ/CPF:11.222.333/0001-81 TEL.:(11)2723-8256""")

PEDIDO_COM_OBS = PEDIDO + "\nOBS: NF 913477"


# ------------------------------------------------------------------ pedido / NF
def test_pedido():
    assert leitor.achar_pedido(PEDIDO) == "4659701"
    assert leitor.achar_pedido("PEDIDO DE COMPRA NR: 4653501") == "4653501"


def test_pedido_do_fornecedor_nao_confunde():
    """A página de pedido do próprio fornecedor não deve ganhar do pedido da FIC."""
    pedido_fornecedor = "PEDIDODECOMPRADOCLIENTE:4632301\nCLIENTE DATA"
    r = leitor.extrair([pedido_fornecedor, PEDIDO], Path("x.pdf"), VAZIO)
    assert r.pedido == "4659701"


def test_nf_pela_chave_de_acesso():
    assert leitor.achar_nf([DANFE, PEDIDO]) == "914315"


def test_chave_com_digito_errado_e_ignorada():
    chave = fazer_chave(CNPJ_FORNECEDOR, 123456)
    errada = chave[:-1] + str((int(chave[-1]) + 1) % 10)
    assert leitor.achar_chaves(errada) == []
    assert leitor.achar_chaves(chave) == [chave]


def test_nf_formatos_do_cabecalho():
    assert leitor.achar_nf(["DANFE\nGUARULHOS-SP N°000096695 CONSULTA"]) == "96695"
    assert leitor.achar_nf(["DANFE\nCEP:03490000 N.002.333.752 CHAVEDEACESSO"]) == "2333752"
    assert leitor.achar_nf(["DANFE\nDEOLIVEIRA890 N°775245 CONSULTA"]) == "775245"


def test_nf_da_observacao_do_pedido():
    assert leitor.achar_nf([PEDIDO_COM_OBS]) == "913477"


def test_sem_nf():
    assert leitor.achar_nf([PEDIDO]) == ""


# ------------------------------------------------------------------------ marca
@pytest.mark.parametrize("razao, esperado", [
    ("COMERCIAL ELETRICA ARICANDUVA", "ARICANDUVA"),
    ("COMERCIALELETRICAARICANDUVA", "ARICANDUVA"),
    ("DOMINIUM MAT.HIDRE FERRAGENS LTDA-EPP", "DOMINIUM"),
    ("JOININGCOMERCIOELETRO-ELETRICOSLTDA", "JOINING"),
    ("BUSCARIOLIINDUSTRIAECOMERCIODEMOTORESELETRICOS", "BUSCARIOLI"),
    ("ELETROFERROELETRFERROSEFERREIRELI", "ELETROFERRO"),
    ("ELETROLESTECOMIMPMATSELETRLTDA", "ELETROLESTE"),
    ("DISTRIBUIDORA DE MATERIAIS ELETRICOS SAO JOSE LTDA", "SAO_JOSE"),
    ("COMPEL MATERIAIS ELETRICOS LTDA", "COMPEL"),
    ("ELETRO BUSCARIOLI LTDA", "BUSCARIOLI"),
])
def test_nome_principal(razao, esperado):
    assert leitor.nome_principal(razao) == esperado


def test_marca_do_pedido():
    assert leitor.achar_marca([DANFE, PEDIDO], VAZIO) == ("ARICANDUVA", False)


def test_conserta_letra_comida_pelo_ocr():
    pedido = "PEDIDODECOMPRANR:4642401\n.A:30/10/2026\nLETROLESTECOMIMPMATSELETRLTDA DATA EMISSAO :30/10/2026"
    danfe = "IDENTIFICACAODOEMITENTE DANFE\nELETROLESTECOMIMPMATELETRLTDA\nELETROLESTE CEP:03490000"
    assert leitor.achar_marca([danfe, pedido], VAZIO)[0] == "ELETROLESTE"


def test_encurta_nome_grudado_pela_danfe():
    pedido = "PEDIDODECOMPRANR:4640501\nCLIENTE :CABOMAQFORESTINDECOMLTDA DATA EMISSAO :30/10/2026"
    danfe = "CABOMAQ-FORESTIERIINDUSTRIAE DANFE\nCOMERCIOLTDA DOCUMENTOAUXILIAR"
    assert leitor.achar_marca([danfe, pedido], VAZIO)[0] == "CABOMAQ"


# ------------------------------------------------------------------ aprendizado
def test_aprendido_por_cnpj_tem_prioridade():
    marcas = {"por_cnpj": {CNPJ_FORNECEDOR: "ARIC"}, "por_nome": {}}
    r = leitor.extrair([DANFE, PEDIDO], Path("x.pdf"), marcas)
    assert r.cnpj == CNPJ_FORNECEDOR
    assert (r.marca, r.marca_aprendida) == ("ARIC", True)


def test_formato_antigo_do_marcas_json():
    assert leitor.achar_marca([PEDIDO], {"ARICANDUVA": "ARIC"})[0] == "ARIC"


def test_aprender_salva_e_reaplica(tmp_path, monkeypatch):
    monkeypatch.setattr(leitor, "ARQUIVO_MARCAS", tmp_path / "marcas.json")
    monkeypatch.setattr(leitor, "ARQUIVO_MARCAS_USUARIO", tmp_path / "usuario" / "marcas.json")
    marcas = leitor.carregar_marcas()

    r = leitor.extrair([DANFE, PEDIDO], Path("a.pdf"), marcas)
    assert r.marca == "ARICANDUVA"
    leitor.aprender(r, "aric", marcas)

    # Outro PDF do mesmo fornecedor, lido depois: já sai com a marca aprendida
    de_novo = leitor.extrair([DANFE, PEDIDO], Path("b.pdf"), leitor.carregar_marcas())
    assert (de_novo.marca, de_novo.marca_aprendida) == ("ARIC", True)


def test_interpretar_nome_digitado():
    assert leitor.interpretar_nome("JNG_NF_775245_PD_4652501.pdf") == \
        {"marca": "JNG", "nf": "775245", "pedido": "4652501"}
    assert leitor.interpretar_nome("CABOMAQ_PD_4638701") == \
        {"marca": "CABOMAQ", "nf": "", "pedido": "4638701"}
    assert leitor.interpretar_nome("qualquer nome") == {}
    assert leitor.nome_de_arquivo_livre('meu:arquivo?') == "meuarquivo.pdf"


def test_nome_final():
    r = leitor.Resultado(Path("x.pdf"), marca="ARICANDUVA", nf="913477", pedido="4653501")
    assert r.novo_nome() == "ARICANDUVA_NF_913477_PD_4653501.pdf"
    r.nf = ""
    assert r.novo_nome() == "ARICANDUVA_PD_4653501.pdf"
    r.pedido = ""
    assert r.novo_nome() == ""  # sem NF e sem pedido: não renomeia
    r.nome_manual = "Meu nome.pdf"
    assert r.novo_nome() == "Meu nome.pdf"


# -------------------------------------------------------------------------- OCR
def _pdf_escaneado(tmp_path, rotacao=0):
    """Cria um PDF só com imagem (como um escaneado), opcionalmente girado."""
    import pymupdf

    original = pymupdf.open()
    pagina = original.new_page()
    linhas = ["PEDIDO DE COMPRA NR: 4653501", "Cliente : COMERCIAL ELETRICA ARICANDUVA",
              "OBS: NF 913477"]
    for i, linha in enumerate(linhas):
        pagina.insert_text((60, 100 + i * 40), linha, fontsize=16)
    escala = 200 / 72
    imagem = pagina.get_pixmap(matrix=pymupdf.Matrix(escala, escala).prerotate(rotacao))

    escaneado = pymupdf.open()
    nova = escaneado.new_page(width=imagem.width * 72 / 200, height=imagem.height * 72 / 200)
    nova.insert_image(nova.rect, pixmap=imagem)
    arquivo = tmp_path / f"escaneado_{rotacao}.pdf"
    escaneado.save(arquivo)
    return arquivo


def test_ocr_em_pdf_escaneado(tmp_path):
    r = leitor.ler_pdf(_pdf_escaneado(tmp_path), VAZIO)
    assert r.novo_nome() == "ARICANDUVA_NF_913477_PD_4653501.pdf"


def test_ocr_em_pagina_escaneada_de_lado(tmp_path):
    r = leitor.ler_pdf(_pdf_escaneado(tmp_path, rotacao=90), VAZIO)
    assert r.novo_nome() == "ARICANDUVA_NF_913477_PD_4653501.pdf"
