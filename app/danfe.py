"""Desenha o DANFE A4 retrato no leiaute da NT 2026.010, só com dados que estão no XML."""
import io
from decimal import Decimal

import barcode
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import simpleSplit
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from .parser import Item, Nota, Participante

NORMAL, NEGRITO = "Times-Roman", "Times-Bold"
MARGEM = 7.0
LARGURA = 210 - 2 * MARGEM
FIM_PAGINA = 297 - MARGEM
LINHA = 6.8            # altura de uma linha de campos, em mm
ALTURA_ADICIONAIS = 27.0
ENTRELINHA = 2.5       # entre linhas da tabela de itens, em mm
FONTE_ITEM = 5.6

COLUNAS = [
    ("DESCRIÇÃO DO PRODUTO / SERVIÇO", 52), ("CST / CFOP", 12), ("QTD / UN", 14), ("VLR UNIT", 15),
    ("VLR TOTAL", 16), ("BASES DE CÁLCULO", 25), ("ALÍQUOTAS", 30), ("VALOR DOS TRIBUTOS", 32),
]
# Pares lado a lado nas colunas de alíquota e de valor
PARES = [("ICMS", "CBS"), ("IBS UF", "IPI"), ("IBS MUN", "IS")]
REGIMES = {
    "1": "1 - SIMPLES NACIONAL", "2": "2 - SIMPLES NACIONAL, EXCESSO DE SUBLIMITE",
    "3": "3 - REGIME NORMAL", "4": "4 - MEI",
}
FRETES = {
    "0": "0 - REMETENTE", "1": "1 - DESTINATÁRIO", "2": "2 - TERCEIROS", "3": "3 - PRÓPRIO REMET.",
    "4": "4 - PRÓPRIO DEST.", "9": "9 - SEM FRETE",
}


def br(valor: Decimal, minimo: int = 2, maximo: int = 2) -> str:
    """1234.5 -> 1.234,50. Corta zeros à direita até o mínimo de casas."""
    inteiro, _, casas = f"{valor:,.{maximo}f}".partition(".")
    casas = casas.rstrip("0").ljust(minimo, "0")
    return inteiro.replace(",", ".") + (f",{casas}" if casas else "")


def documento(valor: str) -> str:
    if len(valor) == 14:
        return f"{valor[:2]}.{valor[2:5]}.{valor[5:8]}/{valor[8:12]}-{valor[12:]}"
    if len(valor) == 11:
        return f"{valor[:3]}.{valor[3:6]}.{valor[6:9]}-{valor[9:]}"
    return valor


def data(iso: str) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if len(iso) >= 10 else ""


def cep(valor: str) -> str:
    return f"{valor[:5]}-{valor[5:]}" if len(valor) == 8 else valor


class Folha:
    """Embrulha o Canvas para trabalhar em mm, com y crescendo de cima para baixo."""

    def __init__(self, canvas: Canvas):
        self.c = canvas

    def caixa(self, x, y, w, h):
        self.c.rect(x * mm, (297 - y - h) * mm, w * mm, h * mm)

    def linha(self, x1, y1, x2, y2):
        self.c.line(x1 * mm, (297 - y1) * mm, x2 * mm, (297 - y2) * mm)

    def texto(self, x, y, conteudo, tam=8.0, fonte=NORMAL, alinhar="e", largura=None):
        """y é a linha de base. Se passar da largura, reduz a fonte e, por último, corta."""
        conteudo = str(conteudo)
        if largura:
            while tam > 5 and stringWidth(conteudo, fonte, tam) > largura * mm:
                tam -= 0.25
            if stringWidth(conteudo, fonte, tam) > largura * mm:
                while conteudo and stringWidth(conteudo + "...", fonte, tam) > largura * mm:
                    conteudo = conteudo[:-1]
                conteudo += "..."
        self.c.setFont(fonte, tam)
        desenhar = {"e": self.c.drawString, "c": self.c.drawCentredString, "d": self.c.drawRightString}
        desenhar[alinhar](x * mm, (297 - y) * mm, conteudo)

    def campo(self, x, y, w, rotulo, valor="", h=LINHA, alinhar="e", fonte=NORMAL):
        self.caixa(x, y, w, h)
        self.texto(x + 0.8, y + 2.1, rotulo, 4.8, largura=w - 1.4)
        px = {"e": x + 1, "c": x + w / 2, "d": x + w - 1}[alinhar]
        self.texto(px, y + h - 1.3, valor, 8, fonte, alinhar, w - 2)

    def campos(self, y, lista, alinhar="e"):
        """Desenha uma linha de campos (rótulo, valor, largura) e devolve o próximo y."""
        x = MARGEM
        for rotulo, valor, w in lista:
            self.campo(x, y, w, rotulo, valor, alinhar=alinhar)
            x += w
        return y + LINHA

    def titulo(self, y, conteudo):
        self.texto(MARGEM, y + 2.5, conteudo, 6, NEGRITO)
        return y + 3.2

    def codigo_barras(self, x, y, w, h, chave):
        modulos = barcode.get("code128", chave).build()[0]
        passo = w / len(modulos)
        inicio = 0
        for i in range(1, len(modulos) + 1):  # junta módulos vizinhos em uma barra só
            if i == len(modulos) or modulos[i] != modulos[inicio]:
                if modulos[inicio] == "1":
                    self.c.rect((x + inicio * passo) * mm, (297 - y - h) * mm,
                                (i - inicio) * passo * mm, h * mm, stroke=0, fill=1)
                inicio = i


class Danfe:
    def __init__(self, nota: Nota):
        self.nota = nota

    def gerar(self) -> bytes:
        # A primeira passada só conta as folhas; a segunda desenha com o total certo.
        _, folhas = self._desenhar(0)
        pdf, _ = self._desenhar(folhas)
        return pdf

    # ---------- montagem das folhas ----------
    def _desenhar(self, total_folhas: int) -> tuple[bytes, int]:
        saida = io.BytesIO()
        self.f = Folha(Canvas(saida, pagesize=A4))
        self.f.c.setTitle(f"DANFE {self.nota.numero}")
        self.total_folhas, self.pagina = total_folhas, 1

        y = self._cabecalho(self._canhoto(MARGEM))
        y = self._destinatario(y)
        y = self._fatura(y)
        y = self._totais(y)
        y = self._transporte(y)
        y = self._issqn(y)
        fim_itens = FIM_PAGINA - ALTURA_ADICIONAIS
        sobra = self._adicionais(fim_itens)

        y = self._inicio_tabela(y)
        topo = y
        for item in self.nota.itens:
            linhas, altura = self._medir(item)
            if y + altura > fim_itens:
                self._fechar_tabela(topo, fim_itens)
                y, fim_itens = self._nova_folha(), FIM_PAGINA
                y = topo = self._inicio_tabela(y)
            self._item(y, item, linhas)
            y += altura
            self.f.linha(MARGEM, y, MARGEM + LARGURA, y)
        self._fechar_tabela(topo, y if self.pagina > 1 else fim_itens)
        if sobra:
            self._continuacao(sobra, y)

        self._marca_dagua()
        self.f.c.save()
        return saida.getvalue(), self.pagina

    def _nova_folha(self) -> float:
        self._marca_dagua()
        self.f.c.showPage()
        self.pagina += 1
        return self._cabecalho(MARGEM)

    def _marca_dagua(self):
        if self.nota.protocolo and not self.nota.homologacao:
            return
        c = self.f.c
        c.saveState()
        c.setFillColorRGB(0.8, 0.1, 0.1, alpha=0.22)
        c.translate(105 * mm, 135 * mm)
        c.rotate(52)
        c.setFont(NEGRITO, 62)
        c.drawCentredString(0, 0, "SEM VALOR FISCAL")
        c.restoreState()

    # ---------- blocos ----------
    def _canhoto(self, y) -> float:
        n, f = self.nota, self.f
        f.caixa(MARGEM, y, 164, 8)
        frase = (f"RECEBEMOS DE {n.emitente.nome} OS PRODUTOS/SERVIÇOS CONSTANTES DA NOTA FISCAL INDICADA AO LADO. "
                 f"EMISSÃO: {data(n.emissao)}  VALOR TOTAL: R$ {br(n.totais['total_nota'])}  "
                 f"DESTINATÁRIO: {n.destinatario.nome}")
        for i, parte in enumerate(simpleSplit(frase, NORMAL, 5.6, 162 * mm)[:3]):
            f.texto(MARGEM + 1, y + 2.5 + i * 2.3, parte, 5.6)
        f.campo(MARGEM, y + 8, 40, "DATA DE RECEBIMENTO")
        f.campo(MARGEM + 40, y + 8, 124, "IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR")
        f.caixa(MARGEM + 164, y, LARGURA - 164, 8 + LINHA)
        centro = MARGEM + 164 + (LARGURA - 164) / 2
        f.texto(centro, y + 4, "NF-e", 9, NEGRITO, "c")
        f.texto(centro, y + 8.5, f"Nº {self._numero()}", 8.5, NEGRITO, "c")
        f.texto(centro, y + 13, f"SÉRIE {n.serie}", 8.5, NEGRITO, "c")
        y += 8 + LINHA + 1.5
        f.c.setDash(2, 2)
        f.linha(MARGEM, y, MARGEM + LARGURA, y)
        f.c.setDash()
        return y + 1.5

    def _numero(self) -> str:
        numero = self.nota.numero.zfill(9)
        return f"{numero[:3]}.{numero[3:6]}.{numero[6:]}"

    def _cabecalho(self, y) -> float:
        n, f, e = self.nota, self.f, self.nota.emitente
        h = 30
        f.caixa(MARGEM, y, 78, h)
        ty = y + 5
        for parte in simpleSplit(e.nome, NEGRITO, 10.5, 74 * mm)[:2]:
            f.texto(MARGEM + 39, ty, parte, 10.5, NEGRITO, "c")
            ty += 4.2
        for parte in (e.endereco, e.bairro, f"{e.municipio} - {e.uf}   CEP {cep(e.cep)}",
                      f"Fone: {e.fone}" if e.fone else ""):
            f.texto(MARGEM + 39, ty + 1, parte, 7.5, alinhar="c", largura=74)
            ty += 3.6

        x = MARGEM + 78
        f.caixa(x, y, 32, h)
        f.texto(x + 16, y + 4.5, "DANFE", 11, NEGRITO, "c")
        f.texto(x + 16, y + 7.5, "Documento Auxiliar da", 6.5, alinhar="c")
        f.texto(x + 16, y + 10, "Nota Fiscal Eletrônica", 6.5, alinhar="c")
        f.texto(x + 3, y + 14, "0 - ENTRADA", 6.5)
        f.texto(x + 3, y + 17, "1 - SAÍDA", 6.5)
        f.caixa(x + 23, y + 12, 5.5, 5.5)
        f.texto(x + 25.75, y + 16, "0" if n.entrada else "1", 9, NEGRITO, "c")
        f.texto(x + 16, y + 21.5, f"Nº {self._numero()}", 8.5, NEGRITO, "c")
        f.texto(x + 16, y + 25, f"SÉRIE {n.serie}", 8, NEGRITO, "c")
        f.texto(x + 16, y + 28.4, f"FOLHA {self.pagina}/{self.total_folhas}", 8, NEGRITO, "c")

        x, w = x + 32, LARGURA - 110
        f.caixa(x, y, w, 13)
        f.codigo_barras(x + 4, y + 1.5, w - 8, 10, n.chave)
        chave = " ".join(n.chave[i:i + 4] for i in range(0, 44, 4))
        f.campo(x, y + 13, w, "CHAVE DE ACESSO", chave, alinhar="c", fonte=NEGRITO)
        f.caixa(x, y + 13 + LINHA, w, h - 13 - LINHA)
        f.texto(x + w / 2, y + 24, "Consulta de autenticidade no portal nacional da NF-e", 7.5, alinhar="c")
        f.texto(x + w / 2, y + 27.5, "www.nfe.fazenda.gov.br/portal ou no site da Sefaz autorizadora", 7.5, alinhar="c")
        y += h

        protocolo = n.protocolo or "NF-e AINDA NÃO AUTORIZADA"
        y = f.campos(y, [("NATUREZA DA OPERAÇÃO", n.natureza, 110),
                         ("PROTOCOLO DE AUTORIZAÇÃO DE USO", protocolo, LARGURA - 110)])
        y = f.campos(y, [("INSCRIÇÃO ESTADUAL", e.ie, 65), ("INSCRIÇÃO ESTADUAL DO SUBST. TRIB.", e.ie_st, 65),
                         ("CNPJ / CPF", documento(e.documento), LARGURA - 130)])
        # O segundo campo fica em branco: a NT 2026.010 ainda não liga o quadro a uma tag.
        f.campo(MARGEM, y, 98, "CÓDIGO DO REGIME TRIBUTÁRIO (CRT)", REGIMES.get(e.crt, e.crt), fonte=NEGRITO)
        f.campo(MARGEM + 98, y, LARGURA - 98, "TIPO DE REGIME DE APURAÇÃO DO IBS E DA CBS")
        return y + LINHA

    def _destinatario(self, y) -> float:
        n, f = self.nota, self.f
        d: Participante = n.destinatario
        y = f.titulo(y, "DESTINATÁRIO / REMETENTE")
        y = f.campos(y, [("NOME / RAZÃO SOCIAL", d.nome, 126), ("CNPJ / CPF", documento(d.documento), 42),
                         ("DATA DA EMISSÃO", data(n.emissao), 28)])
        y = f.campos(y, [("ENDEREÇO", d.endereco, 94), ("BAIRRO / DISTRITO", d.bairro, 48), ("CEP", cep(d.cep), 26),
                         ("DATA DA ENTRADA / SAÍDA", data(n.saida), 28)])
        return f.campos(y, [("MUNICÍPIO", d.municipio, 80), ("FONE / FAX", d.fone, 34), ("UF", d.uf, 12),
                            ("INSCRIÇÃO ESTADUAL", d.ie, 42), ("HORA DA ENTRADA / SAÍDA", n.saida[11:19], 28)])

    def _fatura(self, y) -> float:
        n, f = self.nota, self.f
        if not n.fatura and not n.duplicatas:
            return y
        y = f.titulo(y, "FATURA / DUPLICATAS")
        if n.fatura:
            def valor(tag):
                return br(Decimal(n.fatura[tag] or 0))
            y = f.campos(y, [("NÚMERO", n.fatura["nFat"], 49), ("VALOR ORIGINAL", valor("vOrig"), 49),
                             ("VALOR DO DESCONTO", valor("vDesc"), 49), ("VALOR LÍQUIDO", valor("vLiq"), 49)])
        for i in range(0, len(n.duplicatas), 4):
            grupo = n.duplicatas[i:i + 4]
            f.caixa(MARGEM, y, LARGURA, 4)
            for j, (numero, vence, valor) in enumerate(grupo):
                f.texto(MARGEM + 1 + j * 49, y + 2.9, f"{numero}   {data(vence)}   R$ {br(valor)}", 7, largura=47)
            y += 4
        return y

    def _totais(self, y) -> float:
        f, t = self.f, self.nota.totais

        def linha(y, campos):
            w = LARGURA / len(campos)
            return f.campos(y, [(rotulo, br(t[tag]), w) for rotulo, tag in campos], "d")

        y = f.titulo(y, "TOTAL DOS PRODUTOS E TOTAL DA NOTA")
        y = linha(y, [("VALOR TOTAL DOS PRODUTOS", "vProd"), ("VALOR DO FRETE", "vFrete"), ("VALOR DO SEGURO", "vSeg"),
                      ("DESCONTO", "vDesc"), ("OUTRAS DESPESAS ACESSÓRIAS", "vOutro")])
        f.campo(MARGEM, y, LARGURA / 5, "VALOR TOTAL DA NOTA", br(t["total_nota"]), alinhar="d", fonte=NEGRITO)
        f.caixa(MARGEM + LARGURA / 5, y, LARGURA * 4 / 5, LINHA)
        y += LINHA

        y = f.titulo(y, "TOTAL DO ICMS / IPI")
        y = linha(y, [("BASE DE CÁLCULO DO ICMS", "vBC"), ("VALOR DO ICMS", "vICMS"), ("BASE DE CÁLCULO DO ICMS ST", "vBCST"),
                      ("VALOR DO ICMS ST", "vST"), ("VALOR DO IPI", "vIPI")])
        extras = [(r, tag) for r, tag in (
            ("VALOR DO FCP", "vFCP"), ("VALOR DO FCP RETIDO POR ST", "vFCPST"), ("ICMS INTERESTADUAL (DIFAL)", "vICMSUFDest"),
            ("FCP UF DE DESTINO", "vFCPUFDest"), ("ICMS MONOFÁSICO", "vICMSMono"),
            ("ICMS MONOFÁSICO RETENÇÃO", "vICMSMonoReten")) if t[tag]]
        if extras:
            y = linha(y, extras)

        if self.nota.tem_ibscbs:
            y = f.titulo(y, "TOTAL DO IBS / CBS / IS")
            y = linha(y, [("BASE DE CÁLCULO DO IBS / CBS", "vBCIBSCBS"), ("VALOR DA CBS", "vCBS"), ("VALOR DO IBS UF", "vIBSUF"),
                          ("VALOR DO IBS MUNICÍPIO", "vIBSMun"), ("VALOR DO IMPOSTO SELETIVO", "vIS")])
            mono = [("IBS MONOFÁSICO", "vIBSMono"), ("CBS MONOFÁSICA", "vCBSMono"),
                    ("IBS MONOFÁSICO POR RETENÇÃO", "vIBSMonoReten"), ("CBS MONOFÁSICA POR RETENÇÃO", "vCBSMonoReten")]
            if any(t[tag] for _, tag in mono):
                y = linha(y, mono)
        return y

    def _transporte(self, y) -> float:
        t, f = self.nota.transporte, self.f
        if not t:
            return y
        y = f.titulo(y, "TRANSPORTADOR / VOLUMES TRANSPORTADOS")
        y = f.campos(y, [("NOME / RAZÃO SOCIAL", t["xNome"], 74), ("FRETE POR CONTA", FRETES.get(t["modFrete"], ""), 32),
                         ("CÓDIGO ANTT", t["RNTC"], 20), ("PLACA DO VEÍCULO", t["placa"], 22), ("UF", t["placa_uf"], 10),
                         ("CNPJ / CPF", documento(t["CNPJ"] or t["CPF"]), 38)])
        y = f.campos(y, [("ENDEREÇO", t["xEnder"], 92), ("MUNICÍPIO", t["xMun"], 56), ("UF", t["UF"], 10),
                         ("INSCRIÇÃO ESTADUAL", t["IE"], 38)])

        def peso(tag):
            return br(Decimal(t[tag]), 3, 3) if t[tag] else ""
        return f.campos(y, [("QUANTIDADE", t["qVol"], 26), ("ESPÉCIE", t["esp"], 34), ("MARCA", t["marca"], 34),
                            ("NUMERAÇÃO", t["nVol"], 34), ("PESO BRUTO", peso("pesoB"), 34), ("PESO LÍQUIDO", peso("pesoL"), 34)])

    def _issqn(self, y) -> float:
        t = self.nota.totais
        if not t["ISSQN_vServ"]:
            return y
        y = self.f.titulo(y, "CÁLCULO DO ISSQN")
        w = LARGURA / 3
        return self.f.campos(y, [("VALOR TOTAL DOS SERVIÇOS", br(t["ISSQN_vServ"]), w), ("BASE DE CÁLCULO", br(t["ISSQN_vBC"]), w),
                                 ("VALOR DO ISSQN", br(t["ISSQN_vISS"]), w)], "d")

    def _adicionais(self, y) -> list[str]:
        """Desenha o quadro no fim da folha 1 e devolve as linhas que não couberam."""
        n, f = self.nota, self.f
        y = f.titulo(y, "DADOS ADICIONAIS")
        h = FIM_PAGINA - y
        f.campo(MARGEM, y, 128, "INFORMAÇÕES COMPLEMENTARES", h=h)
        f.campo(MARGEM + 128, y, LARGURA - 128, "RESERVADO AO FISCO", h=h)
        cabem = int((h - 4) / 2.7)
        linhas = simpleSplit(n.info_complementar, NORMAL, 6.5, 126 * mm)
        fisco = simpleSplit(n.info_fisco, NORMAL, 6.5, (LARGURA - 130) * mm)
        for x, grupo in ((MARGEM + 1, linhas), (MARGEM + 129, fisco)):
            for i, parte in enumerate(grupo[:cabem]):
                f.texto(x, y + 4.8 + i * 2.7, parte, 6.5)
        return linhas[cabem:] + fisco[cabem:]

    def _continuacao(self, linhas: list[str], y: float):
        if self.pagina == 1:
            y = self._nova_folha()
        y = self.f.titulo(y + 1, "CONTINUAÇÃO DOS DADOS ADICIONAIS")
        for parte in linhas:
            if y + 3 > FIM_PAGINA:
                y = self._nova_folha() + 1
            self.f.texto(MARGEM + 1, y + 2.5, parte, 6.5)
            y += 2.7

    # ---------- tabela de itens ----------
    def _inicio_tabela(self, y) -> float:
        y = self.f.titulo(y, "DADOS DOS PRODUTOS / SERVIÇOS")
        x = MARGEM
        for nome, w in COLUNAS:
            self.f.caixa(x, y, w, 4.5)
            self.f.texto(x + w / 2, y + 3, nome, 5.4, NEGRITO, "c", w - 1)
            x += w
        return y + 4.5

    def _fechar_tabela(self, topo, fim):
        x = MARGEM
        for _, w in COLUNAS:
            self.f.linha(x, topo, x, fim)
            x += w
        self.f.linha(x, topo, x, fim)
        self.f.linha(MARGEM, fim, MARGEM + LARGURA, fim)

    def _medir(self, item: Item) -> tuple[list[str], float]:
        largura = (COLUNAS[0][1] - 2) * mm
        linhas = simpleSplit(f"{item.codigo}: {item.descricao}", NEGRITO, FONTE_ITEM, largura)
        if item.info:
            linhas += simpleSplit(item.info, NORMAL, FONTE_ITEM, largura)
        classe = f" [cClassTrib {item.cclasstrib}]" if item.cclasstrib else ""
        linhas.append(f"[NCM {item.ncm}]{classe}")
        return linhas, max(len(linhas), len(self._bases(item)), 3) * ENTRELINHA + 1.2

    @staticmethod
    def _bases(item: Item) -> list[tuple[str, Decimal]]:
        ordem = (("ICMS", "ICMS"), ("IBS / CBS", "CBS"), ("IS", "IS"), ("IPI", "IPI"))
        return [(rotulo, item.tributos[chave].base) for rotulo, chave in ordem if chave in item.tributos]

    def _item(self, y, item: Item, linhas: list[str]):
        f, tam = self.f, FONTE_ITEM

        def base(i):
            return y + 2.3 + i * ENTRELINHA

        x = MARGEM
        prefixo = f"{item.codigo}:"
        for i, parte in enumerate(linhas):
            if i == 0 and parte.startswith(prefixo):
                f.texto(x + 1, base(0), prefixo, tam, NEGRITO)
                recuo = stringWidth(prefixo + " ", NEGRITO, tam) / mm
                f.texto(x + 1 + recuo, base(0), parte[len(prefixo):].strip(), tam)
            else:
                f.texto(x + 1, base(i), parte, tam)
        x += COLUNAS[0][1]

        for largura, (cima, baixo) in zip(
            (12, 14), ((item.cst, item.cfop), (br(item.quantidade, 0, 4), item.unidade)), strict=True
        ):
            f.texto(x + largura / 2, base(0), cima, tam, alinhar="c", largura=largura - 1)
            f.texto(x + largura / 2, base(1), baixo, tam, alinhar="c", largura=largura - 1)
            x += largura
        f.texto(x + 14, base(0), br(item.valor_unitario, 2, 10), tam, alinhar="d", largura=13)
        x += 15
        f.texto(x + 15, base(0), br(item.valor_total), tam, alinhar="d", largura=14)
        x += 16

        for i, (rotulo, valor) in enumerate(self._bases(item)):
            f.texto(x + 1, base(i), rotulo, tam)
            f.texto(x + 24, base(i), br(valor), tam, alinhar="d")
        x += 25

        for largura, mostrar in ((30, lambda t: br(t.aliquota, 2, 4) + "%"), (32, lambda t: br(t.valor))):
            esquerda = largura * 0.56
            for i, par in enumerate(PARES):
                for chave, inicio, w in ((par[0], x, esquerda), (par[1], x + esquerda, largura - esquerda)):
                    if chave in item.tributos:
                        f.texto(inicio + 0.6, base(i), chave, 5)
                        f.texto(inicio + w - 0.6, base(i), mostrar(item.tributos[chave]), 5.2, alinhar="d")
            x += largura


def gerar_danfe(nota: Nota) -> bytes:
    return Danfe(nota).gerar()
