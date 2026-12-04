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

import queue
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import cnpj_online
import leitor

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


class App:
    def __init__(self, raiz: tk.Tk):
        self.raiz = raiz
        raiz.title("Renomeador de Pedidos")
        raiz.geometry("1220x580")
        raiz.minsize(800, 400)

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

        self._montar_tela()
        threading.Thread(target=self._trabalhador, daemon=True).start()
        self._conferir_saida()

    # ------------------------------------------------------------------ tela
    def _montar_tela(self):
        estilo = ttk.Style()
        estilo.configure("Treeview", rowheight=24)

        barra = ttk.Frame(self.raiz, padding=(10, 10, 10, 4))
        barra.pack(fill="x")
        ttk.Button(barra, text="➕ Adicionar PDFs", command=self.escolher_arquivos).pack(side="left")
        ttk.Button(barra, text="📁 Adicionar pasta", command=self.escolher_pasta).pack(side="left", padx=6)
        ttk.Button(barra, text="🗑 Limpar lista", command=self.limpar).pack(side="left")
        ttk.Button(barra, text="📚 Marcas aprendidas", command=self.abrir_marcas).pack(side="left", padx=6)
        self.btn_desfazer = ttk.Button(barra, text="↩ Desfazer", command=self.desfazer, state="disabled")
        self.btn_desfazer.pack(side="right")
        self.btn_renomear = ttk.Button(barra, text="✔ Renomear", command=self.renomear)
        self.btn_renomear.pack(side="right", padx=6)

        opcoes = ttk.Frame(self.raiz, padding=(10, 0, 10, 4))
        opcoes.pack(fill="x")
        ttk.Radiobutton(opcoes, text="Renomear os arquivos originais", value="renomear",
                        variable=self.modo).pack(side="left")
        ttk.Radiobutton(opcoes, text="Salvar cópias renomeadas em outra pasta", value="copiar",
                        variable=self.modo, command=self._escolher_destino).pack(side="left", padx=12)
        self.lbl_destino = ttk.Label(opcoes, text="", foreground="#555")
        self.lbl_destino.pack(side="left")

        receita = ttk.Frame(self.raiz, padding=(10, 0, 10, 6))
        receita.pack(fill="x")
        ttk.Checkbutton(receita, text="🌐 Consultar o CNPJ do fornecedor na Receita (precisa de internet)",
                        variable=self.var_online, command=self._mudou_config).pack(side="left")
        ttk.Label(receita, text="   Marca pela Receita:").pack(side="left")
        escolha = ttk.Combobox(receita, textvariable=self.var_pref, values=list(PREFERENCIAS),
                               state="readonly", width=14)
        escolha.pack(side="left", padx=4)
        escolha.bind("<<ComboboxSelected>>", lambda e: self._mudou_config())

        quadro = ttk.Frame(self.raiz, padding=(10, 0, 10, 0))
        quadro.pack(fill="both", expand=True)
        self.tabela = ttk.Treeview(quadro, columns=COLUNAS, show="headings", selectmode="extended")
        for c in COLUNAS:
            self.tabela.heading(c, text=TITULOS[c])
            self.tabela.column(c, width=LARGURAS[c], anchor="w")
        rolagem = ttk.Scrollbar(quadro, orient="vertical", command=self.tabela.yview)
        self.tabela.configure(yscrollcommand=rolagem.set)
        self.tabela.pack(side="left", fill="both", expand=True)
        rolagem.pack(side="right", fill="y")

        self.tabela.tag_configure("ok", background="#e8f6ec")
        self.tabela.tag_configure("revisar", background="#fff6d6")
        self.tabela.tag_configure("erro", background="#fde4e4")
        self.tabela.tag_configure("feito", background="#dfe9fb")
        self.tabela.bind("<Double-1>", self._editar_celula)
        self.tabela.bind("<Delete>", lambda e: self.remover_selecionados())

        rodape = ttk.Frame(self.raiz, padding=10)
        rodape.pack(fill="x")
        self.progresso = ttk.Progressbar(rodape, mode="determinate", length=220)
        self.progresso.pack(side="right")
        dica = ("Arraste PDFs para a janela ou use os botões. "
                "Duplo clique numa célula para corrigir: o programa aprende a marca.")
        if not TemDnD:
            dica = "Use os botões para adicionar PDFs. Duplo clique numa célula para corrigir."
        self.lbl_status = ttk.Label(rodape, text=dica)
        self.lbl_status.pack(side="left")

        if TemDnD:
            self.raiz.drop_target_register(DND_FILES)
            self.raiz.dnd_bind("<<Drop>>", self._soltar_arquivos)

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

    def adicionar(self, caminhos):
        ja_na_lista = {str(r.arquivo) for r in self.resultados.values()}
        novos = 0
        for c in caminhos:
            p = Path(c)
            if p.suffix.lower() != ".pdf" or str(p) in ja_na_lista:
                continue
            ja_na_lista.add(str(p))
            linha = self.tabela.insert("", "end", values=(p.name, "", "", "", "", "⏳ Na fila..."))
            self.resultados[linha] = leitor.Resultado(arquivo=p)
            self.fila.put(linha)
            novos += 1
        if novos:
            if self.lidos >= self.enfileirados:  # nova leva: zera a barra
                self.lidos = self.enfileirados = 0
            self.enfileirados += novos
            self.progresso.config(maximum=self.enfileirados, value=self.lidos)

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
                if tipo == "lendo":
                    self._atualizar_status(linha, "🔎 Lendo...")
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
        restantes = self.fila.qsize()
        self.lbl_status.config(text=f"Lendo... faltam {restantes}" if restantes else
                               "Leitura concluída. Confira a tabela e clique em Renomear.")

    def _redesenhar(self, linha, status: str | None = None, tag: str | None = None):
        r = self.resultados[linha]
        novo = r.novo_nome()
        if status is None:
            if r.erro and not novo:
                status, tag = f"❌ {r.erro}", "erro"
            elif r.erro:
                status, tag = f"⚠ {r.erro}", "revisar"
            elif r.aviso:
                status, tag = f"⚠ {r.aviso}", "revisar"
            elif r.nome_manual:
                status, tag = "✓ Nome digitado", "ok"
            else:
                status = "✓ Pronto" + (" (sem NF)" if not r.nf else "")
                status += {"aprendida": " · marca aprendida", "receita": " · Receita"}.get(r.fonte_marca, "")
                if r.fonte_marca == "pdf" and self.cfg_online and r.cnpj:
                    status += " · sem consulta (internet?)"
                tag = "ok"
        fantasia = r.receita_fantasia
        if leitor.normalizar(fantasia).strip() in leitor.FANTASIAS_INUTEIS:
            fantasia = ""  # "MATRIZ", "FILIAL"... não ajudam
        fornecedor = f"{fantasia} ({r.receita_razao})" if fantasia and r.receita_razao \
            else (fantasia or r.receita_razao)
        if fornecedor and not r.receita_confirmada:
            fornecedor = "⚠ " + fornecedor
        self.tabela.item(linha, values=(r.arquivo.name, r.marca, r.nf, r.pedido,
                                        fornecedor or "—", novo, status), tags=(tag,))

    # ----------------------------------------------------- edição manual
    def _editar_celula(self, evento):
        linha = self.tabela.identify_row(evento.y)
        coluna = self.tabela.identify_column(evento.x)
        if not linha or not coluna:
            return
        nome_coluna = COLUNAS[int(coluna[1:]) - 1]
        if nome_coluna not in EDITAVEIS:
            return
        x, y, larg, alt = self.tabela.bbox(linha, coluna)
        caixa = ttk.Entry(self.tabela)
        caixa.insert(0, self.tabela.set(linha, nome_coluna))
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
        r.aviso = ""  # o usuário mexeu: considera conferido
        if coluna == "novo":
            partes = leitor.interpretar_nome(valor)
            if partes:  # seguiu o padrão MARCA_NF_x_PD_y: separa e aprende
                r.marca, r.nf, r.pedido = partes["marca"], partes["nf"], partes["pedido"]
                r.nome_manual = ""
            else:       # nome livre: usa como está
                r.nome_manual = leitor.nome_de_arquivo_livre(valor)
        elif coluna == "marca":
            r.marca, r.nome_manual = leitor.limpar_para_nome(valor), ""
        else:
            setattr(r, coluna, "".join(ch for ch in valor if ch.isdigit()))
            r.nome_manual = ""
        r.conferir()

        # Aprendizado: a marca mudou na mão => guarda para o fornecedor
        if r.marca and r.marca != marca_antes:
            onde = leitor.aprender(r, r.marca, self.marcas)
            r.marca_aprendida = True
            outras = self._reaplicar_aprendizado(ignorar=linha)
            msg = f"Aprendido: {r.marca}"
            if r.cnpj:
                msg += f" (CNPJ {r.cnpj})"
            if outras:
                msg += f" · aplicado em mais {outras} PDF(s) da lista"
            if not onde:
                msg += " · ATENÇÃO: não consegui salvar o marcas.json"
            self.lbl_status.config(text=msg)
        self._redesenhar(linha)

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
        menor = min((self.resultados[l].marca for l in linhas), key=len)
        for l in linhas:
            r = self.resultados[l]
            if r.marca != menor and r.marca.startswith(menor):
                r.marca = menor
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
        try:
            ARQUIVO_CONFIG.parent.mkdir(parents=True, exist_ok=True)
            ARQUIVO_CONFIG.write_text(json.dumps({"consultar_online": self.cfg_online,
                                                  "preferencia": self.cfg_preferencia}), encoding="utf-8")
        except OSError:
            pass
        # Reaplica nos PDFs já lidos usando o que já foi consultado (sem nova consulta)
        for linha, r in self.resultados.items():
            if r.fonte_marca not in ("receita", "pdf") or r.nome_manual \
                    or "feito" in self.tabela.item(linha, "tags"):
                continue
            info = cnpj_online.do_cache(r.cnpj) if (self.cfg_online and r.cnpj) else None
            if info and r.receita_confirmada:
                r.marca, r.fonte_marca = leitor.marca_pela_receita(info, self.cfg_preferencia), "receita"
                self._redesenhar(linha)

    def abrir_marcas(self):
        """Janela para ver e apagar o que o programa aprendeu."""
        janela = tk.Toplevel(self.raiz)
        janela.title("Marcas aprendidas")
        janela.geometry("520x360")
        ttk.Label(janela, padding=8, wraplength=500, text="Fornecedores que o programa já reconhece. "
                  "Para ensinar um novo, corrija a marca na tabela.").pack(anchor="w")
        lista = ttk.Treeview(janela, columns=("chave", "marca"), show="headings")
        lista.heading("chave", text="CNPJ / trecho da razão social")
        lista.heading("marca", text="Marca")
        lista.column("chave", width=320)
        lista.column("marca", width=160)
        lista.pack(fill="both", expand=True, padx=8)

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

        botoes = ttk.Frame(janela, padding=8)
        botoes.pack(fill="x")
        ttk.Button(botoes, text="Remover selecionadas", command=remover).pack(side="left")
        ttk.Button(botoes, text="Fechar", command=janela.destroy).pack(side="right")
        preencher()

    # ---------------------------------------------------------- renomear
    def _escolher_destino(self):
        pasta = filedialog.askdirectory(title="Onde salvar as cópias renomeadas?")
        if pasta:
            self.pasta_destino = Path(pasta)
            self.lbl_destino.config(text=f"→ {pasta}")
        else:
            self.modo.set("renomear")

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
        if self.lidos < self.enfileirados:
            messagebox.showinfo("Aguarde", "Ainda há PDFs sendo lidos.")
            return
        copiar = self.modo.get() == "copiar"
        if copiar and not self.pasta_destino:
            self._escolher_destino()
            if not self.pasta_destino:
                return

        com_aviso = [l for l, r in self.resultados.items()
                     if r.aviso and r.novo_nome() and "feito" not in self.tabela.item(l, "tags")]
        incluir_avisos = True
        if com_aviso:
            resposta = messagebox.askyesnocancel(
                "Conferir antes",
                f"{len(com_aviso)} arquivo(s) estão em amarelo: o nome do fornecedor na "
                "Receita não bate com o que está escrito no PDF.\n\n"
                "Sim = renomear todos mesmo assim\n"
                "Não = renomear só os que estão OK (os amarelos ficam para você conferir)\n"
                "Cancelar = não renomear nada")
            if resposta is None:
                return
            incluir_avisos = resposta

        feitos, pulados, falhas = [], 0, []
        for linha, r in self.resultados.items():
            novo_nome = r.novo_nome()
            tag_atual = self.tabela.item(linha, "tags")
            if not novo_nome or "feito" in tag_atual or (r.aviso and not incluir_avisos):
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
                self._redesenhar(linha, status="✔ Renomeado" if not copiar else "✔ Copiado",
                                 tag="feito")
                self.tabela.set(linha, "novo", destino.name)
            except OSError as e:
                falhas.append(f"{r.arquivo.name}: {e}")
                self._redesenhar(linha, status=f"❌ {e.strerror or e}", tag="erro")

        self.ultimas_renomeacoes = feitos
        self.btn_desfazer.config(state="normal" if feitos else "disabled")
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

    # ------------------------------------------------------------ outros
    def remover_selecionados(self):
        for linha in self.tabela.selection():
            self.tabela.delete(linha)
            self.resultados.pop(linha, None)

    def limpar(self):
        for linha in self.tabela.get_children():
            self.tabela.delete(linha)
        self.resultados.clear()
        self.ultimas_renomeacoes = []
        self.btn_desfazer.config(state="disabled")
        self.lidos = self.enfileirados = 0
        self.progresso.config(value=0, maximum=1)


def main():
    raiz = TkinterDnD.Tk() if TemDnD else tk.Tk()
    App(raiz)
    raiz.mainloop()


if __name__ == "__main__":
    main()
