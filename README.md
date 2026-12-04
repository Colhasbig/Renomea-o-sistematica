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

## Instalação (para rodar pelo Python)

Precisa do [Python 3.10+](https://www.python.org/downloads/). No Windows, marque "Add Python to PATH" na instalação.

```bash
pip install -r requirements.txt
python app.py
```

### Gerar o executável (Windows)

Dê dois cliques em `gerar_executavel.bat`. O programa fica em `dist\RenomeadorPedidos\`. O `marcas.json` fica ao lado do executável e pode ser editado sem gerar o programa de novo.

## Como ele encontra cada informação

| Dado | Onde procura |
|---|---|
| **Pedido** | `PEDIDO DE COMPRA NR: 4653501` (pedido da FIC) |
| **NF** | 1º a chave de acesso da DANFE (44 dígitos, conferida pelo dígito verificador, então o número sai exato). 2º o `Nº 000.913.477` do cabeçalho. 3º `NF 913477` nas observações do pedido. Se não achar, a NF fica fora do nome. |
| **Marca** | 1º o que o programa já aprendeu (pelo CNPJ do fornecedor). 2º o nome principal do campo `Cliente :` do pedido, conferido com o emitente da DANFE. |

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

## Estrutura

```
app.py                 interface (tkinter)
leitor.py              leitura do PDF, OCR e extração dos dados
marcas.json            apelidos de marcas (editável)
tests/test_leitor.py   testes da extração
gerar_executavel.bat   gera o .exe com PyInstaller
```

Testar a extração pelo terminal, sem abrir a janela:

```bash
python leitor.py "C:\pasta\com\pdfs"
python -m pytest tests
```
