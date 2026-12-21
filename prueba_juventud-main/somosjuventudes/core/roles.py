"""Roles, secciones flexibles y panel de administración.
admin: todo. referente / colaborador: se asignan por sección. socio: se inscribe."""
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.text import slugify
from . import sheets
from .categorias import CATEGORIAS

NIVEL = {"colaborador": 1, "referente": 2}

def secciones():
    filas = sheets.rows("secciones")
    if not filas:  # primera vez: se cargan las secciones que ya existían
        with sheets.LOCK:
            if not sheets.fresh("secciones"):
                sheets.book().worksheet("secciones").append_rows(
                    [[k, v, "", "activa"] for k, v in CATEGORIAS.items()])
            sheets.cache.delete("sheet:secciones")
        filas = sheets.rows("secciones")
    mapa = {s["id"]: dict(s) for s in filas}
    for s in mapa.values():
        padre = mapa.get(s["padre"])
        s["visible"] = s["estado"] != "pausada" and (not padre or padre["estado"] != "pausada")
        s["titulo"] = f"{padre['nombre']} › {s['nombre']}" if padre else s["nombre"]
    return mapa

def asignaciones(u):
    """'deportes:referente,cultura:colaborador' -> dict"""
    pares = (p.split(":") for p in str(u.get("asignaciones", "")).split(",") if ":" in p)
    return {s: r for s, r in pares if r in NIVEL}

def yo(request):
    """Usuario leído de la hoja (no de la cookie): un cambio de rol o una pausa rigen enseguida."""
    if not hasattr(request, "_yo"):
        email = request.session.get("user", {}).get("email")
        u = next((x for x in sheets.rows("usuarios") if email and x["email"] == email), None)
        if u and u.get("estado") == "pausado":
            u = None
        if u:
            u = dict(u, es_admin=u["rol"] == "admin")
            u["activo"] = u["es_admin"] or u.get("estado") != "pendiente"
            u["asig"] = asignaciones(u) if u["activo"] else {}
            u["gestiona"] = u["es_admin"] or bool(u["asig"])
            u["es_referente"] = u["es_admin"] or "referente" in u["asig"].values()
        request._yo = u
    return request._yo

def puede(u, slug, minimo="referente"):
    """¿Tiene al menos ese rol en la sección? El rol en la sección madre vale para sus hijas."""
    if not u:
        return False
    if u["es_admin"]:
        return True
    padre = secciones().get(slug, {}).get("padre")
    return any(NIVEL.get(u["asig"].get(s), 0) >= NIVEL[minimo] for s in (slug, padre) if s)

def mis_secciones(u, minimo="referente"):
    return [(k, s["titulo"]) for k, s in secciones().items() if puede(u, k, minimo)]

def exigir(condicion):
    if not condicion:
        raise Http404

def panel(request):
    u = yo(request)
    exigir(u and u["es_admin"])
    if request.method == "POST":
        p = request.POST
        accion, ident = p.get("accion"), p.get("id", "")
        mapa = secciones()
        persona = next((x for x in sheets.fresh("usuarios") if x["id"] == ident), None)
        if accion == "crear":
            nombre = " ".join(p.get("nombre", "").split())[:60]
            slug = slugify(nombre)
            padre = p.get("padre", "")
            if not slug or slug in mapa:
                messages.error(request, "Escribí un nombre que no exista todavía.")
            else:  # solo un nivel de subsecciones
                if padre not in mapa or mapa[padre]["padre"]:
                    padre = ""
                sheets.add("secciones", {"id": slug, "nombre": nombre, "padre": padre, "estado": "activa"})
        elif accion == "alternar" and ident in mapa:
            nuevo = "activa" if mapa[ident]["estado"] == "pausada" else "pausada"
            sheets.update("secciones", ident, {"estado": nuevo})
        elif accion == "propuesta":
            sheets.update("propuestas", ident, {"estado": "resuelta"})
        elif persona and accion in ("aprobar", "pausar"):
            if persona["email"] == u["email"]:
                messages.error(request, "No podés pausar tu propia cuenta.")
            else:
                sheets.update("usuarios", ident, {"estado": "activo" if accion == "aprobar" else "pausado"})
        elif persona and accion in ("hacer_admin", "quitar_admin"):
            if persona["email"] == u["email"]:
                messages.error(request, "No podés cambiar tu propio rol.")
            else:
                sheets.update("usuarios", ident, {"rol": "admin" if accion == "hacer_admin" else "socio"})
        elif persona and accion in ("asignar", "desasignar"):
            asig, slug, rol = asignaciones(persona), p.get("seccion"), p.get("rol")
            if accion == "desasignar":
                asig.pop(slug, None)
            elif slug in mapa and rol in NIVEL:
                asig[slug] = rol
            sheets.update("usuarios", ident, {"asignaciones": ",".join(f"{s}:{r}" for s, r in asig.items())})
        return redirect("panel")
    mapa = secciones()
    nombres = {k: s["titulo"] for k, s in mapa.items()}
    usuarios = [dict(x, lista=[(s, nombres.get(s, s), r) for s, r in asignaciones(x).items()])
                for x in sheets.rows("usuarios")]
    usuarios.sort(key=lambda x: (x.get("estado") != "pendiente", x["nombre"].lower()))
    return render(request, "core/panel.html", {
        "usuarios": usuarios, "secs": mapa.values(), "raices": [s for s in mapa.values() if not s["padre"]],
        "propuestas": [dict(x, sec=nombres.get(x["seccion"], x["seccion"])) for x in sheets.rows("propuestas")
                       if x["estado"] == "pendiente"]})

def proponer(request):
    u = yo(request)
    propias = mis_secciones(u)
    exigir(propias)
    if request.method == "POST":
        slug, texto = request.POST.get("seccion"), request.POST.get("texto", "").strip()[:1000]
        if texto and slug in dict(propias):
            sheets.add("propuestas", {"seccion": slug, "email": u["email"], "texto": texto, "estado": "pendiente"})
            messages.success(request, "Propuesta enviada a la comisión.")
            return redirect("gestionar")
    return render(request, "core/proponer.html", {"secs": propias})
