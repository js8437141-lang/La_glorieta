import base64, csv, json, re
from functools import wraps
from django.contrib import messages
from django.contrib.auth.hashers import check_password, make_password
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from . import sheets
from .roles import exigir, mis_secciones, puede, secciones, yo

MAX_POR_PERSONA = 4
MAX_FOTOS = 6
MAX_BYTES_FOTO = 150_000

def _num(x, tipo=float):
    try:
        return tipo(str(x).replace(",", ".") or 0)
    except ValueError:
        return tipo(0)

def _fotos(x):
    return re.findall(r"[0-9a-f]{12}", str(x.get("fotos", "")))

def _publicos():
    return [e for e in _eventos() if e["visible"]]

def _novs(slugs=None):
    out, secs = [], secciones()
    for n in reversed(sheets.rows("novedades")):
        s = n.get("seccion")
        if (slugs and s not in slugs) or not secs.get(s, {}).get("visible", True):
            continue
        out.append(dict(n, fotos_lista=_fotos(n)))
    return out

def _guardar_fotos(request, maximo=MAX_FOTOS):
    """Valida las fotos enviadas por el navegador (JPEG ya achicado) y las guarda en la Sheet."""
    try:
        lista = json.loads(request.POST.get("fotos_json") or "[]")
    except ValueError:
        return ""
    buenas = []
    for url in (lista if isinstance(lista, list) else [])[:maximo]:
        if not isinstance(url, str) or not url.startswith("data:image/jpeg;base64,"):
            continue
        b64 = url.split(",", 1)[1]
        try:
            raw = base64.b64decode(b64, validate=True)
        except ValueError:
            continue
        if raw[:3] == b"\xff\xd8\xff" and len(raw) <= MAX_BYTES_FOTO:
            buenas.append(b64)
    return ",".join(sheets.guardar_imagenes(buenas))

def _campos(e):
    """Convierte la columna 'campos' del evento en una lista de preguntas."""
    out = []
    lineas = [x.strip() for x in re.split(r"[\n;]+", str(e.get("campos", ""))) if x.strip()]
    for i, linea in enumerate(lineas):
        etiqueta, opciones = linea, []
        if ":" in linea:
            etiqueta, resto = linea.split(":", 1)
            opciones = [o.strip() for o in resto.split("/") if o.strip()]
        requerido = "(opcional)" not in etiqueta.lower()
        largo = "(largo)" in etiqueta.lower()
        etiqueta = re.sub(r"\((opcional|largo)\)", "", etiqueta, flags=re.I).strip()
        out.append({"i": i, "label": etiqueta, "opciones": opciones,
                    "requerido": requerido, "largo": largo, "valor": ""})
    return out

def _momento(x):
    return str(x or "").strip().replace(" ", "T")[:16]

def _estado(e):
    """Estado de la inscripción según las fechas de apertura y cierre."""
    ahora = timezone.localtime().strftime("%Y-%m-%dT%H:%M")
    abre, cierra = _momento(e.get("abre")), _momento(e.get("cierra"))
    if abre and ahora < abre:
        return "pronto"
    if cierra and ahora >= cierra:
        return "cerrado"
    return "abierto"

def _fecha_corta(x):
    m = _momento(x)
    return f"{m[8:10]}/{m[5:7]}/{m[:4]} {m[11:]}" if m else ""

def _eventos():
    ins, secs = sheets.rows("inscripciones"), secciones()
    out = []
    for e in sheets.rows("eventos"):
        if str(e["publicado"]).strip().upper() in ("NO", "FALSE", "0"):
            continue
        e = dict(e)
        cupos = _num(e["cupos"], int)
        vendidas = sum(_num(i["cantidad"], int) for i in ins if i["evento_id"] == e["id"])
        precio = _num(e["precio"])
        e.update(cupos_n=cupos, vendidas=vendidas, precio_n=precio, gratis=precio == 0,
                 disponibles=(cupos - vendidas) if cupos else None,
                 agotado=bool(cupos) and vendidas >= cupos,
                 cat_nombre=secs.get(e["categoria"], {}).get("titulo", e["categoria"]),
                 visible=secs.get(e["categoria"], {}).get("visible", True),
                 fecha_txt=str(e["fecha"]).replace("T", " "), campos_lista=_campos(e), fotos_lista=_fotos(e))
        e.update(estado=_estado(e), abre_txt=_fecha_corta(e.get("abre")), cierra_txt=_fecha_corta(e.get("cierra")))
        out.append(e)
    return sorted(out, key=lambda e: str(e["fecha"]))

def login_required(f):
    @wraps(f)
    def w(request, *a, **k):
        if not yo(request):
            request.session.pop("user", None)
            messages.info(request, "Iniciá sesión o registrate para continuar.")
            return redirect("ingresar")
        return f(request, *a, **k)
    return w

def inicio(request):
    return render(request, "core/inicio.html", {"eventos": _publicos()[:6],
                  "novedades": _novs()[:3]})

def novedades(request):
    return render(request, "core/novedades.html", {"novedades": _novs()})

def seccion(request, slug):
    secs = secciones()
    s = secs.get(slug)
    if not s or not s["visible"]:
        raise Http404
    hijas = [x for x in secs.values() if x["padre"] == slug and x["visible"]]
    slugs = {slug} | {x["id"] for x in hijas}
    return render(request, "core/seccion.html", {"nombre": s["titulo"], "hijas": hijas, "novedades": _novs(slugs),
                  "eventos": [e for e in _publicos() if e["categoria"] in slugs]})

def evento(request, eid):
    e = next((x for x in _eventos() if x["id"] == eid), None)
    u = yo(request)
    if not e or not (e["visible"] or puede(u, e["categoria"])):
        raise Http404
    campos = e["campos_lista"]
    if request.method == "POST":
        if not u:
            messages.info(request, "Iniciá sesión o registrate para inscribirte.")
            return redirect("ingresar")
        if not u["activo"] or not e["visible"]:
            messages.error(request, "Tu cuenta todavía espera la aprobación de la comisión." if not u["activo"]
                           else "Esta sección está pausada.")
            return redirect("evento", eid=eid)
        # Con formulario propio: una inscripción por persona. Sin formulario: hasta MAX entradas.
        cant = 1 if campos else _num(request.POST.get("cantidad"), int)
        limite = 1 if campos else MAX_POR_PERSONA
        resp, falta = [], False
        for c in campos:
            v = " ".join(request.POST.get(f"campo_{c['i']}", "").split())[:500]
            if c["opciones"] and v not in c["opciones"]:
                v = ""
            c["valor"] = v
            if c["requerido"] and not v:
                falta = True
            resp.append(f"{c['label']}: {v}".replace(" | ", " / "))
        if falta:
            messages.error(request, "Completá todos los datos obligatorios.")
            return render(request, "core/evento.html", {"e": e, "max": MAX_POR_PERSONA})
        with sheets.LOCK:
            sheets.cache.delete("sheet:inscripciones")
            e = next(x for x in _eventos() if x["id"] == eid)
            ya = sum(_num(i["cantidad"], int) for i in sheets.rows("inscripciones")
                     if i["evento_id"] == eid and i["email"] == u["email"])
            if e["estado"] != "abierto":
                messages.error(request, "La inscripción no está abierta.")
            elif campos and ya >= 1:
                messages.error(request, "Ya estás inscripto en este evento.")
            elif cant < 1 or ya + cant > limite:
                messages.error(request, f"Podés reservar hasta {limite} entradas por persona (ya tenés {ya}).")
            elif e["disponibles"] is not None and cant > e["disponibles"]:
                messages.error(request, f"Quedan solo {e['disponibles']} lugares.")
            else:
                fila = sheets.add("inscripciones", {"evento_id": eid, "email": u["email"], "cantidad": cant,
                                                    "total": cant * e["precio_n"], "datos": " | ".join(resp)})
                total = sum(_num(i["cantidad"], int) for i in sheets.fresh("inscripciones") if i["evento_id"] == eid)
                if e["cupos_n"] and total > e["cupos_n"]:
                    sheets.remove("inscripciones", fila["id"])
                    messages.error(request, "Los lugares se agotaron justo ahora.")
                else:
                    messages.success(request, "¡Listo! Tu inscripción quedó registrada." if campos
                                     else f"¡Listo! Reservaste {cant} entrada(s).")
        return redirect("evento", eid=eid)
    return render(request, "core/evento.html", {"e": e, "max": MAX_POR_PERSONA})

@login_required
def mis_entradas(request):
    u = request.session["user"]
    ev = {e["id"]: e for e in _eventos()}
    mias = [dict(i, evento=ev.get(i["evento_id"])) for i in sheets.rows("inscripciones") if i["email"] == u["email"]]
    return render(request, "core/mis_entradas.html", {"mias": mias})

def registro(request):
    if request.method == "POST":
        nombre, email = request.POST["nombre"].strip(), request.POST["email"].strip().lower()
        pw = request.POST["password"]
        if len(pw) < 8:
            messages.error(request, "La contraseña debe tener al menos 8 caracteres.")
        elif any(u["email"] == email for u in sheets.rows("usuarios")):
            messages.error(request, "Ese email ya tiene cuenta. Iniciá sesión.")
        else:
            sheets.add("usuarios", {"nombre": nombre, "email": email, "password": make_password(pw),
                                   "rol": "socio", "estado": "pendiente"})
            request.session["user"] = {"nombre": nombre, "email": email, "rol": "socio"}
            messages.info(request, "Cuenta creada. La comisión tiene que aprobarla para que puedas inscribirte.")
            return redirect("inicio")
    return render(request, "core/auth.html", {"modo": "registro"})

def ingresar(request):
    if request.method == "POST":
        email, pw = request.POST["email"].strip().lower(), request.POST["password"]
        u = next((x for x in sheets.rows("usuarios") if x["email"] == email), None)
        if u and u.get("estado") == "pausado":
            messages.error(request, "Tu cuenta está pausada. Contactá a la comisión.")
        elif u and check_password(pw, u["password"]):
            request.session["user"] = {"nombre": u["nombre"], "email": email, "rol": u["rol"]}
            return redirect("inicio")
        else:
            messages.error(request, "Email o contraseña incorrectos.")
    return render(request, "core/auth.html", {"modo": "ingreso"})

def salir(request):
    request.session.flush()
    return redirect("inicio")



def _fila(tabla, id_):
    x = next((x for x in sheets.fresh(tabla) if x["id"] == id_), None)
    if not x:
        raise Http404
    return x

def _fotos_edicion(request, fila):
    """Devuelve (valor de la columna fotos, ids que hay que borrar)."""
    antes = _fotos(fila or {})
    quitar = [i for i in antes if i in request.POST.getlist("quitar")]
    quedan = [i for i in antes if i not in quitar]
    nuevas = _guardar_fotos(request, MAX_FOTOS - len(quedan))
    return ",".join(quedan + ([nuevas] if nuevas else [])), quitar

def _guardar(request, tabla, fila, datos):
    datos["fotos"], quitar = _fotos_edicion(request, fila)
    if fila:
        sheets.update(tabla, fila["id"], datos)
        sheets.borrar_imagenes(quitar)
        messages.success(request, "Cambios guardados.")
        return redirect("gestionar")
    sheets.add(tabla, datos)
    messages.success(request, "Publicado correctamente.")
    return redirect("gestionar")

@login_required
def publicar(request, eid=None):
    fila = _fila("eventos", eid) if eid else None
    valores = fila or {"precio": 0, "cupos": 0, "publicado": "SI"}
    u = yo(request)
    propias = mis_secciones(u, "referente")
    exigir(propias)
    if fila:  # editar requiere ser referente de la sección actual
        exigir(puede(u, fila.get("categoria")))
    if request.method == "POST" and not (u["es_admin"] or request.POST.get("categoria") in dict(propias)):
        raise Http404
    if request.method == "POST":
        p = request.POST
        datos = {k: p.get(k, "").replace("\r", "").strip() for k in
                 ("titulo", "categoria", "descripcion", "fecha", "lugar", "precio", "cupos",
                  "imagen", "campos", "abre", "cierra")}
        datos["publicado"] = "NO" if p.get("oculto") else "SI"
        if datos["abre"] and datos["cierra"] and datos["cierra"] <= datos["abre"]:
            messages.error(request, "El cierre debe ser posterior a la apertura.")
            valores = dict(valores, **datos)
        else:
            return _guardar(request, "eventos", fila, datos)
    e = dict(valores, oculto=str(valores.get("publicado", "")).upper() in ("NO", "FALSE", "0"),
             fotos_lista=_fotos(valores))
    for k in ("fecha", "abre", "cierra"):
        e[k] = _momento(e.get(k))
    return render(request, "core/publicar.html", {"e": e, "editando": bool(fila), "categorias": propias})

@login_required
def publicar_novedad(request, nid=None):
    fila = _fila("novedades", nid) if nid else None
    u = yo(request)
    propias = mis_secciones(u, "colaborador")
    exigir(propias)
    if fila:  # editar requiere ser referente de la sección actual
        exigir(puede(u, fila.get("seccion")))
    if request.method == "POST" and not (u["es_admin"] or request.POST.get("seccion") in dict(propias)):
        raise Http404
    if request.method == "POST":
        datos = {k: request.POST.get(k, "").strip() for k in ("titulo", "texto", "seccion")}
        return _guardar(request, "novedades", fila, datos)
    n = dict(fila or {}, fotos_lista=_fotos(fila or {}))
    return render(request, "core/publicar_novedad.html", {"n": n, "editando": bool(fila), "categorias": propias, "general": u["es_admin"]})

@login_required
def gestionar(request):
    u = yo(request)
    exigir(u["gestiona"])
    if request.method == "POST" and request.POST.get("tabla") in ("eventos", "novedades"):
        tabla = request.POST["tabla"]
        fila = _fila(tabla, request.POST.get("id"))
        exigir(puede(u, fila.get("categoria" if tabla == "eventos" else "seccion")))
        sheets.borrar_imagenes(_fotos(fila))
        sheets.remove(tabla, fila["id"])
        messages.success(request, "Eliminado.")
        return redirect("gestionar")
    def propias(tabla, col):
        return [dict(x, edita=puede(u, x.get(col))) for x in reversed(sheets.rows(tabla))
                if puede(u, x.get(col), "colaborador")]
    return render(request, "core/gestionar.html", {"eventos": propias("eventos", "categoria"),
                  "novedades": propias("novedades", "seccion")})

@login_required
def subir_fotos(request, tabla, id_):
    exigir(tabla in ("eventos", "novedades"))
    fila = _fila(tabla, id_)
    exigir(puede(yo(request), fila.get("categoria" if tabla == "eventos" else "seccion"), "colaborador"))
    if request.method == "POST":
        antes = _fotos(fila)
        nuevas = _guardar_fotos(request, max(0, MAX_FOTOS - len(antes)))
        if nuevas:
            sheets.update(tabla, id_, {"fotos": ",".join(antes + [nuevas])})
            messages.success(request, "Fotos agregadas.")
        else:
            messages.error(request, f"No se agregaron fotos (máximo {MAX_FOTOS} por publicación).")
        return redirect("gestionar")
    return render(request, "core/fotos.html", {"titulo": fila["titulo"]})

def favicon(request):
    import mimetypes
    from django.contrib.staticfiles import finders
    from django.http import FileResponse, HttpResponse
    for ext in ("png", "ico", "jpg", "jpeg", "svg", "webp", "gif"):
        ruta = finders.find(f"core/icon-1950.{ext}")
        if ruta:
            r = FileResponse(open(ruta, "rb"), content_type=mimetypes.guess_type(ruta)[0] or "image/png")
            r["Cache-Control"] = "public, max-age=300"
            return r
    # Ícono provisorio: se usa mientras no exista core/static/core/icon-1950.(png, jpg, svg...)
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
           "<rect y='14' width='100' height='12' fill='#ef4b4b'/><rect y='26' width='100' height='12' fill='#f98b32'/><rect y='38' width='100' height='12' fill='#f7cc3c'/><rect y='50' width='100' height='12' fill='#4caf6d'/><rect y='62' width='100' height='12' fill='#4a86d8'/><rect y='74' width='100' height='12' fill='#9b59b6'/></svg>")
    return HttpResponse(svg, content_type="image/svg+xml")


def _inscriptos(eid):
    nombres = {u["email"]: u["nombre"] for u in sheets.rows("usuarios")}
    return [dict(i, nombre=nombres.get(i["email"], "")) for i in sheets.rows("inscripciones") if i["evento_id"] == eid]

def _evento_admin(eid):
    ev = next((x for x in sheets.rows("eventos") if x["id"] == eid), None)
    if not ev:
        raise Http404
    return ev

@login_required
def inscriptos(request, eid):
    exigir(puede(yo(request), _evento_admin(eid)["categoria"]))
    ev, filas = _evento_admin(eid), _inscriptos(eid)
    return render(request, "core/inscriptos.html", {"ev": ev, "filas": filas,
                  "personas": sum(_num(f["cantidad"], int) for f in filas)})

@login_required
def inscriptos_csv(request, eid):
    exigir(puede(yo(request), _evento_admin(eid)["categoria"]))
    ev = _evento_admin(eid)
    r = HttpResponse(content_type="text/csv; charset=utf-8")
    r["Content-Disposition"] = f'attachment; filename="inscriptos-{eid}.csv"'
    r.write("\ufeff")
    w = csv.writer(r)
    w.writerow(["Fecha", "Nombre", "Email", "Cantidad", "Total", "Datos"])
    seguro = lambda x: "'" + str(x) if str(x)[:1] in "=+-@" else x
    for f in _inscriptos(eid):
        w.writerow([seguro(f.get(k, "")) for k in ("fecha", "nombre", "email", "cantidad", "total", "datos")])
    return r


def imagen(request, iid):
    try:
        datos = sheets.leer_imagen(iid)
    except Exception:  # por ejemplo, límite momentáneo de Google: no se guarda en caché
        r = HttpResponse("Probá de nuevo en unos segundos.", status=503, content_type="text/plain")
        r["Retry-After"] = "5"
        r["Cache-Control"] = "no-store"
        return r
    if not datos:
        r = HttpResponse(status=404)
        r["Cache-Control"] = "no-store"
        return r
    r = HttpResponse(datos, content_type="image/jpeg")
    r["Cache-Control"] = "public, max-age=31536000, s-maxage=31536000, immutable"
    r["X-Content-Type-Options"] = "nosniff"
    return r
