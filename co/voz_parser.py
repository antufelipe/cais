"""Parser dos comandos de voz do Cais: regras + busca aproximada contra os nomes vivos.

Python puro, sem LLM e sem rede. Usa rapidfuzz quando está instalado (dependência opcional da voz,
ativada por `ativar_rapidfuzz()` depois da instalação sob demanda) e cai para difflib sem ele.
Vem do protótipo medido (parser v2) com as duas correções que o relatório deixou de fora:

1. "projeto" ou "aba" dito com um nome que não casa NÃO cai no Projeto ou na aba atual: volta
   `nao_reconhecido` com o nome ouvido (o front avisa e não executa nada).
2. "dispara a aba X que …" (verbo de entrega trocado pelo STT) vira enviar_aba, com prévia.

    interpretar("Cais, avisa a aba API que roda os testes", estado)
    -> {"intencao": "enviar_aba", "alvo": "API", "texto": "roda os testes", "confianca": 0.95,
        "precisa_confirmar": True, "agente": None, "prefixo": "cais", "nao_reconhecido": None}

estado = {"projetos": [...], "abas": [...], "grupos": [...], "agentes": [...]}

Intenções: ir_projeto, ir_aba, enviar_aba, nova_conversa, fechar_aba, proxima_atencao,
bordo (alvo "abrir"/"fechar"/"alternar"), alternar_grupo, ditado (sem prefixo "Cais"),
desconhecido (tem prefixo mas não casou nenhuma regra), vazio.

Regras de segurança:
- fechar_aba e enviar_aba sempre pedem confirmação (prévia).
- prefixo "fraco" (Casa, Caixa, Quais…) só vale com vírgula/pausa logo depois + verbo de comando,
  e sempre pede confirmação; sem isso, é ditado.
- alvo entre 60 e 72 pontos só é aceito com palavra-chave explícita ("projeto", "aba"), folga de
  15 pontos sobre o 2º colocado e confirmação.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from difflib import SequenceMatcher

MOTOR = "difflib"  # ou "rapidfuzz", depois de ativar_rapidfuzz()


def similaridade(a: str, b: str) -> float:
    """0..100. Trocada por fuzz.ratio quando o rapidfuzz está disponível (os testes também a trocam)."""
    return SequenceMatcher(None, a, b).ratio() * 100.0


def ativar_rapidfuzz() -> bool:
    """Usa o rapidfuzz se ele puder ser importado agora (a voz o instala sob demanda). True se ativou."""
    global similaridade, MOTOR
    try:
        from rapidfuzz import fuzz
    except ImportError:
        return False

    def _rf(a: str, b: str) -> float:
        return float(fuzz.ratio(a, b))

    similaridade = _rf
    MOTOR = "rapidfuzz"
    return True


ativar_rapidfuzz()


# ---------------------------------------------------------------- normalização

def normalizar(s: str) -> str:
    """minúsculas, sem acento, sem pontuação, espaços simples."""
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Tok:
    n: str      # normalizado
    ini: int    # posição no texto original
    fim: int


_RE_TOK = re.compile(r"\w+(?:[-']\w+)*|:")


def tokenizar(texto: str) -> list[Tok]:
    return [Tok(normalizar(m.group()) if m.group() != ":" else ":", m.start(), m.end())
            for m in _RE_TOK.finditer(texto)]


# ---------------------------------------------------------------- vocabulário

HESITACOES = {"e", "eh", "ehh", "ha", "han", "hum", "hm", "humm", "ah", "ahn", "aham", "tipo", "ne", "entao"}
CHAMADAS = {"ei", "oi", "hey", "ola", "ok", "okay"}  # antes do "Cais" ("o" fica de fora: "O cais do porto…")
# Grafias do STT para "Cais". Fortes: aceitas sozinhas (ou similaridade >= 85 com "cais").
PREFIXO_FORTE = {"cais", "kais", "caiss", "kaiz", "caiz", "cays", "kays", "caix"}
_RE_PREFIXO_GRUDADO = re.compile(r"^(e|ei|i|hei|oi)?[ck]ai[sz]{1,2}$")  # "Icais", "Eicais"
# Fracas: palavras reais parecidas; exigem vírgula logo depois + verbo de comando, e confirmação.
PREFIXO_FRACO = {"casa", "caixa", "quais", "cas", "kai", "cai", "case", "gais", "caes", "cause"}

V_ENVIAR = {"avisa", "avise", "manda", "mande", "diz", "diga", "fala", "fale", "escreve", "escreva",
            "pede", "peca", "responde", "responda", "envia", "envie", "pergunta", "pergunte",
            "lembra", "lembre", "comenta", "informa", "informe"}
V_FECHAR = {"fecha", "fechar", "feche", "encerra", "encerrar", "encerre", "mata", "finaliza", "finalizar"}
V_ESCONDER = {"esconde", "esconder", "oculta", "ocultar", "recolhe", "recolher", "tira", "some"} | V_FECHAR
V_MOSTRAR = {"abre", "abrir", "abra", "mostra", "mostrar", "mostre", "exibe", "exibir", "expande", "ver"}
V_NAVEGAR = {"vai", "va", "ir", "volta", "foca", "leva", "troca", "muda", "alterna", "entra", "quero",
             "nova", "novo", "proxima", "quem", "tem", "alguem", "cria", "comeca", "projeto", "aba"}
V_COMANDO = V_ENVIAR | V_ESCONDER | V_MOSTRAR | V_NAVEGAR
PALAVRA_ABA = {"aba", "abas", "abba", "aaba"}
PALAVRA_BORDO = {"bordo", "borda", "bordos", "bordou"}
DEITICOS = {"esta", "essa", "atual", "aqui", "isso", "este", "esse"}
LIGACOES = {"a", "o", "as", "os", "para", "pra", "pro", "na", "no", "ao", "do", "da", "de", "em",
            "um", "uma", "com", "por", "favor", "me", "leva", "vai", "ir", "volta", "foca", "quero",
            "abre", "abrir", "abra", "mostra", "mostrar", "troca", "trocar", "muda", "mudar", "alterna",
            "alternar", "agora", "projeto", "aba", "grupo", "abas", "entra"}
# palavras reais que começam com "aba" (não desgrudar)
_ABA_REAIS = {"abaixo", "abaixa", "abaixar", "abacaxi", "abandona", "abandonar", "abafa", "abastece", "abate"}

LIMIAR_ALVO = 72.0      # aceita direto
LIMIAR_CONFIRMA = 60.0  # aceita pedindo confirmação (só com palavra-chave explícita e folga)
FOLGA = 15.0
RANKING_MAX_TOKENS = 40  # o alvo vem no começo da fala; um texto longo não multiplica o custo da busca


# ---------------------------------------------------------------- busca aproximada

def ranking(toks: list[Tok], candidatos: list[str], max_janela: int = 6):
    """Melhor pontuação de cada candidato sobre janelas de 1..6 tokens.

    Devolve lista [(pontuação, candidato, fim_da_janela)] em ordem decrescente.
    Também compara a janela sem espaços (siglas soletradas: "a p i" -> "api"). Só as janelas que começam
    nos primeiros RANKING_MAX_TOKENS tokens (custo ~ tokens x janelas x candidatos).
    """
    melhor: dict[str, tuple[float, int]] = {}
    norm = [(c, normalizar(c)) for c in candidatos]
    palavras = [t.n for t in toks]
    for i in range(min(len(palavras), RANKING_MAX_TOKENS)):
        if palavras[i] == ":":
            break
        for j in range(i + 1, min(len(palavras), i + max_janela) + 1):
            if ":" in palavras[i:j]:
                break
            jan = " ".join(palavras[i:j])
            junta = jan.replace(" ", "")
            if len(junta) < 3:  # evita casar "a" com "API"
                continue
            for c, cn in norm:
                s = max(similaridade(jan, cn), similaridade(junta, cn.replace(" ", "")))
                if s > melhor.get(c, (-1.0, 0))[0] + 1e-9:
                    melhor[c] = (s, j)
    return sorted(((s, c, j) for c, (s, j) in melhor.items()), key=lambda x: -x[0])


def melhor_alvo(toks, candidatos, max_janela=6):
    """(candidato, pontuação, fim_da_janela) do 1º colocado, ou (None, 0, -1)."""
    r = ranking(toks, candidatos, max_janela)
    return (r[0][1], r[0][0], r[0][2]) if r else (None, 0.0, -1)


def escolher(toks, candidatos, explicito: bool):
    """Decide o alvo. Devolve (candidato|None, pontuação, fim, precisa_confirmar)."""
    r = ranking(toks, candidatos)
    if not r:
        return None, 0.0, -1, False
    s, c, j = r[0]
    segundo = r[1][0] if len(r) > 1 else 0.0
    if s >= LIMIAR_ALVO:
        return c, s, j, s - segundo < 5  # empate técnico -> confirma
    if explicito and s >= LIMIAR_CONFIRMA and s - segundo >= FOLGA:
        return c, s, j, True
    return None, s, -1, False


def _sem_ligacoes(toks: list[Tok]) -> list[Tok]:
    return [t for t in toks if t.n not in LIGACOES and t.n not in HESITACOES]


def _texto_original(texto: str, toks: list[Tok], k: int) -> str:
    """Texto do usuário a partir do token k, pulando 'que', ':' e vírgulas iniciais."""
    while k < len(toks) and toks[k].n in {"que", ":", "pra", "para", "pedindo"}:
        k += 1
    if k >= len(toks):
        return ""
    return texto[toks[k].ini:].strip().rstrip(".").strip()


def _desgrudar(toks: list[Tok]) -> list[Tok]:
    """Corrige fronteiras de palavra comuns no STT: "abaloge" -> "aba loge", "projetos pline" -> "projeto spline"."""
    out: list[Tok] = []
    k = 0
    while k < len(toks):
        t = toks[k]
        if t.n.startswith("aba") and len(t.n) > 4 and t.n not in _ABA_REAIS and t.n not in PALAVRA_ABA:
            out += [Tok("aba", t.ini, t.ini + 3), Tok(t.n[3:], t.ini + 3, t.fim)]
        elif t.n == "projetos" and k + 1 < len(toks) and toks[k + 1].n != ":":
            nx = toks[k + 1]
            out += [Tok("projeto", t.ini, t.fim - 1), Tok("s" + nx.n, t.fim - 1, nx.fim)]
            k += 1
        else:
            out.append(t)
        k += 1
    return out


def _e_verbo(t: Tok, conjunto: set[str], limiar: float = 80) -> bool:
    if t.n in conjunto:
        return True
    return len(t.n) >= 4 and any(len(v) >= 4 and similaridade(t.n, v) >= limiar for v in conjunto)


# ---------------------------------------------------------------- prefixo

def _achar_prefixo(texto: str, toks: list[Tok]):
    """Devolve (força, índice do 1º token depois do prefixo). força: 'forte' | 'fraco' | None."""
    i = 0
    while i < len(toks) and i < 3 and (toks[i].n in HESITACOES or toks[i].n in CHAMADAS):
        i += 1
    if i >= len(toks):
        return None, 0
    w = toks[i].n
    if w in PREFIXO_FORTE or _RE_PREFIXO_GRUDADO.match(w) or (len(w) >= 4 and similaridade(w, "cais") >= 85):
        return "forte", i + 1
    if w in PREFIXO_FRACO:
        pausa = texto[toks[i].fim:toks[i].fim + 1] in {",", ".", "!", ":"}
        prox = next((t for t in toks[i + 1:] if t.n not in HESITACOES), None)
        if pausa and prox is not None and _e_verbo(prox, V_COMANDO):
            return "fraco", i + 1
    return None, 0


# ---------------------------------------------------------------- interpretação

def _res(intencao, alvo=None, texto=None, conf=0.0, confirmar=False, agente=None, prefixo=None,
         nao_reconhecido=None):
    return {"intencao": intencao, "alvo": alvo, "texto": texto, "confianca": round(conf, 3),
            "precisa_confirmar": bool(confirmar or nao_reconhecido or (intencao not in ("ditado",) and conf < 0.7)),
            "agente": agente, "prefixo": prefixo, "nao_reconhecido": nao_reconhecido}


def _trecho(texto: str, toks: list[Tok]) -> str | None:
    """O nome como foi ouvido (texto original do 1º ao último token), para o aviso "não reconheci 'X'"."""
    if not toks:
        return None
    return texto[toks[0].ini:toks[-1].fim].strip() or None


def _tem(toks, conjunto):
    return any(t.n in conjunto for t in toks)


def _idx(toks, conjunto):
    for k, t in enumerate(toks):
        if t.n in conjunto:
            return k
    return -1


def _tem_fuzzy(toks, palavra, limiar=84):
    return any(similaridade(t.n, palavra) >= limiar for t in toks)


def _idx_fuzzy(toks, palavra, limiar=84):
    for k, t in enumerate(toks):
        if similaridade(t.n, palavra) >= limiar:
            return k
    return -1


def _comando(texto: str, r: list[Tok], estado: dict):
    """r = tokens depois do prefixo. Devolve dict ou None."""
    projetos, abas = estado.get("projetos", []), estado.get("abas", [])
    grupos, agentes = estado.get("grupos", []), estado.get("agentes", [])
    limpo = _desgrudar([t for t in r if t.n not in HESITACOES])
    if not limpo:
        return None
    s = " ".join(t.n for t in limpo)
    cabeca = limpo[:3]  # verbo principal fica no começo

    # 1. enviar a uma aba: verbo de entrega no início
    kv = next((k for k, t in enumerate(cabeca) if _e_verbo(t, V_ENVIAR, 85)), -1)  # 85: "esconde"~"responde"=80
    if kv >= 0:
        resto = limpo[kv + 1:]
        k = 0  # pula "para a aba", "na aba", "o", ...
        while k < len(resto) and (resto[k].n in {"para", "pra", "pro", "a", "o", "na", "no", "ao", "do", "da"}
                                  or resto[k].n in PALAVRA_ABA):
            k += 1
        explicito = any(t.n in PALAVRA_ABA for t in resto[:k])
        alvo, sc, fim, conf_extra = escolher(resto[k:], abas, explicito)
        if alvo:
            txt = _texto_original(texto, resto, k + fim)
            conf = 0.95 * sc / 100 * (1.0 if txt else 0.6)
            return _res("enviar_aba", alvo, txt or None, conf, confirmar=True)
        return _res("enviar_aba", None, _texto_original(texto, resto, k), 0.4, confirmar=True)

    # 2. bordo
    # "painel" só no comando curto ("abre o painel"): numa frase maior pode ser o nome de uma aba ou de um projeto
    nucleo = [t for t in limpo if t.n not in ("o", "a", "meu")]
    if _tem(limpo, PALAVRA_BORDO) or (len(nucleo) == 2 and nucleo[1].n in ("painel", "paineis")
                                      and (_e_verbo(nucleo[0], V_ESCONDER) or _tem(nucleo[:1], V_MOSTRAR))):
        if any(_e_verbo(t, V_ESCONDER) for t in limpo):
            return _res("bordo", "fechar", conf=0.95)
        if _tem(limpo, V_MOSTRAR):
            return _res("bordo", "abrir", conf=0.95)
        return _res("bordo", "alternar", conf=0.85)

    # 3. fechar aba (sempre confirma)
    kf = next((k for k, t in enumerate(cabeca) if _e_verbo(t, V_FECHAR)), -1)
    if kf >= 0:
        resto = limpo[kf + 1:]
        alvo, sc, _, _c = escolher(_sem_ligacoes(resto), abas, _tem(resto, PALAVRA_ABA))
        if alvo:
            return _res("fechar_aba", alvo, conf=0.95 * sc / 100, confirmar=True)
        if _tem(resto, DEITICOS) or not _sem_ligacoes(resto):
            return _res("fechar_aba", None, conf=0.9, confirmar=True)
        # um nome foi dito e não casou: nunca vira "fechar a aba atual" (correção 1)
        return _res("fechar_aba", None, conf=0.5, confirmar=True,
                    nao_reconhecido=_trecho(texto, _sem_ligacoes(resto)))

    # 4. próxima que precisa de mim
    if (re.search(r"\bprecisa(m)? de mim\b", s) or re.search(r"\b(me )?esperando\b", s)
            or re.search(r"\bproxim[ao]\b", s) and not _tem(limpo, PALAVRA_ABA | {"projeto"})
            or re.search(r"\bproxim[ao] aba\b", s)):
        return _res("proxima_atencao", conf=0.9)

    # 5. nova conversa
    if re.search(r"\b(nova|novo) (conversa|chat|sessao|aba)\b|\bconversa nova\b", s):
        agente = None
        for a in agentes:
            if _tem_fuzzy(limpo, normalizar(a), 85):
                agente = a
        k = _idx_fuzzy(limpo, "projeto", 85)
        cand = limpo[k + 1:] if k >= 0 else limpo
        cand = [t for t in _sem_ligacoes(cand) if t.n not in {"nova", "novo", "conversa", "chat", "comeca",
                                                               "cria", "inicia", "abre"}
                and not (agente and similaridade(t.n, normalizar(agente)) >= 85)]
        alvo, sc, _, conf_extra = escolher(cand, projetos, k >= 0)
        if alvo:
            return _res("nova_conversa", alvo, conf=0.95 * sc / 100, confirmar=conf_extra, agente=agente)
        nomes = [t for t in cand if t.n not in DEITICOS]
        if k >= 0 and nomes:  # "projeto LED": não cai no Projeto atual (correção 1, caso n03 com ruído)
            return _res("nova_conversa", None, conf=0.3, confirmar=True, agente=agente,
                        nao_reconhecido=_trecho(texto, nomes))
        return _res("nova_conversa", None, conf=0.9, agente=agente)

    # 6. grupo de abas
    if _tem_fuzzy(limpo, "grupo", 85):
        k = _idx_fuzzy(limpo, "grupo", 85)
        alvo, sc, _, conf_extra = escolher(_sem_ligacoes(limpo[k + 1:]), grupos, True)
        if alvo:
            return _res("alternar_grupo", alvo, conf=0.95 * sc / 100, confirmar=conf_extra)
        return _res("alternar_grupo", None, conf=0.4)

    # 7. ir para aba (palavra "aba" presente)
    k = _idx(limpo, PALAVRA_ABA)
    if k >= 0:
        resto = limpo[k + 1:]
        alvo, sc, fim, conf_extra = escolher(resto, abas, True)  # sem tirar ligações: "a p i" -> "api"
        if alvo:
            # "dispara a aba X que <texto>": o STT trocou o verbo de entrega; vira envio com prévia (correção 2)
            depois = resto[fim:]
            if len(depois) >= 2 and depois[0].n in {"que", ":"}:
                txt = _texto_original(texto, resto, fim)
                if txt:
                    return _res("enviar_aba", alvo, txt, conf=0.9 * sc / 100, confirmar=True)
            return _res("ir_aba", alvo, conf=0.95 * sc / 100, confirmar=conf_extra)

    # 8. ir para projeto ("projeto" presente) ou nome solto (projeto ou aba, o que casar melhor)
    k = _idx_fuzzy(limpo, "projeto", 85)
    cand = _sem_ligacoes(limpo[k + 1:] if k >= 0 else limpo)
    if k >= 0:
        ap, sp, _, conf_extra = escolher(cand, projetos, True)
        if ap:
            return _res("ir_projeto", ap, conf=0.95 * sp / 100, confirmar=conf_extra)
    ap, sp, _ = melhor_alvo(cand, projetos)
    aa, sa, _ = melhor_alvo(cand, abas)
    if max(sp, sa) >= LIMIAR_ALVO:
        if sp >= sa:
            return _res("ir_projeto", ap, conf=0.85 * sp / 100, confirmar=abs(sp - sa) < 5)
        return _res("ir_aba", aa, conf=0.85 * sa / 100, confirmar=abs(sp - sa) < 5)
    return None


def interpretar(texto: str, estado: dict) -> dict:
    texto = (texto or "").strip()
    toks = tokenizar(texto)
    if not toks:
        return _res("vazio", conf=1.0)
    forca, i = _achar_prefixo(texto, toks)
    if forca:
        r = _comando(texto, toks[i:], estado)
        if r is not None:
            if forca == "fraco":
                r["confianca"] = round(r["confianca"] * 0.85, 3)
                r["precisa_confirmar"] = True
            r["prefixo"] = toks[i - 1].n
            return r
        if forca == "forte":
            return _res("desconhecido", texto=_texto_original(texto, toks, i), conf=0.3,
                        confirmar=True, prefixo=toks[i - 1].n)
    return _res("ditado", texto=texto, conf=0.9)

