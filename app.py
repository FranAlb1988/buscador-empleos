# -*- coding: utf-8 -*-
"""
Buscador de Empleos Chile
Agrega ofertas laborales activas desde portales de prestigio:
  - LinkedIn (API pública de invitados)
  - Computrabajo Chile
  - Trabajando.cl
  - GetOnBrd (empleos tech)
Prioriza Santiago / Región Metropolitana, luego remoto e híbrido, luego resto de Chile.
"""
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-CL,es;q=0.9,en;q=0.8",
}
TIMEOUT = 15

TAGS_PERMITIDOS = {"p", "ul", "ol", "li", "strong", "em", "b", "i", "br",
                   "h1", "h2", "h3", "h4", "h5", "div", "span", "u"}


# ---------------------------------------------------------------- utilidades

def sin_acentos(texto):
    return unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode()


def slug(texto):
    s = sin_acentos(texto).lower().strip()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def limpiar_html(fragmento):
    """Deja solo tags de formato básico y elimina atributos/scripts."""
    if not fragmento:
        return ""
    soup = BeautifulSoup(fragmento, "html.parser")
    for tag in soup.find_all(True):
        if tag.name not in TAGS_PERMITIDOS:
            tag.unwrap()
        else:
            tag.attrs = {}
    return str(soup)


def puntaje(oferta):
    """0 = Santiago/RM (incluye híbrido en Santiago), 1 = remoto, 2 = resto de Chile."""
    ubic = sin_acentos(oferta.get("ubicacion", "")).lower()
    modalidad = oferta.get("modalidad", "")
    es_santiago = any(p in ubic for p in
                      ("santiago", "metropolitana", "providencia", "las condes",
                       "nunoa", "vitacura", "huechuraba", "maipu", "la florida",
                       "quilicura", "pudahuel", "san bernardo", "colina"))
    if es_santiago:
        return 0
    if modalidad == "remoto" or "remoto" in ubic or "remote" in ubic:
        return 1
    return 2


def fecha_ts(oferta):
    return oferta.get("fecha_ts") or 0


# ---------------------------------------------------------------- LinkedIn

def buscar_linkedin(cargo):
    url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
    ofertas = []
    for start in (0, 25):
        r = requests.get(url, params={
            "keywords": cargo, "location": "Chile",
            "f_TPR": "r2592000",  # publicadas en los últimos 30 días
            "start": start,
        }, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            break
        soup = BeautifulSoup(r.text, "html.parser")
        tarjetas = soup.select("div.base-search-card")
        if not tarjetas:
            break
        for card in tarjetas:
            urn = card.get("data-entity-urn", "")
            job_id = urn.split(":")[-1] if urn else None
            titulo = card.select_one(".base-search-card__title")
            empresa = card.select_one(".base-search-card__subtitle")
            ubic = card.select_one(".job-search-card__location")
            enlace = card.select_one("a.base-card__full-link")
            tiempo = card.select_one("time")
            if not (titulo and enlace and job_id):
                continue
            fecha_str = (tiempo.get("datetime") or "") if tiempo else ""
            try:
                ts = int(datetime.strptime(fecha_str, "%Y-%m-%d").timestamp())
            except ValueError:
                ts = 0
            texto_ubic = ubic.get_text(strip=True) if ubic else "Chile"
            texto = f"{titulo.get_text(strip=True)} {texto_ubic}".lower()
            modalidad = "remoto" if "remot" in texto else "nd"
            ofertas.append({
                "fuente": "LinkedIn",
                "id": job_id,
                "titulo": titulo.get_text(strip=True),
                "empresa": empresa.get_text(strip=True) if empresa else "",
                "ubicacion": texto_ubic,
                "modalidad": modalidad,
                "fecha": fecha_str,
                "fecha_ts": ts,
                "url": enlace["href"].split("?")[0],
                "descripcion": None,  # se carga bajo demanda
                "detalle_ref": job_id,
            })
    return ofertas


def detalle_linkedin(job_id):
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
    for _ in range(3):  # el endpoint público a veces responde 429; reintentar
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "html.parser")
            desc = soup.select_one(".show-more-less-html__markup")
            criterios = soup.select(".description__job-criteria-item")
            extra = ""
            for c in criterios:
                sub = c.select_one("h3")
                val = c.select_one("span")
                if sub and val:
                    extra += (f"<p><strong>{sub.get_text(strip=True)}:</strong> "
                              f"{val.get_text(strip=True)}</p>")
            if desc:
                return limpiar_html(str(desc)) + extra
        time.sleep(1.2)
    return None


# ---------------------------------------------------------------- Computrabajo

def _parsear_fecha_relativa(texto):
    t = sin_acentos(texto).lower()
    hoy = datetime.now()
    if "hoy" in t or "hora" in t or "minuto" in t:
        d = hoy
    elif "ayer" in t:
        d = hoy - timedelta(days=1)
    else:
        m = re.search(r"(\d+)\s*dia", t)
        d = hoy - timedelta(days=int(m.group(1))) if m else None
    return (d.strftime("%Y-%m-%d"), int(d.timestamp())) if d else (texto.strip(), 0)


def buscar_computrabajo(cargo):
    base = "https://cl.computrabajo.com"
    ofertas = []
    # búsqueda nacional; el orden del portal ya favorece relevancia
    for ruta in (f"/trabajo-de-{slug(cargo)}-en-region-metropolitana",
                 f"/trabajo-de-{slug(cargo)}"):
        r = requests.get(base + ruta, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        for card in soup.select("article.box_offer"):
            enlace = card.select_one("a.js-o-link")
            if not enlace:
                continue
            href = base + enlace["href"].split("#")[0]
            empresa_el = card.select_one("[offer-grid-article-company-url]") \
                or card.select_one("p.dFlex a")
            ubic_el = card.select_one("p.fs16 span.mr10")
            fecha_el = card.select_one("p.fs13")
            fecha, ts = _parsear_fecha_relativa(fecha_el.get_text(strip=True) if fecha_el else "")
            texto_card = sin_acentos(card.get_text(" ", strip=True)).lower()
            modalidad = "remoto" if "remoto" in texto_card else (
                "hibrido" if "hibrido" in texto_card else "nd")
            ofertas.append({
                "fuente": "Computrabajo",
                "id": card.get("data-id") or href,
                "titulo": enlace.get_text(strip=True),
                "empresa": empresa_el.get_text(strip=True) if empresa_el else "",
                "ubicacion": ubic_el.get_text(strip=True) if ubic_el else "Chile",
                "modalidad": modalidad,
                "fecha": fecha,
                "fecha_ts": ts,
                "url": href,
                "descripcion": None,
                "detalle_ref": href,
            })
        if len(ofertas) >= 20:  # con la búsqueda de RM suele bastar
            break
    return ofertas


def detalle_computrabajo(url):
    r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    cont = soup.select_one("div[div-link='oferta']") or soup.select_one("p.mbB")
    if not cont:
        # fallback: bloque principal de detalle
        cont = soup.select_one("div.box_detail") or soup.select_one("main")
    if cont:
        for basura in cont.select("script, style, form, .box_resume, .fs13"):
            basura.decompose()
        return limpiar_html(str(cont))
    meta = soup.select_one("meta[property='og:description']")
    return f"<p>{meta['content']}</p>" if meta and meta.get("content") else None


# ---------------------------------------------------------------- Trabajando.cl

def buscar_trabajando(cargo):
    r = requests.get("https://www.trabajando.cl/api/searchjob",
                     params={"palabraClave": cargo}, headers=HEADERS, timeout=TIMEOUT)
    if r.status_code != 200:
        return []
    ofertas = []
    for o in r.json().get("ofertas", []):
        fecha_str = (o.get("fechaPublicacion") or "")[:10]
        try:
            ts = int(datetime.strptime(fecha_str, "%Y-%m-%d").timestamp())
        except ValueError:
            ts = 0
        texto = sin_acentos(f"{o.get('nombreCargo','')} {o.get('ubicacion','')}").lower()
        modalidad = "remoto" if "remoto" in texto else (
            "hibrido" if "hibrido" in texto else "nd")
        ofertas.append({
            "fuente": "Trabajando.cl",
            "id": str(o.get("idOferta")),
            "titulo": o.get("nombreCargo", ""),
            "empresa": o.get("nombreEmpresa", ""),
            "ubicacion": o.get("ubicacion", "Chile"),
            "modalidad": modalidad,
            "fecha": fecha_str,
            "fecha_ts": ts,
            "url": f"https://www.trabajando.cl/trabajo-empleo/{o.get('idOferta')}",
            "descripcion": None,
            "detalle_ref": str(o.get("idOferta")),
        })
    return ofertas


def detalle_trabajando(id_oferta):
    r = requests.get(f"https://www.trabajando.cl/api/ofertas/{id_oferta}",
                     headers=HEADERS, timeout=TIMEOUT)
    if r.status_code != 200:
        return None
    o = r.json()
    partes = []
    if o.get("descripcionOferta"):
        partes.append(o["descripcionOferta"])
    if o.get("requisitosMinimos"):
        partes.append(f"<h3>Requisitos mínimos</h3><p>{o['requisitosMinimos']}</p>")
    datos = []
    for etiqueta, clave in (("Jornada", "nombreJornada"), ("Tipo de contrato", "tipoContrato"),
                            ("Área", "nombreArea"), ("Vacantes", "cantidadVacantes"),
                            ("Ubicación", "ubicacion")):
        if o.get(clave):
            datos.append(f"<li><strong>{etiqueta}:</strong> {o[clave]}</li>")
    if datos:
        partes.append("<h3>Datos de la oferta</h3><ul>" + "".join(datos) + "</ul>")
    return limpiar_html("".join(partes)) if partes else None


# ---------------------------------------------------------------- GetOnBrd

MAPA_MODALIDAD_GOB = {
    "no_remote": "presencial", "hybrid": "hibrido",
    "remote": "remoto", "fully_remote": "remoto",
    "remote_local": "remoto", "temporarily_remote": "remoto",
}


def buscar_getonbrd(cargo):
    r = requests.get("https://www.getonbrd.com/api/v0/search/jobs",
                     params={"query": cargo, "per_page": 30},
                     headers=HEADERS, timeout=TIMEOUT)
    if r.status_code != 200:
        return []
    ofertas = []
    for item in r.json().get("data", []):
        a = item.get("attributes", {})
        paises = a.get("countries") or []
        modalidad = MAPA_MODALIDAD_GOB.get(a.get("remote_modality"), "nd")
        # solo Chile, o remotas postulables desde cualquier lugar
        if "Chile" not in paises and modalidad != "remoto":
            continue
        ciudades = a.get("location_cities") or []
        regiones = a.get("location_regions") or []
        ubic = ", ".join(ciudades or regiones) or (
            "Remoto" if modalidad == "remoto" else ", ".join(paises) or "Chile")
        ts = a.get("published_at") or 0
        partes = []
        for clave in ("description", "functions", "desirable", "benefits"):
            titulo_sec = a.get(f"{clave}_headline")
            cuerpo = a.get(clave)
            if cuerpo:
                if titulo_sec:
                    partes.append(f"<h3>{titulo_sec}</h3>")
                partes.append(cuerpo)
        salario = ""
        if a.get("min_salary") and a.get("max_salary"):
            salario = (f"<p><strong>Renta estimada:</strong> "
                       f"USD {a['min_salary']}–{a['max_salary']} /mes</p>")
        ofertas.append({
            "fuente": "GetOnBrd",
            "id": item.get("id"),
            "titulo": a.get("title", ""),
            "empresa": (a.get("company") or {}).get("data", {}).get("id", "").replace("-", " ").title()
            if isinstance(a.get("company"), dict) else "",
            "ubicacion": ubic,
            "modalidad": modalidad,
            "fecha": datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else "",
            "fecha_ts": ts,
            "url": (item.get("links") or {}).get("public_url", ""),
            "descripcion": limpiar_html(salario + "".join(partes)),
            "detalle_ref": None,
        })
    return ofertas


# ---------------------------------------------------------------- agregador

FUENTES = {
    "LinkedIn": buscar_linkedin,
    "Computrabajo": buscar_computrabajo,
    "Trabajando.cl": buscar_trabajando,
    "GetOnBrd": buscar_getonbrd,
}

DETALLES = {
    "LinkedIn": detalle_linkedin,
    "Computrabajo": detalle_computrabajo,
    "Trabajando.cl": detalle_trabajando,
}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/buscar")
def api_buscar():
    cargo = (request.args.get("cargo") or "").strip()
    if not cargo:
        return jsonify({"error": "Indica un cargo a buscar"}), 400

    resultados, estado_fuentes = [], {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futuros = {pool.submit(fn, cargo): nombre for nombre, fn in FUENTES.items()}
        for fut in as_completed(futuros):
            nombre = futuros[fut]
            try:
                lote = fut.result()
                resultados.extend(lote)
                estado_fuentes[nombre] = {"ok": True, "cantidad": len(lote)}
            except Exception as exc:
                estado_fuentes[nombre] = {"ok": False, "error": str(exc)[:120]}

    # deduplicar por título+empresa normalizados (conserva la primera fuente)
    vistos, unicas = set(), []
    for o in resultados:
        clave = (sin_acentos(o["titulo"]).lower().strip(),
                 sin_acentos(o["empresa"]).lower().strip())
        if clave in vistos:
            continue
        vistos.add(clave)
        o["prioridad"] = puntaje(o)
        unicas.append(o)

    unicas.sort(key=lambda o: (o["prioridad"], -fecha_ts(o)))
    return jsonify({
        "cargo": cargo,
        "actualizado": datetime.now().strftime("%d-%m-%Y %H:%M"),
        "fuentes": estado_fuentes,
        "total": len(unicas),
        "ofertas": unicas,
    })


@app.route("/api/detalle")
def api_detalle():
    fuente = request.args.get("fuente", "")
    ref = request.args.get("ref", "")
    fn = DETALLES.get(fuente)
    if not fn or not ref:
        return jsonify({"descripcion": None})
    try:
        return jsonify({"descripcion": fn(ref)})
    except Exception:
        return jsonify({"descripcion": None})


if __name__ == "__main__":
    # local: 127.0.0.1:5178 — en hosting (Render define PORT) escucha en 0.0.0.0
    import os
    puerto = int(os.environ.get("PORT", 5178))
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    app.run(host=host, port=puerto, debug=False)
