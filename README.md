# Conversor de NF-e + novo DANFE

Recebe uma NF-e 4.00 no leiaute antigo (XML ou JSON simples) e gera:

1. o XML com IBS, CBS, Imposto Seletivo e cClassTrib (NT 2025.002);
2. o DANFE A4 retrato no leiaute da NT 2026.010.

![DANFE gerado com a nota fictícia de exemplo](docs/danfe-exemplo.png)

Explicação completa, com exemplos de cálculo: [docs/Conversor-NFe-explicado.pdf](docs/Conversor-NFe-explicado.pdf)

**É um MVP de estudo.** Alíquotas de 2027, Imposto Seletivo e mapa de NCM são simulados. Não use para emitir nota real.

## Como rodar (Windows, PowerShell)

1. Instale, dentro da pasta do projeto:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python -m pip install -r requirements.txt
   ```

2. Suba o servidor:

   ```powershell
   .\.venv\Scripts\python -m uvicorn app.main:app
   ```

3. Abra <http://127.0.0.1:8000>, envie `samples/sample_nfe_antiga.xml`, clique em Converter e baixe o PDF e o XML.
   Para ver o Imposto Seletivo e o total mudando, escolha o cenário de 2027.

Testes: `.\.venv\Scripts\python -m pytest`

## Executável (sem Python)

Dois cliques em `ConversorNFe.exe`: ele liga o servidor e abre o navegador. Para desligar, feche a janela preta.
Na primeira vez ele cria `regras_tributarias.json` ao lado; edite esse arquivo para mudar as regras.

Para gerar o `.exe` de novo depois de mudar o código (sai em `dist/`):

```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --onefile --name ConversorNFe --add-data "app/templates;app/templates" --add-data "config;config" --add-data "samples;samples" iniciar.py
```

## Pastas

```
iniciar.py        ponto de entrada do .exe
app/
  caminhos.py      onde ficam os arquivos, com Python ou no .exe
  main.py          API e tela
  entrada_json.py  JSON simples -> NF-e antiga
  gerador_xml.py   NF-e antiga -> NF-e com IBS/CBS/IS
  regras.py        NCM -> cClassTrib, alíquotas e cálculo
  parser.py        XML -> objetos Python
  danfe.py         objetos -> PDF
  xml_utils.py     funções de XML e de arredondamento
config/regras_tributarias.json   regras editáveis, sem mexer no código
samples/                         notas fictícias
docs/                            PDF explicativo e imagem do DANFE
tests/
```

## Decisões

- **ReportLab no lugar de WeasyPrint:** o WeasyPrint precisa de bibliotecas nativas que não vêm com o pip no Windows.
- **Decimal, nunca float:** float erra centavos.
- **O DANFE é desenhado a partir do XML final:** assim o papel não mostra nada que não esteja no XML.
- **Assinatura e protocolo são removidos:** mudar o conteúdo invalida os dois. O XML novo precisa ser assinado e transmitido.
- **Base do IBS/CBS:** valor da operação menos ICMS, FCP, PIS, COFINS e ISS, mais o IS. A regra UB16-10, que validava a soma, foi removida pela NT 2026.008.
- **Total da nota:** em 2026 os tributos novos não somam. No cenário de 2027 somam, como simulação.

## Limites conhecidos

- O XML não foi validado com o XSD oficial nem com a SEFAZ.
- O leiaute do DANFE foi feito com base em guias de terceiros sobre a NT 2026.010, não no PDF oficial.
- A classificação usa só o NCM. Na vida real depende também do tipo de operação e do destinatário.
- Não trata tributação monofásica, diferimento, compra governamental, IS por unidade nem contingência.
- A tela usa o Tailwind por CDN: sem internet ela funciona, mas sem estilo.

## Créditos

Projeto de Eduardo Dias, desenvolvido com apoio do Claude Code.
