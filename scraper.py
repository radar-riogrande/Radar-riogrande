import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from urllib.parse import quote_plus, urljoin
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.riogrande.rs.leg.br"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RadarCidadaoRG/2.0"
}

FONTES_LOCAIS = [
    ("O Litorâneo", "site:olitoraneo.com.br"),
    ("Papareia News", "site:papareianews.com"),
    ("Rio Grande TEM", "site:riograndetem.com.br"),
    ("GZH Zona Sul", "site:gauchazh.clicrbs.com.br \"Rio Grande\""),
    ("Rádio Oceano", "\"oceano\" \"Rio Grande\""),
    ("Rio Grande Atento", "\"Rio Grande Atento\""),
    ("Rio Grande em Foco", "\"Rio Grande em Foco\""),
    ("Rio Grande Notícias", "\"Rio Grande Notícias\"")
]

def carregar_dados_atuais():
    try:
        with open("dados.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"vereadores": [], "ultimas_movimentacoes": []}

def buscar_rss_google_news(consulta, fonte_padrao="Imprensa Local", limite=8):
    url = f"https://news.google.com/rss/search?q={quote_plus(consulta)}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    resultados = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:limite]:
            titulo_bruto = item.findtext("title", "").strip()
            link = item.findtext("link", "").strip()
            pub_date = item.findtext("pubDate", "").strip()
            source_el = item.find("source")
            fonte = source_el.text.strip() if source_el is not None and source_el.text else fonte_padrao

            titulo = titulo_bruto.rsplit(" - ", 1)[0].strip() if " - " in titulo_bruto else titulo_bruto
            data_fmt = pub_date[:16] if pub_date else ""

            if titulo and link:
                resultados.append({
                    "titulo": titulo[:220],
                    "fonte": fonte,
                    "data": data_fmt,
                    "url": link
                })
    except Exception:
        pass
    return resultados

def enriquecer_camara(vereadores):
    try:
        resp = requests.get(f"{BASE_URL}/vereadores", headers=HEADERS, timeout=25)
        if resp.status_code != 200:
            return vereadores
        soup = BeautifulSoup(resp.text, "html.parser")
        links_camara = soup.select("a[href*='/vereador']")

        for v in vereadores:
            apelido = v.get("nome_urna", v["nome"]).lower()
            primeiro = v["nome"].split()[0].lower()
            for a in links_camara:
                txt = a.get_text(" ", strip=True).lower()
                if apelido in txt or (len(primeiro) > 3 and primeiro in txt):
                    href = urljoin(BASE_URL, a.get("href", "/vereadores"))
                    v["perfil_url"] = href
                    img = a.select_one("img")
                    if img and img.get("src"):
                        v["foto"] = urljoin(BASE_URL, img["src"])
                    break
    except Exception:
        pass
    return vereadores

def coletar_noticias_locais_gerais():
    todas = []
    vistos = set()

    for nome_veiculo, filtro in FONTES_LOCAIS:
        query = f"{filtro} (vereador OR Câmara OR prefeitura OR política OR Rio Grande)"
        itens = buscar_rss_google_news(query, fonte_padrao=nome_veiculo, limite=5)
        for it in itens:
            if it["titulo"] not in vistos:
                vistos.add(it["titulo"])
                todas.append(it)

    return todas[:25]

def main():
    atual = carregar_dados_atuais()
    vereadores = atual.get("vereadores", [])
    vereadores = enriquecer_camara(vereadores)

    noticias_gerais = coletar_noticias_locais_gerais()

    dominios_locais = "(site:olitoraneo.com.br OR site:papareianews.com OR site:riograndetem.com.br OR site:gauchazh.clicrbs.com.br OR \"Rio Grande Atento\" OR \"Rio Grande em Foco\" OR \"Oceano\" OR \"Rio Grande Notícias\")"

    for v in vereadores:
        nome_busca = v.get("nome_urna") or v["nome"].split("(")[0].strip()
        query_vereador = f"\"{nome_busca}\" \"Rio Grande\" {dominios_locais}"
        noticias_v = buscar_rss_google_news(query_vereador, fonte_padrao="Imprensa Local", limite=4)

        if not noticias_v:
            noticias_v = buscar_rss_google_news(f"\"{nome_busca}\" \"Rio Grande\"", fonte_padrao="Notícias RG", limite=3)

        # Combina atividades fixas (ex: Mesa Diretora) com notícias encontradas
        fixas = [a for a in v.get("atividades", []) if a.get("fixa")]
        novas = [
            {
                "titulo": n["titulo"],
                "fonte": n["fonte"],
                "data": n["data"],
                "url": n["url"],
                "fixa": False
            }
            for n in noticias_v
        ]
        v["atividades"] = (fixas + novas)[:5]

    saida = {
        "cidade": "Rio Grande - RS",
        "fonte": BASE_URL,
        "atualizado_em": datetime.now().strftime("%d/%m/%Y às %H:%M"),
        "total_vereadores": len(vereadores),
        "vereadores": vereadores,
        "ultimas_movimentacoes": noticias_gerais if noticias_gerais else atual.get("ultimas_movimentacoes", [])
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
