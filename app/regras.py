"""Motor de regras: decide cClassTrib, alíquotas e calcula IBS, CBS e IS de um item."""
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from .caminhos import REGRAS
from .xml_utils import NotaInvalida, aliquota, dinheiro

CEM = Decimal(100)


@dataclass
class Tributo:
    nominal: Decimal
    efetiva: Decimal
    valor: Decimal


@dataclass
class ImpostoSeletivo:
    cst: str
    classificacao: str
    base: Decimal
    aliquota: Decimal
    valor: Decimal


@dataclass
class TributosItem:
    cst: str
    cclasstrib: str
    reducao: Decimal
    base: Decimal
    ibs_uf: Tributo
    ibs_mun: Tributo
    cbs: Tributo
    seletivo: ImpostoSeletivo | None

    @property
    def total(self) -> Decimal:
        seletivo = self.seletivo.valor if self.seletivo else Decimal(0)
        return self.ibs_uf.valor + self.ibs_mun.valor + self.cbs.valor + seletivo


def _por_prefixo(tabela: dict, ncm: str):
    """Devolve a regra do prefixo mais específico: 220210 ganha de 2202."""
    for tamanho in range(len(ncm), 1, -1):
        if ncm[:tamanho] in tabela:
            return tabela[ncm[:tamanho]]
    return None


class MotorRegras:
    def __init__(self, arquivo: Path = REGRAS):
        self.config = json.loads(Path(arquivo).read_text(encoding="utf-8"))

    @property
    def crt_padrao(self) -> str:
        return self.config["crt_padrao"]

    def escolher_cenario(self, emissao: date, pedido: str = "auto") -> tuple[str, dict]:
        cenarios = self.config["cenarios"]
        if pedido != "auto":
            if pedido not in cenarios:
                raise NotaInvalida(f"Cenário desconhecido: {pedido}")
            return pedido, cenarios[pedido]
        em_ordem = sorted(cenarios.items(), key=lambda par: par[1]["vigente_desde"])
        escolhido = em_ordem[0]
        for nome, cenario in em_ordem:
            if date.fromisoformat(cenario["vigente_desde"]) <= emissao:
                escolhido = (nome, cenario)
        return escolhido

    def calcular(self, ncm: str, base_sem_is: Decimal, cenario: dict) -> TributosItem:
        codigo = (
            _por_prefixo(self.config["ncm_para_cclasstrib"], ncm)
            or self.config["cclasstrib_padrao"]
        )
        classe = self.config["classificacoes"][codigo]
        reducao = Decimal(classe["reducao"])

        seletivo = None
        regra_is = _por_prefixo(self.config["imposto_seletivo"], ncm)
        if cenario["aplicar_is"] and regra_is:
            base_is = dinheiro(base_sem_is)
            p_is = aliquota(Decimal(regra_is["pIS"]))
            seletivo = ImpostoSeletivo(
                regra_is["cst"], regra_is["cClassTribIS"],
                base_is, p_is, dinheiro(base_is * p_is / CEM),
            )

        # O Imposto Seletivo entra na base do IBS e da CBS.
        base = dinheiro(base_sem_is + (seletivo.valor if seletivo else 0))

        def tributo(chave: str) -> Tributo:
            nominal = aliquota(Decimal(cenario[chave]))
            efetiva = aliquota(nominal * (1 - reducao / CEM))
            return Tributo(nominal, efetiva, dinheiro(base * efetiva / CEM))

        return TributosItem(
            classe["cst"], codigo, reducao, base,
            tributo("pIBSUF"), tributo("pIBSMun"), tributo("pCBS"), seletivo,
        )
