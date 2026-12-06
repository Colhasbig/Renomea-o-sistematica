"""
acesso.py - Login, presença ("quem está conectado") e administração de usuários.

Conversa com o projeto Supabase "renomeador-pedidos":
  * Login e senhas: Supabase Auth (as senhas ficam criptografadas lá, nunca aqui)
  * Presença: a cada minuto o programa chama registrar_presenca(); se o
    administrador retirou o acesso, a resposta diz isso e o programa trava
  * Administração: função "admin-usuarios" no servidor, que confere se quem
    pediu é administrador. A chave poderosa do Supabase fica só no servidor.

A chave abaixo é a chave PÚBLICA (publishable) do projeto: pode ficar no
programa, porque só dá acesso ao que as regras de segurança do banco permitem.
"""

from __future__ import annotations

import json
import platform
import socket
import time
import urllib.error
import urllib.request
import unicodedata

SUPABASE_URL = "https://pctxkdtsrsnzcozasgtj.supabase.co"
CHAVE_PUBLICA = "sb_publishable_ChtlsGWK2E0S6wCGd_c0XA_kTLi_wnL"
DOMINIO = "usuarios.renomeador.invalid"  # e-mail interno (igual ao da função do servidor)
TEMPO_LIMITE = 15
INTERVALO_PRESENCA = 60  # segundos entre um "estou conectado" e outro


class ErroAcesso(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""


class SemConexao(ErroAcesso):
    pass


def limpar_usuario(texto: str) -> str:
    """"João Silva" -> "joao.silva" (mesma regra do servidor)."""
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return ".".join(texto.strip().lower().split())


def nome_do_computador() -> str:
    try:
        return (platform.node() or socket.gethostname() or "")[:80]
    except OSError:
        return ""


def _requisicao(metodo: str, caminho: str, corpo: dict | None = None,
                token: str | None = None) -> tuple[int, object]:
    """Faz a chamada HTTP. Devolve (status, resposta em JSON)."""
    cabecalhos = {"apikey": CHAVE_PUBLICA, "Content-Type": "application/json",
                  "Accept": "application/json"}
    if token:
        cabecalhos["Authorization"] = f"Bearer {token}"
    dados = json.dumps(corpo).encode("utf-8") if corpo is not None else None
    pedido = urllib.request.Request(SUPABASE_URL + caminho, data=dados, method=metodo,
                                    headers=cabecalhos)
    try:
        with urllib.request.urlopen(pedido, timeout=TEMPO_LIMITE) as r:
            texto = r.read().decode("utf-8")
            return r.status, (json.loads(texto) if texto else None)
    except urllib.error.HTTPError as e:
        texto = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(texto) if texto else None
        except ValueError:
            return e.code, {"mensagem": texto}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise SemConexao("Sem conexão com o servidor. Confira a internet e tente de novo.") from e


def _mensagem_de_erro(resposta: object, padrao: str) -> str:
    if isinstance(resposta, dict):
        for chave in ("erro", "error_description", "msg", "message", "mensagem"):
            if resposta.get(chave):
                return str(resposta[chave])
    return padrao


def sistema_configurado() -> bool:
    """Já existe administrador? (antes disso o programa mostra o "primeiro acesso")"""
    status, resposta = _requisicao("POST", "/rest/v1/rpc/sistema_configurado", {})
    if status != 200:
        raise ErroAcesso(_mensagem_de_erro(resposta, "Não foi possível falar com o servidor."))
    return bool(resposta)


def criar_primeiro_admin(nome: str, usuario: str, senha: str) -> None:
    status, resposta = _requisicao("POST", "/functions/v1/admin-usuarios", {
        "acao": "primeiro_admin", "nome": nome, "usuario": limpar_usuario(usuario), "senha": senha})
    if status != 200 or not (isinstance(resposta, dict) and resposta.get("ok")):
        raise ErroAcesso(_mensagem_de_erro(resposta, "Não foi possível criar o administrador."))


class Sessao:
    """Uma pessoa logada no programa."""

    def __init__(self):
        self.token = ""
        self.token_renovacao = ""
        self.expira_em = 0.0
        self.usuario = ""
        self.nome = ""
        self.papel = ""
        self.computador = nome_do_computador()

    @property
    def eh_admin(self) -> bool:
        return self.papel == "admin"

    # ------------------------------------------------------------- login
    def entrar(self, usuario: str, senha: str) -> None:
        usuario = limpar_usuario(usuario)
        if not usuario or not senha:
            raise ErroAcesso("Informe usuário e senha.")
        status, resposta = _requisicao("POST", "/auth/v1/token?grant_type=password",
                                       {"email": f"{usuario}@{DOMINIO}", "password": senha})
        if status != 200:
            codigo = resposta.get("error_code", "") if isinstance(resposta, dict) else ""
            if codigo == "user_banned":
                raise ErroAcesso("Seu acesso foi retirado. Fale com o administrador.")
            if status in (400, 401):
                raise ErroAcesso("Usuário ou senha incorretos.")
            raise ErroAcesso(_mensagem_de_erro(resposta, "Não foi possível entrar."))
        self._guardar_tokens(resposta)
        situacao = self.presenca(entrando=True)
        if not situacao.get("ok"):
            self.token = ""
            raise ErroAcesso(self.explicar(situacao.get("motivo", "")))

    def _guardar_tokens(self, resposta: dict) -> None:
        self.token = resposta["access_token"]
        self.token_renovacao = resposta.get("refresh_token", "")
        self.expira_em = time.time() + int(resposta.get("expires_in", 3600))

    def _renovar_se_preciso(self) -> None:
        if self.token and time.time() < self.expira_em - 120:
            return
        status, resposta = _requisicao("POST", "/auth/v1/token?grant_type=refresh_token",
                                       {"refresh_token": self.token_renovacao})
        if status != 200:
            codigo = resposta.get("error_code", "") if isinstance(resposta, dict) else ""
            if codigo == "user_banned":
                raise ErroAcesso(self.explicar("acesso_retirado"))
            raise ErroAcesso("Sua sessão expirou. Entre de novo.")
        self._guardar_tokens(resposta)

    @staticmethod
    def explicar(motivo: str) -> str:
        return {
            "acesso_retirado": "Seu acesso foi retirado pelo administrador.",
            "sem_perfil": "Este usuário não tem acesso ao Renomeador. Fale com o administrador.",
        }.get(motivo, "Seu acesso não está liberado. Fale com o administrador.")

    # --------------------------------------------------------- presença
    def _rpc(self, funcao: str, parametros: dict | None = None):
        self._renovar_se_preciso()
        status, resposta = _requisicao("POST", f"/rest/v1/rpc/{funcao}", parametros or {}, self.token)
        if status == 401:
            raise ErroAcesso("Sua sessão expirou. Entre de novo.")
        if status not in (200, 204):
            raise ErroAcesso(_mensagem_de_erro(resposta, "O servidor recusou o pedido."))
        return resposta

    def presenca(self, entrando: bool = False) -> dict:
        """Avisa que o programa está aberto. Devolve {"ok": bool, "motivo"/"nome"/"papel"...}."""
        situacao = self._rpc("registrar_presenca", {"p_computador": self.computador,
                                                    "p_entrando": entrando}) or {}
        if situacao.get("ok"):
            self.usuario = situacao.get("usuario", self.usuario)
            self.nome = situacao.get("nome", self.nome)
            self.papel = situacao.get("papel", self.papel)
        return situacao

    def sair(self) -> None:
        """Avisa a saída (sem travar o fechamento se a internet cair)."""
        if not self.token:
            return
        try:
            self._rpc("registrar_saida")
        except ErroAcesso:
            pass
        finally:
            self.token = ""

    # ---------------------------------------------------- administrador
    def usuarios(self) -> list[dict]:
        return self._rpc("painel_usuarios") or []

    def historico(self, limite: int = 200) -> list[dict]:
        return self._rpc("historico_acessos", {"p_limite": limite}) or []

    def administrar(self, acao: str, **dados) -> dict:
        self._renovar_se_preciso()
        status, resposta = _requisicao("POST", "/functions/v1/admin-usuarios",
                                       {"acao": acao, **dados}, self.token)
        if status != 200 or not (isinstance(resposta, dict) and resposta.get("ok")):
            raise ErroAcesso(_mensagem_de_erro(resposta, "Não foi possível concluir."))
        return resposta
