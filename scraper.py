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

def carregar_dados_atuais():
    try:
        with open("dados.json", "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"vereadores": [], "ultimas_movimentacoes": []}

def coletar_vereadores(vereadores_atuais):
    try:
        url = f"{BASE_URL}/vereadores"
        resp = requests.get(url, headers=HEADERS, timeout=30)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")

        encontrados = []
        vistos = set()

        for card in soup.select("a[href*='/vereador'], .vereador, .parlamentar, .card"):
            nome_el = card.select_one("h2, h3, h4, .nome, .titulo")
            img_el = card.select_one("img")
            texto = card.get_text(" ", strip=True)

            nome = nome_el.get_text(strip=True) if nome_el else ""
            if not nome or len(nome) < 4 or nome in vistos:
                continue

            partido_match = re.search(
                r"\b(PT|PL|MDB|PP|PSDB|PDT|PSOL|UNIÃO|REPUBLICANOS|PSD|PODEMOS|PCdoB|PSB|NOVO|CIDADANIA|AVANTE|SOLIDARIEDADE|PRD)\b",
                texto
            )
            partido = partido_match.group(1) if partido_match else "Partido não informado"
            link = urljoin(BASE_URL, card.get("href", "/vereadores"))
            foto = urljoin(BASE_URL, img_el["src"]) if img_el and img_el.get("src") else ""

            vistos.add(nome)
            encontrados.append({
                "nome": nome,
                "partido": partido,
                "foto": foto,
                "perfil_url": link,
                "atividades": []
            })

        # Só substitui a lista se o site devolver pelo menos 10 parlamentares
        if len(encontrados) >= 10:
            return encontrados
    except Exception:
        pass

    return vereadores_atuais

def coletar_atividades_legislativas(movs_atuais):
    urls_teste = [
        f"{BASE_URL}/",
        f"{BASE_URL}/processo-legislativo",
        f"{BASE_URL}/proposituras",
        f"{BASE_URL}/noticias"
    ]
    atividades = []
    titulos_vistos = set()

    for url in urls_teste:
        try:
            resp = requests.get(url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for item in soup.select("article, .item, .noticia, .propositura, li, tr")[:40]:
                titulo_el = item.select_one("h2, h3, h4, a")
                link_el = item.select_one("a[href]")
                if not titulo_el:
                    continue
                titulo = " ".join(titulo_el.get_text(" ", strip=True).split())
                if len(titulo) < 18 or titulo in titulos_vistos:
                    continue
                titulos_vistos.add(titulo)
                atividades.append({
                    "titulo": titulo[:220],
                    "resumo": " ".join(item.get_text(" ", strip=True).split())[:350],
                    "url": urljoin(BASE_URL, link_el["href"]) if link_el else url
                })
        except Exception:
            continue

    return atividades[:15] if atividades else movs_atuais

def main():
    atual = carregar_dados_atuais()
    vereadores = coletar_vereadores(atual.get("vereadores", []))
    atividades = coletar_atividades_legislativas(atual.get("ultimas_movimentacoes", []))

    for v in vereadores:
        nome_base = v["nome"].split("(")[0].strip()
        primeiro_nome = nome_base.split()[0].lower() if nome_base else ""
        relacionadas = [
            {"titulo": a["titulo"], "resumo": a["resumo"], "url": a["url"]}
            for a in atividades
            if primeiro_nome and len(primeiro_nome) > 3 and primeiro_nome in a["resumo"].lower()
        ]
        if relacionadas:
            v["atividades"] = relacionadas[:3]

    saida = {
        "cidade": "Rio Grande - RS",
        "fonte": BASE_URL,
        "atualizado_em": datetime.now().strftime("%d/%m/%Y às %H:%M"),
        "total_vereadores": len(vereadores),
        "vereadores": vereadores,
        "ultimas_movimentacoes": atividades
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    main()
