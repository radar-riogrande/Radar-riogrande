import json
import re
from datetime import datetime
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://www.riogrande.rs.leg.br"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) RadarCidadaoRG/1.0"
}

def coletar_vereadores():
    url = f"{BASE_URL}/vereadores"
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    vereadores = []
    vistos = set()

    for card in soup.select("a[href*='/vereador'], .vereador, .parlamentar, .card"):
        nome_el = card.select_one("h2, h3, h4, .nome, .titulo")
        img_el = card.select_one("img")
        texto = card.get_text(" ", strip=True)

        nome = nome_el.get_text(strip=True) if nome_el else ""
        if not nome or len(nome) < 4 or nome in vistos:
            continue

        partido_match = re.search(r"\b(PT|PL|MDB|PP|PSDB|PDT|PSOL|UNIÃO|REPUBLICANOS|PSD|PODEMOS|PCdoB|PSB|NOVO|CIDADANIA|AVANTE|SOLIDARIEDADE)\b", texto)
        partido = partido_match.group(1) if partido_match else "Partido não informado"

        link = urljoin(BASE_URL, card.get("href", "/vereadores"))
        foto = urljoin(BASE_URL, img_el["src"]) if img_el and img_el.get("src") else ""

        vistos.add(nome)
        vereadores.append({
            "nome": nome,
            "partido": partido,
            "foto": foto,
            "perfil_url": link,
            "atividades": []
        })

    return vereadores

def coletar_atividades_legislativas():
    urls_teste = [
        f"{BASE_URL}/processo-legislativo",
        f"{BASE_URL}/proposituras",
        f"{BASE_URL}/noticias"
    ]
    atividades = []

    for url in urls_teste:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .item, .noticia, .propositura, tr")[:30]:
                titulo_el = item.select_one("h2, h3, h4, a, td")
                link_el = item.select_one("a[href]")
                if not titulo_el:
                    continue
                titulo = titulo_el.get_text(" ", strip=True)
                if len(titulo) < 15:
                    continue
                atividades.append({
                    "titulo": titulo[:220],
                    "resumo": item.get_text(" ", strip=True)[:350],
                    "url": urljoin(BASE_URL, link_el["href"]) if link_el else url
                })
        except Exception:
            continue

    return atividades[:40]

def main():
    vereadores = coletar_vereadores()
    atividades = coletar_atividades_legislativas()

    for v in vereadores:
        primeiro_nome = v["nome"].split()[0].lower()
        nome_completo = v["nome"].lower()
        relacionadas = [
            a for a in atividades
            if nome_completo in a["resumo"].lower() or primeiro_nome in a["resumo"].lower()
        ]
        v["atividades"] = relacionadas[:5]

    saida = {
        "cidade": "Rio Grande - RS",
        "fonte": BASE_URL,
        "atualizado_em": datetime.now().strftime("%d/%m/%Y às %H:%M"),
        "total_vereadores": len(vereadores),
        "vereadores": vereadores,
        "ultimas_movimentacoes": atividades[:15]
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
