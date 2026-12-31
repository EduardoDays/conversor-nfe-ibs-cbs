import io
from decimal import Decimal as D
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app.danfe import gerar_danfe
from app.entrada_json import digito_verificador, json_para_xml
from app.gerador_xml import converter
from app.main import app
from app.parser import ler_nota
from app.regras import MotorRegras
from app.xml_utils import NotaInvalida, achar, achar_todos, ler_arvore, numero, texto

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
XML = (SAMPLES / "sample_nfe_antiga.xml").read_bytes()
motor = MotorRegras()


def convertido(cenario="auto", xml=XML):
    resultado = converter(xml, motor, cenario)
    return resultado, achar(ler_arvore(resultado.xml), "infNFe")


def filhos(no):
    return [f.tag.split("}")[1] for f in no]


def test_exemplo_e_realmente_antigo():
    assert b"IBSCBS" not in XML and b"<CRT>" not in XML


def test_exemplo_xml_e_o_mesmo_do_json():
    assert json_para_xml((SAMPLES / "sample_nfe.json").read_bytes()) == XML


def test_digito_verificador_da_chave():
    # chave fictícia publicada em guia de terceiros, com DV conhecido
    assert digito_verificador("3526121122233300018155001000012345173915248") == "6"


def test_crt_ausente_e_incluido_no_fim_do_emitente():
    resultado, inf = convertido()
    assert filhos(achar(inf, "emit"))[-1] == "CRT"
    assert texto(inf, "emit/CRT") == "3"
    assert any("CRT" in aviso for aviso in resultado.avisos)


def test_ordem_das_tags():
    _, inf = convertido("2027")
    cerveja = achar_todos(inf, "det")[3]
    assert filhos(achar(cerveja, "imposto")) == ["ICMS", "IPI", "PIS", "COFINS", "IS", "IBSCBS"]
    assert filhos(achar(cerveja, "imposto/IBSCBS/gIBSCBS")) == ["vBC", "gIBSUF", "gIBSMun", "vIBS", "gCBS"]
    assert filhos(cerveja)[-1] == "vItem"
    assert filhos(achar(inf, "total")) == ["ICMSTot", "ISTot", "IBSCBSTot", "vNFTot"]


def test_valores_de_2026_conferidos_na_mao():
    _, inf = convertido()
    cafeteira, arroz, mel, _ = achar_todos(inf, "det")
    # 1800,00 - ICMS 324,00 - PIS 29,70 - COFINS 136,80 = 1309,50
    g = achar(cafeteira, "imposto/IBSCBS/gIBSCBS")
    assert numero(g, "vBC") == D("1309.50")
    assert numero(g, "gIBSUF/vIBSUF") == D("1.31")
    assert numero(g, "gCBS/vCBS") == D("11.79")
    assert achar(g, "gCBS/gRed") is None
    # cesta básica: redução de 100%
    assert texto(arroz, "imposto/IBSCBS/cClassTrib") == "200003"
    assert numero(arroz, "imposto/IBSCBS/gIBSCBS/gCBS/vCBS") == 0
    # redução de 60%: 0,9% vira 0,36%
    assert texto(mel, "imposto/IBSCBS/gIBSCBS/gCBS/gRed/pAliqEfet") == "0.3600"


@pytest.mark.parametrize("cenario", ["2026", "2027"])
def test_totais_batem_com_os_itens(cenario):
    _, inf = convertido(cenario)
    itens, total = achar_todos(inf, "det"), achar(inf, "total")
    for no_item, no_total in (
        ("imposto/IBSCBS/gIBSCBS/vBC", "IBSCBSTot/vBCIBSCBS"),
        ("imposto/IBSCBS/gIBSCBS/vIBS", "IBSCBSTot/gIBS/vIBS"),
        ("imposto/IBSCBS/gIBSCBS/gCBS/vCBS", "IBSCBSTot/gCBS/vCBS"),
        ("imposto/IS/vIS", "ISTot/vIS"),
        ("vItem", "vNFTot"),
    ):
        assert sum(numero(d, no_item) for d in itens) == numero(total, no_total), no_total


def test_total_da_nota_so_muda_quando_ha_cobranca():
    _, teste = convertido("2026")
    assert numero(teste, "total/vNFTot") == numero(teste, "total/ICMSTot/vNF")
    assert achar(teste, "total/ISTot") is None
    _, cobranca = convertido("2027")
    assert numero(cobranca, "total/vNFTot") > numero(cobranca, "total/ICMSTot/vNF")


@pytest.mark.parametrize("dia, esperado", [("2026-12-30", "2026"), ("2027-02-28", "2026"), ("2027-03-01", "2027")])
def test_cenario_automatico_pela_data(dia, esperado):
    assert convertido(xml=XML.replace(b"2026-12-30", dia.encode()))[0].cenario == esperado


def test_nota_ja_convertida_nao_e_alterada():
    primeira = converter(XML, motor)
    assert converter(primeira.xml, motor).xml == primeira.xml


def test_nota_autorizada_perde_protocolo_e_assinatura():
    corpo = XML.split(b"?>", 1)[1].strip()
    assinatura = b'<Signature xmlns="http://www.w3.org/2000/09/xmldsig#"/></NFe>'
    proc = (b'<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe" versao="4.00">'
            + corpo.replace(b"</NFe>", assinatura)
            + b"<protNFe><infProt><nProt>135</nProt></infProt></protNFe></nfeProc>")
    resultado = converter(proc, motor)
    assert b"Signature" not in resultado.xml and b"nProt" not in resultado.xml
    assert len(resultado.avisos) == 3


def test_danfe_mostra_os_campos_novos():
    leitor = PdfReader(io.BytesIO(gerar_danfe(ler_nota(converter(XML, motor, "2027").xml))))
    conteudo = leitor.pages[0].extract_text()
    assert len(leitor.pages) == 1
    for trecho in ("TOTAL DO IBS / CBS / IS", "3 - REGIME NORMAL", "TIPO DE REGIME DE APURAÇÃO",
                   "[NCM 22030000] [cClassTrib 000001]", "3,52%", "FOLHA 1/1", "SEM VALOR FISCAL"):
        assert trecho in conteudo, trecho


def test_danfe_com_muitos_itens_nao_perde_nenhum():
    nota = ler_nota(converter(XML, motor).xml)
    nota.itens = nota.itens * 30
    nota.info_complementar = "observação comprida " * 300 + "FIMDOTEXTO"
    paginas = PdfReader(io.BytesIO(gerar_danfe(nota))).pages
    tudo = "".join(p.extract_text() for p in paginas)
    assert tudo.count("CAF-001:") == 30 and tudo.count("CRV-350:") == 30
    assert "FIMDOTEXTO" in tudo and f"FOLHA {len(paginas)}/{len(paginas)}" in tudo


@pytest.mark.parametrize("ruim", [
    b"oi", b"<a/>", XML.replace(b"<mod>55", b"<mod>65"), XML.replace(b"<vProd>1800.00", b"<vProd>abc"),
])
def test_entrada_invalida_da_erro_claro(ruim):
    with pytest.raises(NotaInvalida):
        converter(ruim, motor)


def test_entidade_externa_nao_e_lida(tmp_path):
    segredo = tmp_path / "segredo.txt"
    segredo.write_text("SEGREDO")
    ataque = XML.replace(b"?>", f'?><!DOCTYPE x [<!ENTITY e SYSTEM "{segredo.as_uri()}">]>'.encode(), 1)
    ataque = ataque.replace(b"VENDA DE MERCADORIA", b"&e;")
    assert b"SEGREDO" not in converter(ataque, motor).xml


@pytest.mark.parametrize("arquivo", ["sample_nfe_antiga.xml", "sample_nfe.json"])
def test_fluxo_completo_pela_api(arquivo):
    cliente = TestClient(app)
    assert cliente.get("/").status_code == 200
    resposta = cliente.post("/api/converter", files={"arquivo": (SAMPLES / arquivo).read_bytes()})
    assert resposta.status_code == 200, resposta.text
    base = f"/resultado/{resposta.json()['id']}"
    assert cliente.get(f"{base}/pdf").content.startswith(b"%PDF")
    assert b"IBSCBSTot" in cliente.get(f"{base}/xml?baixar=true").content


def test_api_devolve_422_para_arquivo_errado():
    for ruim in (b"nada", b'{"ide": {}}', b"{quebrado"):
        assert TestClient(app).post("/api/converter", files={"arquivo": ruim}).status_code == 422
