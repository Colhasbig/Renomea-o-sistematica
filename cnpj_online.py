"""
cnpj_online.py - Consulta o CNPJ do fornecedor na base pública da Receita Federal
e devolve a razão social e o nome fantasia EXATOS (sem erro de OCR).

Usa serviços gratuitos, sem cadastro, um como reserva do outro:
  1. BrasilAPI           https://brasilapi.com.br/api/cnpj/v1/<cnpj>
  2. CNPJ.ws (pública)   https://publica.cnpj.ws/cnpj/<cnpj>        (3 consultas/min)
  3. ReceitaWS           https://receitaws.com.br/v1/cnpj/<cnpj>   (3 consultas/min)

Cada CNPJ é consultado uma única vez e fica guardado em cnpj_cache.json,
então os limites por minuto não atrapalham e o programa funciona sem
internet para fornecedores já consultados.
Sem internet, nada quebra: o programa só usa o nome lido no PDF.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

PASTA_DADOS = Path(os.environ.get("APPDATA", Path.home())) / "RenomeadorPedidos"
ARQUIVO_CACHE = PASTA_DADOS / "cnpj_cache.json"
TEMPO_LIMITE = 8  # segundos por tentativa

SERVICOS = [
    ("BrasilAPI", "https://brasilapi.com.br/api/cnpj/v1/{cnpj}"),
    ("CNPJ.ws", "https://publica.cnpj.ws/cnpj/{cnpj}"),
    ("ReceitaWS", "https://receitaws.com.br/v1/cnpj/{cnpj}"),
]

# Se a internet falhar, não insiste a cada PDF: espera um pouco antes de tentar de novo
_sem_internet_ate = 0.0
_cache: dict | None = None


def _carregar_cache() -> dict:
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(ARQUIVO_CACHE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = {}
    return _cache


def _salvar_cache():
    try:
        ARQUIVO_CACHE.parent.mkdir(parents=True, exist_ok=True)
        ARQUIVO_CACHE.write_text(json.dumps(_cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass  # sem permissão para gravar: só não guarda


def interpretar_resposta(dados: dict) -> dict | None:
    """Converte a resposta de qualquer um dos 3 serviços para um formato único."""
    if not isinstance(dados, dict) or dados.get("status") == "ERROR":
        return None
    razao = dados.get("razao_social") or dados.get("nome") or ""
    fantasia = (dados.get("nome_fantasia") or dados.get("fantasia")
                or (dados.get("estabelecimento") or {}).get("nome_fantasia") or "")
    if not razao:
        return None
    return {"razao_social": razao.strip(), "nome_fantasia": (fantasia or "").strip()}


def _baixar(url: str) -> dict:
    pedido = urllib.request.Request(url, headers={
        "User-Agent": "RenomeadorPedidos/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(pedido, timeout=TEMPO_LIMITE) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def do_cache(cnpj: str) -> dict | None:
    """Dados já consultados antes (não usa a internet)."""
    return _carregar_cache().get("".join(ch for ch in cnpj if ch.isdigit()))


def consultar(cnpj: str) -> dict | None:
    """
    Devolve {"razao_social", "nome_fantasia", "fonte"} ou None se não conseguiu
    (sem internet, CNPJ inexistente, serviços fora do ar...).
    """
    global _sem_internet_ate
    cnpj = "".join(c for c in cnpj if c.isdigit())
    if len(cnpj) != 14:
        return None
    cache = _carregar_cache()
    if cnpj in cache:
        return cache[cnpj]
    if time.time() < _sem_internet_ate:
        return None

    falhas_de_rede = 0
    for nome, modelo in SERVICOS:
        try:
            dados = interpretar_resposta(_baixar(modelo.format(cnpj=cnpj)))
        except urllib.error.HTTPError:
            continue  # 404 (não achou), 429 (limite por minuto)...: tenta o próximo
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            falhas_de_rede += 1
            continue
        if dados:
            dados["fonte"] = nome
            cache[cnpj] = dados
            _salvar_cache()
            return dados

    if falhas_de_rede == len(SERVICOS):  # nenhum respondeu: provavelmente sem internet
        _sem_internet_ate = time.time() + 120
    return None


if __name__ == "__main__":
    # Teste pelo terminal:  python cnpj_online.py 03317342000128 00478805000145
    import sys
    import leitor
    # No GitHub Actions, "::notice::" faz a linha aparecer em destaque no resumo do build
    prefixo = "::notice title=CNPJ::" if os.environ.get("GITHUB_ACTIONS") else ""
    for numero in sys.argv[1:]:
        info = consultar(numero)
        if not info:
            print(f"{prefixo}{numero}: não consegui consultar")
            continue
        print(f"{prefixo}{numero}: {info['razao_social']} | fantasia: {info['nome_fantasia'] or '-'} "
              f"| marca: {leitor.marca_pela_receita(info)} (fonte {info['fonte']})")
        time.sleep(1)
