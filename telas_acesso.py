"""
telas_acesso.py - Telas de login, primeiro acesso e painel do administrador.

  PainelLogin     cobre a janela principal até a pessoa entrar (ou quando o
                  acesso dela é retirado / a sessão expira)
  JanelaUsuarios  só para administradores: quem está conectado, histórico,
                  criar acesso, retirar/devolver acesso, redefinir senha...
"""

from __future__ import annotations

import tkinter as tk
from datetime import datetime, timezone
from tkinter import messagebox, ttk

import acesso

EVENTOS = {
    "entrou": "Entrou no programa",
    "saiu": "Saiu do programa",
    "acesso_retirado": "Acesso retirado",
    "acesso_devolvido": "Acesso devolvido",
    "criado": "Acesso criado",
    "senha_redefinida": "Senha redefinida",
    "papel_alterado": "Tipo de acesso alterado",
    "excluido": "Usuário excluído",
}


def _data(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def quando_curto(texto: str | None) -> str:
    """'agora', 'há 5 min', 'há 2 h' ou '03/12 14:22'."""
    d = _data(texto)
    if not d:
        return "nunca entrou"
    segundos = (datetime.now(timezone.utc) - d).total_seconds()
    if segundos < 90:
        return "agora"
    if segundos < 3600:
        return f"há {int(segundos // 60)} min"
    if segundos < 6 * 3600:
        return f"há {int(segundos // 3600)} h"
    return d.astimezone().strftime("%d/%m %H:%M")


def data_hora(texto: str | None) -> str:
    d = _data(texto)
    return d.astimezone().strftime("%d/%m/%Y %H:%M") if d else ""


# ===========================================================================
# Login / primeiro acesso
# ===========================================================================
class PainelLogin:
    def __init__(self, app):
        self.app = app
        cor = app.cor
        self.fundo = tk.Frame(app.raiz, background=cor["nevoa"])
        borda = tk.Frame(self.fundo, background=cor["borda"], padx=1, pady=1)
        borda.place(relx=0.5, rely=0.47, anchor="center")
        self.cartao = tk.Frame(borda, background=cor["branco"], padx=36, pady=30)
        self.cartao.pack()
        self.ao_entrar = None

    # ---- montagem
    def _limpar(self):
        for w in self.cartao.winfo_children():
            w.destroy()

    def _cabecalho(self, subtitulo: str):
        app, cor = self.app, self.app.cor
        if app.img_icone:
            if not hasattr(self, "img"):
                self.img = app.img_icone.subsample(2 if app.fator >= 1.4 else 4)
            tk.Label(self.cartao, image=self.img, background=cor["branco"]).pack(pady=(0, 10))
        tk.Label(self.cartao, text="Renomeador de Pedidos", background=cor["branco"],
                 foreground=cor["grafite"], font=app._fonte(16, "bold")).pack()
        tk.Label(self.cartao, text=subtitulo, background=cor["branco"], foreground=cor["ardosia"],
                 font=app._fonte(10), wraplength=320, justify="center").pack(pady=(4, 18))

    def _campo(self, rotulo: str, segredo: bool = False, valor: str = "") -> ttk.Entry:
        cor = self.app.cor
        tk.Label(self.cartao, text=rotulo, background=cor["branco"], foreground=cor["grafite"],
                 font=self.app._fonte(10), anchor="w").pack(fill="x")
        campo = ttk.Entry(self.cartao, width=34, show="•" if segredo else "", font=self.app._fonte(11))
        campo.insert(0, valor)
        campo.pack(fill="x", pady=(3, 12), ipady=3)
        return campo

    def _mensagem(self, texto: str, cor_texto: str | None = None):
        self.lbl_msg = tk.Label(self.cartao, text=texto, background=self.app.cor["branco"],
                                foreground=cor_texto or "#B42318", font=self.app._fonte(10),
                                wraplength=320, justify="left", anchor="w")
        self.lbl_msg.pack(fill="x", pady=(0, 8))

    def _botao(self, texto: str, comando):
        self.botao = ttk.Button(self.cartao, text=texto, style="Primario.TButton", command=comando)
        self.botao.pack(fill="x", pady=(6, 0))
        self.app.raiz.bind("<Return>", lambda e: comando())

    def _ocupado(self, texto: str):
        self.botao.config(text=texto, state="disabled")
        self.lbl_msg.config(text="")

    # ---- telas
    def mostrar(self):
        self.fundo.place(x=0, y=0, relwidth=1, relheight=1)
        self.fundo.lift()

    def esconder(self):
        self.app.raiz.unbind("<Return>")
        self.fundo.place_forget()

    def carregando(self):
        self.mostrar()
        self._limpar()
        self._cabecalho("Conectando ao servidor...")

    def sem_conexao(self, texto: str):
        self.mostrar()
        self._limpar()
        self._cabecalho("Não foi possível conectar")
        self._mensagem(texto)
        self._botao("Tentar de novo", self.app.iniciar_acesso)

    def entrar(self, aviso: str = ""):
        self.mostrar()
        self._limpar()
        self._cabecalho("Entre com o seu usuário e senha.")
        self._mensagem(aviso)
        self.c_usuario = self._campo("Usuário", valor=self.app.ultimo_usuario)
        self.c_senha = self._campo("Senha", segredo=True)
        self._botao("Entrar", self._enviar_login)
        (self.c_senha if self.app.ultimo_usuario else self.c_usuario).focus_set()

    def _enviar_login(self):
        usuario, senha = self.c_usuario.get().strip(), self.c_senha.get()
        if not usuario or not senha:
            self.lbl_msg.config(text="Informe usuário e senha.")
            return
        self._ocupado("Entrando...")
        sessao = acesso.Sessao()

        def pronto(ok, valor):
            if ok:
                self.app.ao_logar(sessao, usuario)
            else:
                self.botao.config(text="Entrar", state="normal")
                self.lbl_msg.config(text=str(valor))
                self.c_senha.delete(0, "end")
                self.c_senha.focus_set()

        self.app.em_segundo_plano(lambda: sessao.entrar(usuario, senha), pronto)

    def primeiro_acesso(self):
        self.mostrar()
        self._limpar()
        self._cabecalho("Primeiro acesso: crie a conta do administrador. "
                        "Ela vai liberar e retirar o acesso das outras pessoas.")
        self._mensagem("")
        self.c_nome = self._campo("Seu nome")
        self.c_usuario = self._campo("Usuário (ex.: joao.silva)")
        self.c_senha = self._campo("Senha (mínimo 8 caracteres)", segredo=True)
        self.c_senha2 = self._campo("Repita a senha", segredo=True)
        self._botao("Criar administrador", self._enviar_primeiro)
        self.c_nome.focus_set()

    def _enviar_primeiro(self):
        nome, usuario = self.c_nome.get().strip(), self.c_usuario.get().strip()
        senha, senha2 = self.c_senha.get(), self.c_senha2.get()
        problema = validar_formulario(nome, usuario, senha, senha2)
        if problema:
            self.lbl_msg.config(text=problema)
            return
        self._ocupado("Criando...")
        sessao = acesso.Sessao()

        def criar_e_entrar():
            acesso.criar_primeiro_admin(nome, usuario, senha)
            sessao.entrar(usuario, senha)

        def pronto(ok, valor):
            if ok:
                self.app.ao_logar(sessao, acesso.limpar_usuario(usuario))
            else:
                self.botao.config(text="Criar administrador", state="normal")
                self.lbl_msg.config(text=str(valor))

        self.app.em_segundo_plano(criar_e_entrar, pronto)


def validar_formulario(nome: str, usuario: str, senha: str | None, senha2: str | None) -> str:
    """Confere os dados antes de mandar ao servidor. Devolve a mensagem de erro ou ""."""
    import re
    if nome is not None and not nome.strip():
        return "Informe o nome."
    if usuario is not None and not re.fullmatch(r"[a-z0-9._-]{3,30}", acesso.limpar_usuario(usuario)):
        return "O usuário deve ter de 3 a 30 caracteres: letras, números, ponto, hífen ou _."
    if senha is not None:
        if len(senha) < 8:
            return "A senha deve ter pelo menos 8 caracteres."
        if senha != senha2:
            return "As senhas não são iguais."
    return ""


# ===========================================================================
# Painel do administrador
# ===========================================================================
class JanelaUsuarios:
    ATUALIZAR_A_CADA = 15_000  # ms

    def __init__(self, app):
        self.app = app
        cor = app.cor
        self.janela = tk.Toplevel(app.raiz)
        self.janela.title("Usuários e acessos")
        self.janela.geometry("980x560")
        self.janela.minsize(760, 420)
        self.janela.configure(background=cor["nevoa"])
        self.janela.transient(app.raiz)
        self.dados: dict[str, dict] = {}
        self._agendado = None

        topo = ttk.Frame(self.janela, padding=(18, 14, 18, 4))
        topo.pack(fill="x")
        ttk.Label(topo, text="Usuários e acessos", font=app._fonte(14, "bold")).pack(anchor="w")
        ttk.Label(topo, style="Discreto.TLabel",
                  text="Veja quem está usando o programa agora e libere ou retire acessos.").pack(anchor="w")

        abas = ttk.Notebook(self.janela, style="Fic.TNotebook")
        abas.pack(fill="both", expand=True, padx=18, pady=(8, 0))
        self.aba_usuarios = ttk.Frame(abas, padding=(0, 10, 0, 0))
        self.aba_historico = ttk.Frame(abas, padding=(0, 10, 0, 0))
        abas.add(self.aba_usuarios, text="Usuários")
        abas.add(self.aba_historico, text="Histórico de acessos")
        abas.bind("<<NotebookTabChanged>>", lambda e: self.atualizar())
        self.abas = abas

        self._montar_usuarios()
        self._montar_historico()

        rodape = ttk.Frame(self.janela, padding=(18, 8, 18, 12))
        rodape.pack(fill="x")
        self.lbl_rodape = ttk.Label(rodape, style="Discreto.TLabel", text="")
        self.lbl_rodape.pack(side="left")
        ttk.Button(rodape, text="Atualizar agora", command=self.atualizar).pack(side="right")

        self.janela.protocol("WM_DELETE_WINDOW", self.fechar)
        self.atualizar()

    # ---- montagem
    def _tabela(self, pai, colunas: dict[str, tuple[str, int]]) -> ttk.Treeview:
        moldura = tk.Frame(pai, background=self.app.cor["borda"], padx=1, pady=1)
        moldura.pack(fill="both", expand=True)
        dentro = tk.Frame(moldura, background=self.app.cor["branco"])
        dentro.pack(fill="both", expand=True)
        tabela = ttk.Treeview(dentro, columns=list(colunas), show="headings", selectmode="browse")
        for nome, (titulo, largura) in colunas.items():
            tabela.heading(nome, text=titulo, anchor="w")
            tabela.column(nome, width=largura, anchor="w", minwidth=50)
        rolagem = ttk.Scrollbar(dentro, orient="vertical", command=tabela.yview)
        tabela.configure(yscrollcommand=rolagem.set)
        tabela.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")
        return tabela

    def _montar_usuarios(self):
        barra = ttk.Frame(self.aba_usuarios)
        barra.pack(fill="x", pady=(0, 8))
        ttk.Button(barra, text="Novo usuário", style="PrimarioPequeno.TButton",
                   command=self.novo_usuario).pack(side="left")
        self.b_retirar = ttk.Button(barra, text="Retirar acesso", command=self.alternar_acesso)
        self.b_retirar.pack(side="left", padx=(8, 0))
        self.b_senha = ttk.Button(barra, text="Redefinir senha", command=self.redefinir_senha)
        self.b_senha.pack(side="left", padx=(8, 0))
        self.b_papel = ttk.Button(barra, text="Tornar administrador", command=self.alternar_papel)
        self.b_papel.pack(side="left", padx=(8, 0))
        self.b_excluir = ttk.Button(barra, text="Excluir", command=self.excluir)
        self.b_excluir.pack(side="right")

        self.t_usuarios = self._tabela(self.aba_usuarios, {
            "situacao": ("Situação", 150), "nome": ("Nome", 200), "usuario": ("Usuário", 140),
            "tipo": ("Tipo", 120), "computador": ("Computador", 150), "visto": ("Último sinal", 120)})
        t = self.t_usuarios
        t.tag_configure("online", foreground="#1E8449")
        t.tag_configure("offline", foreground=self.app.cor["grafite"])
        t.tag_configure("retirado", foreground="#B42318", background="#FDECEC")
        t.bind("<<TreeviewSelect>>", lambda e: self._ajustar_botoes())
        self._ajustar_botoes()

    def _montar_historico(self):
        self.t_historico = self._tabela(self.aba_historico, {
            "quando": ("Quando", 140), "usuario": ("Usuário", 150), "evento": ("O que aconteceu", 220),
            "computador": ("Computador", 170), "feito_por": ("Feito por", 150)})

    # ---- dados
    def atualizar(self):
        if self._agendado:
            self.janela.after_cancel(self._agendado)
            self._agendado = None
        sessao = self.app.sessao
        if not sessao:
            return

        def buscar():
            return sessao.usuarios(), sessao.historico(200)

        def pronto(ok, valor):
            if not self.janela.winfo_exists():
                return
            if ok:
                usuarios, historico = valor
                self._preencher(usuarios, historico)
                self.lbl_rodape.config(text="Atualizado às " + datetime.now().strftime("%H:%M:%S")
                                       + ". A lista se atualiza sozinha a cada 15 segundos.")
            else:
                self.lbl_rodape.config(text=f"Não foi possível atualizar: {valor}")
            self._agendado = self.janela.after(self.ATUALIZAR_A_CADA, self.atualizar)

        self.app.em_segundo_plano(buscar, pronto)

    def _preencher(self, usuarios: list[dict], historico: list[dict]):
        selecionado = self._selecionado()
        sel_id = selecionado["id"] if selecionado else None
        t = self.t_usuarios
        t.delete(*t.get_children())
        self.dados = {}
        conectados = 0
        for u in usuarios:
            if not u["ativo"]:
                situacao, tag = "Acesso retirado", "retirado"
            elif u["online"]:
                situacao, tag = "● Conectado agora", "online"
                conectados += 1
            else:
                situacao, tag = "Desconectado", "offline"
            nome = u["nome"] + ("  (você)" if u["usuario"] == self.app.sessao.usuario else "")
            linha = t.insert("", "end", tags=(tag,), values=(
                situacao, nome, u["usuario"], "Administrador" if u["papel"] == "admin" else "Usuário",
                u.get("computador") or "", quando_curto(u.get("visto_em"))))
            self.dados[linha] = u
            if u["id"] == sel_id:
                t.selection_set(linha)
        self.abas.tab(0, text=f"Usuários ({conectados} conectado{'s' if conectados != 1 else ''})")

        h = self.t_historico
        h.delete(*h.get_children())
        for ev in historico:
            h.insert("", "end", values=(data_hora(ev["quando"]), ev["usuario"],
                                        EVENTOS.get(ev["evento"], ev["evento"]),
                                        ev.get("computador") or "", ev.get("feito_por") or ""))
        self._ajustar_botoes()

    def _selecionado(self) -> dict | None:
        sel = self.t_usuarios.selection()
        return self.dados.get(sel[0]) if sel else None

    def _ajustar_botoes(self):
        u = self._selecionado()
        estado = "normal" if u else "disabled"
        for b in (self.b_retirar, self.b_senha, self.b_papel, self.b_excluir):
            b.config(state=estado)
        if u:
            self.b_retirar.config(text="Devolver acesso" if not u["ativo"] else "Retirar acesso")
            self.b_papel.config(text="Tornar usuário comum" if u["papel"] == "admin" else "Tornar administrador")
            if u["usuario"] == self.app.sessao.usuario:  # não deixa se trancar para fora
                for b in (self.b_retirar, self.b_papel, self.b_excluir):
                    b.config(state="disabled")

    # ---- ações
    def _executar(self, acao: str, sucesso: str, **dados):
        sessao = self.app.sessao

        def pronto(ok, valor):
            if ok:
                self.lbl_rodape.config(text=sucesso)
                self.atualizar()
            else:
                messagebox.showerror("Não foi possível", str(valor), parent=self.janela)

        self.app.em_segundo_plano(lambda: sessao.administrar(acao, **dados), pronto)

    def alternar_acesso(self):
        u = self._selecionado()
        if not u:
            return
        if u["ativo"]:
            if not messagebox.askyesno(
                    "Retirar acesso",
                    f"Retirar o acesso de {u['nome']} ({u['usuario']})?\n\n"
                    "Se a pessoa estiver com o programa aberto, ele trava em até 1 minuto. "
                    "Você pode devolver o acesso depois.", parent=self.janela):
                return
            self._executar("retirar", f"Acesso de {u['usuario']} retirado.", id=u["id"])
        else:
            self._executar("devolver", f"Acesso de {u['usuario']} devolvido.", id=u["id"])

    def alternar_papel(self):
        u = self._selecionado()
        if not u:
            return
        novo = "usuario" if u["papel"] == "admin" else "admin"
        texto = ("Tornar {n} administrador? Administradores veem quem está conectado e "
                 "podem criar e retirar acessos." if novo == "admin"
                 else "Tirar de {n} o acesso de administrador?").format(n=u["nome"])
        if messagebox.askyesno("Tipo de acesso", texto, parent=self.janela):
            self._executar("alterar_papel", f"Tipo de acesso de {u['usuario']} alterado.",
                           id=u["id"], papel=novo)

    def excluir(self):
        u = self._selecionado()
        if not u:
            return
        if messagebox.askyesno(
                "Excluir usuário",
                f"Excluir {u['nome']} ({u['usuario']}) de vez?\n\nIsso não pode ser desfeito. "
                "Para só bloquear, use \"Retirar acesso\".", icon="warning", parent=self.janela):
            self._executar("excluir", f"Usuário {u['usuario']} excluído.", id=u["id"])

    def novo_usuario(self):
        Formulario(self, "Novo usuário", campos=("nome", "usuario", "senha", "tipo"),
                   ao_salvar=lambda d: self._executar(
                       "criar", f"Acesso de {acesso.limpar_usuario(d['usuario'])} criado.",
                       nome=d["nome"], usuario=d["usuario"], senha=d["senha"], papel=d["tipo"]))

    def redefinir_senha(self):
        u = self._selecionado()
        if not u:
            return
        Formulario(self, f"Nova senha para {u['nome']}", campos=("senha",),
                   ao_salvar=lambda d: self._executar(
                       "redefinir_senha", f"Senha de {u['usuario']} redefinida.",
                       id=u["id"], senha=d["senha"]))

    def fechar(self):
        if self._agendado:
            self.janela.after_cancel(self._agendado)
        self.janela.destroy()
        self.app.janela_usuarios = None


class Formulario:
    """Janelinha de cadastro (novo usuário) ou de nova senha."""

    def __init__(self, painel: JanelaUsuarios, titulo: str, campos: tuple, ao_salvar):
        app = painel.app
        cor = app.cor
        self.janela = tk.Toplevel(painel.janela)
        self.janela.title(titulo)
        self.janela.configure(background=cor["branco"])
        self.janela.resizable(False, False)
        self.janela.transient(painel.janela)
        self.campos = campos
        self.ao_salvar = ao_salvar
        corpo = tk.Frame(self.janela, background=cor["branco"], padx=24, pady=20)
        corpo.pack()
        tk.Label(corpo, text=titulo, background=cor["branco"], font=app._fonte(13, "bold"),
                 foreground=cor["grafite"]).pack(anchor="w", pady=(0, 12))
        self.entradas = {}

        def campo(chave, rotulo, segredo=False):
            tk.Label(corpo, text=rotulo, background=cor["branco"], foreground=cor["grafite"],
                     font=app._fonte(10), anchor="w").pack(fill="x")
            e = ttk.Entry(corpo, width=36, show="•" if segredo else "", font=app._fonte(11))
            e.pack(fill="x", pady=(3, 10), ipady=2)
            self.entradas[chave] = e

        if "nome" in campos:
            campo("nome", "Nome")
        if "usuario" in campos:
            campo("usuario", "Usuário (ex.: maria.souza)")
        if "senha" in campos:
            campo("senha", "Senha (mínimo 8 caracteres)", segredo=True)
            campo("senha2", "Repita a senha", segredo=True)
        if "tipo" in campos:
            self.tipo = tk.StringVar(value="usuario")
            linha = tk.Frame(corpo, background=cor["branco"])
            linha.pack(fill="x", pady=(0, 6))
            for valor, texto in (("usuario", "Usuário"), ("admin", "Administrador")):
                ttk.Radiobutton(linha, text=texto, value=valor, variable=self.tipo,
                                style="Branco.TRadiobutton").pack(side="left", padx=(0, 14))
        self.lbl_erro = tk.Label(corpo, text="", background=cor["branco"], foreground="#B42318",
                                 font=app._fonte(10), wraplength=300, justify="left", anchor="w")
        self.lbl_erro.pack(fill="x")
        botoes = tk.Frame(corpo, background=cor["branco"])
        botoes.pack(fill="x", pady=(10, 0))
        ttk.Button(botoes, text="Salvar", style="PrimarioPequeno.TButton",
                   command=self.salvar).pack(side="right")
        ttk.Button(botoes, text="Cancelar", command=self.janela.destroy).pack(side="right", padx=8)
        self.janela.bind("<Return>", lambda e: self.salvar())
        self.janela.bind("<Escape>", lambda e: self.janela.destroy())
        next(iter(self.entradas.values())).focus_set()
        self.janela.grab_set()

    def salvar(self):
        d = {k: e.get() for k, e in self.entradas.items()}
        problema = validar_formulario(d.get("nome"), d.get("usuario"), d.get("senha"), d.get("senha2"))
        if problema:
            self.lbl_erro.config(text=problema)
            return
        if "tipo" in self.campos:
            d["tipo"] = self.tipo.get()
        self.janela.destroy()
        self.ao_salvar(d)
