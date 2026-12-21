# Somos Juventudes — Dirección de Juventud (Django + Google Sheets)

## Puesta en marcha
1. `pip install -r requirements.txt`
2. Google Cloud: creá una **cuenta de servicio**, activá las APIs *Google Sheets* y descargá su JSON como `credenciales.json` (raíz del proyecto).
3. Creá una Google Sheet vacía y **compartila (Editor) con el email de la cuenta de servicio**.
4. `export GOOGLE_SHEET_ID=<id de la URL de la sheet>`
5. `python manage.py runserver` — al primer acceso se crean las pestañas: usuarios, eventos, inscripciones, novedades.

## Administrador
Registrate en el sitio y, en la pestaña `usuarios`, cambiá `rol` a `admin`. Aparecen los botones **Gestionar** y **Comisión**.

## Roles
- **admin**: todo; aprueba usuarios, asigna roles, crea y pausa secciones.
- **referente** (por sección y sus subsecciones): publica, edita y elimina en su área, ve inscriptos y propone cambios.
- **colaborador** (por sección): publica novedades o resultados y agrega fotos; no edita ni elimina.
- **socio**: se inscribe (con la cuenta aprobada) y ve sus inscripciones.

Las cuentas que ya existían siguen activas.

## Datos
- `eventos.precio` = 0 → gratis. `eventos.cupos` = 0 → sin límite.
- `eventos.categoria` = deportes, somos-musica, disenar, talento-urbano, escritura-joven, emprendedores, juventudes, joven-podes.
- `eventos.publicado` = NO oculta el evento. Novedades: cargá filas (titulo, texto) en la pestaña `novedades`.

## Límites de Sheets (importante)
Sirve para un volumen moderado (cuota ~60 lecturas/min; hay caché de 20 s). Corré **un solo proceso** de la app (el control de cupos usa un lock en memoria). Para campañas masivas conviene migrar a PostgreSQL: solo hay que reemplazar `core/sheets.py`.
Los pagos no están integrados: "pago" muestra el precio y registra la reserva.

## Despliegue en Vercel
Variables de entorno: `GOOGLE_SHEET_ID`, `GOOGLE_CREDENTIALS_JSON` (contenido completo del JSON), `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0`.
