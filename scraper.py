import json
import os
import re
import time
import urllib.parse
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import xml.etree.ElementTree as ET
import requests
from bs4 import BeautifulSoup

URL_CAMARA = "https://www.riogrande.rs.leg.br"
URL_SAPL = "https://sapl.riogrande.rs.leg.br"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
}

BAIRROS_RG = [
    "Cassino", "Balneário Cassino", "Parque Marinha", "Junção", "Cidade Nova",
    "Centro", "Vila Militar", "Quinta", "Povo Novo", "Ilha dos Marinheiros",
    "Ilha da Torotama", "São João", "Santa Rosa", "Barra", "Lar Gaúcho",
    "Navegantes", "Buchholz", "Jardim do Sol", "Hidráulica", "Profilurb",
    "Castelo Branco", "São Miguel", "Bolaxa", "Senandes", "Querência",
    "Vila Maria", "Getúlio Vargas", "Trevo", "Taim", "Vila Braz"
]


def carregar_base():
    if os.path.exists("dados.json"):
        with open("dados.json", "r", encoding="utf-8") as f:
            return json.load(f)
    return {"executivo": [], "vereadores": [], "ultimas_movimentacoes": [], "mural_bairros": []}


def normalizar(txt):
    import unicodedata
    return "".join(
        c for c in unicodedata.normalize("NFD", (txt or "").lower())
        if unicodedata.category(c) != "Mn"
    )


def extrair_portal_novo_camara(vereadores_base):
    """Lê notícias oficiais, fotos e agenda de sessões do portal atual (riogrande.rs.leg.br)."""
    noticias_oficiais = []
    ultima_agenda = ""

    # 1. Página de Vereadores (fotos)
    try:
        resp = requests.get(f"{URL_CAMARA}/vereadores", headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for img in soup.find_all("img"):
                alt = normalizar(img.get("alt"))
                src = img.get("src") or ""
                if alt and src and not src.startswith("data:"):
                    if src.startswith("/"):
                        src = URL_CAMARA + src
                    for v in vereadores_base:
                        if not v.get("foto"):
                            if normalizar(v["nome"]) in alt or normalizar(v.get("nome_urna")) in alt:
                                v["foto"] = src
    except Exception as e:
        print(f"Aviso fotos portal Câmara: {e}")

    # 2. Agenda de Sessões Plenárias / Audiências
    try:
        resp = requests.get(f"{URL_CAMARA}/agendas", headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            texto = soup.get_text(" ", strip=True)
            datas = re.findall(r"\b\d{2}/\d{2}/202\d\b", texto)
            if datas:
                ultima_agenda = datas[0]
            else:
                # Fallback para mês/ano exibido na agenda
                m_mes = re.search(r"(Janeiro|Fevereiro|Março|Abril|Maio|Junho|Julho|Agosto|Setembro|Outubro|Novembro|Dezembro)\s+202\d", texto, re.I)
                if m_mes:
                    ultima_agenda = m_mes.group(0)
    except Exception as e:
        print(f"Aviso agenda Câmara: {e}")

    # 3. Últimas Notícias Oficiais da Câmara
    try:
        resp = requests.get(URL_CAMARA, headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/noticia/" in href:
                    titulo = a.get_text(" ", strip=True)
                    if len(titulo) > 15 and "LER MAIS" not in titulo.upper():
                        full_url = href if href.startswith("http") else URL_CAMARA + href
                        noticias_oficiais.append({
                            "titulo": titulo,
                            "url": full_url,
                            "fonte": "Câmara RG",
                            "ts": int(time.time()),
                            "data": datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y"),
                            "data_hora": datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y às %H:%M")
                        })
    except Exception as e:
        print(f"Aviso notícias portal Câmara: {e}")

    return vereadores_base, noticias_oficiais[:6], ultima_agenda


def extrair_presenca_sessoes(vereadores_base, ultima_agenda):
    """Lê resumos de sessões e listas de presença no SAPL para somar frequência real."""
    contagem_presenca = {v["nome"]: 0 for v in vereadores_base}
    total_sessoes_lidas = 0
    ultima_data_sessao = ultima_agenda

    try:
        resp = requests.get(f"{URL_SAPL}/sessao/pesquisar-sessao", headers=HEADERS, timeout=20)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            links_sessao = []
            for a in soup.find_all("a", href=True):
                m = re.search(r"/sessao/(\d+)", a["href"])
                if m:
                    sid = m.group(1)
                    if sid not in links_sessao:
                        links_sessao.append(sid)

            # Inspeciona as últimas 10 sessões listadas
            for sid in links_sessao[:10]:
                try:
                    r_resumo = requests.get(f"{URL_SAPL}/sessao/{sid}/resumo", headers=HEADERS, timeout=15)
                    if r_resumo.status_code != 200:
                        continue
                    txt_resumo = BeautifulSoup(r_resumo.text, "html.parser").get_text(" ", strip=True)
                    txt_norm = normalizar(txt_resumo)

                    if "lista de presenca" in txt_norm or "presenca" in txt_norm:
                        total_sessoes_lidas += 1
                        if not ultima_data_sessao:
                            datas = re.findall(r"\b\d{2}/\d{2}/202\d\b", txt_resumo)
                            if datas:
                                ultima_data_sessao = datas[0]

                        for v in vereadores_base:
                            nome_n = normalizar(v["nome"])
                            urna_n = normalizar(v.get("nome_urna"))
                            # Verifica sobrenome principal ou nome de urna na lista de presença
                            partes = [p for p in nome_n.split() if len(p) > 3]
                            sobrenome = partes[-1] if partes else nome_n
                            if (urna_n and urna_n in txt_norm) or (sobrenome in txt_norm and partes[0] in txt_norm):
                                contagem_presenca[v["nome"]] += 1
                    time.sleep(0.2)
                except Exception:
                    continue
    except Exception as e:
        print(f"Aviso leitura sessões: {e}")

    for v in vereadores_base:
        if "presenca" not in v:
            v["presenca"] = {"presentes": 0, "total": 0, "ultima_sessao": "Mistério..."}
        if total_sessoes_lidas > 0:
            v["presenca"]["presentes"] = contagem_presenca[v["nome"]]
            v["presenca"]["total"] = total_sessoes_lidas
        if ultima_data_sessao:
            v["presenca"]["ultima_sessao"] = ultima_data_sessao

    return vereadores_base


def detectar_fonte(titulo, link):
    t = (titulo + " " + link).lower()
    if "instagram.com" in t:
        return "Instagram"
    if "facebook.com" in t:
        return "Facebook"
    if "litoraneo" in t:
        return "O Litorâneo"
    if "papareia" in t:
        return "Papareia News"
    if "riograndetem" in t:
        return "Rio Grande TEM"
    if "gauchazh" in t or "gzh" in t:
        return "GZH"
    if "oceano" in t:
        return "Grupo Oceano"
    if "riogrande.rs.leg.br" in t:
        return "Câmara RG"
    if "riogrande.rs.gov.br" in t:
        return "Prefeitura RG"
    return "Imprensa Local"


def buscar_noticias_rss(query, limite=6):
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    resultados = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        root = ET.fromstring(resp.content)
        for item in root.findall("./channel/item")[:limite]:
            titulo = item.find("title").text if item.find("title") is not None else ""
            link = item.find("link").text if item.find("link") is not None else ""
            pub = item.find("pubDate").text if item.find("pubDate") is not None else ""
            ts = 0
            data_fmt = ""
            data_hora_fmt = ""
            if pub:
                try:
                    dt = parsedate_to_datetime(pub)
                    ts = int(dt.timestamp())
                    dt_br = dt.astimezone(timezone(timedelta(hours=-3)))
                    data_fmt = dt_br.strftime("%d/%m/%Y")
                    data_hora_fmt = dt_br.strftime("%d/%m/%Y às %H:%M")
                except Exception:
                    pass
            titulo_limpo = re.sub(r"\s+-\s+[^-]+$", "", titulo).strip()
            resultados.append({
                "titulo": titulo_limpo,
                "url": link,
                "fonte": detectar_fonte(titulo, link),
                "ts": ts,
                "data": data_fmt,
                "data_hora": data_hora_fmt
            })
    except Exception as e:
        print(f"Erro RSS ({query}): {e}")
    return resultados


def main():
    atual = carregar_base()
    executivo = atual.get("executivo", [])
    vereadores, noticias_oficiais, ultima_agenda = extrair_portal_novo_camara(atual.get("vereadores", []))
    vereadores = extrair_presenca_sessoes(vereadores, ultima_agenda)

    mais_recente_global = atual.get("ultima_atividade_imprensa", {
        "timestamp": 0, "data_hora": "", "politico": "", "titulo": "", "url": ""
    })

    # Atualiza Executivo
    for ex in executivo:
        nome_busca = ex.get("nome_urna") or ex["nome"]
        q_imprensa = f'"{nome_busca}" "Rio Grande"'
        q_redes = f'"{nome_busca}" "Rio Grande" (site:instagram.com OR site:facebook.com)'
        noticias = buscar_noticias_rss(q_imprensa, limite=4) + buscar_noticias_rss(q_redes, limite=2)
        vistas = set()
        unicas = []
        for n in sorted(noticias, key=lambda x: x["ts"], reverse=True):
            if n["titulo"] not in vistas:
                vistas.add(n["titulo"])
                unicas.append(n)
        if unicas:
            ex["atividades"] = unicas[:4]
            ex["ultima_noticia_ts"] = unicas[0]["ts"]
            ex["ultima_noticia_data"] = unicas[0]["data"]
            if unicas[0]["ts"] > mais_recente_global.get("timestamp", 0):
                mais_recente_global = {
                    "timestamp": unicas[0]["ts"],
                    "data_hora": unicas[0]["data_hora"],
                    "politico": nome_busca,
                    "titulo": unicas[0]["titulo"],
                    "url": unicas[0]["url"]
                }
        time.sleep(0.3)

    # Atualiza os 21 Vereadores
    for v in vereadores:
        nome_busca = v.get("nome_urna") or v["nome"]
        q_imprensa = f'"{nome_busca}" ("Rio Grande" OR "Câmara")'
        q_redes = f'"{nome_busca}" "Rio Grande" (site:instagram.com OR site:facebook.com)'
        noticias = buscar_noticias_rss(q_imprensa, limite=4) + buscar_noticias_rss(q_redes, limite=2)

        vistas = set()
        unicas = []
        bairros_atuais = set(v.get("bairros_atuacao", []))

        for n in sorted(noticias, key=lambda x: x["ts"], reverse=True):
            if n["titulo"] not in vistas:
                vistas.add(n["titulo"])
                unicas.append(n)
                for b in BAIRROS_RG:
                    if b.lower() in n["titulo"].lower():
                        bairros_atuais.add(b)

        v["bairros_atuacao"] = sorted(list(bairros_atuais))

        if unicas:
            v["atividades"] = unicas[:4]
            v["ultima_noticia_ts"] = unicas[0]["ts"]
            v["ultima_noticia_data"] = unicas[0]["data"]
            if unicas[0]["ts"] > mais_recente_global.get("timestamp", 0):
                mais_recente_global = {
                    "timestamp": unicas[0]["ts"],
                    "data_hora": unicas[0]["data_hora"],
                    "politico": nome_busca,
                    "titulo": unicas[0]["titulo"],
                    "url": unicas[0]["url"]
                }
        time.sleep(0.3)

    vereadores.sort(key=lambda x: x.get("ultima_noticia_ts", 0), reverse=True)

    # Radar geral da imprensa de Rio Grande + notícias oficiais da Câmara
    manchetes_gerais = buscar_noticias_rss(
        '("Câmara de Vereadores" OR "Prefeitura" OR "vereador") "Rio Grande" (O Litorâneo OR Papareia OR Rio Grande TEM OR GZH OR Oceano)',
        limite=8
    )
    if not manchetes_gerais:
        manchetes_gerais = buscar_noticias_rss('"Câmara de Vereadores" "Rio Grande" RS', limite=6)

    todas_manchetes = manchetes_gerais + noticias_oficiais

    if manchetes_gerais and manchetes_gerais[0]["ts"] > mais_recente_global.get("timestamp", 0):
        mais_recente_global = {
            "timestamp": manchetes_gerais[0]["ts"],
            "data_hora": manchetes_gerais[0]["data_hora"],
            "politico": "Legislativo / Executivo RG",
            "titulo": manchetes_gerais[0]["titulo"],
            "url": manchetes_gerais[0]["url"]
        }

    agora_br = datetime.now(timezone(timedelta(hours=-3))).strftime("%d/%m/%Y às %H:%M")

    saida = {
        "cidade": "Rio Grande - RS",
        "fonte": URL_CAMARA,
        "email_contato": atual.get("email_contato", "radar.legislativo.riogrande@gmail.com"),
        "atualizado_em": agora_br,
        "ultima_atividade_imprensa": mais_recente_global,
        "executivo": executivo,
        "vereadores": vereadores,
        "ultimas_movimentacoes": todas_manchetes if todas_manchetes else atual.get("ultimas_movimentacoes", []),
        "mural_bairros": atual.get("mural_bairros", [])
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

    print(f"Radar Rio Grande atualizado em {agora_br}")


if __name__ == "__main__":
    main()
