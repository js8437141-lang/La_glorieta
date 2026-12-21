"""Capa de acceso a Google Sheets (cada pestaña = una tabla)."""
import base64, json, threading, time, uuid
from datetime import datetime
import gspread
from django.conf import settings
from django.core.cache import cache
from google.oauth2.service_account import Credentials

LOCK = threading.Lock()
_book = None
_hojas = {}    # pestañas ya abiertas: evita pedirle a Google la lista en cada lectura
_ultimo = {}   # última lectura buena, por si Google falla un momento
HEADERS = {
    "usuarios": ["id", "nombre", "email", "password", "rol", "creado", "estado", "asignaciones"],
    "secciones": ["id", "nombre", "padre", "estado"],
    "propuestas": ["id", "seccion", "email", "texto", "estado", "creado"],
    "eventos": ["id", "titulo", "categoria", "descripcion", "fecha", "lugar", "precio", "cupos", "imagen", "publicado", "campos", "fotos", "abre", "cierra"],
    "inscripciones": ["id", "evento_id", "email", "cantidad", "total", "fecha", "datos"],
    "imagenes": ["id", "parte", "datos"],
    "novedades": ["id", "titulo", "texto", "fecha", "seccion", "fotos"],
}

def reintentar(f):
    """Repite una LECTURA si Google responde "demasiadas consultas" (429) o falla un momento."""
    for espera in (1, 2, None):
        try:
            return f()
        except gspread.exceptions.APIError as e:
            codigo = e.response.status_code
            if espera is None or not (codigo == 429 or codigo >= 500):
                raise
            time.sleep(espera)

def book():
    global _book
    if _book is None:
        scopes = ["https://www.googleapis.com/auth/spreadsheets"]
        if settings.GOOGLE_CREDENTIALS_JSON:
            creds = Credentials.from_service_account_info(json.loads(settings.GOOGLE_CREDENTIALS_JSON), scopes=scopes)
        else:
            creds = Credentials.from_service_account_file(settings.GOOGLE_CREDENTIALS_FILE, scopes=scopes)
        libro = reintentar(lambda: gspread.authorize(creds).open_by_key(settings.GOOGLE_SHEET_ID))
        hojas = {w.title: w for w in reintentar(libro.worksheets)}
        for nombre, cols in HEADERS.items():  # crea las pestañas que falten
            if nombre not in hojas:
                hojas[nombre] = libro.add_worksheet(nombre, 1000, len(cols))
                hojas[nombre].append_row(cols)
        # todos los encabezados en una sola consulta
        rangos = reintentar(lambda: libro.values_batch_get([f"{n}!1:1" for n in HEADERS]))["valueRanges"]
        for (nombre, cols), rango in zip(HEADERS.items(), rangos):
            actual = rango.get("values", [[]])[0]
            nuevas = [c for c in cols if c not in actual]
            if nuevas:  # columnas nuevas: se agregan solas al encabezado
                ws = hojas[nombre]
                faltan = len(actual) + len(nuevas) - ws.col_count
                if faltan > 0:
                    ws.add_cols(faltan)
                for n, c in enumerate(nuevas, len(actual) + 1):
                    ws.update_cell(1, n, c)
        _hojas.update(hojas)
        _book = libro  # solo se guarda si la preparación terminó bien
    return _book

def hoja(tabla):
    book()
    return _hojas[tabla]

def _registros(valores):
    if not valores:
        return []
    cols = valores[0]
    return [dict(zip(cols, f + [""] * (len(cols) - len(f)))) for f in valores[1:]]

def rows(tabla):
    datos = cache.get(f"sheet:{tabla}")
    if datos is not None:
        return datos
    # se traen todas las pestañas que faltan en UNA sola consulta (menos las fotos)
    faltan = [t for t in HEADERS if t != "imagenes" and cache.get(f"sheet:{t}") is None]
    try:
        libro = book()
        rangos = reintentar(lambda: libro.values_batch_get(faltan))["valueRanges"]
    except Exception:
        if tabla in _ultimo:  # mejor mostrar datos de hace un rato que caerse
            return _ultimo[tabla]
        raise
    for t, rango in zip(faltan, rangos):
        _ultimo[t] = _registros(rango.get("values", []))
        cache.set(f"sheet:{t}", _ultimo[t], settings.SHEETS_CACHE_SECONDS)
    return _ultimo[tabla]

def add(tabla, datos):
    datos.setdefault("id", uuid.uuid4().hex[:8])
    datos.setdefault("fecha" if tabla in ("inscripciones", "novedades") else "creado",
                     datetime.now().strftime("%Y-%m-%d %H:%M"))
    hoja(tabla).append_row([str(datos.get(c, "")) for c in HEADERS[tabla]])
    cache.delete(f"sheet:{tabla}")
    return datos

def update(tabla, id_, cambios):
    """Reescribe la fila respetando el orden real de las columnas de la hoja."""
    ws = hoja(tabla)
    cols = ws.row_values(1)
    celda = ws.find(id_, in_column=1)
    if not celda:
        return False
    fila = ws.row_values(celda.row)
    fila += [""] * (len(cols) - len(fila))
    for k, v in cambios.items():
        fila[cols.index(k)] = str(v)
    ws.update(values=[fila], range_name=f"A{celda.row}", value_input_option="RAW")
    cache.delete(f"sheet:{tabla}")
    return True

def fresh(tabla):
    """Lectura directa, sin caché (para verificar cupos)."""
    return reintentar(lambda: hoja(tabla).get_all_records(numericise_ignore=["all"]))

def remove(tabla, id_):
    ws = hoja(tabla)
    celda = ws.find(id_, in_column=1)
    if celda:
        ws.delete_rows(celda.row)
    cache.delete(f"sheet:{tabla}")


# ---------- Fotos guardadas dentro de la propia Sheet (pestaña "imagenes") ----------
CHUNK = 45000  # una celda de Google Sheets admite hasta 50.000 caracteres

def guardar_imagenes(lista_b64):
    """Guarda cada foto (base64) cortada en trozos. Devuelve los ids."""
    ids, filas = [], []
    for b64 in lista_b64:
        iid = uuid.uuid4().hex[:12]
        ids.append(iid)
        for n, i in enumerate(range(0, len(b64), CHUNK)):
            filas.append([iid, n, b64[i:i + CHUNK]])
    if filas:
        hoja("imagenes").append_rows(filas, value_input_option="RAW")
        cache.delete("img-col")
    return ids

def leer_imagen(iid):
    """Devuelve los bytes de la foto o None si no existe."""
    ws = hoja("imagenes")
    for intento in (0, 1):
        col = cache.get("img-col") if intento == 0 else None
        if col is None:
            col = ws.col_values(1)
            cache.set("img-col", col, 120)
        filas = [n + 1 for n, v in enumerate(col) if v == iid]
        if not filas:
            continue  # tal vez la lista guardada está vieja: se vuelve a leer
        datos = [r for r in ws.get(f"A{min(filas)}:C{max(filas)}") if len(r) >= 3 and r[0] == iid]
        if len(datos) == len(filas):  # si no coincide, las filas cambiaron de lugar
            datos.sort(key=lambda r: int(r[1]))
            return base64.b64decode("".join(r[2] for r in datos))
    return None

def borrar_imagenes(ids):
    ids = set(ids)
    if not ids:
        return
    ws = hoja("imagenes")
    filas = sorted((n + 1 for n, v in enumerate(ws.col_values(1)) if v in ids), reverse=True)
    grupos = []
    for f in filas:  # junta filas contiguas y borra de abajo hacia arriba
        if grupos and f == grupos[-1][0] - 1:
            grupos[-1][0] = f
        else:
            grupos.append([f, f])
    for a, b in grupos:
        ws.delete_rows(a, b)
    cache.delete("img-col")
