# Renomeação sistemática de pedidos

Aplicativo de computador que lê PDFs de **pedido de compra + nota fiscal (DANFE)**, encontra a **marca (fornecedor)**, o **número da NF** e o **número do pedido**, e renomeia cada arquivo assim:

```
ARICANDUVA_NF_913477_PD_4653501.pdf
```

A marca é só o **nome principal** do fornecedor (ex.: "COMERCIAL ELETRICA ARICANDUVA LTDA" vira `ARICANDUVA`). Se o PDF não tiver NF, ela fica de fora do nome:

```
ARICANDUVA_PD_4659701.pdf
```

Funciona com PDFs digitais e também com **PDFs escaneados**, inclusive páginas escaneadas de lado, (CamScanner etc.), usando OCR que roda no próprio computador, sem internet e sem instalar nada além dos pacotes Python.

**Canhotos:** o programa também reconhece canhotos de notas fiscais emitidas pela própria FIC (a DANFE de venda que volta assinada pelo cliente) e nomeia assim:

```
CANHOTO_NF_28135.pdf
```

O número vem da chave de acesso da nota. A coluna Fornecedor mostra o cliente, para conferência.

## Como usar

1. Abra o programa.
2. Adicione os PDFs com **Adicionar PDFs**, **Adicionar pasta** ou arrastando para a janela.
3. Espere a leitura (cerca de 5 a 10 segundos por PDF escaneado).
4. Confira a tabela:
   - 🟩 verde: pronto
   - 🟨 amarelo: falta algum dado, confira
   - 🟥 vermelho: não dá para renomear
   - Dê **duplo clique** em Marca, NF, Pedido ou Novo nome para corrigir.
5. Clique em **Renomear**. Se errar, use **Desfazer**.

Se você marcar *"Salvar cópias renomeadas em outra pasta"*, os originais ficam intactos.

## Usuários, senhas e administrador

> **Login DESLIGADO desde 09/12/2026:** o programa abre direto, sem usuário e senha (`EXIGIR_LOGIN = False` no `app.py`). Para religar, troque para `True`. O texto abaixo descreve como funciona com o login ligado.

Com o login ligado, o programa só abre depois do login. Os usuários ficam no projeto Supabase **renomeador-pedidos**: as senhas são guardadas criptografadas pelo Supabase, nunca no computador.

**Primeiro acesso:** na primeira vez que o programa abrir, ele pede para criar a conta do **administrador** (nome, usuário e senha). Depois disso, essa tela não aparece mais.

**O administrador** tem o botão **Usuários e acessos**, que mostra:

- **quem está conectado agora**, em qual computador e quando deu o último sinal (o programa avisa o servidor a cada minuto);
- o **histórico**: entradas, saídas e tudo o que o administrador fez;
- os botões **Novo usuário**, **Retirar acesso** / **Devolver acesso**, **Redefinir senha**, **Tornar administrador** e **Excluir**.

Ao **retirar o acesso** de quem está com o programa aberto, a tela dessa pessoa trava em até 1 minuto e volta para o login com o aviso "Seu acesso foi retirado pelo administrador". O administrador não consegue retirar o próprio acesso nem tirar o último administrador, para nunca ficar trancado para fora.

O programa precisa de internet para entrar. Se a internet cair com o programa aberto, ele continua funcionando e volta a avisar o servidor quando a conexão voltar.

Detalhes técnicos: `acesso.py` (login e presença), `telas_acesso.py` (telas), `supabase/migrations/` (tabelas e regras de segurança) e `supabase/functions/admin-usuarios/` (ações do administrador, que rodam no servidor, onde fica a chave de serviço).

## Instalação (para rodar pelo Python)

Precisa do [Python 3.10+](https://www.python.org/downloads/). No Windows, marque "Add Python to PATH" na instalação.

```bash
pip install -r requirements.txt
python app.py
```

### Gerar o executável (Windows)

Dê dois cliques em `gerar_executavel.bat`. O programa fica em `dist\RenomeadorPedidos\`. O `marcas.json` fica ao lado do executável e pode ser editado sem gerar o programa de novo.

## Quando o programa tem dúvida sobre a empresa

A linha fica **vermelha, em negrito**, com **(?)** ao lado da marca e a mensagem *"Dúvida na empresa: abra o PDF original"*. Isso acontece quando o nome da empresa não foi confirmado por uma segunda fonte:

- não está no que o programa já aprendeu;
- não foi confirmado pela Receita (ou a Receita trouxe outra empresa);
- foi lido só no pedido e não aparece na nota fiscal, ou não deu para ler.

O que fazer: dê **duplo clique no nome do arquivo** (ou use **Abrir PDF original**), confira a empresa e corrija ou confirme a marca na tabela. O programa aprende com isso e, nos próximos PDFs desse fornecedor, não terá mais dúvida. Se outro PDF do mesmo CNPJ na lista tiver a empresa confirmada, a dúvida é resolvida sozinha.

Ao clicar em **Renomear** com linhas vermelhas, o programa pergunta se renomeia mesmo assim ou só as que estão certas.

## Como ele encontra cada informação

| Dado | Onde procura |
|---|---|
| **Pedido** | `PEDIDO DE COMPRA NR: 4653501` (pedido da FIC) |
| **NF** | 1º a chave de acesso da DANFE (44 dígitos, conferida pelo dígito verificador, então o número sai exato). 2º o `Nº 000.913.477` do cabeçalho. 3º `NF 913477` nas observações do pedido. Se não achar, a NF fica fora do nome. |
| **Marca** | 1º o que o programa já aprendeu (pelo CNPJ do fornecedor). 2º o nome oficial na Receita, consultando o CNPJ. 3º sem internet: o nome principal do campo `Cliente :` do pedido, conferido com o emitente da DANFE. |

## Consulta do CNPJ na Receita (nome sem erro)

O programa lê o CNPJ do fornecedor no PDF. Esse número é conferido pelo dígito verificador, então não sai errado. Com ele, o programa consulta a base pública da Receita Federal pela internet e usa o **nome oficial** da empresa, sem depender do OCR:

- **Nome fantasia** (padrão): ex. `JNG`. Se a empresa não tiver nome fantasia, ou se ele for só "MATRIZ"/"FILIAL", usa a razão social.
- **Razão social**: ex. "JOINING COMERCIO ELETRO-ELETRICOS LTDA" vira `JOINING`.

A coluna **Fornecedor (Receita)** mostra o nome oficial para você conferir.

- A consulta é gratuita e não precisa de cadastro. Ela usa a BrasilAPI, com CNPJ.ws e ReceitaWS de reserva.
- Cada CNPJ é consultado **uma vez só** e fica guardado no computador. Da segunda vez, funciona até sem internet.
- Sem internet, o programa usa o nome lido no PDF, como antes.
- O que você ensinou ao programa (correções) sempre tem prioridade sobre a Receita.
- **Trava de segurança:** o CNPJ pode ser lido de outro lugar do PDF, ou a consulta pode trazer outra empresa. Por isso, o nome da Receita **só é usado se também estiver escrito no PDF**. A comparação tolera pequenos erros de OCR. Se não bater, o programa mantém o nome lido no PDF, pinta a linha de amarelo com o aviso ("o CNPJ X é de Y, mas esse nome não aparece no PDF") e, ao clicar em Renomear, pergunta se renomeia os amarelos ou deixa para você conferir.
- Para desligar, desmarque **🌐 Consultar o CNPJ do fornecedor na Receita**.

Testar pelo terminal: `python cnpj_online.py 03317342000128`

## O programa aprende com as suas correções

Se a marca sair diferente do que você usa (ex.: saiu `JOINING` e vocês chamam de `JNG`):

- dê duplo clique na **Marca** e digite `JNG`, **ou**
- dê duplo clique no **Novo nome** e digite `JNG_NF_775245_PD_4652501`.

O programa guarda `CNPJ do fornecedor → JNG` no `marcas.json`. Daí em diante, todo PDF desse fornecedor já sai como `JNG`, e os outros PDFs dele que estiverem na lista são corrigidos na hora. O botão **📚 Marcas aprendidas** mostra o que ele já sabe e permite apagar.

Se você digitar no Novo nome algo fora do padrão (ex.: `Pedido Cabomaq sem nota`), o arquivo recebe exatamente esse nome, e nada é aprendido.

O `marcas.json` também pode ser editado à mão:

```json
{
  "por_cnpj": { "03317342000128": "JNG" },
  "por_nome": { "ARICANDUVA": "ARICANDUVA" }
}
```

## Trocar a logo do aplicativo

O cabeçalho do programa mostra a logo da FIC (`assets/marca_fic.jpg`). O ícone da janela e do `.exe` também usa essa logo, até existir uma logo própria do aplicativo:

1. Salve a logo nova como **`assets/icone_app.png`**, de preferência quadrada (1024×1024) e com fundo branco ou transparente.
2. Envie para o GitHub. O build roda `ferramentas/gerar_icones.py`, que tira o fundo, gera o `icone.ico` e coloca a logo no `.exe` novo.

Para gerar localmente: `pip install pillow` e `python ferramentas/gerar_icones.py`.

## Estrutura

```
app.py                 interface (tkinter)
leitor.py              leitura do PDF, OCR e extração dos dados
cnpj_online.py         consulta do CNPJ na Receita (com cache)
acesso.py              login, presença e administração de usuários (Supabase)
telas_acesso.py        telas de login, primeiro acesso e painel do administrador
supabase/              tabelas, regras de segurança e função do servidor
marcas.json            apelidos de marcas (editável)
tests/test_leitor.py   testes da extração
gerar_executavel.bat   gera o .exe com PyInstaller
assets/                logos, ícone e desenhos da interface
ferramentas/           gerar_icones.py (prepara as imagens a partir das logos)
```

Testar a extração pelo terminal, sem abrir a janela:

```bash
python leitor.py "C:\pasta\com\pdfs"
python -m pytest tests
```
