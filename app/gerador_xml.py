"""Recebe a NF-e 4.00 antiga e devolve o XML com IBS, CBS e IS (NT 2025.002)."""
import copy
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .regras import MotorRegras, Tributo, TributosItem
from .xml_utils import (
    NS, NotaInvalida, achar, achar_todos, criar, dinheiro, ler_arvore, numero, serializar, texto,
)

ZERO = Decimal(0)


@dataclass
class Conversao:
    xml: bytes
    cenario: str
    avisos: list[str] = field(default_factory=list)


def _localizar_nfe(raiz):
    nfe = raiz if raiz.tag == f"{{{NS}}}NFe" else achar(raiz, "NFe")
    inf = achar(nfe, "infNFe")
    if inf is None:
        raise NotaInvalida("Não encontrei o grupo NFe/infNFe. O arquivo é mesmo uma NF-e?")
    if texto(inf, "ide/mod") != "55":
        raise NotaInvalida("Só o modelo 55 (NF-e) é aceito.")
    if inf.get("versao") != "4.00":
        raise NotaInvalida(f"Versão de leiaute não suportada: {inf.get('versao')}")
    chave = (inf.get("Id") or "").removeprefix("NFe")
    if len(chave) != 44:
        raise NotaInvalida("O atributo Id precisa ter a chave de acesso de 44 posições.")
    if not achar_todos(inf, "det"):
        raise NotaInvalida("A nota não tem itens.")
    return nfe, inf


def _data_emissao(inf) -> date:
    try:
        return date.fromisoformat(texto(inf, "ide/dhEmi")[:10])
    except ValueError as erro:
        raise NotaInvalida("Data de emissão (dhEmi) ausente ou inválida.") from erro


def _base_calculo(det) -> Decimal:
    """Valor da operação menos os tributos antigos, que não entram na base do IBS/CBS.

    A regra UB16-10, que validava esta soma, foi removida pela NT 2026.008.
    A composição é a mesma que continua descrita para o IS na regra UB05-10.
    """
    prod, imposto = achar(det, "prod"), achar(det, "imposto")
    soma = sum((numero(prod, t) for t in ("vProd", "vFrete", "vSeg", "vOutro")), ZERO)
    soma += numero(imposto, "II/vII")
    menos = numero(prod, "vDesc")
    for caminho in (
        "ICMS/*/vICMS", "ICMS/*/vFCP", "ICMS/*/vICMSMono",
        "ICMSUFDest/vICMSUFDest", "ICMSUFDest/vFCPUFDest",
        "PIS/*/vPIS", "COFINS/*/vCOFINS", "ISSQN/vISSQN",
    ):
        menos += numero(imposto, caminho)
    return max(soma - menos, ZERO)


def _valor_item(det) -> Decimal:
    """vItem conforme a regra VB01-10 da NT 2025.002."""
    prod, imposto = achar(det, "prod"), achar(det, "imposto")
    entra_no_total = texto(prod, "indTot", "1") == "1"
    total = numero(prod, "vProd") if entra_no_total else ZERO
    total += sum((numero(prod, t) for t in ("vFrete", "vSeg", "vOutro")), ZERO)
    total -= numero(prod, "vDesc")
    for caminho in ("ICMS/*/vICMSST", "ICMS/*/vICMSMonoReten", "ICMS/*/vFCPST", "II/vII", "IPI/*/vIPI"):
        total += numero(imposto, caminho)
    total += numero(det, "impostoDevol/IPI/vIPIDevol")
    if texto(imposto, "ICMS/*/indDeduzDeson") == "1":
        total -= numero(imposto, "ICMS/*/vICMSDeson")
    if texto(imposto, "PISST/indSomaPISST") == "1":
        total += numero(imposto, "PISST/vPIS")
    if texto(imposto, "COFINSST/indSomaCOFINSST") == "1":
        total += numero(imposto, "COFINSST/vCOFINS")
    return total


def _gravar_tributo(pai, grupo: str, sufixo: str, tributo: Tributo, t: TributosItem) -> None:
    no = criar(pai, grupo)
    criar(no, f"p{sufixo}", tributo.nominal)
    if t.cst == "200":  # CST 200 = alíquota reduzida, que obriga o grupo gRed
        reducao = criar(no, "gRed")
        criar(reducao, "pRedAliq", f"{t.reducao:.4f}")
        criar(reducao, "pAliqEfet", tributo.efetiva)
    criar(no, f"v{sufixo}", tributo.valor)


def _gravar_item(det, t: TributosItem, valor_item: Decimal) -> None:
    imposto = achar(det, "imposto")
    # IS e IBSCBS são os últimos grupos de <imposto>, por isso basta acrescentar no fim.
    if t.seletivo:
        no = criar(imposto, "IS")
        criar(no, "CSTIS", t.seletivo.cst)
        criar(no, "cClassTribIS", t.seletivo.classificacao)
        criar(no, "vBCIS", t.seletivo.base)
        criar(no, "pIS", t.seletivo.aliquota)
        criar(no, "vIS", t.seletivo.valor)

    ibscbs = criar(imposto, "IBSCBS")
    criar(ibscbs, "CST", t.cst)
    criar(ibscbs, "cClassTrib", t.cclasstrib)
    valores = criar(ibscbs, "gIBSCBS")
    criar(valores, "vBC", t.base)
    _gravar_tributo(valores, "gIBSUF", "IBSUF", t.ibs_uf, t)
    _gravar_tributo(valores, "gIBSMun", "IBSMun", t.ibs_mun, t)
    criar(valores, "vIBS", t.ibs_uf.valor + t.ibs_mun.valor)
    _gravar_tributo(valores, "gCBS", "CBS", t.cbs, t)

    criar(det, "vItem", dinheiro(valor_item))


def _gravar_totais(inf, itens: list[TributosItem], valor_total: Decimal) -> None:
    total = achar(inf, "total")
    seletivos = [t.seletivo.valor for t in itens if t.seletivo]
    if seletivos:
        criar(criar(total, "ISTot"), "vIS", sum(seletivos, ZERO))

    uf = sum((t.ibs_uf.valor for t in itens), ZERO)
    mun = sum((t.ibs_mun.valor for t in itens), ZERO)
    cbs = sum((t.cbs.valor for t in itens), ZERO)

    tot = criar(total, "IBSCBSTot")
    criar(tot, "vBCIBSCBS", sum((t.base for t in itens), ZERO))
    g_ibs = criar(tot, "gIBS")
    for grupo, tag, valor in (("gIBSUF", "vIBSUF", uf), ("gIBSMun", "vIBSMun", mun)):
        no = criar(g_ibs, grupo)
        criar(no, "vDif", "0.00")
        criar(no, "vDevTrib", "0.00")
        criar(no, tag, valor)
    criar(g_ibs, "vIBS", uf + mun)
    criar(g_ibs, "vCredPres", "0.00")
    criar(g_ibs, "vCredPresCondSus", "0.00")
    g_cbs = criar(tot, "gCBS")
    criar(g_cbs, "vDif", "0.00")
    criar(g_cbs, "vDevTrib", "0.00")
    criar(g_cbs, "vCBS", cbs)
    criar(g_cbs, "vCredPres", "0.00")
    criar(g_cbs, "vCredPresCondSus", "0.00")
    criar(total, "vNFTot", dinheiro(valor_total))


def _completar_crt(inf, motor: MotorRegras, avisos: list[str]) -> str:
    crt = texto(inf, "emit/CRT")
    if crt:
        return crt
    usa_csosn = any(texto(det, "imposto/ICMS/*/CSOSN") for det in achar_todos(inf, "det"))
    crt = "1" if usa_csosn else motor.crt_padrao
    emit = achar(inf, "emit")
    antigo = achar(emit, "CRT")
    if antigo is not None:
        emit.remove(antigo)
    criar(emit, "CRT", crt)
    motivo = "a nota usa CSOSN" if usa_csosn else "é o padrão da configuração"
    avisos.append(f"O XML não tinha CRT. Usei {crt} porque {motivo}. Confirme com o emitente.")
    return crt


def converter(conteudo: bytes, motor: MotorRegras, cenario_pedido: str = "auto") -> Conversao:
    raiz = ler_arvore(conteudo)
    nfe, inf = _localizar_nfe(raiz)

    if any(achar(det, "imposto/IBSCBS") is not None for det in achar_todos(inf, "det")):
        return Conversao(conteudo, "original", [
            "A nota já tem os grupos IBS/CBS. O XML foi mantido sem alteração e só o DANFE foi gerado."
        ])

    if achar(inf, "emit") is None or achar(inf, "total/ICMSTot") is None:
        raise NotaInvalida("A nota não tem os grupos emit ou total/ICMSTot.")

    avisos: list[str] = []
    nome, cenario = motor.escolher_cenario(_data_emissao(inf), cenario_pedido)

    if achar(raiz, "protNFe") is not None:
        avisos.append(
            "A nota de entrada já estava autorizada. Nota autorizada não pode ser alterada: "
            "o resultado é uma simulação, sem o protocolo."
        )
    # A saída é um novo NFe, sem protocolo e sem assinatura, que deixariam de ser válidos.
    nfe = copy.deepcopy(nfe)
    inf = achar(nfe, "infNFe")
    for assinatura in nfe.findall("{http://www.w3.org/2000/09/xmldsig#}Signature"):
        nfe.remove(assinatura)
        avisos.append("A assinatura digital foi removida, porque o conteúdo mudou. Assine o XML novo antes de transmitir.")

    crt = _completar_crt(inf, motor, avisos)
    if crt != "3" and nome == "2026":
        avisos.append("Emitente do Simples ou MEI: pela NT 2025.002, a tributação de IBS/CBS só começa em 2027. Valores apenas ilustrativos.")

    tributos, total_nota = [], ZERO
    for det in achar_todos(inf, "det"):
        if achar(det, "prod") is None or achar(det, "imposto") is None:
            raise NotaInvalida(f"Item {det.get('nItem')} sem os grupos prod ou imposto.")
        t = motor.calcular(texto(det, "prod/NCM"), _base_calculo(det), cenario)
        valor_item = _valor_item(det) + (t.total if cenario["somar_no_total"] else ZERO)
        _gravar_item(det, t, valor_item)
        tributos.append(t)
        total_nota += valor_item
    _gravar_totais(inf, tributos, total_nota)

    if cenario["somar_no_total"]:
        avisos.append(
            "Simulação: IBS, CBS e IS foram somados em vItem e vNFTot. Em nota real, a NT 2026.008 "
            "espera que o ERP já envie vProd com esses tributos no preço."
        )
    elif dinheiro(total_nota) != numero(inf, "total/ICMSTot/vNF"):
        avisos.append(
            f"A soma dos itens ({dinheiro(total_nota)}) é diferente do vNF informado "
            f"({numero(inf, 'total/ICMSTot/vNF')}). Confira a nota de origem."
        )
    return Conversao(serializar(nfe), nome, avisos)
