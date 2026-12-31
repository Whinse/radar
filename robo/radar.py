"""Robô do Radar Regulatório.

O que faz, em ordem:
  1. lê as palavras de robo/palavras.txt;
  2. consulta as fontes oficiais, só o que saiu desde a última consulta que deu certo;
  3. guarda em dados/achados.json o que combina com as palavras;
  4. anota, fonte por fonte, se a consulta deu certo ou falhou.

Não interpreta norma: só avisa que ela saiu. Usa apenas o que já vem no Python,
então não há nada para instalar (e nada de fora que possa quebrar o robô).

  python3 robo/radar.py            consulta e grava
  python3 robo/radar.py --conferir termina com erro se alguma fonte está falhando há dias
"""
import json, re, sys, time, unicodedata, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
DADOS = RAIZ / "dados" / "achados.json"
PALAVRAS = RAIZ / "robo" / "palavras.txt"
BRASILIA = timezone(timedelta(hours=-3))
HOJE = datetime.now(BRASILIA).date()

PRIMEIRA_VEZ = 30      # na primeira consulta, olha 30 dias para trás
NO_MAXIMO = 45         # depois de uma falha longa, recupera até 45 dias
GUARDAR = 365          # achado com mais de um ano sai da lista
DIAS_DE_FALHA = 3      # falhou por tantos dias: --conferir acusa erro
PAUSA = 1.5            # segundos entre pedidos, para não pesar nos sites
SITES = ("www.gov.br", "anvisalegis.datalegis.net")

ANVISA = "https://anvisalegis.datalegis.net/action/ActionDatalegis.php"
MAPA = "https://www.gov.br/agricultura/pt-br"


# ---------- ferramentas ----------
def limpar(t):
    return re.sub(r"\s+", " ", re.sub("[\ue000-\uf8ff]", " ", t)).strip()


def simples(t):
    """Minúsculas e sem acento, para 'Fécula' e 'fecula' serem a mesma coisa."""
    t = unicodedata.normalize("NFD", t.lower())
    return limpar("".join(c for c in t if unicodedata.category(c) != "Mn"))


def dia(texto):
    d, m, a = map(int, re.split(r"[/.]", texto))
    return date(a, m, d)


def baixar(url):
    erro = None
    for tentativa in range(3):
        time.sleep(PAUSA * (1 + 4 * tentativa))
        try:
            pedido = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (compatible; RadarRegulatorio/1.0; robo de estudo)",
                "Accept": "text/html", "Accept-Language": "pt-BR"})
            with urllib.request.urlopen(pedido, timeout=60) as r:
                bruto = r.read(8_000_000)
                nome = r.headers.get_content_charset()
            if not nome:
                m = re.search(rb"charset=[\"']?([\w-]+)", bruto[:3000])
                nome = m.group(1).decode() if m else "utf-8"
            return bruto.decode(nome, "replace")
        except Exception as e:
            erro = e
    raise RuntimeError(f"o site não respondeu ({erro})")


class Leitor(HTMLParser):
    """Transforma a página em pedaços (endereço do link ou None, texto)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pedacos, self.link, self.mudo = [], None, 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.mudo += 1
        elif tag == "a":
            self.link = dict(attrs).get("href") or ""
            self.pedacos.append((self.link, ""))

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.mudo = max(0, self.mudo - 1)
        elif tag == "a":
            self.link = None

    def handle_data(self, t):
        if not self.mudo and t.strip():
            self.pedacos.append((self.link, t))


def ler(html):
    p = Leitor()
    p.feed(html)
    return p.pedacos


def blocos(pedacos, padrao, chave):
    """Junta os pedaços por item: [chave, texto do link, texto que vem depois dele]."""
    itens, atual = [], None
    for link, texto in pedacos:
        if link is not None and re.search(padrao, link):
            k = chave(link)
            if atual is None or atual[0] != k:
                atual = [k, "", ""]
                itens.append(atual)
            atual[1] += " " + texto
        elif atual:
            atual[2] += " " + texto
    return [[k, limpar(a), limpar(b)] for k, a, b in itens]


# ---------- palavras ----------
def carregar_palavras():
    secoes, nome = {}, None
    for linha in PALAVRAS.read_text("utf-8").splitlines():
        linha = limpar(linha).lower()
        if not linha or linha.startswith("#"):
            continue
        if linha.startswith("["):
            nome = simples(linha.strip("[]"))
            secoes[nome] = []
        elif nome:
            secoes[nome].append(linha)
    if not secoes.get("procurar"):
        raise SystemExit("robo/palavras.txt está sem palavras em [procurar]")
    return secoes


def tem(palavra, texto):
    p = re.escape(palavra.rstrip("*").strip())
    fim = r"\w*" if palavra.endswith("*") else r"s?"
    return re.search(rf"\b{p}{fim}\b", texto) is not None


def achar(lista, texto):
    t = simples(texto)
    return [r for r in lista if all(tem(simples(p), t) for p in r.split("+"))]


# ---------- fontes ----------
# Cada fonte devolve (achados, quantos itens leu, aviso ou None) e dá erro se algo não bater.
def fonte_anvisa(desde, P):
    """Todos os atos da Anvisa no Diário Oficial, dia por dia, pelo AnvisaLegis."""
    achados, lidos, aviso, d = [], 0, None, desde
    while d <= HOJE:
        dd = d.strftime("%d/%m/%Y")
        pagina = baixar(ANVISA + "?" + urllib.parse.urlencode({
            "acao": "abrirEmentario", "cod_modulo": 293, "cod_menu": 8499,
            "COD_ORGAO_SUPERIOR": "", "DATAINI": dd, "DATAFIM": dd}))
        if "extrato dou" not in simples(pagina):
            raise RuntimeError("a página da Anvisa mudou de formato")
        atos = ler_atos(pagina)
        lidos += len(atos)
        if len(atos) >= 50 and not achar(P["ignorar"], atos[-1]["ementa"]):
            aviso = f"em {dd} havia mais atos do que a página mostra; confira esse dia no site"
        for ato in atos:
            novo = avaliar_ato(ato, d, P)
            if novo:
                achados.append(novo)
        d += timedelta(days=1)
    if lidos == 0 and (HOJE - desde).days >= 7:
        raise RuntimeError("uma semana sem nenhum ato: a página deve ter mudado de formato")
    return achados, lidos, aviso


def chave_ato(link):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(link).query)
    return tuple(q.get(c, [""])[0] for c in ("tipo", "numeroAto", "seqAto", "valorAno", "orgao"))


def titulo_do_ato(texto):
    # O site cola a situação ("Vigente", "Alterador", "Ativo (a)") na frente do nome do ato.
    return re.sub(r"^.{0,25}?(?=(Resolução|Instrução|Consulta|Portaria|Despacho|Orientação|Edital|Retificação|Aresto|Tomada|Aviso)\b)",
                  "", texto)


def ler_atos(pagina):
    atos, vistos = [], set()
    for k, dentro, depois in blocos(ler(pagina), r"acao=(detalharAtosArvore|abrirTextoAto)", chave_ato):
        m = re.search(r"(.{3,120}?\bde \d{1,2}[/.]\d{1,2}[/.]\d{4})\s*(.*)", dentro)
        if not m or k in vistos:
            continue
        vistos.add(k)
        atos.append({"chave": k, "titulo": titulo_do_ato(m[1]), "ementa": m[2] or depois[:600]})
    return atos


def avaliar_ato(ato, publicado, P):
    titulo, ementa = ato["titulo"], ato["ementa"]
    tipo, numero, seq, ano, orgao = ato["chave"]
    link = ANVISA + "?" + urllib.parse.urlencode({
        "acao": "abrirTextoAto", "link": "S", "tipo": tipo, "numeroAto": numero, "seqAto": seq,
        "valorAno": ano, "orgao": orgao, "cod_modulo": 293, "cod_menu": 8499}, safe="/")
    if re.search(r"\bRE\b", titulo) or orgao.startswith("RE/"):
        # RE trata de uma empresa por vez. Só interessa a medida preventiva sobre alimento.
        if "medida" not in simples(ementa) or "preventiva" not in simples(ementa):
            return None
        texto = simples(" ".join(t for _, t in ler(baixar(link))))
        if not re.search(r"tipo de produto\W{0,5}(\w+\W{1,3})?(aliment|aditivo|embalage)", texto):
            return None
        palavras = ["alimento"] + [p for p in ("amido", "fécula", "polvilho", "mandioca", "milho") if tem(simples(p), texto)]
        ementa = "Medida preventiva sobre alimento (pode ser recolhimento, apreensão ou proibição). Abra o texto para ver o produto."
    else:
        if achar(P["ignorar"], ementa):
            return None
        palavras = achar(P["procurar"], titulo + " " + ementa)
        if not palavras and "retifica" in simples(titulo + " " + ementa) and re.search(
                r"rdc|colegiada|instrucao normativa|consulta publica", simples(titulo)):
            # Correção de norma costuma vir sem dizer o assunto: confere no texto.
            palavras = achar(P["procurar"], " ".join(t for _, t in ler(baixar(link))))
        if not palavras:
            return None
    return montar("anvisa", "Anvisa", titulo, ementa, publicado, link, palavras)


def fonte_mapa(fonte, caminho, padrao, precisa):
    def consultar(desde, P):
        achados, lidos = [], 0
        for n in range(6):
            pagina = baixar(MAPA + caminho + (f"?b_start:int={30 * n}" if n else ""))
            datas = []
            for link, titulo, depois in blocos(ler(pagina), padrao, lambda l: l.split("?")[0].split("#")[0]):
                m = re.search(r"publicado\s*(?:em\s*)?(\d\d/\d\d/\d{4})", depois) or re.search(r"(\d\d/\d\d/\d{4})", depois)
                if not titulo or not m:
                    continue
                publicado = dia(m[1])
                datas.append(publicado)
                lidos += 1
                resumo = limpar(depois[:m.start()])[:400]
                if publicado < desde or achar(P["ignorar"], titulo):
                    continue
                palavras = achar(P["procurar"], titulo + " " + (resumo if precisa else ""))
                if not palavras or (precisa and not achar(P["noticia precisa ter"], titulo + " " + resumo)):
                    continue
                novo = montar(fonte, "MAPA", titulo, resumo if precisa else "", publicado, link, palavras)
                prazo = re.search(r"t[ée]rmino:?\s*(\d\d[/.]\d\d[/.]\d{4})", depois[:600], re.I)
                if prazo and not precisa:
                    novo["prazo"] = dia(prazo[1]).isoformat()
                achados.append(novo)
            if not datas:
                raise RuntimeError("a página do MAPA mudou de formato")
            if min(datas) < desde:
                break
        return achados, lidos, None
    return consultar


FONTES = [
    ("anvisa", "Anvisa: atos do dia no Diário Oficial", ANVISA + "?acao=abrirEmentario&cod_modulo=293&cod_menu=8499", fonte_anvisa),
    ("mapa-consultas", "MAPA: consultas públicas", MAPA + "/acesso-a-informacao/participacao-social/consultas-publicas/colecao-consulta-publica",
     fonte_mapa("mapa-consultas", "/acesso-a-informacao/participacao-social/consultas-publicas/colecao-consulta-publica",
                r"/consultas-publicas/20\d\d/.", False)),
    ("mapa-noticias", "MAPA: notícias sobre regras", MAPA + "/assuntos/noticias",
     fonte_mapa("mapa-noticias", "/assuntos/noticias", r"/agricultura/pt-br/assuntos/noticias/20\d\d/.", True)),
]


# ---------- gravar ----------
def montar(fonte, orgao, titulo, ementa, publicado, link, palavras):
    if urllib.parse.urlparse(link).hostname not in SITES:
        raise RuntimeError("link fora dos sites oficiais")
    # Nome de empresa não entra no painel: fica só no texto oficial.
    if re.search(r"\b(ltda|eireli|s\.a\.|s/a)(?=\W|$)", ementa, re.I):
        ementa = ""
    return {"id": link, "fonte": fonte, "orgao": orgao, "titulo": titulo[:400], "ementa": ementa[:600],
            "data": publicado.isoformat(), "link": link, "palavras": [p.replace("*", "").replace("+", "e") for p in palavras[:6]]}


def consultar():
    P = carregar_palavras()
    P.setdefault("ignorar", [])
    P.setdefault("noticia precisa ter", [])
    velho = json.loads(DADOS.read_text("utf-8")) if DADOS.exists() else {}
    agora = datetime.now(BRASILIA).isoformat(timespec="seconds")
    guardados = {a["id"]: a for a in velho.get("achados", [])}
    for a in guardados.values():
        if a["fonte"] == "anvisa":
            a["titulo"] = titulo_do_ato(a["titulo"])
    antes = {f["id"]: f for f in velho.get("fontes", [])}
    fontes = []
    for fid, nome, url, buscar in FONTES:
        f = antes.get(fid, {})
        ultima = f.get("ultima_ok")
        desde = HOJE - timedelta(days=PRIMEIRA_VEZ)
        if ultima:  # repete os 2 dias anteriores, porque publicação pode entrar atrasada no site
            desde = max(datetime.fromisoformat(ultima).date() - timedelta(days=2), HOJE - timedelta(days=NO_MAXIMO))
        novo = {"id": fid, "nome": nome, "url": url, "ok": False, "ultima_ok": ultima,
                "falha_desde": None, "erro": None, "aviso": None, "lidos": 0}
        try:
            achados, novo["lidos"], novo["aviso"] = buscar(desde, P)
            novo.update(ok=True, ultima_ok=agora)
            for a in achados:
                a["visto_em"] = guardados.get(a["id"], {}).get("visto_em", agora)
                guardados[a["id"]] = a
            print(f"OK     {nome}: leu {novo['lidos']} itens desde {desde}, {len(achados)} combinam")
        except Exception as e:  # uma fonte fora do ar não derruba as outras nem apaga nada
            novo["erro"] = str(e)[:200]
            novo["falha_desde"] = f.get("falha_desde") or agora
            print(f"FALHOU {nome}: {e}")
        fontes.append(novo)
    limite = (HOJE - timedelta(days=GUARDAR)).isoformat()
    lista = sorted((a for a in guardados.values() if a["data"] >= limite),
                   key=lambda a: (a["data"], a["titulo"]), reverse=True)
    DADOS.parent.mkdir(exist_ok=True)
    DADOS.write_text(json.dumps({"verificado_em": agora, "fontes": fontes, "achados": lista},
                                ensure_ascii=False, indent=1) + "\n", "utf-8")
    print(f"{len(lista)} achados guardados em {DADOS.relative_to(RAIZ)}")


def conferir():
    ruins = []
    for f in json.loads(DADOS.read_text("utf-8"))["fontes"]:
        if not f["ok"] and (HOJE - datetime.fromisoformat(f["falha_desde"]).date()).days >= DIAS_DE_FALHA:
            ruins.append(f"{f['nome']}: falhando desde {f['falha_desde'][:10]} ({f['erro']})")
    if ruins:
        raise SystemExit("\n".join(ruins))
    print("Nenhuma fonte com falha prolongada.")


if __name__ == "__main__":
    conferir() if "--conferir" in sys.argv else consultar()
