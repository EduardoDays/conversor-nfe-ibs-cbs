"""Funções pequenas de XML e de números usadas pelo resto do projeto."""
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from lxml import etree

NS = "http://www.portalfiscal.inf.br/nfe"


class NotaInvalida(ValueError):
    """Erro de entrada que pode ser mostrado direto para o usuário."""


def ler_arvore(conteudo: bytes):
    # Sem entidades externas e sem rede: o arquivo vem de fora, então não é confiável.
    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, load_dtd=False, remove_blank_text=True
    )
    try:
        return etree.fromstring(conteudo, parser)
    except etree.XMLSyntaxError as erro:
        raise NotaInvalida(f"O arquivo não é um XML válido: {erro.msg}") from erro


def _com_ns(caminho: str) -> str:
    return "/".join(p if p in ("*", ".") else f"{{{NS}}}{p}" for p in caminho.split("/"))


def achar(no, caminho: str):
    return None if no is None else no.find(_com_ns(caminho))


def achar_todos(no, caminho: str) -> list:
    return [] if no is None else no.findall(_com_ns(caminho))


def texto(no, caminho: str, padrao: str = "") -> str:
    achado = achar(no, caminho)
    return padrao if achado is None else (achado.text or "").strip()


def numero(no, caminho: str) -> Decimal:
    valor = texto(no, caminho) or "0"
    try:
        convertido = Decimal(valor)
    except InvalidOperation:
        convertido = Decimal("NaN")
    if not convertido.is_finite():
        raise NotaInvalida(f"Valor numérico inválido na tag {caminho}: {valor!r}")
    return convertido


def criar(pai, tag: str, valor=None):
    no = etree.SubElement(pai, f"{{{NS}}}{tag}")
    if valor is not None:
        no.text = str(valor)
    return no


def criar_de_dict(pai, dados: dict) -> None:
    """Cria tags a partir de um dicionário, na mesma ordem. Lista vira tag repetida."""
    for tag, valor in dados.items():
        for item in valor if isinstance(valor, list) else [valor]:
            if isinstance(item, dict):
                criar_de_dict(criar(pai, tag), item)
            else:
                criar(pai, tag, item)


def dinheiro(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.01"), ROUND_HALF_UP)


def aliquota(valor: Decimal) -> Decimal:
    return valor.quantize(Decimal("0.0001"), ROUND_HALF_UP)


def serializar(raiz) -> bytes:
    return etree.tostring(raiz, xml_declaration=True, encoding="UTF-8")
