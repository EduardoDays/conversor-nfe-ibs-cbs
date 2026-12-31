"""Lê uma NF-e (antiga ou já com IBS/CBS) e devolve objetos simples de Python."""
from dataclasses import dataclass
from decimal import Decimal

from .xml_utils import NotaInvalida, achar, achar_todos, ler_arvore, numero, texto

ZERO = Decimal(0)


@dataclass
class Participante:
    nome: str
    documento: str
    ie: str
    ie_st: str
    crt: str
    endereco: str
    bairro: str
    municipio: str
    uf: str
    cep: str
    fone: str


@dataclass
class ValorTributo:
    """Uma linha da tabela de itens. base é None quando já aparece em outra linha."""
    aliquota: Decimal
    valor: Decimal
    base: Decimal | None = None


@dataclass
class Item:
    codigo: str
    descricao: str
    info: str
    ncm: str
    cfop: str
    cst: str
    unidade: str
    quantidade: Decimal
    valor_unitario: Decimal
    valor_total: Decimal
    cclasstrib: str
    tributos: dict[str, ValorTributo]  # chaves: ICMS, IPI, IBS UF, IBS MUN, CBS, IS


@dataclass
class Nota:
    chave: str
    numero: str
    serie: str
    natureza: str
    emissao: str
    saida: str
    entrada: bool
    homologacao: bool
    protocolo: str
    emitente: Participante
    destinatario: Participante
    itens: list[Item]
    totais: dict[str, Decimal]
    tem_ibscbs: bool
    fatura: dict[str, str]
    duplicatas: list[tuple[str, str, Decimal]]
    transporte: dict[str, str]
    info_complementar: str
    info_fisco: str


def _participante(no, grupo_endereco: str) -> Participante:
    end = achar(no, grupo_endereco)
    rua = ", ".join(filter(None, (texto(end, t) for t in ("xLgr", "nro", "xCpl"))))
    return Participante(
        nome=texto(no, "xNome"),
        documento=texto(no, "CNPJ") or texto(no, "CPF") or texto(no, "idEstrangeiro"),
        ie=texto(no, "IE"), ie_st=texto(no, "IEST"), crt=texto(no, "CRT"),
        endereco=rua, bairro=texto(end, "xBairro"), municipio=texto(end, "xMun"),
        uf=texto(end, "UF"), cep=texto(end, "CEP"), fone=texto(end, "fone"),
    )


def _tributos(imposto) -> dict[str, ValorTributo]:
    achados: dict[str, ValorTributo] = {}
    if achar(imposto, "ICMS/*/vICMS") is not None:
        achados["ICMS"] = ValorTributo(
            numero(imposto, "ICMS/*/pICMS"), numero(imposto, "ICMS/*/vICMS"), numero(imposto, "ICMS/*/vBC"))
    if achar(imposto, "IPI/IPITrib") is not None:
        achados["IPI"] = ValorTributo(
            numero(imposto, "IPI/IPITrib/pIPI"), numero(imposto, "IPI/IPITrib/vIPI"),
            numero(imposto, "IPI/IPITrib/vBC"))
    grupo = achar(imposto, "IBSCBS/gIBSCBS")
    if grupo is not None:
        base = numero(grupo, "vBC")
        for rotulo, tag in (("CBS", "CBS"), ("IBS UF", "IBSUF"), ("IBS MUN", "IBSMun")):
            no = achar(grupo, f"g{tag}")
            # Com redução, o DANFE mostra a alíquota efetiva.
            caminho = "gRed/pAliqEfet" if achar(no, "gRed") is not None else f"p{tag}"
            achados[rotulo] = ValorTributo(numero(no, caminho), numero(no, f"v{tag}"), base)
    if achar(imposto, "IS/vIS") is not None:
        achados["IS"] = ValorTributo(
            numero(imposto, "IS/pIS"), numero(imposto, "IS/vIS"), numero(imposto, "IS/vBCIS"))
    return achados


def _item(det) -> Item:
    prod, imposto = achar(det, "prod"), achar(det, "imposto")
    situacao = texto(imposto, "ICMS/*/CST") or texto(imposto, "ICMS/*/CSOSN")
    return Item(
        codigo=texto(prod, "cProd"), descricao=texto(prod, "xProd"), info=texto(det, "infAdProd"),
        ncm=texto(prod, "NCM"), cfop=texto(prod, "CFOP"),
        cst=texto(imposto, "ICMS/*/orig") + situacao,
        unidade=texto(prod, "uCom"), quantidade=numero(prod, "qCom"),
        valor_unitario=numero(prod, "vUnCom"), valor_total=numero(prod, "vProd"),
        cclasstrib=texto(imposto, "IBSCBS/cClassTrib"), tributos=_tributos(imposto),
    )


def _totais(total) -> dict[str, Decimal]:
    icms = achar(total, "ICMSTot")
    valores = {tag: numero(icms, tag) for tag in (
        "vBC", "vICMS", "vBCST", "vST", "vProd", "vFrete", "vSeg", "vDesc", "vOutro", "vIPI", "vNF",
        "vFCP", "vFCPST", "vFCPUFDest", "vICMSUFDest", "vICMSMono", "vICMSMonoReten",
    )}
    novo = achar(total, "IBSCBSTot")
    valores |= {
        "vBCIBSCBS": numero(novo, "vBCIBSCBS"),
        "vIBSUF": numero(novo, "gIBS/gIBSUF/vIBSUF"),
        "vIBSMun": numero(novo, "gIBS/gIBSMun/vIBSMun"),
        "vCBS": numero(novo, "gCBS/vCBS"),
        "vIS": numero(total, "ISTot/vIS"),
    }
    for tag in ("vIBSMono", "vCBSMono", "vIBSMonoReten", "vCBSMonoReten"):
        valores[tag] = numero(novo, f"gMono/{tag}")
    for tag in ("vServ", "vBC", "vISS"):
        valores[f"ISSQN_{tag}"] = numero(total, f"ISSQNtot/{tag}")
    tem_total_novo = achar(total, "vNFTot") is not None
    valores["total_nota"] = numero(total, "vNFTot") if tem_total_novo else valores["vNF"]
    return valores


def ler_nota(conteudo: bytes) -> Nota:
    raiz = ler_arvore(conteudo)
    inf = achar(raiz, "NFe/infNFe")
    if inf is None:
        inf = achar(raiz, "infNFe")
    if inf is None:
        raise NotaInvalida("Não encontrei o grupo infNFe.")

    protocolo = texto(raiz, "protNFe/infProt/nProt")
    if protocolo:
        protocolo += " - " + texto(raiz, "protNFe/infProt/dhRecbto").replace("T", " ")[:19]

    transp = achar(inf, "transp")
    transporte = {tag: texto(transp, f"transporta/{tag}")
                  for tag in ("CNPJ", "CPF", "xNome", "IE", "xEnder", "xMun", "UF")}
    transporte |= {"placa": texto(transp, "veicTransp/placa"), "placa_uf": texto(transp, "veicTransp/UF"),
                   "RNTC": texto(transp, "veicTransp/RNTC")}
    transporte |= {tag: texto(transp, f"vol/{tag}")
                   for tag in ("qVol", "esp", "marca", "nVol", "pesoB", "pesoL")}
    tem_transporte = any(transporte.values())
    transporte["modFrete"] = texto(transp, "modFrete")

    fat = achar(inf, "cobr/fat")
    return Nota(
        chave=(inf.get("Id") or "").removeprefix("NFe"),
        numero=texto(inf, "ide/nNF"), serie=texto(inf, "ide/serie"), natureza=texto(inf, "ide/natOp"),
        emissao=texto(inf, "ide/dhEmi"), saida=texto(inf, "ide/dhSaiEnt"),
        entrada=texto(inf, "ide/tpNF") == "0", homologacao=texto(inf, "ide/tpAmb") == "2",
        protocolo=protocolo,
        emitente=_participante(achar(inf, "emit"), "enderEmit"),
        destinatario=_participante(achar(inf, "dest"), "enderDest"),
        itens=[_item(det) for det in achar_todos(inf, "det")],
        totais=_totais(achar(inf, "total")),
        tem_ibscbs=achar(inf, "total/IBSCBSTot") is not None,
        fatura={} if fat is None else {t: texto(fat, t) for t in ("nFat", "vOrig", "vDesc", "vLiq")},
        duplicatas=[(texto(d, "nDup"), texto(d, "dVenc"), numero(d, "vDup"))
                    for d in achar_todos(inf, "cobr/dup")],
        transporte=transporte if tem_transporte else {},
        info_complementar=texto(inf, "infAdic/infCpl"), info_fisco=texto(inf, "infAdic/infAdFisco"),
    )
