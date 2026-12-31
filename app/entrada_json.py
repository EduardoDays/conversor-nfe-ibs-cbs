"""Transforma um JSON simples em NF-e 4.00 no leiaute antigo.

emit, dest, transp, cobr e pag usam os nomes das tags da NF-e e na mesma ordem dela.
O XML gerado segue pelo mesmo caminho de um XML enviado pelo usuário.
"""
import json
from decimal import Decimal, InvalidOperation

from lxml import etree

from .xml_utils import NS, NotaInvalida, criar, criar_de_dict, dinheiro, serializar


def digito_verificador(chave43: str) -> str:
    """Módulo 11 com pesos de 2 a 9. ord()-48 também atende o CNPJ com letras."""
    soma = sum((ord(c) - 48) * (2 + i % 8) for i, c in enumerate(reversed(chave43)))
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def _dec(dados: dict, campo: str) -> Decimal:
    return Decimal(str(dados.get(campo, "0")))


def _item(inf, n: int, item: dict, tot: dict) -> None:
    det = criar(inf, "det")
    det.set("nItem", str(n))
    qtd, unit, desc = _dec(item, "qCom"), _dec(item, "vUnCom"), _dec(item, "vDesc")
    v_prod = dinheiro(qtd * unit)
    prod = {
        "cProd": item["cProd"], "cEAN": "SEM GTIN", "xProd": item["xProd"], "NCM": item["NCM"],
        "CFOP": item["CFOP"], "uCom": item["uCom"], "qCom": f"{qtd:.4f}", "vUnCom": f"{unit:.4f}",
        "vProd": v_prod, "cEANTrib": "SEM GTIN", "uTrib": item["uCom"], "qTrib": f"{qtd:.4f}",
        "vUnTrib": f"{unit:.4f}",
    }
    if desc:
        prod["vDesc"] = dinheiro(desc)
    prod["indTot"] = "1"
    criar_de_dict(criar(det, "prod"), prod)

    imposto = criar(det, "imposto")
    base = v_prod - dinheiro(desc)
    orig, p_icms = str(item.get("orig", "0")), _dec(item, "pICMS")
    icms = criar(imposto, "ICMS")
    if p_icms:
        v_icms = dinheiro(base * p_icms / 100)
        criar_de_dict(criar(icms, "ICMS00"), {
            "orig": orig, "CST": "00", "modBC": "3", "vBC": base, "pICMS": f"{p_icms:.4f}", "vICMS": v_icms,
        })
        tot["vBC"] += base
        tot["vICMS"] += v_icms
    else:
        criar_de_dict(criar(icms, "ICMS40"), {"orig": orig, "CST": "40"})

    p_ipi = _dec(item, "pIPI")
    if p_ipi:
        v_ipi = dinheiro(base * p_ipi / 100)
        criar_de_dict(criar(imposto, "IPI"), {"cEnq": "999", "IPITrib": {
            "CST": "50", "vBC": base, "pIPI": f"{p_ipi:.4f}", "vIPI": v_ipi,
        }})
        tot["vIPI"] += v_ipi

    for nome in ("PIS", "COFINS"):
        aliq = _dec(item, f"p{nome}")
        grupo = criar(imposto, nome)
        if aliq:
            valor = dinheiro(base * aliq / 100)
            criar_de_dict(criar(grupo, f"{nome}Aliq"), {
                "CST": "01", "vBC": base, f"p{nome}": f"{aliq:.4f}", f"v{nome}": valor,
            })
            tot[f"v{nome}"] += valor
        else:
            criar_de_dict(criar(grupo, f"{nome}NT"), {"CST": "06"})
    if item.get("infAdProd"):
        criar(det, "infAdProd", item["infAdProd"])
    tot["vProd"] += v_prod
    tot["vDesc"] += dinheiro(desc)


def json_para_xml(conteudo: bytes) -> bytes:
    try:
        dados = json.loads(conteudo)
        return _montar(dados)
    except json.JSONDecodeError as erro:
        raise NotaInvalida(f"JSON inválido na linha {erro.lineno}: {erro.msg}") from erro
    except KeyError as erro:
        raise NotaInvalida(f"Falta o campo {erro} no JSON.") from erro
    except (InvalidOperation, TypeError, AttributeError, ValueError) as erro:
        raise NotaInvalida("O JSON tem um campo com tipo ou número inválido.") from erro


def _montar(dados: dict) -> bytes:
    ide, emit = dados["ide"], dados["emit"]
    if not dados["itens"]:
        raise NotaInvalida("O JSON não tem itens.")
    emissao = ide["dhEmi"]
    documento = str(emit["CNPJ"]).zfill(14)
    chave = (
        f"{ide['cUF']}{emissao[2:4]}{emissao[5:7]}{documento}55"
        f"{int(ide['serie']):03d}{int(ide['nNF']):09d}1{int(ide['cNF']):08d}"
    )
    if len(chave) != 43:
        raise NotaInvalida("Não deu para montar a chave: confira cUF, dhEmi, CNPJ, série e número.")
    dv = digito_verificador(chave)

    nfe = etree.Element(f"{{{NS}}}NFe", nsmap={None: NS})
    inf = criar(nfe, "infNFe")
    inf.set("versao", "4.00")
    inf.set("Id", f"NFe{chave}{dv}")
    criar_de_dict(criar(inf, "ide"), {
        "cUF": ide["cUF"], "cNF": f"{int(ide['cNF']):08d}", "natOp": ide["natOp"], "mod": "55",
        "serie": ide["serie"], "nNF": ide["nNF"], "dhEmi": emissao, "tpNF": ide.get("tpNF", "1"),
        "idDest": ide.get("idDest", "1"), "cMunFG": emit["enderEmit"]["cMun"], "tpImp": "1",
        "tpEmis": "1", "cDV": dv, "tpAmb": ide.get("tpAmb", "2"), "finNFe": "1", "indFinal": "0",
        "indPres": "9", "indIntermed": "0", "procEmi": "0", "verProc": "conversor-1.0",
    })
    criar_de_dict(criar(inf, "emit"), emit)
    criar_de_dict(criar(inf, "dest"), dados["dest"])

    tot = {c: Decimal("0.00") for c in ("vBC", "vICMS", "vProd", "vDesc", "vIPI", "vPIS", "vCOFINS")}
    for n, item in enumerate(dados["itens"], 1):
        _item(inf, n, item, tot)

    icms_tot = dict.fromkeys((
        "vBC", "vICMS", "vICMSDeson", "vFCP", "vBCST", "vST", "vFCPST", "vFCPSTRet", "vProd",
        "vFrete", "vSeg", "vDesc", "vII", "vIPI", "vIPIDevol", "vPIS", "vCOFINS", "vOutro",
    ), "0.00") | tot
    icms_tot["vNF"] = tot["vProd"] - tot["vDesc"] + tot["vIPI"]
    criar_de_dict(criar(criar(inf, "total"), "ICMSTot"), icms_tot)
    criar_de_dict(criar(inf, "transp"), dados.get("transp", {"modFrete": "9"}))
    if "cobr" in dados:
        criar_de_dict(criar(inf, "cobr"), dados["cobr"])
    criar_de_dict(criar(inf, "pag"), dados.get("pag", {"detPag": {"tPag": "90", "vPag": "0.00"}}))
    if dados.get("infCpl"):
        criar(criar(inf, "infAdic"), "infCpl", dados["infCpl"])
    return serializar(nfe)
