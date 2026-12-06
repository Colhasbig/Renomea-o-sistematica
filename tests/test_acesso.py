"""
Testes do login/presença/administração com o servidor simulado (sem internet).
"""
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import acesso  # noqa: E402
import telas_acesso  # noqa: E402


class ServidorFalso:
    """Responde como o Supabase responderia, e guarda o que foi pedido."""

    def __init__(self):
        self.pedidos = []
        self.senha_certa = "senha-forte-123"
        self.banido = False
        self.ativo = True
        self.admin_existe = True

    def __call__(self, metodo, caminho, corpo=None, token=None):
        self.pedidos.append((caminho, corpo, token))
        if caminho.startswith("/auth/v1/token?grant_type=password"):
            if self.banido:
                return 400, {"error_code": "user_banned", "msg": "User is banned"}
            if corpo["password"] != self.senha_certa:
                return 400, {"error_code": "invalid_credentials", "msg": "Invalid login credentials"}
            return 200, {"access_token": "tok1", "refresh_token": "ref1", "expires_in": 3600}
        if caminho.startswith("/auth/v1/token?grant_type=refresh_token"):
            return 200, {"access_token": "tok2", "refresh_token": "ref2", "expires_in": 3600}
        if caminho == "/rest/v1/rpc/registrar_presenca":
            if not self.ativo:
                return 200, {"ok": False, "motivo": "acesso_retirado"}
            return 200, {"ok": True, "usuario": "maria.souza", "nome": "Maria Souza", "papel": "admin"}
        if caminho == "/rest/v1/rpc/sistema_configurado":
            return 200, self.admin_existe
        if caminho == "/rest/v1/rpc/registrar_saida":
            return 204, None
        if caminho == "/functions/v1/admin-usuarios":
            if corpo["acao"] == "retirar" and corpo.get("id") == "eu":
                return 400, {"ok": False, "erro": "Você não pode retirar o seu próprio acesso."}
            return 200, {"ok": True}
        return 404, {"message": "não existe"}


@pytest.fixture
def servidor(monkeypatch):
    falso = ServidorFalso()
    monkeypatch.setattr(acesso, "_requisicao", falso)
    return falso


def test_limpar_usuario():
    assert acesso.limpar_usuario("  João  Silva ") == "joao.silva"
    assert acesso.limpar_usuario("MARIA.Souza") == "maria.souza"


def test_login_certo(servidor):
    s = acesso.Sessao()
    s.entrar("Maria Souza", "senha-forte-123")
    assert s.token == "tok1" and s.eh_admin and s.nome == "Maria Souza"
    caminho, corpo, _ = servidor.pedidos[0]
    assert corpo["email"] == f"maria.souza@{acesso.DOMINIO}"  # usuário vira e-mail interno
    caminho, corpo, token = servidor.pedidos[1]
    assert caminho.endswith("registrar_presenca") and corpo["p_entrando"] is True and token == "tok1"


def test_senha_errada(servidor):
    with pytest.raises(acesso.ErroAcesso, match="Usuário ou senha incorretos"):
        acesso.Sessao().entrar("maria.souza", "errada")


def test_usuario_com_acesso_retirado_nao_entra(servidor):
    servidor.banido = True
    with pytest.raises(acesso.ErroAcesso, match="acesso foi retirado"):
        acesso.Sessao().entrar("maria.souza", "senha-forte-123")


def test_perfil_desativado_nao_entra(servidor):
    servidor.ativo = False
    s = acesso.Sessao()
    with pytest.raises(acesso.ErroAcesso, match="retirado pelo administrador"):
        s.entrar("maria.souza", "senha-forte-123")
    assert s.token == ""


def test_presenca_detecta_acesso_retirado(servidor):
    s = acesso.Sessao()
    s.entrar("maria.souza", "senha-forte-123")
    servidor.ativo = False
    assert s.presenca() == {"ok": False, "motivo": "acesso_retirado"}


def test_renova_o_token_antes_de_expirar(servidor):
    s = acesso.Sessao()
    s.entrar("maria.souza", "senha-forte-123")
    s.expira_em = time.time() + 30  # quase vencendo
    s.presenca()
    assert s.token == "tok2"
    assert any("refresh_token" in p[0] for p in servidor.pedidos)


def test_sem_internet(monkeypatch):
    def cai(*a, **k):
        raise acesso.SemConexao("Sem conexão com o servidor.")
    monkeypatch.setattr(acesso, "_requisicao", cai)
    with pytest.raises(acesso.SemConexao):
        acesso.sistema_configurado()


def test_administrar_mostra_o_erro_do_servidor(servidor):
    s = acesso.Sessao()
    s.entrar("maria.souza", "senha-forte-123")
    assert s.administrar("criar", nome="Ana", usuario="ana", senha="12345678")["ok"]
    with pytest.raises(acesso.ErroAcesso, match="próprio acesso"):
        s.administrar("retirar", id="eu")


def test_sair_avisa_e_limpa(servidor):
    s = acesso.Sessao()
    s.entrar("maria.souza", "senha-forte-123")
    s.sair()
    assert s.token == "" and servidor.pedidos[-1][0].endswith("registrar_saida")


def test_validar_formulario():
    v = telas_acesso.validar_formulario
    assert v("Ana", "ana.lima", "12345678", "12345678") == ""
    assert "nome" in v("", "ana", "12345678", "12345678")
    assert "usuário" in v("Ana", "a", "12345678", "12345678")
    assert "8 caracteres" in v("Ana", "ana.lima", "123", "123")
    assert "iguais" in v("Ana", "ana.lima", "12345678", "87654321")
    assert v(None, None, "12345678", "12345678") == ""  # só senha (redefinir)


def test_quando_curto():
    agora = datetime.now(timezone.utc)
    assert telas_acesso.quando_curto(None) == "nunca entrou"
    assert telas_acesso.quando_curto(agora.isoformat()) == "agora"
    assert telas_acesso.quando_curto((agora - timedelta(minutes=5)).isoformat()) == "há 5 min"
    assert telas_acesso.quando_curto((agora - timedelta(hours=2)).isoformat()) == "há 2 h"
