"""
leitor.py - Lê PDFs de pedido/nota fiscal e extrai MARCA, NF e PEDIDO.

Funciona com:
  * PDFs "digitais" (com texto embutido)  -> leitura direta, instantânea
  * PDFs escaneados (CamScanner, etc.)     -> OCR com RapidOCR (offline),
    inclusive páginas escaneadas de lado (giradas 90°/180°)

Onde cada dado é procurado (em ordem de confiança):
  NF     1) chave de acesso da DANFE (44 dígitos, conferida pelo dígito verificador)
         2) "Nº 000.913.477" no cabeçalho da DANFE
         3) "NF 913477" nas observações do pedido
  PEDIDO "PEDIDO DE COMPRA NR: 4653501" (pedido da FIC)
  CANHOTO DANFE emitida pela FIC (sem pedido de compra) -> CANHOTO_NF_<número>
  MARCA  1) o que o usuário já ensinou (marcas.json), pelo CNPJ ou pelo nome
         2) nome fantasia / razão social da Receita Federal, consultando o CNPJ
            na internet (cnpj_online.py) -> nome exato, sem erro de OCR
         3) sem internet: nome principal do fornecedor, tirado do campo
            "Cliente" do pedido e conferido com o emitente da DANFE

Teste pelo terminal:
    python leitor.py "C:/caminho/da/pasta/com/pdfs"
"""

from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf  # PyMuPDF: abre o PDF e transforma páginas em imagem

# --------------------------------------------------------------------------
# Configuração
# --------------------------------------------------------------------------
# Pasta do programa. Quando vira executável (PyInstaller), o marcas.json
# fica ao lado do .exe, para você poder editar sem recompilar.
if getattr(sys, "frozen", False):
    PASTA_APP = Path(sys.executable).parent
else:
    PASTA_APP = Path(__file__).parent
ARQUIVO_MARCAS = PASTA_APP / "marcas.json"
# Se a pasta do programa não permitir gravar, o aprendizado vai para cá:
ARQUIVO_MARCAS_USUARIO = Path(os.environ.get("APPDATA", Path.home())) / "RenomeadorPedidos" / "marcas.json"

DPI_OCR = 200          # resolução da imagem enviada ao OCR
CNPJ_FIC = "26674783"  # raiz do CNPJ da FIC: nunca é o fornecedor

# Palavras genéricas da razão social que NÃO são a marca.
PALAVRAS_GENERICAS = {
    "COMERCIAL", "COMERCIO", "COM", "ELETRICA", "ELETRICAS", "ELETRICO",
    "ELETRICOS", "ELETR", "ELETRO", "MATERIAIS", "MATERIAL", "MAT", "MATS",
    "DISTRIBUIDORA", "DISTRIBUIDOR", "DISTRIBUICAO", "DIST", "INDUSTRIA",
    "IND", "LTDA", "EIRELI", "EPP", "ME", "SA", "CIA", "E", "DE", "DO", "DA",
    "DOS", "DAS", "CONSTRUCAO", "CONSTRUCOES", "HIDRAULICA", "HIDRAULICOS",
    "FERRAGENS", "IMPORTADORA", "EXPORTADORA", "IMP", "EXP", "ATACADO",
    "ATACADISTA", "GRUPO", "LOJA", "LOJAS",
}
# Quando o OCR gruda tudo ("COMERCIALELETRICAARICANDUVA"), tiramos estes do começo
PREFIXOS_GRUDADOS = sorted([p for p in PALAVRAS_GENERICAS if len(p) >= 7], key=len, reverse=True)
# ...e cortamos o nome onde começa um destes ("JOININGCOMERCIO..." -> "JOINING")
CORTES = ["COMERCI", "COMIMP", "COMLTDA", "COMDE", "INDUSTRI", "INDECOM", "INDCOM",
          "IMPORT", "IMPMAT", "EXPORT", "MATERI", "ELETR", "LTDA", "EIRELI",
          "FERRAGEN", "HIDRAUL", "DISTRIB", "ATACAD", "CONSTRU", "MAQUINA"]
# Palavras que só fazem sentido junto com a seguinte ("SAO JOSE", "NOVA ERA")
JUNTAR_COM_PROXIMA = {"SAO", "SANTA", "SANTO", "SAN", "NOVA", "NOVO", "SUPER", "MEGA", "CASA"}


@dataclass
class Resultado:
    arquivo: Path
    marca: str = ""
    nf: str = ""
    pedido: str = ""
    cnpj: str = ""             # CNPJ do fornecedor (chave do aprendizado)
    cnpjs: list = field(default_factory=list)  # todos os CNPJs do fornecedor achados
    razao: str = ""            # razão social como foi lida
    marca_aprendida: bool = False
    fonte_marca: str = ""      # "aprendida", "receita" ou "pdf"
    receita_razao: str = ""    # razão social oficial (consulta do CNPJ)
    receita_fantasia: str = ""  # nome fantasia oficial (consulta do CNPJ)
    receita_confirmada: bool = False  # o nome da Receita aparece escrito no PDF?
    duvida: str = ""           # dúvida sobre a empresa: o usuário deve abrir o PDF original
    tipo: str = "pedido"       # "pedido" (pedido de compra + NF do fornecedor) ou "canhoto"
    cliente: str = ""          # canhoto: para quem a FIC vendeu (destinatário da NF)
    nome_manual: str = ""      # nome digitado pelo usuário (tem prioridade)
    erro: str = ""
    texto: str = field(default="", repr=False)  # texto lido (útil p/ depurar)

    def novo_nome(self) -> str:
        """Monta o nome do arquivo. Partes que não foram encontradas ficam de fora."""
        if self.nome_manual:
            return self.nome_manual
        if self.tipo == "canhoto":  # canhoto de NF emitida pela FIC
            return f"CANHOTO_NF_{self.nf}.pdf" if self.nf else ""
        if not (self.nf or self.pedido):  # sem NF e sem pedido não renomeia
            return ""
        partes = [limpar_para_nome(self.marca)] if self.marca else []
        if self.nf:
            partes.append(f"NF_{self.nf}")
        if self.pedido:
            partes.append(f"PD_{self.pedido}")
        return "_".join(partes) + ".pdf"

    def conferir(self):
        """Atualiza a mensagem de erro conforme o que falta."""
        if self.nome_manual:
            self.erro = ""
            return
        if self.tipo == "canhoto":
            self.erro = "" if self.nf else "Não encontrado: número da NF"
            return
        faltando = [n for n, v in (("marca", self.marca), ("pedido", self.pedido)) if not v]
        self.erro = ("Não encontrado: " + ", ".join(faltando)) if faltando else ""


# --------------------------------------------------------------------------
# Utilidades de texto
# --------------------------------------------------------------------------
def sem_acentos(texto: str) -> str:
    nfkd = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def normalizar(texto: str) -> str:
    """Maiúsculas e sem acento: facilita as buscas com regex."""
    return sem_acentos(texto).upper()


def limpar_para_nome(texto: str) -> str:
    """Só letras, números e _ (seguro para nome de arquivo)."""
    texto = re.sub(r"[^A-Z0-9]+", "_", normalizar(texto))
    return texto.strip("_")


def nome_de_arquivo_livre(texto: str) -> str:
    """Para nomes digitados pelo usuário: tira só o que o Windows não aceita."""
    texto = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", texto).strip().rstrip(".")
    if texto and not texto.lower().endswith(".pdf"):
        texto += ".pdf"
    return texto


def compactar(texto: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", normalizar(texto))


# --------------------------------------------------------------------------
# Leitura do PDF (texto embutido ou OCR)
# --------------------------------------------------------------------------
_motor_ocr = None


def motor_ocr():
    """Carrega o RapidOCR só quando precisar (demora ~1 s na 1ª vez)."""
    global _motor_ocr
    if _motor_ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _motor_ocr = RapidOCR()
    return _motor_ocr


def _agrupar_em_linhas(caixas) -> list[str]:
    """
    O OCR devolve pedacinhos de texto soltos, cada um com sua posição.
    Aqui juntamos os pedaços que estão na mesma altura, formando linhas.
    """
    itens = []
    for caixa, texto, _conf in caixas:
        ys = [p[1] for p in caixa]
        xs = [p[0] for p in caixa]
        itens.append({"y": (min(ys) + max(ys)) / 2, "h": max(ys) - min(ys),
                      "x": min(xs), "t": texto})
    itens.sort(key=lambda i: i["y"])

    linhas: list[list[dict]] = []
    for item in itens:
        if linhas:
            ultima = linhas[-1]
            y_med = sum(i["y"] for i in ultima) / len(ultima)
            if abs(item["y"] - y_med) < max(item["h"], 8) * 0.6:
                ultima.append(item)
                continue
        linhas.append([item])
    return [" ".join(i["t"] for i in sorted(l, key=lambda i: i["x"])) for l in linhas]


def _ocr(pagina, rotacao: int) -> tuple[str, float, bool]:
    """OCR de uma página girada. Devolve (texto, pontuação, parece_de_lado)."""
    escala = DPI_OCR / 72
    matriz = pymupdf.Matrix(escala, escala).prerotate(rotacao)
    imagem = pagina.get_pixmap(matrix=matriz).tobytes("png")
    caixas, _ = motor_ocr()(imagem, use_cls=True)
    caixas = caixas or []
    # Pontuação: quanto texto foi lido com confiança. Página girada => pouco texto bom.
    pontos = sum(len(t) * float(c) for _, t, c in caixas if float(c) > 0.7)
    de_pe = sum(1 for b, _, _ in caixas if _altura(b) > 1.5 * _largura(b))
    deitadas = sum(1 for b, _, _ in caixas if _largura(b) > 1.5 * _altura(b))
    return "\n".join(_agrupar_em_linhas(caixas)), pontos, de_pe > deitadas


def _altura(caixa):
    ys = [p[1] for p in caixa]
    return max(ys) - min(ys)


def _largura(caixa):
    xs = [p[0] for p in caixa]
    return max(xs) - min(xs)


def ocr_pagina(pagina) -> str:
    tentativas = [_ocr(pagina, 0)]
    # Página com pouco texto legível ou com caixas "em pé": provavelmente
    # foi escaneada de lado. Tenta as outras rotações.
    if tentativas[0][2] or tentativas[0][1] < 600:
        for rotacao in (90, 270, 180):
            tentativas.append(_ocr(pagina, rotacao))
            texto, pontos, de_lado = tentativas[-1]
            if not de_lado and pontos >= 1500:
                break
    # Fica com a melhor, preferindo a que deixa o texto "deitado": com o texto
    # em pé, as linhas viram colunas e a ordem das informações se perde.
    melhor_pontos = max(p for _, p, _ in tentativas)
    deitadas = [t for t in tentativas if not t[2] and t[1] >= 0.7 * melhor_pontos]
    return max(deitadas or tentativas, key=lambda t: t[1])[0]


def ler_paginas(caminho: Path) -> list[str]:
    """Devolve o texto de cada página do PDF."""
    paginas = []
    with pymupdf.open(caminho) as doc:
        for pagina in doc:
            texto = pagina.get_text().strip()
            if len(texto) < 40:  # quase sem texto => é imagem escaneada
                texto = ocr_pagina(pagina)
            paginas.append(texto)
    return paginas


# --------------------------------------------------------------------------
# CNPJ e chave de acesso
# --------------------------------------------------------------------------
def cnpj_valido(cnpj: str) -> bool:
    if len(cnpj) != 14 or len(set(cnpj)) == 1:
        return False
    def dv(base, pesos):
        resto = sum(int(d) * p for d, p in zip(base, pesos)) % 11
        return "0" if resto < 2 else str(11 - resto)
    p1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    return dv(cnpj[:12], p1) == cnpj[12] and dv(cnpj[:13], [6] + p1) == cnpj[13]


def chave_valida(chave: str) -> bool:
    """Confere o dígito verificador (módulo 11) da chave de acesso da NF-e."""
    if len(chave) != 44 or chave[20:22] not in ("55", "65"):
        return False
    pesos = [2, 3, 4, 5, 6, 7, 8, 9]
    soma = sum(int(d) * pesos[i % 8] for i, d in enumerate(reversed(chave[:43])))
    dv = 11 - soma % 11
    return str(0 if dv >= 10 else dv) == chave[43]


def achar_chaves(texto: str) -> list[str]:
    """Chaves de acesso válidas no texto (aceita escrita em grupos: 3526 1100 ...)."""
    candidatas = re.findall(r"(?<!\d)\d{44}(?!\d)", texto)
    juntas = re.sub(r"(?<=\d)[ .](?=\d)", "", texto)
    candidatas += re.findall(r"(?<!\d)\d{44}(?!\d)", juntas)
    return [c for c in dict.fromkeys(candidatas) if chave_valida(c)]


def achar_cnpjs(texto: str) -> list[str]:
    """CNPJs válidos no texto, sem o da FIC."""
    achados = []
    for m in re.finditer(r"(?<!\d)(\d{2})\.?(\d{3})\.?(\d{3})\s*/?\s*(\d{4})\s*-?\s*(\d{2})(?!\d)", texto):
        cnpj = "".join(m.groups())
        if cnpj_valido(cnpj) and not cnpj.startswith(CNPJ_FIC):
            achados.append(cnpj)
    return list(dict.fromkeys(achados))


# --------------------------------------------------------------------------
# Extração dos campos
# --------------------------------------------------------------------------
RE_PEDIDO_FIC = re.compile(r"PEDIDO\s*DE\s*COMPRA\s*N\s*[RO0º°]?\s*\.?\s*[:.]?\s*(\d{5,10})")


def eh_danfe(texto: str) -> bool:
    c = texto.replace(" ", "")
    return "DANFE" in c or "NOTAFISCAL" in c or "CHAVEDEACESSO" in c


def achar_pedido(texto: str) -> str:
    m = RE_PEDIDO_FIC.search(texto)
    if m:
        return m.group(1)
    m = re.search(r"\bPEDIDO\s*(?:N\s*[RO0º°]?\.?)?\s*[:.]?\s*(\d{5,10})\b", texto)
    return m.group(1) if m else ""


def eh_da_fic(chave: str) -> bool:
    return chave[6:20].startswith(CNPJ_FIC)


def eh_canhoto(paginas: list[str]) -> bool:
    """
    Canhoto = DANFE emitida PELA FIC (venda para cliente), devolvida assinada.
    Não tem pedido de compra da FIC nem NF de fornecedor.
    """
    if any(RE_PEDIDO_FIC.search(t) for t in paginas):
        return False
    chaves = [c for t in paginas if eh_danfe(t) for c in achar_chaves(t)]
    if any(not eh_da_fic(c) for c in chaves):
        return False  # tem NF de fornecedor: não é canhoto
    if any(eh_da_fic(c) for c in chaves):
        return True
    # Chave ilegível: reconhece pelo texto do canhoto "RECEBEMOS DE FIC ..."
    return any("RECEBEMOSDEFIC" in t.replace(" ", "") and eh_danfe(t) for t in paginas)


def achar_cliente_do_canhoto(paginas: list[str]) -> tuple[str, str]:
    """Nome e CNPJ do destinatário (o cliente) na DANFE do canhoto."""
    for texto in paginas:
        m = re.search(r"DESTINATARIO\s*/?\s*REMETENTE[^\n]*\n[^\n]*RAZAO\s*SOCIAL[^\n]*\n([^\n]+)", texto)
        if m:
            linha = m.group(1)
            cnpjs = achar_cnpjs(linha)
            nome = re.split(r"\d{2}[.,]?\d{3}[.,]?\d{3}|\d{3}[.,]\d{3}[.,]\d{3}", linha)[0]
            return nome.strip(" .-:"), (cnpjs[0] if cnpjs else "")
    return "", ""


def achar_nf(paginas: list[str], da_fic: bool = False) -> str:
    """Número da NF. da_fic=True para canhotos (NF emitida pela própria FIC)."""
    danfes = [t for t in paginas if eh_danfe(t)]
    # 1) Chave de acesso: posições 26 a 34 são o número da NF
    for texto in danfes:
        for chave in achar_chaves(texto):
            if eh_da_fic(chave) == da_fic:  # pedido: NF do fornecedor / canhoto: NF da FIC
                return str(int(chave[25:34]))
    # 2) Cabeçalho da DANFE: "Nº 000.913.477", "N°000096695", "NRO.: 000.028.135"
    padroes = [
        r"NRO\s*\.?\s*(?:NOTA)?\s*[:.]?\s*(\d{3}[.,]\d{3}[.,]\d{3})(?![\d/-])",
        r"\bN\s*[º°O0\"'.]{0,3}\s*[:.]?\s*(\d{3}[.,]\d{3}[.,]\d{3})(?![\d/-])",
        r"\bN\s*[º°\"'.]{1,3}\s*[:.]?\s*(\d{6,9})(?![\d/.-])",
        r"(?<![\d./-])(\d{3}\.\d{3}\.\d{3})(?![\d./-])",
    ]
    for padrao in padroes:
        for texto in danfes:
            m = re.search(padrao, texto)
            if m:
                numero = int(re.sub(r"\D", "", m.group(1)))
                if numero:
                    return str(numero)
    # 3) Observação do pedido: "OBS: NF 913477"
    for texto in paginas:
        m = re.search(r"\bNF\s*[:.\-]?\s*(\d{4,9})\b", texto)
        if m:
            return str(int(m.group(1)))
    return ""


def _linha_do_cliente(texto_pedido: str) -> tuple[str, bool]:
    """
    Pega a razão social do campo "Cliente" do pedido da FIC.
    Devolve (nome, tem_rotulo). Sem o rótulo "Cliente :", o OCR pode ter
    comido a 1ª letra do nome (ex.: "LETROLESTE").
    """
    linhas = texto_pedido.splitlines()
    candidatas = [l for l in linhas if re.search(r"CLIENTE\s*[|:;.]", l)]
    candidatas += [l for l in linhas if re.search(r"DATA\s*EMISS", l)]
    for linha in candidatas:
        parte = re.split(r"DATA\s*EMISS", linha)[0]
        m = re.match(r"^\s*([A-Z ]{0,10}?)\s*[|:;]+\s*(.+)$", parte)
        if m:
            nome, tem_rotulo = m.group(2), True
        else:
            nome, tem_rotulo = parte, False
        nome = nome.strip(" .:-|")
        if re.search(r"[A-Z]{3,}", nome):  # precisa ter letras (não só números)
            return nome, tem_rotulo
    return "", False


def nome_principal(razao: str) -> str:
    """
    Fica só com o nome principal do fornecedor:
      "COMERCIAL ELETRICA ARICANDUVA LTDA"      -> "ARICANDUVA"
      "DOMINIUM MAT.HIDRE FERRAGENS LTDA-EPP"   -> "DOMINIUM"
      "JOININGCOMERCIOELETRO-ELETRICOSLTDA"     -> "JOINING"
      "BUSCARIOLIINDUSTRIAECOMERCIODEMOTORES"   -> "BUSCARIOLI"
    """
    palavras = re.sub(r"[^A-Z0-9]+", " ", normalizar(razao)).split()
    # 1) Tira palavras genéricas do começo (soltas ou grudadas)
    while palavras:
        p = palavras[0]
        if p in PALAVRAS_GENERICAS or p.isdigit():
            palavras.pop(0)
            continue
        prefixo = next((g for g in PREFIXOS_GRUDADOS
                        if p.startswith(g) and len(p) - len(g) >= 3), None)
        if not prefixo:
            break
        palavras[0] = p[len(prefixo):]
    if not palavras:
        return ""

    def cortar(palavra: str) -> str:
        posicoes = [i for t in CORTES if (i := palavra.find(t, 3)) >= 3]
        return palavra[:min(posicoes)] if posicoes else palavra

    principal = cortar(palavras[0])
    if principal in JUNTAR_COM_PROXIMA and len(palavras) > 1:
        principal += "_" + cortar(palavras[1])
    return principal


def _consertar_inicio(nome: str, outras: list[str]) -> str:
    """Se o OCR comeu a 1ª letra ("LETROLESTE"), recupera pela DANFE ("ELETROLESTE")."""
    contagem = Counter()
    for texto in outras:
        for m in re.finditer(rf"(?<![A-Z])([A-Z]{{0,2}}){re.escape(nome)}", texto):
            contagem[m.group(1)] += 1
    if contagem:
        prefixo, vezes = contagem.most_common(1)[0]
        if prefixo and vezes > contagem.get("", 0):
            return prefixo + nome
    return nome


def _encurtar_pela_danfe(nome: str, outras: list[str]) -> str:
    """
    "CABOMAQFOREST" (pedido, tudo grudado) + "CABOMAQ-FORESTIERI" (DANFE)
    => o nome principal é "CABOMAQ".
    """
    for k in range(4, len(nome) - 2):
        padrao = re.escape(nome[:k]) + r"[\s\-./,]+" + re.escape(nome[k:k + 3])
        if any(re.search(padrao, t) for t in outras):
            return nome[:k]
    return nome


def achar_razao_social(paginas: list[str]) -> str:
    """Compatibilidade: devolve a razão social lida no pedido (ou na DANFE)."""
    for texto in paginas:
        if RE_PEDIDO_FIC.search(texto):
            nome, _ = _linha_do_cliente(texto)
            if nome:
                return nome
    for texto in paginas:
        m = re.search(r"IDENTIFICACAO\s*DO\s*EMITENTE[^\n]*\n([^\n]+)", texto)
        if m:
            return re.split(r"DANFE|DOCUMENTO", m.group(1))[0].strip()
    return ""


def achar_marca(paginas: list[str], marcas: dict | None = None, cnpjs: list[str] | None = None
                ) -> tuple[str, bool]:
    """Devolve (marca, veio_do_aprendizado)."""
    marcas = normalizar_marcas(marcas or {})
    razao = achar_razao_social(paginas)

    # 1) Aprendido pelo CNPJ (o jeito mais seguro: o OCR não muda o CNPJ)
    for cnpj in cnpjs or []:
        if cnpj in marcas["por_cnpj"]:
            return marcas["por_cnpj"][cnpj], True
    # 2) Aprendido pelo nome
    compacto = compactar(razao)
    for trecho, marca in marcas["por_nome"].items():
        if trecho and trecho in compacto:
            return marca, True
    # 3) Automático: nome principal do campo "Cliente" do pedido
    pag_pedido = next((i for i, t in enumerate(paginas) if RE_PEDIDO_FIC.search(t)), None)
    if pag_pedido is not None:
        nome, tem_rotulo = _linha_do_cliente(paginas[pag_pedido])
        outras = [t for i, t in enumerate(paginas) if i != pag_pedido]
        principal = nome_principal(nome)
        if principal:
            if not tem_rotulo:
                principal = _consertar_inicio(principal, outras)
            return _encurtar_pela_danfe(principal, outras), False
    # 4) Sem pedido da FIC: tenta o emitente da DANFE / canhoto "RECEBEMOS DE ..."
    for texto in paginas:
        m = (re.search(r"IDENTIFICACAO\s*DO\s*EMITENTE[^\n]*\n([^\n]+)", texto)
             or re.search(r"RECEBEMOS\s*DE\s*([A-Z0-9 .&-]+)", texto))
        if m:
            principal = nome_principal(re.split(r"DANFE|DOCUMENTO|OS\s*PRODUTOS", m.group(1))[0])
            if principal:
                return principal, False
    return "", False


# Nomes fantasia que não servem como marca (são de filial/sede, não da empresa)
FANTASIAS_INUTEIS = {"MATRIZ", "FILIAL", "SEDE", "DIRECAO GERAL", "LOJA", "ESCRITORIO",
                     "DEPOSITO", "CENTRO DE DISTRIBUICAO", "CD", "NAO INFORMADO"}


def marca_pela_receita(info: dict, preferencia: str = "fantasia") -> str:
    """
    Escolhe a marca a partir dos dados oficiais do CNPJ.
    preferencia="fantasia": usa o nome fantasia (ex.: "JNG"), e a razão social
    se não houver um nome fantasia útil. preferencia="razao": usa sempre a razão social.
    """
    fantasia = normalizar(info.get("nome_fantasia") or "").strip()
    razao = normalizar(info.get("razao_social") or "")
    if preferencia == "fantasia" and fantasia and fantasia not in FANTASIAS_INUTEIS \
            and len(re.sub(r"[^A-Z]", "", fantasia)) >= 2:
        principal = nome_principal(fantasia)
        if principal:
            return principal
    return nome_principal(razao)


def aparece_no_texto(nome: str, texto: str, max_erros: int) -> bool:
    """
    O nome aparece no texto, aceitando até `max_erros` letras erradas, faltando
    ou sobrando (erros comuns de OCR, ex.: "ARICANDUUA")? Busca aproximada
    (distância de edição em qualquer trecho do texto).
    """
    if not nome:
        return False
    if nome in texto or max_erros == 0:
        return nome in texto
    anterior = [0] * (len(texto) + 1)  # pode começar em qualquer ponto do texto
    for i, letra in enumerate(nome, 1):
        atual = [i] + [0] * len(texto)
        for j, c in enumerate(texto, 1):
            atual[j] = min(anterior[j - 1] + (letra != c), anterior[j] + 1, atual[j - 1] + 1)
        anterior = atual
    return min(anterior) <= max_erros


def receita_confere(info: dict, paginas: list[str]) -> bool:
    """
    Trava de segurança: o CNPJ pode ter sido pego errado (ou a consulta pode
    devolver outra empresa). Só confiamos no nome da Receita se ele também
    estiver escrito no PDF.
    """
    texto = compactar(" ".join(paginas))
    candidatos = {nome_principal(info.get("razao_social") or "")}
    fantasia = normalizar(info.get("nome_fantasia") or "").strip()
    if fantasia and fantasia not in FANTASIAS_INUTEIS:
        candidatos.add(nome_principal(fantasia))
    for nome in candidatos:
        nome = compactar(nome)
        if len(nome) >= 3 and aparece_no_texto(nome, texto, len(nome) // 5):
            return True
    return False


def formatar_cnpj(c: str) -> str:
    return f"{c[:2]}.{c[2:5]}.{c[5:8]}/{c[8:12]}-{c[12:]}" if len(c) == 14 else c


def ler_pdf(caminho: str | Path, marcas: dict | None = None,
            consultar_online: bool = False, preferencia: str = "fantasia") -> Resultado:
    caminho = Path(caminho)
    r = Resultado(arquivo=caminho)
    try:
        paginas = [normalizar(p) for p in ler_paginas(caminho)]
    except Exception as e:  # PDF corrompido, protegido por senha, etc.
        r.erro = f"Não foi possível abrir: {e}"
        return r
    return extrair(paginas, caminho, marcas, consultar_online, preferencia)


def extrair(paginas: list[str], caminho: Path, marcas: dict | None = None,
            consultar_online: bool = False, preferencia: str = "fantasia") -> Resultado:
    """Extrai os dados do texto já lido (separado para facilitar os testes)."""
    r = Resultado(arquivo=Path(caminho))
    r.texto = "\n\n----- página -----\n\n".join(paginas)
    marcas = carregar_marcas() if marcas is None else marcas

    if eh_canhoto(paginas):
        return extrair_canhoto(r, paginas, consultar_online)

    r.pedido = next((m.group(1) for t in paginas if (m := RE_PEDIDO_FIC.search(t))), "") \
        or next((p for p in map(achar_pedido, paginas) if p), "")
    r.nf = achar_nf(paginas)

    # CNPJ do fornecedor: da chave de acesso ou do pedido
    cnpjs = []
    for t in paginas:
        if eh_danfe(t):
            cnpjs += [c[6:20] for c in achar_chaves(t) if not c[6:20].startswith(CNPJ_FIC)]
    for t in paginas:
        if RE_PEDIDO_FIC.search(t):
            cnpjs += achar_cnpjs(t)
    cnpjs = list(dict.fromkeys(cnpjs))
    r.cnpjs = cnpjs
    r.cnpj = cnpjs[0] if cnpjs else ""
    r.razao = achar_razao_social(paginas)
    r.marca, r.marca_aprendida = achar_marca(paginas, marcas, cnpjs)
    r.fonte_marca = "aprendida" if r.marca_aprendida else "pdf"

    # Consulta o CNPJ na Receita: nome oficial, sem erro de OCR
    if consultar_online and cnpjs:
        import cnpj_online
        for cnpj in cnpjs:
            info = cnpj_online.consultar(cnpj)
            if info:
                r.cnpj = cnpj
                r.receita_razao = info.get("razao_social", "")
                r.receita_fantasia = info.get("nome_fantasia", "")
                r.receita_confirmada = receita_confere(info, paginas)
                oficial = marca_pela_receita(info, preferencia)
                if r.receita_confirmada:
                    if not r.marca_aprendida and oficial:
                        r.marca, r.fonte_marca = oficial, "receita"
                elif not r.marca_aprendida:
                    # Não bate com o PDF: mantém o nome lido e marca a dúvida
                    r.duvida = (f"O CNPJ {formatar_cnpj(cnpj)} é de \"{r.receita_razao}\", "
                                "mas esse nome não aparece no PDF")
                    if not r.marca and oficial:
                        r.marca, r.fonte_marca = oficial, "receita"
                break
    if not r.duvida:
        r.duvida = duvida_sobre_empresa(r, paginas)
    r.conferir()
    return r


def duvida_sobre_empresa(r: Resultado, paginas: list[str]) -> str:
    """
    O programa tem certeza da empresa? Tem quando: o usuário já ensinou (aprendida),
    ou a Receita confirmou, ou o nome lido no pedido também aparece na nota fiscal
    (duas fontes independentes). Senão, explica a dúvida.
    """
    if not r.marca:
        return "Não identifiquei a empresa"
    if r.fonte_marca == "aprendida" or (r.fonte_marca == "receita" and r.receita_confirmada):
        return ""
    nome = compactar(r.marca)
    pag_pedido = next((i for i, t in enumerate(paginas) if RE_PEDIDO_FIC.search(t)), None)
    outras = [t for i, t in enumerate(paginas) if i != pag_pedido]
    if pag_pedido is not None and outras:
        if len(nome) >= 3 and aparece_no_texto(nome, compactar(" ".join(outras)), len(nome) // 5):
            return ""
        return "O nome da empresa só foi lido no pedido; a nota fiscal não confirma"
    return "O nome da empresa foi lido de um lugar só, sem confirmação"


def extrair_canhoto(r: Resultado, paginas: list[str], consultar_online: bool) -> Resultado:
    """Canhoto de NF emitida pela FIC: o nome é CANHOTO_NF_<número>."""
    r.tipo = "canhoto"
    r.nf = achar_nf(paginas, da_fic=True)
    r.cliente, cnpj_cliente = achar_cliente_do_canhoto(paginas)
    if consultar_online and cnpj_cliente:  # nome oficial do cliente, só para conferência
        import cnpj_online
        info = cnpj_online.consultar(cnpj_cliente)
        if info and info.get("razao_social"):
            r.cliente = info["razao_social"]
    r.conferir()
    return r


# --------------------------------------------------------------------------
# Aprendizado (marcas.json)
# --------------------------------------------------------------------------
def normalizar_marcas(dados: dict) -> dict:
    """Aceita o formato antigo ({"ARICANDUVA": "ARICANDUVA"}) e o novo."""
    if "por_cnpj" in dados or "por_nome" in dados:
        por_cnpj = dados.get("por_cnpj", {})
        por_nome = dados.get("por_nome", {})
    else:
        por_cnpj, por_nome = {}, {k: v for k, v in dados.items() if not k.startswith("_")}
    return {
        "por_cnpj": {re.sub(r"\D", "", k): v for k, v in por_cnpj.items() if not k.startswith("_")},
        "por_nome": {compactar(k): v for k, v in por_nome.items() if not k.startswith("_")},
    }


def _ler_json(caminho: Path) -> dict:
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def carregar_marcas() -> dict:
    """Junta o marcas.json do programa com o aprendizado do usuário."""
    base = normalizar_marcas(_ler_json(ARQUIVO_MARCAS))
    usuario = normalizar_marcas(_ler_json(ARQUIVO_MARCAS_USUARIO))
    base["por_cnpj"].update(usuario["por_cnpj"])
    base["por_nome"].update(usuario["por_nome"])
    return base


def aprender(resultado: Resultado, marca: str, marcas: dict) -> str:
    """
    Guarda a marca corrigida pelo usuário. Da próxima vez que aparecer um PDF
    do mesmo fornecedor (mesmo CNPJ ou mesma razão social), ela é usada.
    Devolve onde foi salvo.
    """
    marca = limpar_para_nome(marca)
    if not marca:
        return ""
    for cnpj in resultado.cnpjs or ([resultado.cnpj] if resultado.cnpj else []):
        marcas["por_cnpj"][cnpj] = marca
    for razao in (resultado.receita_razao, resultado.razao):
        if razao and len(compactar(razao)) >= 4:
            marcas["por_nome"][compactar(razao)] = marca

    return salvar_marcas(marcas)


def salvar_marcas(marcas: dict) -> str:
    """Grava o marcas.json. Devolve o caminho onde salvou ("" se falhou)."""
    dados = {
        "_como_usar": "Marcas aprendidas. por_cnpj: CNPJ do fornecedor -> marca. "
                      "por_nome: trecho da razão social (maiúsculas, sem espaços) -> marca. "
                      "Pode editar à mão ou corrigir a marca dentro do programa.",
        "por_cnpj": dict(sorted(marcas["por_cnpj"].items(), key=lambda x: x[1])),
        "por_nome": dict(sorted(marcas["por_nome"].items(), key=lambda x: x[1])),
    }
    texto = json.dumps(dados, ensure_ascii=False, indent=2)
    for destino in (ARQUIVO_MARCAS, ARQUIVO_MARCAS_USUARIO):
        try:
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(texto, encoding="utf-8")
            return str(destino)
        except OSError:
            continue
    return ""


def aplicar_aprendizado(resultado: Resultado, marcas: dict) -> bool:
    """Reaplica o que foi aprendido num resultado já lido. True se mudou a marca."""
    cnpjs = resultado.cnpjs or ([resultado.cnpj] if resultado.cnpj else [])
    marca = next((marcas["por_cnpj"][c] for c in cnpjs if c in marcas["por_cnpj"]), None)
    for razao in (resultado.receita_razao, resultado.razao):
        if marca or not razao:
            continue
        compacto = compactar(razao)
        marca = next((m for t, m in marcas["por_nome"].items() if t and t in compacto), None)
    if resultado.tipo == "canhoto" or not marca:
        return False
    mudou = marca != resultado.marca or bool(resultado.duvida)
    resultado.marca, resultado.marca_aprendida = marca, True
    resultado.fonte_marca = "aprendida"
    resultado.duvida = ""  # o usuário já ensinou: não há mais dúvida
    resultado.conferir()
    return mudou


def interpretar_nome(nome: str) -> dict:
    """
    Lê um nome digitado pelo usuário. Se seguir o padrão
    MARCA_NF_123_PD_456 (ou MARCA_PD_456), separa as partes.
    """
    base = re.sub(r"\.pdf$", "", nome.strip(), flags=re.I)
    m = re.fullmatch(r"(.+?)_NF_(\d+)(?:_-)?_PD_(\d+)", base, flags=re.I) \
        or re.fullmatch(r"(.+?)(?:_NF_)?()_PD_(\d+)", base, flags=re.I)
    if not m:
        m2 = re.fullmatch(r"(.+?)_NF_(\d+)", base, flags=re.I)
        if m2:
            return {"marca": limpar_para_nome(m2.group(1)), "nf": m2.group(2), "pedido": ""}
        return {}
    return {"marca": limpar_para_nome(m.group(1)), "nf": m.group(2), "pedido": m.group(3)}


# --------------------------------------------------------------------------
# Modo terminal (para testes)
# --------------------------------------------------------------------------
if __name__ == "__main__":
    alvo = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    arquivos = sorted(alvo.glob("*.pdf")) if alvo.is_dir() else [alvo]
    marcas = carregar_marcas()
    for arq in arquivos:
        res = ler_pdf(arq, marcas)
        print(f"{arq.name}\n   -> {res.novo_nome() or '(não renomear)'}  {res.erro}")
