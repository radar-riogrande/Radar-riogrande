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

URL_CAMARA = "https://www.riogrande.rs.leg.br/vereadores"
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


def extrair_dados_camara(vereadores_base):
    """Tenta atualizar fotos oficiais e dados públicos do portal da Câmara."""
    try:
        resp = requests.get(URL_CAMARA, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return vereadores_base
        soup = BeautifulSoup(resp.text, "html.parser")
        mapa_fotos = {}
        for img in soup.find_all("img"):
            alt = (img.get("alt") or "").strip().lower()
            src = img.get("src") or ""
            if alt and src and not src.startswith("data:"):
                if src.startswith("/"):
                    src = "https://www.riogrande.rs.leg.br" + src
                mapa_fotos[alt] = src

        for v in vereadores_base:
            nome_l = v["nome"].lower()
            urna_l = (v.get("nome_urna") or "").lower()
            for alt_txt, url_img in mapa_fotos.items():
                if nome_l in alt_txt or (urna_l and urna_l in alt_txt):
                    v["foto"] = url_img
                    break
    except Exception as e:
        print(f"Aviso portal Câmara: {e}")
    return vereadores_base


def extrair_presenca_sapl(vereadores_base):
    """Consulta o SAPL da Câmara para tentar atualizar a última sessão registrada."""
    try:
        resp = requests.get(f"{URL_SAPL}/sessao/pesquisar-sessao", headers=HEADERS, timeout=15)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "html.parser")
            texto = soup.get_text(" ", strip=True)
            datas = re.findall(r"\b\d{2}/\d{2}/202\d\b", texto)
            if datas:
                ultima = datas[0]
                for v in vereadores_base:
                    if "presenca" not in v:
                        v["presenca"] = {"presentes": 0, "total": 0, "ultima_sessao": ultima}
                    else:
                        v["presenca"]["ultima_sessao"] = ultima
    except Exception as e:
        print(f"Aviso SAPL: {e}")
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
    vereadores = extrair_dados_camara(atual.get("vereadores", []))
    vereadores = extrair_presenca_sapl(vereadores)

    mais_recente_global = atual.get("ultima_atividade_imprensa", {
        "timestamp": 0, "data_hora": "", "politico": "", "titulo": "", "url": ""
    })

    # Atualiza Executivo (Prefeita e Vice)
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
        time.sleep(0.35)

    # Atualiza os 21 Vereadores (Imprensa + Facebook/Instagram públicos + Detecção de Bairros)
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
        time.sleep(0.35)

    vereadores.sort(key=lambda x: x.get("ultima_noticia_ts", 0), reverse=True)

    # Radar geral da imprensa de Rio Grande
    manchetes_gerais = buscar_noticias_rss(
        '("Câmara de Vereadores" OR "Prefeitura" OR "vereador") "Rio Grande" (O Litorâneo OR Papareia OR Rio Grande TEM OR GZH OR Oceano)',
        limite=10
    )
    if not manchetes_gerais:
        manchetes_gerais = buscar_noticias_rss('"Câmara de Vereadores" "Rio Grande" RS', limite=8)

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
        "ultimas_movimentacoes": manchetes_gerais if manchetes_gerais else atual.get("ultimas_movimentacoes", []),
        "mural_bairros": atual.get("mural_bairros", [])
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

    print(f"Radar Rio Grande atualizado em {agora_br}")


if __name__ == "__main__":
    main()
