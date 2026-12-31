"""API e tela web. Rode com: python -m uvicorn app.main:app"""
import logging
import re
import uuid
from collections import OrderedDict

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.templating import Jinja2Templates

from .caminhos import RECURSOS
from .danfe import gerar_danfe
from .entrada_json import json_para_xml
from .gerador_xml import converter
from .parser import ler_nota
from .regras import MotorRegras
from .xml_utils import NotaInvalida

TAMANHO_MAXIMO = 5 * 1024 * 1024
MAXIMO_GUARDADO = 30

app = FastAPI(title="Conversor NF-e + novo DANFE")
templates = Jinja2Templates(directory=RECURSOS / "app" / "templates")
# Fica só na memória: nenhuma nota é gravada em disco, e tudo some ao fechar o servidor.
resultados: OrderedDict[str, tuple[str, bytes, bytes]] = OrderedDict()


@app.get("/")
def pagina(request: Request):
    return templates.TemplateResponse(request, "index.html", {"cenarios": MotorRegras().config["cenarios"]})


@app.get("/exemplo/{formato}")
def exemplo(formato: str):
    nomes = {"xml": "sample_nfe_antiga.xml", "json": "sample_nfe.json"}
    if formato not in nomes:
        raise HTTPException(404, "Exemplo não encontrado.")
    return FileResponse(RECURSOS / "samples" / nomes[formato], filename=nomes[formato])


@app.post("/api/converter")
def converter_nota(arquivo: UploadFile = File(...), cenario: str = Form("auto")):
    conteudo = arquivo.file.read(TAMANHO_MAXIMO + 1)
    if len(conteudo) > TAMANHO_MAXIMO:
        raise HTTPException(413, "O arquivo passa de 5 MB.")
    try:
        conteudo = conteudo.removeprefix(b"\xef\xbb\xbf")
        if conteudo.lstrip().startswith(b"{"):
            conteudo = json_para_xml(conteudo)
        # As regras são lidas a cada conversão: editou o JSON, já vale na próxima.
        conversao = converter(conteudo, MotorRegras(), cenario)
        nota = ler_nota(conversao.xml)
        pdf = gerar_danfe(nota)
    except NotaInvalida as erro:
        raise HTTPException(422, str(erro)) from erro
    except Exception as erro:
        logging.exception("Falha inesperada na conversão")
        raise HTTPException(500, "Erro inesperado. Veja o detalhe no terminal do servidor.") from erro

    codigo = uuid.uuid4().hex
    resultados[codigo] = (re.sub(r"\W", "", nota.chave), conversao.xml, pdf)
    while len(resultados) > MAXIMO_GUARDADO:
        resultados.popitem(last=False)

    totais = nota.totais
    return {
        "id": codigo, "cenario": conversao.cenario, "avisos": conversao.avisos,
        "numero": nota.numero, "emitente": nota.emitente.nome, "crt": nota.emitente.crt,
        "totais": {tag: str(totais[tag]) for tag in
                   ("vNF", "vBCIBSCBS", "vCBS", "vIBSUF", "vIBSMun", "vIS", "total_nota")},
    }


@app.get("/resultado/{codigo}/{formato}")
def baixar(codigo: str, formato: str, baixar: bool = False):
    if codigo not in resultados or formato not in ("xml", "pdf"):
        raise HTTPException(404, "Resultado não encontrado. Converta a nota de novo.")
    chave, xml, pdf = resultados[codigo]
    conteudo, tipo = (xml, "application/xml") if formato == "xml" else (pdf, "application/pdf")
    nome = f"{chave}-ibscbs.xml" if formato == "xml" else f"DANFE-{chave}.pdf"
    modo = "attachment" if baixar else "inline"
    return Response(conteudo, media_type=tipo, headers={"Content-Disposition": f'{modo}; filename="{nome}"'})
