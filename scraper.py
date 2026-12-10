import json
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
import requests
from bs4 import BeautifulSoup

FUSO_BR = timezone(timedelta(hours=-3))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "pt-BR,pt;q=0.9"
}

URL_CAMARA = "https://www.riogrande.rs.leg.br"


def normalizar_texto(txt: str) -> str:
    if not txt:
        return ""
    mapa = str.maketrans("áàãâéêíóôõúüçÁÀÃÂÉÊÍÓÔÕÚÜÇ", "aaaaeeiooouucAAAAEEIOOOUUC")
    return txt.translate(mapa).lower().strip()


def calcular_meses_mandato(inicio_str: str = "2025-01-01") -> int:
    agora = datetime.now(FUSO_BR)
    ano_ini, mes_ini, _ = map(int, inicio_str.split("-"))
    meses = (agora.year - ano_ini) * 12 + (agora.month - mes_ini) + 1
    return max(1, meses)


def buscar_google_news_rss(query: str, limite: int = 5):
    url = f"https://news.google.com/rss/search?q={urllib.parse.quote(query)}&hl=pt-BR&gl=BR&ceid=BR:pt-419"
    itens = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        if resp.status_code != 200:
            return itens
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:limite]:
            titulo_raw = item.findtext("title") or ""
            link = item.findtext("link") or ""
            pub_date = item.findtext("pubDate") or ""
            source_el = item.find("source")
            fonte = source_el.text.strip() if source_el is not None and source_el.text else "Imprensa Local"

            titulo = titulo_raw.rsplit(" - ", 1)[0].strip() if " - " in titulo_raw else titulo_raw.strip()

            ts = 0
            data_fmt = ""
            if pub_date:
                try:
                    dt = parsedate_to_datetime(pub_date).astimezone(FUSO_BR)
                    if dt.year < 2025:
                        continue
                    ts = int(dt.timestamp())
                    data_fmt = dt.strftime("%d/%m/%Y %H:%M")
                except Exception:
                    pass

            if titulo and link and ts > 0:
                itens.append({
                    "titulo": titulo,
                    "url": link,
                    "fonte": fonte,
                    "data": data_fmt,
                    "timestamp": ts
                })
    except Exception as e:
        print(f"[AVISO] Falha RSS ({query}): {e}")
    return itens


def raspar_portal_camara(dados: dict):
    """Lê Últimas Notícias, Agenda de Eventos, referências de sessões e fotos da Home."""
    noticias_camara = []
    agenda = []
    sessoes_encontradas = []
    try:
        resp = requests.get(URL_CAMARA, headers=HEADERS, timeout=20)
        if resp.status_code != 200:
            return noticias_camara, agenda, sessoes_encontradas
        soup = BeautifulSoup(resp.text, "html.parser")

        # 1. Complementa fotos faltantes a partir da Home
        mapa_imgs = {}
        for img in soup.find_all("img"):
            alt = normalizar_texto(img.get("alt") or "")
            src = img.get("src") or ""
            if alt and src and not src.startswith("data:"):
                if src.startswith("/"):
                    src = URL_CAMARA + src
                mapa_imgs[alt] = src

        for v in dados.get("vereadores", []):
            if not v.get("foto"):
                alvo = normalizar_texto(v.get("nome_urna", ""))
                for alt_key, img_url in mapa_imgs.items():
                    if alvo and alvo in alt_key:
                        v["foto"] = img_url
                        break

        # 2. Captura links de notícias e documentos de sessão da Câmara
        for a in soup.find_all("a", href=True):
            href = a["href"]
            texto = " ".join(a.get_text(" ", strip=True).split())
            full_url = URL_CAMARA + href if href.startswith("/") else href

            if "/noticia/" in href and len(texto) > 20 and "ler mais" not in texto.lower():
                if not any(n["url"] == full_url for n in noticias_camara):
                    noticias_camara.append({
                        "titulo": texto[:180],
                        "url": full_url,
                        "fonte": "Câmara Municipal RG",
                        "data": datetime.now(FUSO_BR).strftime("%d/%m/%Y"),
                        "timestamp": int(datetime.now(FUSO_BR).timestamp())
                    })

            if any(k in normalizar_texto(href + " " + texto) for k in ["sessao", "sessoes", "ata", "pauta"]):
                if len(texto) > 5:
                    data_match = re.search(r"\b\d{2}/\d{2}/202[5-8]\b", texto)
                    sessoes_encontradas.append({
                        "titulo": texto[:160],
                        "url": full_url,
                        "data": data_match.group(0) if data_match else ""
                    })

        # 3. Captura Agenda de Eventos da Home
        texto_pagina = soup.get_text("\n", strip=True)
        linhas = [l.strip() for l in texto_pagina.split("\n") if l.strip()]
        for i, linha in enumerate(linhas):
            if re.match(r"^\d{2}h\d{2}$", linha) and i >= 2:
                dia = linhas[i - 2] if i >= 2 else ""
                mes_ano = linhas[i - 1] if i >= 1 else ""
                desc = linhas[i + 1] if i + 1 < len(linhas) else ""
                if len(desc) > 10 and len(agenda) < 5:
                    data_ev = f"{dia}/{mes_ano}".strip()
                    agenda.append({
                        "data": data_ev,
                        "hora": linha,
                        "evento": desc[:140]
                    })
                    if "sess" in normalizar_texto(desc):
                        sessoes_encontradas.append({
                            "titulo": desc[:140],
                            "url": URL_CAMARA,
                            "data": data_ev
                        })
    except Exception as e:
        print(f"[AVISO] Erro ao ler portal da Câmara: {e}")

    return noticias_camara[:10], agenda, sessoes_encontradas


def atualizar_sessoes_vereador(vereador: dict, sessoes_encontradas: list, atividades: list):
    """Atualiza apenas quando houver dado confiável; caso contrário mantém 'A conferir'."""
    presenca = vereador.setdefault("presenca", {})
    nome_urna = normalizar_texto(vereador.get("nome_urna", ""))

    # Só mantém presentes/total se já houver números positivos confirmados manualmente
    presentes_atual = presenca.get("presentes")
    total_atual = presenca.get("total")
    if not (isinstance(presentes_atual, int) and isinstance(total_atual, int) and total_atual > 0):
        presenca["presentes"] = "A conferir"
        presenca["total"] = "A conferir"

    # Tenta achar data de sessão vinculada ao vereador ou sessão recente com data
    data_sessao = ""
    for s in sessoes_encontradas:
        if nome_urna and nome_urna in normalizar_texto(s.get("titulo", "")) and s.get("data"):
            data_sessao = s["data"]
            break

    if not data_sessao:
        for s in sessoes_encontradas:
            if s.get("data"):
                data_sessao = s["data"]
                break

    if not data_sessao:
        for at in atividades:
            if "sess" in normalizar_texto(at.get("titulo", "")) and at.get("data"):
                data_sessao = at["data"].split(" ")[0]
                break

    if data_sessao:
        presenca["ultima_sessao"] = data_sessao
    elif not presenca.get("ultima_sessao") or presenca.get("ultima_sessao") == "Aguardando sincronização":
        presenca["ultima_sessao"] = "A conferir"


def atualizar_politico(politico: dict, extras_query: str, noticias_oficiais: list, meses_mandato: int, sessoes_encontradas: list):
    nome_urna = politico.get("nome_urna", "")
    nome_completo = politico.get("nome", "")
    termo = nome_urna if len(nome_urna) >= 4 else nome_completo

    q_imprensa = f'"{termo}" ("Rio Grande" OR "{extras_query}") after:2025-01-01'
    q_redes = f'"{termo}" "Rio Grande" (site:instagram.com OR site:facebook.com) after:2025-01-01'

    achados = []
    achados.extend(buscar_google_news_rss(q_imprensa, limite=4))
    time.sleep(0.4)
    achados.extend(buscar_google_news_rss(q_redes, limite=2))
    time.sleep(0.4)

    termo_norm = normalizar_texto(termo)
    for n_of in noticias_oficiais:
        if termo_norm and termo_norm in normalizar_texto(n_of["titulo"]):
            achados.append(n_of)

    vistos = set()
    atividades_unicas = []
    for item in sorted(achados, key=lambda x: x["timestamp"], reverse=True):
        chave = normalizar_texto(item["titulo"])[:60]
        if chave not in vistos:
            vistos.add(chave)
            atividades_unicas.append(item)

    if atividades_unicas:
        politico["atividades"] = atividades_unicas[:5]
        mais_nova = atividades_unicas[0]
        politico["ultima_noticia_ts"] = mais_nova["timestamp"]
        politico["ultima_noticia_data"] = mais_nova["data"].split(" ")[0]

    fin = politico.setdefault("financeiro", {})
    if not fin.get("meses_exercidos"):
        fin["meses_exercidos"] = meses_mandato

    if "presenca" in politico:
        atualizar_sessoes_vereador(politico, sessoes_encontradas, politico.get("atividades", []))


def main():
    with open("dados.json", "r", encoding="utf-8") as f:
        dados = json.load(f)

    agora_br = datetime.now(FUSO_BR)
    meses_mandato = calcular_meses_mandato(dados.get("inicio_mandato", "2025-01-01"))
    noticias_camara, agenda_camara, sessoes_encontradas = raspar_portal_camara(dados)

    if agenda_camara:
        dados["agenda_camara"] = agenda_camara

    todos_eventos = []

    for exec_p in dados.get("executivo", []):
        atualizar_politico(exec_p, "Prefeitura", noticias_camara, meses_mandato, sessoes_encontradas)
        for at in exec_p.get("atividades", []):
            todos_eventos.append({**at, "politico": exec_p["nome_urna"]})

    for ver in dados.get("vereadores", []):
        atualizar_politico(ver, "Câmara", noticias_camara, meses_mandato, sessoes_encontradas)
        for at in ver.get("atividades", []):
            todos_eventos.append({**at, "politico": ver["nome_urna"]})

    dados["vereadores"].sort(
        key=lambda v: (v.get("ultima_noticia_ts", 0), 1 if v.get("cargo_mesa") else 0),
        reverse=True
    )

    vistos_global = set()
    mov_globais = []
    for ev in sorted(todos_eventos, key=lambda x: x["timestamp"], reverse=True):
        chave = normalizar_texto(ev["titulo"])[:60]
        if chave not in vistos_global:
            vistos_global.add(chave)
            mov_globais.append(ev)

    if mov_globais:
        dados["ultimas_movimentacoes"] = mov_globais[:12]
        topo = mov_globais[0]
        dados["ultima_atividade_imprensa"] = {
            "timestamp": topo["timestamp"],
            "data_hora": topo["data"],
            "politico": topo["politico"],
            "titulo": topo["titulo"],
            "url": topo["url"]
        }

    dados["atualizado_em"] = agora_br.strftime("%d/%m/%Y às %H:%M")

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

    print(f"Sincronização concluída em {dados['atualizado_em']} | Meses de mandato: {meses_mandato}")


if __name__ == "__main__":
    main()
