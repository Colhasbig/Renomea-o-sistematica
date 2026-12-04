"""
leitor.py - Lê PDFs de pedido/nota fiscal e extrai MARCA, NF e PEDIDO.

Funciona com:
  * PDFs "digitais" (com texto embutido)  -> leitura direta, instantânea
  * PDFs escaneados (CamScanner, etc.)     -> OCR com RapidOCR (offline)

Também pode ser usado sozinho pelo terminal, para testar:
    python leitor.py "C:/caminho/da/pasta/com/pdfs"
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf  # PyMuPDF: abre o PDF e transforma páginas em imagem

# Pasta do programa. Quando vira executável (PyInstaller), o marcas.json
# fica ao lado do .exe, para você poder editar sem recompilar.
if getattr(sys, "frozen", False):
    PASTA_APP = Path(sys.executable).parent
else:
    PASTA_APP = Path(__file__).parent
ARQUIVO_MARCAS = PASTA_APP / "marcas.json"

# DPI usado para transformar a página em imagem antes do OCR.
# 200 é um bom equilíbrio entre velocidade e precisão.
DPI_OCR = 200

# Palavras genéricas que aparecem na razão social mas NÃO são a marca.
# Ex.: "COMERCIAL ELETRICA ARICANDUVA LTDA" -> "ARICANDUVA"
PALAVRAS_GENERICAS = [
    "COMERCIAL", "COMERCIO", "COM", "ELETRICA", "ELETRICAS", "ELETRICO",
    "ELETRICOS", "ELETRO", "MATERIAIS", "MATERIAL", "MAT", "DISTRIBUIDORA",
    "DISTRIBUIDOR", "DISTRIBUICAO", "DIST", "INDUSTRIA", "IND", "LTDA",
    "EIRELI", "EPP", "ME", "SA", "S/A", "CIA", "E", "DE", "DO", "DA", "DOS",
    "DAS", "CONSTRUCAO", "CONSTRUCOES", "HIDRAULICA", "HIDRAULICOS",
    "FERRAGENS", "IMPORTADORA", "EXPORTADORA", "IMP", "EXP", "ATACADO",
    "ATACADISTA", "GRUPO", "LOJA", "LOJAS",
]
# As mais longas primeiro, para "ELETRICOS" ser removida antes de "ELETRICO"
PALAVRAS_GENERICAS.sort(key=len, reverse=True)


@dataclass
class Resultado:
    arquivo: Path
    marca: str = ""
    nf: str = ""
    pedido: str = ""
    erro: str = ""
    texto: str = field(default="", repr=False)  # texto lido (útil p/ depurar)

    def novo_nome(self) -> str:
        """Monta o nome do arquivo. Partes que não foram encontradas ficam de fora."""
        partes = []
        if self.marca:
            partes.append(limpar_para_nome(self.marca))
        if self.nf:
            partes.append(f"NF_{self.nf}")
        if self.pedido:
            partes.append(f"PD_{self.pedido}")
        # Sem NF e sem pedido não dá para renomear com segurança
        if not (self.nf or self.pedido):
            return ""
        return "_".join(partes) + ".pdf"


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
    """Remove caracteres que o Windows não aceita em nome de arquivo."""
    texto = normalizar(texto)
    texto = re.sub(r"[^A-Z0-9]+", "_", texto)
    return texto.strip("_")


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
    Aqui juntamos os pedaços que estão na mesma altura, formando linhas
    (ex.: "Cliente" + ":COMERCIAL ELETRICA ARICANDUVA").
    """
    itens = []
    for caixa, texto, _conf in caixas:
        ys = [p[1] for p in caixa]
        xs = [p[0] for p in caixa]
        itens.append({
            "y": (min(ys) + max(ys)) / 2,
            "h": max(ys) - min(ys),
            "x": min(xs),
            "t": texto,
        })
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


def ler_paginas(caminho: Path) -> list[str]:
    """Devolve o texto de cada página do PDF."""
    paginas = []
    with pymupdf.open(caminho) as doc:
        for pagina in doc:
            texto = pagina.get_text().strip()
            if len(texto) < 40:  # quase sem texto => é imagem escaneada
                imagem = pagina.get_pixmap(dpi=DPI_OCR).tobytes("png")
                caixas, _ = motor_ocr()(imagem, use_cls=False)
                texto = "\n".join(_agrupar_em_linhas(caixas or []))
            paginas.append(texto)
    return paginas


# --------------------------------------------------------------------------
# Extração dos campos
# --------------------------------------------------------------------------
def achar_pedido(texto: str) -> str:
    # "PEDIDO DE COMPRA NR: 4653501"  (o OCR às vezes junta tudo: PEDIDODECOMPRANR:4653501)
    m = re.search(r"PEDIDO\s*DE\s*COMPRA\s*N\s*[RO0º°]?\.?\s*[:.]?\s*(\d{5,10})", texto)
    if m:
        return m.group(1)
    # Alternativa genérica: "PEDIDO Nº 12345" / "PEDIDO: 12345"
    m = re.search(r"\bPEDIDO\s*(?:N\s*[RO0º°]?\.?)?\s*[:.]?\s*(\d{5,10})\b", texto)
    return m.group(1) if m else ""


def achar_nf(paginas: list[str]) -> str:
    # 1) Na DANFE o número vem como "Nº 000.913.477"
    for texto in paginas:
        compacto = texto.replace(" ", "")  # o OCR às vezes gruda as palavras
        if "DANFE" not in compacto and "NOTAFISCAL" not in compacto:
            continue
        m = re.search(r"N\s*[º°O0]?\s*[:.]?\s*(\d{3}\.\d{3}\.\d{3})(?![\d./-])", texto)
        if not m:  # o OCR às vezes perde o "Nº", mas o número continua lá
            m = re.search(r"(?<![\d./-])(\d{3}\.\d{3}\.\d{3})(?![\d./-])", texto)
        if m:
            return str(int(m.group(1).replace(".", "")))  # tira os zeros à esquerda
    # 2) No pedido às vezes vem anotado: "OBS: NF 913477"
    for texto in paginas:
        m = re.search(r"\bNF\s*[:.]?\s*(\d{4,9})\b", texto)
        if m:
            return str(int(m.group(1)))
    return ""


def carregar_marcas() -> dict[str, str]:
    """Lê o marcas.json: { "trecho da razão social": "MARCA NO NOME DO ARQUIVO" }."""
    try:
        dados = json.loads(ARQUIVO_MARCAS.read_text(encoding="utf-8"))
        return {normalizar(k).replace(" ", ""): v for k, v in dados.items()
                if not k.startswith("_")}
    except (OSError, ValueError):
        return {}


def _tirar_palavras_genericas(nome: str) -> str:
    """
    Tira as palavras genéricas da razão social.
    "DISTRIBUIDORA DE MATERIAIS ELETRICOS SAO JOSE LTDA" -> "SAO JOSE"
    Também trata o OCR que junta tudo: "COMERCIALELETRICAARICANDUVA" -> "ARICANDUVA"
    """
    genericas = set(PALAVRAS_GENERICAS)
    # Para palavras grudadas, só cortamos prefixos longos (evita estragar
    # marcas como "COMPEL", que começa com "COM").
    prefixos_grudados = [p for p in PALAVRAS_GENERICAS if len(p) >= 7]
    sufixos_grudados = ["EIRELI", "LTDA"]

    resultado = []
    for palavra in re.sub(r"[^A-Z0-9 ]", " ", nome).split():
        mudou = True
        while mudou:
            mudou = False
            for p in prefixos_grudados:
                if palavra.startswith(p) and len(palavra) - len(p) >= 3:
                    palavra, mudou = palavra[len(p):], True
            for s in sufixos_grudados:
                if palavra.endswith(s) and len(palavra) - len(s) >= 3:
                    palavra, mudou = palavra[: -len(s)], True
        if palavra not in genericas:
            resultado.append(palavra)
    return " ".join(resultado) or nome


def achar_razao_social(paginas: list[str]) -> str:
    """Procura o nome do fornecedor no pedido ("Cliente :") ou na DANFE (emitente)."""
    for texto in paginas:
        m = re.search(r"CLIENTE\s*[|:;.]+\s*([A-Z0-9 &./-]{3,})", texto)
        if m:
            nome = re.split(r"\s{2,}|DATA\s*EMISS", m.group(1))[0]
            return nome.strip()
    for texto in paginas:
        m = re.search(r"IDENTIFICACAO\s*DO\s*EMITENTE[^\n]*\n([^\n]+)", texto)
        if m:
            return re.split(r"DANFE|DOCUMENTO", m.group(1))[0].strip()
    return ""


def achar_marca(paginas: list[str], marcas: dict[str, str]) -> str:
    razao = achar_razao_social(paginas)
    if not razao:
        return ""
    compacto = razao.replace(" ", "")
    # 1) A lista do marcas.json tem prioridade
    for trecho, marca in marcas.items():
        if trecho and trecho in compacto:
            return marca
    # 2) Senão, usa a razão social sem as palavras genéricas
    return limpar_para_nome(_tirar_palavras_genericas(razao))


def ler_pdf(caminho: str | Path, marcas: dict[str, str] | None = None) -> Resultado:
    caminho = Path(caminho)
    r = Resultado(arquivo=caminho)
    try:
        paginas = [normalizar(p) for p in ler_paginas(caminho)]
    except Exception as e:  # PDF corrompido, protegido por senha, etc.
        r.erro = f"Não foi possível abrir: {e}"
        return r

    r.texto = "\n\n----- página -----\n\n".join(paginas)
    marcas = carregar_marcas() if marcas is None else marcas
    r.pedido = next((p for p in map(achar_pedido, paginas) if p), "")
    r.nf = achar_nf(paginas)
    r.marca = achar_marca(paginas, marcas)

    faltando = [n for n, v in (("marca", r.marca), ("pedido", r.pedido)) if not v]
    if faltando:
        r.erro = "Não encontrado: " + ", ".join(faltando)
    return r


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
