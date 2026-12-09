"""
app.py - Renomeador de Pedidos (interface gráfica)

Como usar:
  1. Adicione os PDFs (botão ou arrastando para a janela)
  2. O programa lê cada PDF e sugere o novo nome: MARCA_NF_xxxx_PD_xxxx.pdf
     (se não achar a NF, fica MARCA_PD_xxxx.pdf)
  3. Confira a tabela. Dê duplo clique em Marca, NF, Pedido ou Novo nome para
     corrigir. Correções de marca são APRENDIDAS: da próxima vez que vier um
     PDF do mesmo fornecedor (mesmo CNPJ), a marca já sai certa.
  4. Clique em "Renomear".

Rodar:  python app.py
"""

from __future__ import annotations

import os
import queue
import shutil
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk

import acesso
import cnpj_online
import leitor
from telas_acesso import JanelaUsuarios, PainelLogin

# Arrastar e soltar é opcional: só funciona se o pacote tkinterdnd2 estiver instalado
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
    TemDnD = True
except ImportError:
    TemDnD = False

COLUNAS = ("arquivo", "marca", "nf", "pedido", "fornecedor", "novo", "status")
TITULOS = {"arquivo": "Arquivo atual", "marca": "Marca", "nf": "NF", "pedido": "Pedido",
           "fornecedor": "Fornecedor (Receita)", "novo": "Novo nome", "status": "Status"}
LARGURAS = {"arquivo": 210, "marca": 110, "nf": 75, "pedido": 80,
            "fornecedor": 230, "novo": 280, "status": 190}
ARQUIVO_CONFIG = cnpj_online.PASTA_DADOS / "config.json"
PREFERENCIAS = {"Nome fantasia": "fantasia", "Razão social": "razao"}
EDITAVEIS = {"marca", "nf", "pedido", "novo"}

# Pasta das imagens (dentro do .exe, o PyInstaller as coloca em sys._MEIPASS)
PASTA_ASSETS = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "assets"

# Identidade visual: cores tiradas da logo da FIC
COR = {
    "vermelho": "#E5333B",   # o vermelho do globo
    "vinho": "#A3303A",      # os continentes
    "vinho_escuro": "#8A2830",
    "branco": "#FFFFFF",
    "nevoa": "#F2F3F5",      # fundo da janela
    "borda": "#DADDE2",
    "grafite": "#22262B",    # texto principal
    "ardosia": "#6B7280",    # texto secundário
    "selecao": "#DCE3EC",    # seleção neutra: vermelho na tabela só significa "conferir"
}
# Cores de cada situação na tabela: (fundo, texto)
SITUACAO = {
    "ok": ("#FFFFFF", "#22262B"),
    "revisar": ("#FFF5D9", "#7A5200"),
    "duvida": ("#F7C6CA", "#8E0F18"),   # dúvida sobre a empresa: abrir o PDF original
    "erro": ("#FDECEC", "#B42318"),
    "feito": ("#F4F5F7", "#8A9099"),
    "fila": ("#FFFFFF", "#8A9099"),
}


# Login DESLIGADO (09/12/2026, pedido urgente do Nicolas: "preciso usar sem cadastro").
# O programa abre direto, sem usuário e senha, e não fala com o servidor.
# Para religar o login, troque para True (o resto do login continua pronto no código).
EXIGIR_LOGIN = False


class App:
    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        self.cor = COR
        self.sessao: acesso.Sessao | None = None  # quem está logado
        self.janela_usuarios = None
        self._presenca_agendada = None
        raiz.title("Renomeador de Pedidos")
        raiz.geometry("1260x680")
        raiz.minsize(900, 480)

        self.resultados: dict[str, leitor.Resultado] = {}  # id da linha -> dados
        self.fila: queue.Queue = queue.Queue()               # PDFs esperando leitura
        self.saida: queue.Queue = queue.Queue()              # resultados prontos
        self.ultimas_renomeacoes: list[tuple[Path, Path]] = []
        self.marcas = leitor.carregar_marcas()
        self.modo = tk.StringVar(value="renomear")
        self.pasta_destino: Path | None = None
        self.enfileirados = 0  # quantos PDFs entraram na fila
        self.lidos = 0         # quantos já foram lidos

        # Configurações (lidas pela thread de leitura como valores simples)
        config = self._ler_config()
        self.cfg_online = bool(config.get("consultar_online", True))
        self.cfg_preferencia = config.get("preferencia", "fantasia")
        self.var_online = tk.BooleanVar(value=self.cfg_online)
        self.var_pref = tk.StringVar(value=next(
            (k for k, v in PREFERENCIAS.items() if v == self.cfg_preferencia), "Nome fantasia"))
        self.ultimo_usuario = config.get("ultimo_usuario", "")

        self._montar_tela()
        threading.Thread(target=self._trabalhador, daemon=True).start()
        self._conferir_saida()
        raiz.protocol("WM_DELETE_WINDOW", self.fechar)
        if EXIGIR_LOGIN:
            self.login = PainelLogin(self)
            self.iniciar_acesso()
        else:
            self.login = None
            self.btn_sair.pack_forget()  # sem conta, não há de onde "sair"
            self.lbl_status.config(text="Pronto. Adicione os PDFs dos pedidos.")

    # ------------------------------------------------------------------ tela
    def _img(self, nome: str) -> tk.PhotoImage:
        """Carrega uma imagem de assets/, na versão 2x em telas com zoom (125%+)."""
        if self.fator >= 1.4 and (PASTA_ASSETS / f"{nome}_2x.png").exists():
            nome += "_2x"
        imagem = tk.PhotoImage(file=PASTA_ASSETS / f"{nome}.png")
        self._imagens.append(imagem)  # o Tk perde a imagem se ninguém guardar referência
        return imagem

    def _fonte(self, tamanho=10, peso="normal"):
        return (self.familia, tamanho, peso)

    def _configurar_estilo(self):
        disponiveis = set(tkfont.families(self.raiz))
        self.familia = next((f for f in ("Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans")
                             if f in disponiveis), "TkDefaultFont")
        self.raiz.configure(background=COR["nevoa"])
        self.raiz.option_add("*Font", self._fonte(10))

        e = ttk.Style(self.raiz)
        e.theme_use("clam")
        self.fator = self.raiz.winfo_fpixels("1i") / 96  # 1.0 = 100%, 1.5 = 150% de zoom
        self._imagens = []
        self._indicadores_com_imagem(e)
        e.configure(".", font=self._fonte(10), background=COR["nevoa"], foreground=COR["grafite"],
                    bordercolor=COR["borda"], focuscolor=COR["vermelho"])
        e.configure("TFrame", background=COR["nevoa"])
        e.configure("Branco.TFrame", background=COR["branco"])
        e.configure("Filete.TFrame", background=COR["vermelho"])
        e.configure("TLabel", background=COR["nevoa"])
        e.configure("Titulo.TLabel", background=COR["branco"], font=self._fonte(15, "bold"))
        e.configure("Sub.TLabel", background=COR["branco"], foreground=COR["ardosia"])
        e.configure("Discreto.TLabel", foreground=COR["ardosia"])
        e.configure("Contador.TLabel", foreground=COR["grafite"], font=self._fonte(10))

        # Botão principal: o único elemento vermelho chamativo da tela
        e.configure("Primario.TButton", background=COR["vermelho"], foreground=COR["branco"],
                    font=self._fonte(11, "bold"), padding=(18, 9), borderwidth=0,
                    lightcolor=COR["vermelho"], darkcolor=COR["vermelho"])
        e.map("Primario.TButton",
              background=[("disabled", "#F1B1B4"), ("pressed", COR["vinho_escuro"]), ("active", COR["vinho"])],
              lightcolor=[("active", COR["vinho"])], darkcolor=[("active", COR["vinho"])],
              foreground=[("disabled", COR["branco"])])
        e.configure("TButton", background=COR["branco"], foreground=COR["grafite"],
                    padding=(12, 6), borderwidth=1, lightcolor=COR["branco"], darkcolor=COR["borda"])
        e.map("TButton", background=[("disabled", COR["nevoa"]), ("active", "#F7F7F8")],
              foreground=[("disabled", "#A3A8B0")], bordercolor=[("active", COR["vinho"])])
        e.configure("PrimarioPequeno.TButton", background=COR["vermelho"], foreground=COR["branco"],
                    font=self._fonte(10, "bold"), padding=(14, 6), borderwidth=0,
                    lightcolor=COR["vermelho"], darkcolor=COR["vermelho"])
        e.map("PrimarioPequeno.TButton",
              background=[("disabled", "#F1B1B4"), ("pressed", COR["vinho_escuro"]), ("active", COR["vinho"])],
              lightcolor=[("active", COR["vinho"])], darkcolor=[("active", COR["vinho"])])
        e.configure("TEntry", fieldbackground=COR["branco"], bordercolor=COR["borda"],
                    lightcolor=COR["borda"], darkcolor=COR["borda"], padding=6)
        e.map("TEntry", bordercolor=[("focus", COR["vermelho"])], lightcolor=[("focus", COR["vermelho"])],
              darkcolor=[("focus", COR["vermelho"])])
        e.configure("Fic.TNotebook", background=COR["nevoa"], borderwidth=0, tabmargins=0)
        e.configure("Fic.TNotebook.Tab", background=COR["nevoa"], foreground=COR["ardosia"],
                    padding=(14, 7), borderwidth=0, font=self._fonte(10))
        e.map("Fic.TNotebook.Tab", background=[("selected", COR["branco"])],
              foreground=[("selected", COR["grafite"])], lightcolor=[("selected", COR["vermelho"])],
              bordercolor=[("selected", COR["borda"])])
        e.configure("Usuario.TLabel", foreground=COR["ardosia"])
        e.configure("Link.TButton", background=COR["branco"], foreground=COR["vinho"],
                    borderwidth=0, padding=(8, 4), lightcolor=COR["branco"], darkcolor=COR["branco"])
        e.map("Link.TButton", background=[("active", COR["selecao"])])
        e.configure("LinkNevoa.TButton", background=COR["nevoa"], foreground=COR["vinho"],
                    borderwidth=0, padding=(6, 4), lightcolor=COR["nevoa"], darkcolor=COR["nevoa"])
        e.map("LinkNevoa.TButton", background=[("active", COR["selecao"])])

        for widget in ("TCheckbutton", "TRadiobutton"):
            e.configure(widget, background=COR["nevoa"], padding=(0, 2))
            e.map(widget, background=[("active", COR["nevoa"])])
        e.configure("Branco.TRadiobutton", background=COR["branco"])
        e.map("Branco.TRadiobutton", background=[("active", COR["branco"])])
        e.configure("TCombobox", fieldbackground=COR["branco"], background=COR["branco"],
                    arrowcolor=COR["vinho"], padding=4)
        e.map("TCombobox", fieldbackground=[("readonly", COR["branco"])],
              selectbackground=[("readonly", COR["branco"])], selectforeground=[("readonly", COR["grafite"])])

        e.configure("Treeview", background=COR["branco"], fieldbackground=COR["branco"],
                    foreground=COR["grafite"], rowheight=int(30 * self.fator), borderwidth=0,
                    font=self._fonte(10))
        e.map("Treeview", background=[("selected", COR["selecao"])],
              foreground=[("selected", COR["grafite"])])
        e.configure("Treeview.Heading", background="#F7F8FA", foreground=COR["ardosia"],
                    font=self._fonte(9, "bold"), relief="flat", padding=(8, 7), borderwidth=0)
        e.map("Treeview.Heading", background=[("active", COR["nevoa"])])
        e.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])  # sem moldura grossa
        e.configure("Fic.Horizontal.TProgressbar", troughcolor="#E4E6EA", background=COR["vermelho"],
                    lightcolor=COR["vermelho"], darkcolor=COR["vermelho"], bordercolor="#E4E6EA",
                    thickness=int(6 * self.fator))
        e.configure("Vertical.TScrollbar", background=COR["nevoa"], troughcolor=COR["branco"],
                    bordercolor=COR["branco"], arrowcolor=COR["ardosia"], lightcolor=COR["nevoa"],
                    darkcolor=COR["nevoa"])

    def _indicadores_com_imagem(self, e: ttk.Style):
        """Troca o "X" padrão das caixas de seleção por desenhos no estilo da FIC."""
        try:
            for tipo, widget in (("check", "TCheckbutton"), ("radio", "TRadiobutton")):
                desligado, ligado = self._img(f"{tipo}_off"), self._img(f"{tipo}_on")
                elemento = f"Fic.{tipo}.indicator"
                e.element_create(elemento, "image", desligado, ("selected", ligado), sticky="w")
                desenho = [("Checkbutton.padding", {"sticky": "nswe", "children": [
                    (elemento, {"side": "left", "sticky": ""}),
                    ("Checkbutton.label", {"side": "left", "sticky": "nswe"})]})]
                e.layout(widget, desenho)
                if tipo == "radio":
                    e.layout("Branco.TRadiobutton", desenho)
        except (tk.TclError, OSError):
            pass  # sem as imagens, fica a caixa padrão

    def _carregar_imagens(self):
        self.img_logo = self.img_icone = None
        try:
            self.img_logo = self._img("logo_cabecalho")
            self.img_icone = tk.PhotoImage(file=PASTA_ASSETS / "icone.png")
            self.raiz.iconphoto(True, self.img_icone)
        except (tk.TclError, OSError):
            pass  # sem as imagens o programa funciona igual

    def _montar_tela(self):
        self._configurar_estilo()
        self._carregar_imagens()

        # ---- cabeçalho branco com a logo e o botão principal
        cab = ttk.Frame(self.raiz, style="Branco.TFrame", padding=(18, 12))
        cab.pack(fill="x")
        if self.img_logo:
            ttk.Label(cab, image=self.img_logo, style="Sub.TLabel").pack(side="left", padx=(0, 12))
        textos = ttk.Frame(cab, style="Branco.TFrame")
        textos.pack(side="left")
        ttk.Label(textos, text="Renomeador de Pedidos", style="Titulo.TLabel").pack(anchor="w")
        ttk.Label(textos, text="FIC Materiais Elétricos", style="Sub.TLabel").pack(anchor="w")
        self.btn_renomear = ttk.Button(cab, text="Renomear", style="Primario.TButton",
                                       command=self.renomear, state="disabled")
        self.btn_renomear.pack(side="right")
        self.btn_desfazer = ttk.Button(cab, text="Desfazer", style="Link.TButton",
                                       command=self.desfazer, state="disabled")
        self.btn_desfazer.pack(side="right", padx=10)
        ttk.Frame(self.raiz, style="Filete.TFrame", height=3).pack(fill="x")

        # ---- barra de ações e opções
        barra = ttk.Frame(self.raiz, padding=(18, 12, 18, 6))
        barra.pack(fill="x")
        ttk.Button(barra, text="Adicionar PDFs", command=self.escolher_arquivos).pack(side="left")
        ttk.Button(barra, text="Adicionar pasta", command=self.escolher_pasta).pack(side="left", padx=6)
        ttk.Button(barra, text="Limpar lista", command=self.limpar).pack(side="left")
        ttk.Button(barra, text="Abrir PDF original", command=self.abrir_selecionado).pack(side="left", padx=6)
        ttk.Button(barra, text="Marcas aprendidas", command=self.abrir_marcas).pack(side="right")
        self.btn_usuarios = ttk.Button(barra, text="Usuários e acessos", command=self.abrir_usuarios)
        self.btn_sair = ttk.Button(barra, text="Sair", style="LinkNevoa.TButton", command=self.sair)
        self.btn_sair.pack(side="right", padx=(0, 12))
        self.lbl_usuario = ttk.Label(barra, text="", style="Usuario.TLabel")
        self.lbl_usuario.pack(side="right")

        opcoes = ttk.Frame(self.raiz, padding=(18, 2, 18, 10))
        opcoes.pack(fill="x")
        ttk.Radiobutton(opcoes, text="Renomear os originais", value="renomear",
                        variable=self.modo, command=self._mudou_modo).pack(side="left")
        ttk.Radiobutton(opcoes, text="Salvar cópias em outra pasta", value="copiar",
                        variable=self.modo, command=self._escolher_destino).pack(side="left", padx=(14, 4))
        self.lbl_destino = ttk.Label(opcoes, text="", style="Discreto.TLabel")
        self.lbl_destino.pack(side="left")
        escolha = ttk.Combobox(opcoes, textvariable=self.var_pref, values=list(PREFERENCIAS),
                               state="readonly", width=13)
        escolha.pack(side="right")
        escolha.bind("<<ComboboxSelected>>", lambda e: self._mudou_config())
        ttk.Label(opcoes, text="usando o", style="Discreto.TLabel").pack(side="right", padx=6)
        ttk.Checkbutton(opcoes, text="Conferir o fornecedor pelo CNPJ na Receita",
                        variable=self.var_online, command=self._mudou_config).pack(side="right")

        # ---- tabela dentro de um painel branco com borda fina
        moldura = tk.Frame(self.raiz, background=COR["borda"], padx=1, pady=1)
        moldura.pack(fill="both", expand=True, padx=18)
        self.painel = tk.Frame(moldura, background=COR["branco"])
        self.painel.pack(fill="both", expand=True)
        self.tabela = ttk.Treeview(self.painel, columns=COLUNAS, show="headings", selectmode="extended")
        for c in COLUNAS:
            self.tabela.heading(c, text=TITULOS[c], anchor="w")
            self.tabela.column(c, width=LARGURAS[c], anchor="w", minwidth=60)
        rolagem = ttk.Scrollbar(self.painel, orient="vertical", command=self.tabela.yview)
        self.tabela.configure(yscrollcommand=rolagem.set)
        self.tabela.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")
        for tag, (fundo, texto) in SITUACAO.items():
            self.tabela.tag_configure(tag, background=fundo, foreground=texto)
        self.tabela.tag_configure("duvida", font=self._fonte(10, "bold"))  # "grifado"
        self.tabela.bind("<Double-1>", self._editar_celula)
        self.tabela.bind("<Delete>", lambda e: self.remover_selecionados())
        self.tabela.bind("<Motion>", self._mostrar_dica)
        self.tabela.bind("<Leave>", lambda e: self._esconder_dica())
        self._dica = None
        self._dica_celula = None

        # ---- área de "arraste aqui" (aparece quando a lista está vazia)
        self.vazio = tk.Canvas(self.painel, background=COR["branco"], highlightthickness=0, cursor="hand2")
        self.vazio.bind("<Configure>", lambda e: self._desenhar_vazio())
        self.vazio.bind("<Button-1>", lambda e: self.escolher_arquivos())

        # ---- rodapé: contadores, mensagem e progresso
        rodape = ttk.Frame(self.raiz, padding=(18, 10))
        rodape.pack(fill="x")
        self.lbl_contadores = tk.Text(rodape, height=1, width=70, borderwidth=0, highlightthickness=0,
                                      background=COR["nevoa"], font=self._fonte(10), cursor="arrow")
        self.lbl_contadores.pack(side="left")
        for tag, cor in (("ok", "#1E8449"), ("duvida", "#A1121C"), ("revisar", "#C98A00"), ("erro", "#B42318"),
                         ("feito", "#8A9099")):
            self.lbl_contadores.tag_configure(tag, foreground=cor)
        self.progresso = ttk.Progressbar(rodape, mode="determinate", length=200,
                                         style="Fic.Horizontal.TProgressbar")
        self.progresso.pack(side="right", pady=4)
        self.lbl_status = ttk.Label(rodape, text="", style="Discreto.TLabel", anchor="e")
        self.lbl_status.pack(side="right", fill="x", expand=True, padx=12)

        if TemDnD:
            self.raiz.drop_target_register(DND_FILES)
            self.raiz.dnd_bind("<<Drop>>", self._soltar_arquivos)
        self._atualizar_resumo()

    # ---- dica: mostra o texto inteiro de uma célula que não coube
    def _mostrar_dica(self, evento):
        linha = self.tabela.identify_row(evento.y)
        coluna = self.tabela.identify_column(evento.x)
        celula = (linha, coluna)
        if celula == self._dica_celula:
            return
        self._esconder_dica()
        self._dica_celula = celula
        if not linha or not coluna:
            return
        nome = COLUNAS[int(coluna[1:]) - 1]
        texto = str(self.tabela.set(linha, nome))
        largura = self.tabela.column(nome, "width")
        if not texto or tkfont.Font(font=self._fonte(10)).measure(texto) < largura - 16:
            return
        self._dica = tk.Toplevel(self.raiz)
        self._dica.wm_overrideredirect(True)
        self._dica.wm_geometry(f"+{evento.x_root + 12}+{evento.y_root + 16}")
        tk.Label(self._dica, text=texto, background=COR["grafite"], foreground=COR["branco"],
                 font=self._fonte(9), padx=8, pady=4, wraplength=520, justify="left").pack()

    def _esconder_dica(self):
        if self._dica is not None:
            self._dica.destroy()
            self._dica = None
        self._dica_celula = None

    def _desenhar_vazio(self):
        c = self.vazio
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 50 or h < 50:
            return
        m = 24
        c.create_rectangle(m, m, w - m, h - m, outline="#D9A3A7", dash=(6, 4), width=2)
        meio = h / 2
        if self.img_icone:
            if not hasattr(self, "img_icone_peq"):
                reducao = 2 if self.fator >= 1.4 else 4
                self.img_icone_peq = self.img_icone.subsample(reducao, reducao)  # 64 px (128 com zoom)
            c.create_image(w / 2, meio - 62 * self.fator, image=self.img_icone_peq)
        titulo = "Arraste os PDFs de pedido para cá" if TemDnD else "Clique para escolher os PDFs de pedido"
        c.create_text(w / 2, meio + 4, text=titulo, fill=COR["grafite"], font=self._fonte(14, "bold"))
        c.create_text(w / 2, meio + 34, fill=COR["ardosia"], font=self._fonte(10),
                      text="O programa lê a marca, a NF e o pedido de cada arquivo e sugere o novo nome.")
        if TemDnD:
            c.create_text(w / 2, meio + 60, fill=COR["vinho"], font=self._fonte(10, "underline"),
                          text="ou clique aqui para escolher os arquivos")

    def _atualizar_resumo(self):
        """Contadores do rodapé, texto do botão principal e área vazia."""
        contagem = {"ok": 0, "duvida": 0, "revisar": 0, "erro": 0, "feito": 0, "fila": 0}
        for linha in self.tabela.get_children():
            tags = self.tabela.item(linha, "tags")
            contagem[tags[0] if tags and tags[0] in contagem else "fila"] += 1

        prontos = sum(1 for l, r in self.resultados.items()
                      if r.novo_nome() and "feito" not in self.tabela.item(l, "tags"))
        verbo = "Copiar" if self.modo.get() == "copiar" else "Renomear"
        if prontos:
            texto = f"{verbo} {prontos} arquivo" + ("s" if prontos > 1 else "")
            self.btn_renomear.config(text=texto, state="normal")
        else:
            self.btn_renomear.config(text=verbo, state="disabled")

        t = self.lbl_contadores
        t.config(state="normal")
        t.delete("1.0", "end")
        partes = [("ok", "prontos" if contagem["ok"] != 1 else "pronto"),
                  ("duvida", "com dúvida na empresa"), ("revisar", "para conferir"), ("erro", "com erro"),
                  ("feito", "renomeados" if contagem["feito"] != 1 else "renomeado")]
        for tag, rotulo in partes:
            if contagem[tag]:
                t.insert("end", "● ", tag)
                t.insert("end", f"{contagem[tag]} {rotulo}     ")
        if contagem["fila"]:
            t.insert("end", f"{contagem['fila']} na fila")
        t.config(state="disabled")

        if self.tabela.get_children():
            self.vazio.place_forget()
        else:
            self.vazio.place(x=0, y=0, relwidth=1, relheight=1)

    def _mudou_modo(self):
        self.lbl_destino.config(text="")
        self._atualizar_resumo()

    # --------------------------------------------------------- adicionar PDFs
    def escolher_arquivos(self):
        caminhos = filedialog.askopenfilenames(title="Escolha os PDFs",
                                               filetypes=[("PDF", "*.pdf"), ("Todos", "*.*")])
        self.adicionar(caminhos)

    def escolher_pasta(self):
        pasta = filedialog.askdirectory(title="Escolha a pasta com os PDFs")
        if pasta:
            self.adicionar(sorted(Path(pasta).glob("*.pdf")) + sorted(Path(pasta).glob("*.PDF")))

    def _soltar_arquivos(self, evento):
        caminhos = []
        for item in self.raiz.tk.splitlist(evento.data):
            p = Path(item)
            if p.is_dir():
                caminhos += sorted(p.glob("*.pdf")) + sorted(p.glob("*.PDF"))
            else:
                caminhos.append(p)
        self.adicionar(caminhos)

    def liberado(self) -> bool:
        """Pode usar? Com o login desligado, sempre; senão, só com alguém logado."""
        return not EXIGIR_LOGIN or self.sessao is not None

    def adicionar(self, caminhos):
        if not self.liberado():
            return  # sem login não faz nada
        ja_na_lista = {str(r.arquivo) for r in self.resultados.values()}
        novos = 0
        for c in caminhos:
            p = Path(c)
            if p.suffix.lower() != ".pdf" or str(p) in ja_na_lista:
                continue
            ja_na_lista.add(str(p))
            linha = self.tabela.insert("", "end", values=(p.name, "", "", "", "", "", "Na fila"),
                                       tags=("fila",))
            self.resultados[linha] = leitor.Resultado(arquivo=p)
            self.fila.put(linha)
            novos += 1
        if novos:
            if self.lidos >= self.enfileirados:  # nova leva: zera a barra
                self.lidos = self.enfileirados = 0
            self.enfileirados += novos
            self.progresso.config(maximum=self.enfileirados, value=self.lidos)
            self.lbl_status.config(text=f"Lendo {self.enfileirados - self.lidos} arquivo(s)...")
        self._atualizar_resumo()

    # ------------------------------------------------- leitura em 2º plano
    def _trabalhador(self):
        """
        Roda numa thread separada para a janela não travar durante o OCR.
        Importante: esta thread NUNCA mexe na janela. Ela só coloca mensagens
        em self.saida, e a janela confere essa fila a cada 150 ms (_conferir_saida).
        """
        while True:
            linha = self.fila.get()
            atual = self.resultados.get(linha)
            if atual is None:  # linha removida antes de ser lida
                self.saida.put(("fim", linha, None))
                continue
            self.saida.put(("lendo", linha, None))
            resultado = leitor.ler_pdf(atual.arquivo, self.marcas,
                                       consultar_online=self.cfg_online,
                                       preferencia=self.cfg_preferencia)
            self.saida.put(("fim", linha, resultado))

    def _conferir_saida(self):
        try:
            while True:
                tipo, linha, resultado = self.saida.get_nowait()
                if tipo == "tarefa":       # resultado de em_segundo_plano()
                    linha(*resultado)      # aqui "linha" é a função ao_terminar
                    continue
                if tipo == "lendo":
                    self._atualizar_status(linha, "Lendo...")
                else:
                    self._receber_resultado(linha, resultado)
        except queue.Empty:
            pass
        self.raiz.after(150, self._conferir_saida)

    def _atualizar_status(self, linha, texto):
        if self.tabela.exists(linha):
            self.tabela.set(linha, "status", texto)

    def _receber_resultado(self, linha, resultado: leitor.Resultado | None):
        self.lidos += 1
        self.progresso["value"] = self.lidos
        if resultado is None or not self.tabela.exists(linha):
            return
        self.resultados[linha] = resultado
        self._redesenhar(linha)
        self._harmonizar(resultado.cnpj)
        restantes = self.enfileirados - self.lidos
        self.lbl_status.config(text=f"Lendo... faltam {restantes}" if restantes else
                               "Leitura concluída. Confira a tabela antes de renomear.")

    def _redesenhar(self, linha, status: str | None = None, tag: str | None = None):
        r = self.resultados[linha]
        novo = r.novo_nome()
        if status is None:
            if r.erro and not novo:
                status, tag = f"✕ {r.erro}", "erro"
            elif r.duvida:
                status, tag = (f"✕ Dúvida na empresa: abra o PDF original (duplo clique no nome "
                               f"do arquivo). {r.duvida}"), "duvida"
            elif r.erro:
                status, tag = f"⚠ {r.erro}", "revisar"
            elif r.nome_manual:
                status, tag = "✓ Nome digitado", "ok"
            elif r.tipo == "canhoto":
                status, tag = "✓ Pronto, canhoto de NF da FIC", "ok"
            else:
                detalhes = []
                if not r.nf:
                    detalhes.append("sem NF")
                detalhes.append({"aprendida": "marca aprendida", "receita": "marca da Receita"}
                                .get(r.fonte_marca, "marca do PDF"))
                if r.fonte_marca == "pdf" and self.cfg_online and r.cnpj:
                    detalhes.append("Receita sem resposta")
                status, tag = "✓ Pronto, " + ", ".join(detalhes), "ok"
        fantasia = r.receita_fantasia
        if leitor.normalizar(fantasia).strip() in leitor.FANTASIAS_INUTEIS:
            fantasia = ""  # "MATRIZ", "FILIAL"... não ajudam
        fornecedor = f"{fantasia} ({r.receita_razao})" if fantasia and r.receita_razao \
            else (fantasia or r.receita_razao)
        if fornecedor and not r.receita_confirmada:
            fornecedor = "⚠ " + fornecedor
        marca = r.marca
        if r.tipo == "canhoto":
            marca, fornecedor = "Canhoto", (f"Cliente: {r.cliente}" if r.cliente else "")
        elif r.duvida and tag == "duvida":
            marca = f"{r.marca}  (?)" if r.marca else "(?)"
        self.tabela.item(linha, values=(r.arquivo.name, marca, r.nf, r.pedido,
                                        fornecedor or "—", novo, status), tags=(tag,))
        self._atualizar_resumo()

    # ----------------------------------------------------- edição manual
    def _editar_celula(self, evento):
        linha = self.tabela.identify_row(evento.y)
        coluna = self.tabela.identify_column(evento.x)
        if not linha or not coluna:
            return
        nome_coluna = COLUNAS[int(coluna[1:]) - 1]
        if nome_coluna == "arquivo":
            self.abrir_pdf(linha)
            return
        if nome_coluna not in EDITAVEIS:
            return
        x, y, larg, alt = self.tabela.bbox(linha, coluna)
        caixa = ttk.Entry(self.tabela)
        r = self.resultados[linha]
        atual = {"marca": r.marca if r.tipo != "canhoto" else ""}.get(nome_coluna,
                                                                     self.tabela.set(linha, nome_coluna))
        caixa.insert(0, atual)
        caixa.select_range(0, "end")
        caixa.place(x=x, y=y, width=larg, height=alt)
        caixa.focus()

        def salvar(_=None):
            if not caixa.winfo_exists():
                return
            valor = caixa.get().strip()
            caixa.destroy()
            self._aplicar_edicao(linha, nome_coluna, valor)

        caixa.bind("<Return>", salvar)
        caixa.bind("<FocusOut>", salvar)
        caixa.bind("<Escape>", lambda e: caixa.destroy())

    def _aplicar_edicao(self, linha, coluna, valor):
        r = self.resultados[linha]
        if "feito" in self.tabela.item(linha, "tags"):
            return  # já renomeado: não mexe mais
        marca_antes = r.marca
        tinha_duvida = bool(r.duvida)
        r.duvida = ""  # o usuário conferiu
        if coluna == "novo":
            partes = leitor.interpretar_nome(valor)
            if partes and partes["marca"] == "CANHOTO" and partes["nf"] and not partes["pedido"]:
                r.tipo, r.nf, r.nome_manual = "canhoto", partes["nf"], ""
            elif partes:  # seguiu o padrão MARCA_NF_x_PD_y: separa e aprende
                r.tipo = "pedido"
                r.marca, r.nf, r.pedido = partes["marca"], partes["nf"], partes["pedido"]
                r.nome_manual = ""
            else:       # nome livre: usa como está
                r.nome_manual = leitor.nome_de_arquivo_livre(valor)
        elif coluna == "marca":
            if r.tipo == "canhoto" and valor:
                r.tipo = "pedido"  # o usuário disse que não é canhoto
            if valor:
                r.marca, r.nome_manual = leitor.limpar_para_nome(valor), ""
        else:
            if r.tipo == "canhoto" and coluna == "pedido" and valor:
                r.tipo = "pedido"
            setattr(r, coluna, "".join(ch for ch in valor if ch.isdigit()))
            r.nome_manual = ""
        r.conferir()

        # Aprendizado: a marca mudou na mão (ou foi confirmada numa linha com dúvida)
        if r.tipo == "pedido" and r.marca and (r.marca != marca_antes or tinha_duvida):
            onde = leitor.aprender(r, r.marca, self.marcas)
            r.marca_aprendida = True
            outras = self._reaplicar_aprendizado(ignorar=linha)
            msg = f"Aprendido: {r.marca}"
            if r.cnpj:
                msg += f" (CNPJ {r.cnpj})"
            if outras:
                msg += f", aplicado em mais {outras} PDF(s) da lista"
            if not onde:
                msg += ". Atenção: não consegui salvar o marcas.json"
            self.lbl_status.config(text=msg)
        self._redesenhar(linha)

    # ------------------------------------------------------- abrir o PDF
    def abrir_pdf(self, linha):
        """Abre o PDF original no leitor de PDF do computador, para conferir."""
        r = self.resultados.get(linha)
        if not r or not r.arquivo.exists():
            messagebox.showwarning("Abrir PDF", "Não encontrei o arquivo. Ele foi movido ou apagado?")
            return
        try:
            if sys.platform == "win32":
                os.startfile(r.arquivo)  # noqa: S606  (abre com o programa padrão de PDF)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(r.arquivo)])
            else:
                subprocess.Popen(["xdg-open", str(r.arquivo)])
        except OSError as e:
            messagebox.showwarning("Abrir PDF", f"Não consegui abrir o PDF: {e}")

    def abrir_selecionado(self):
        selecao = self.tabela.selection()
        if not selecao:
            self.lbl_status.config(text="Selecione um arquivo na lista para abrir o PDF original.")
            return
        for linha in selecao[:5]:  # no máximo 5 de uma vez
            self.abrir_pdf(linha)

    def _reaplicar_aprendizado(self, ignorar=None) -> int:
        mudou = 0
        for linha, r in self.resultados.items():
            if linha == ignorar or r.nome_manual or "feito" in self.tabela.item(linha, "tags"):
                continue
            if leitor.aplicar_aprendizado(r, self.marcas):
                self._redesenhar(linha)
                mudou += 1
        return mudou

    def _harmonizar(self, cnpj: str):
        """
        PDFs do mesmo fornecedor (mesmo CNPJ) às vezes saem com nomes um pouco
        diferentes (ex.: CABOMAQ e CABOMAQFOREST). Usa o mais curto para todos.
        """
        if not cnpj:
            return
        linhas = [l for l, r in self.resultados.items()
                  if cnpj in (r.cnpjs or [r.cnpj]) and r.marca and r.fonte_marca == "pdf" and not r.nome_manual
                  and "feito" not in self.tabela.item(l, "tags")]
        if len(linhas) < 2:
            return
        # Se algum PDF desse CNPJ tem a empresa confirmada, ele resolve a dúvida dos outros
        confiaveis = [self.resultados[l].marca for l in linhas if not self.resultados[l].duvida]
        menor = min(confiaveis or [self.resultados[l].marca for l in linhas], key=len)
        for l in linhas:
            r = self.resultados[l]
            if r.marca != menor and r.marca.startswith(menor):
                r.marca = menor
                if confiaveis:
                    r.duvida = ""
                self._redesenhar(l)
            elif r.duvida and confiaveis and r.marca == menor:
                r.duvida = ""
                self._redesenhar(l)

    # ------------------------------------------------------ configurações
    def _ler_config(self) -> dict:
        try:
            import json
            return json.loads(ARQUIVO_CONFIG.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _mudou_config(self):
        import json
        self.cfg_online = self.var_online.get()
        self.cfg_preferencia = PREFERENCIAS.get(self.var_pref.get(), "fantasia")
        self._salvar_config(consultar_online=self.cfg_online, preferencia=self.cfg_preferencia)
        # Reaplica nos PDFs já lidos usando o que já foi consultado (sem nova consulta)
        for linha, r in self.resultados.items():
            if r.fonte_marca not in ("receita", "pdf") or r.nome_manual \
                    or "feito" in self.tabela.item(linha, "tags"):
                continue
            info = cnpj_online.do_cache(r.cnpj) if (self.cfg_online and r.cnpj) else None
            if info and r.receita_confirmada:
                r.marca, r.fonte_marca = leitor.marca_pela_receita(info, self.cfg_preferencia), "receita"
                self._redesenhar(linha)

    def _salvar_config(self, **mudancas):
        import json
        config = self._ler_config()
        config.update(mudancas)
        try:
            ARQUIVO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
            ARQUIVO_CONFIG.write_text(json.dumps(config), encoding="utf-8")
        except OSError:
            pass

    # ------------------------------------------------- login e presença
    def em_segundo_plano(self, funcao, ao_terminar):
        """Roda `funcao` sem travar a janela; depois chama ao_terminar(ok, resultado_ou_erro)."""
        def rodar():
            try:
                resultado = (True, funcao())
            except acesso.ErroAcesso as e:
                resultado = (False, e)
            except Exception as e:  # erro inesperado: mostra em vez de sumir
                resultado = (False, acesso.ErroAcesso(f"Erro inesperado: {e}"))
            self.saida.put(("tarefa", ao_terminar, resultado))
        threading.Thread(target=rodar, daemon=True).start()

    def iniciar_acesso(self):
        self.login.carregando()

        def pronto(ok, valor):
            if not ok:
                self.login.sem_conexao(str(valor))
            elif valor:
                self.login.entrar()
            else:
                self.login.primeiro_acesso()

        self.em_segundo_plano(acesso.sistema_configurado, pronto)

    def ao_logar(self, sessao: acesso.Sessao, usuario: str):
        self.sessao = sessao
        self.ultimo_usuario = usuario
        self._salvar_config(ultimo_usuario=usuario)
        self.login.esconder()
        tipo = " (administrador)" if sessao.eh_admin else ""
        self.lbl_usuario.config(text=f"{sessao.nome}{tipo}")
        if sessao.eh_admin:
            self.btn_usuarios.pack(side="right", padx=(0, 12), before=self.lbl_usuario)
        else:
            self.btn_usuarios.pack_forget()
        self.lbl_status.config(text=f"Olá, {sessao.nome.split()[0] if sessao.nome else sessao.usuario}.")
        self._agendar_presenca()

    def _agendar_presenca(self):
        if self._presenca_agendada:
            self.raiz.after_cancel(self._presenca_agendada)
        self._presenca_agendada = self.raiz.after(acesso.INTERVALO_PRESENCA * 1000, self._pulsar)

    def _pulsar(self):
        """A cada minuto: avisa que está conectado e confere se o acesso continua liberado."""
        sessao = self.sessao
        if not sessao:
            return

        def pronto(ok, valor):
            if sessao is not self.sessao:
                return  # já saiu/trocou de usuário
            if ok and not valor.get("ok"):
                self.bloquear(acesso.Sessao.explicar(valor.get("motivo", "")))
                return
            if not ok and not isinstance(valor, acesso.SemConexao):
                self.bloquear(str(valor))
                return
            if not ok:  # sem internet agora: continua e tenta de novo no próximo minuto
                self.lbl_status.config(text="Sem conexão com o servidor. Tentando de novo...")
            self._agendar_presenca()

        self.em_segundo_plano(sessao.presenca, pronto)

    def bloquear(self, aviso: str):
        """Acesso retirado ou sessão expirada: volta para a tela de login."""
        self.sessao = None
        if self._presenca_agendada:
            self.raiz.after_cancel(self._presenca_agendada)
            self._presenca_agendada = None
        if self.janela_usuarios:
            self.janela_usuarios.fechar()
        self.login.entrar(aviso=aviso)

    def sair(self):
        sessao = self.sessao
        self.bloquear("")
        if sessao:
            self.em_segundo_plano(sessao.sair, lambda ok, valor: None)

    def abrir_usuarios(self):
        if not (self.sessao and self.sessao.eh_admin):
            return
        if self.janela_usuarios:
            self.janela_usuarios.janela.lift()
            return
        self.janela_usuarios = JanelaUsuarios(self)

    def fechar(self):
        """Ao fechar a janela: avisa a saída (espera no máximo 4 s) e fecha."""
        if self.sessao:
            avisar = threading.Thread(target=self.sessao.sair, daemon=True)
            avisar.start()
            avisar.join(4)
        self.raiz.destroy()

    def abrir_marcas(self):
        """Janela para ver e apagar o que o programa aprendeu."""
        janela = tk.Toplevel(self.raiz)
        janela.title("Marcas aprendidas")
        janela.geometry("560x400")
        janela.configure(background=COR["nevoa"])
        ttk.Label(janela, text="Marcas aprendidas", font=self._fonte(13, "bold"),
                  padding=(14, 12, 14, 0)).pack(anchor="w")
        ttk.Label(janela, padding=(14, 2, 14, 10), wraplength=520, style="Discreto.TLabel",
                  text="Fornecedores que o programa já reconhece. Para ensinar um novo, "
                       "corrija a marca na tabela principal.").pack(anchor="w")
        lista = ttk.Treeview(janela, columns=("chave", "marca"), show="headings")
        lista.heading("chave", text="CNPJ / trecho da razão social")
        lista.heading("marca", text="Marca")
        lista.column("chave", width=320)
        lista.column("marca", width=160)
        lista.pack(fill="both", expand=True, padx=14)

        def preencher():
            lista.delete(*lista.get_children())
            for cnpj, marca in sorted(self.marcas["por_cnpj"].items(), key=lambda x: x[1]):
                lista.insert("", "end", values=(f"CNPJ {cnpj}", marca), tags=("por_cnpj", cnpj))
            for nome, marca in sorted(self.marcas["por_nome"].items(), key=lambda x: x[1]):
                lista.insert("", "end", values=(nome, marca), tags=("por_nome", nome))

        def remover():
            for item in lista.selection():
                tipo, chave = lista.item(item, "tags")
                self.marcas[tipo].pop(str(chave), None)
            leitor.salvar_marcas(self.marcas)
            preencher()

        botoes = ttk.Frame(janela, padding=14)
        botoes.pack(fill="x")
        ttk.Button(botoes, text="Remover selecionadas", command=remover).pack(side="left")
        ttk.Button(botoes, text="Fechar", command=janela.destroy).pack(side="right")
        preencher()

    # ---------------------------------------------------------- renomear
    def _escolher_destino(self):
        pasta = filedialog.askdirectory(title="Onde salvar as cópias renomeadas?")
        if pasta:
            self.pasta_destino = Path(pasta)
            self.lbl_destino.config(text=f"em {pasta}")
        else:
            self.modo.set("renomear")
        self._atualizar_resumo()

    @staticmethod
    def _caminho_livre(destino: Path, origem: Path) -> Path:
        """Se já existe um arquivo com esse nome, acrescenta (2), (3)..."""
        if not destino.exists() or destino.resolve() == origem.resolve():
            return destino
        n = 2
        while True:
            candidato = destino.with_name(f"{destino.stem} ({n}){destino.suffix}")
            if not candidato.exists():
                return candidato
            n += 1

    def renomear(self):
        if not self.liberado():
            return
        if self.lidos < self.enfileirados:
            messagebox.showinfo("Aguarde", "Ainda há PDFs sendo lidos.")
            return
        copiar = self.modo.get() == "copiar"
        if copiar and not self.pasta_destino:
            self._escolher_destino()
            if not self.pasta_destino:
                return

        com_duvida = [l for l, r in self.resultados.items()
                      if r.duvida and r.novo_nome() and "feito" not in self.tabela.item(l, "tags")]
        incluir_duvidas = False
        if com_duvida:
            resposta = messagebox.askyesnocancel(
                "Dúvida na empresa",
                f"{len(com_duvida)} arquivo(s) estão em vermelho: o programa não tem certeza "
                "de qual é a empresa. Abra o PDF original para conferir (duplo clique no nome "
                "do arquivo) e corrija ou confirme a marca na tabela.\n\n"
                "Sim = renomear todos mesmo assim\n"
                "Não = renomear só os que estão OK (os vermelhos ficam para conferir)\n"
                "Cancelar = não renomear nada", icon="warning")
            if resposta is None:
                return
            incluir_duvidas = resposta

        feitos, pulados, falhas = [], 0, []
        for linha, r in self.resultados.items():
            novo_nome = r.novo_nome()
            tag_atual = self.tabela.item(linha, "tags")
            if not novo_nome or "feito" in tag_atual or (r.duvida and not incluir_duvidas):
                pulados += 1
                continue
            pasta = self.pasta_destino if copiar else r.arquivo.parent
            destino = self._caminho_livre(pasta / novo_nome, r.arquivo)
            try:
                if copiar:
                    shutil.copy2(r.arquivo, destino)
                else:
                    r.arquivo.rename(destino)
                    feitos.append((destino, r.arquivo))  # (novo, antigo) para desfazer
                    r.arquivo = destino
                self._redesenhar(linha, status="Renomeado" if not copiar else "Copiado",
                                 tag="feito")
                self.tabela.set(linha, "novo", destino.name)
            except OSError as e:
                falhas.append(f"{r.arquivo.name}: {e}")
                self._redesenhar(linha, status=f"✕ {e.strerror or e}", tag="erro")

        self.ultimas_renomeacoes = feitos
        self.btn_desfazer.config(state="normal" if feitos else "disabled")
        self._atualizar_resumo()
        total_ok = sum(1 for l in self.resultados if "feito" in self.tabela.item(l, "tags"))
        msg = f"{total_ok} arquivo(s) {'copiado(s)' if copiar else 'renomeado(s)'}."
        if pulados:
            msg += f"\n{pulados} pulado(s) (já feitos, sem dados suficientes ou para conferir)."
        if falhas:
            msg += "\n\nFalhas:\n" + "\n".join(falhas[:10])
        self.lbl_status.config(text=msg.split("\n")[0])
        messagebox.showinfo("Pronto", msg)

    def desfazer(self):
        erros = []
        for novo, antigo in reversed(self.ultimas_renomeacoes):
            try:
                novo.rename(antigo)
                for linha, r in self.resultados.items():
                    if r.arquivo == novo:
                        r.arquivo = antigo
                        self._redesenhar(linha)
            except OSError as e:
                erros.append(f"{novo.name}: {e}")
        self.ultimas_renomeacoes = []
        self.btn_desfazer.config(state="disabled")
        if erros:
            messagebox.showwarning("Desfazer", "Alguns não voltaram:\n" + "\n".join(erros))
        else:
            self.lbl_status.config(text="Renomeação desfeita: os arquivos voltaram ao nome original.")
        self._atualizar_resumo()

    # ------------------------------------------------------------ outros
    def remover_selecionados(self):
        for linha in self.tabela.selection():
            self.tabela.delete(linha)
            self.resultados.pop(linha, None)
        self._atualizar_resumo()

    def limpar(self):
        for linha in self.tabela.get_children():
            self.tabela.delete(linha)
        self.resultados.clear()
        self.ultimas_renomeacoes = []
        self.btn_desfazer.config(state="disabled")
        self.lidos = self.enfileirados = 0
        self.progresso.config(value=0, maximum=1)
        self.lbl_status.config(text="")
        self._atualizar_resumo()


def main():
    if sys.platform == "win32":  # texto nítido em telas com zoom (125%, 150%...)
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    raiz = TkinterDnD.Tk() if TemDnD else tk.Tk()
    App(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
