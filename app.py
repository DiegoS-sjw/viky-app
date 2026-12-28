"""Viky, tu asistente virtual, hecha con Flet (Android, iOS y escritorio).

Uso:  py -3.13 app.py     (con el servidor uvicorn encendido en otra terminal)
"""
import base64
import inspect
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta

import flet as ft

try:  # complementos de audio (solo se instalan en la app del celular)
    import flet_audio as fta
    import flet_audio_recorder as ftar
except ImportError:
    fta = ftar = None

try:  # avisos programados dentro del teléfono (solo existe en la app del celular)
    from flet_local_notifications import AndroidScheduleNotificationConfig, FletLocalNotification
except Exception:
    FletLocalNotification = AndroidScheduleNotificationConfig = None

import voz
from cliente import Api, ApiError

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
LOGO = "/logo.jpg"  # archivo assets/logo.jpg
EMPRESA = "BADA CORP"

AZUL = ft.Colors.BLUE_600
MODO = {"oscuro": False}  # lo cambia el interruptor del menú de cuenta


def fondo():
    return "#10151F" if MODO["oscuro"] else ft.Colors.BLUE_50


def superficie():
    return "#1B2230" if MODO["oscuro"] else ft.Colors.WHITE


def suave():  # texto secundario
    return ft.Colors.GREY_400 if MODO["oscuro"] else ft.Colors.GREY_600


def suave2():  # texto secundario un poco más fuerte
    return ft.Colors.GREY_300 if MODO["oscuro"] else ft.Colors.GREY_700
DIAS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
PRIORIDADES = {1: "Alta", 2: "Media", 3: "Baja"}
COLOR_PRIORIDAD = {1: ft.Colors.RED_400, 2: ft.Colors.AMBER_600, 3: ft.Colors.GREEN_500}
ACCIONES = {
    "create_task": "Tarea creada",
    "complete_task": "Tarea completada",
    "update_task": "Tarea actualizada",
    "create_event": "Evento agregado",
    "create_reminder": "Recordatorio creado",
    "create_note": "Nota creada",
    "create_project": "Proyecto creado",
}


# ---------- utilidades ----------
def tarjeta(contenido, padding=16, **kwargs):
    return ft.Container(
        content=contenido,
        bgcolor=superficie(),
        border_radius=16,
        padding=padding,
        shadow=ft.BoxShadow(
            blur_radius=12,
            color=ft.Colors.with_opacity(0.08, ft.Colors.BLACK),
            offset=ft.Offset(0, 4),
        ),
        **kwargs,
    )


def formulario(*campos):
    """Fila adaptable para formularios. Cada campo es (control, columnas en pantalla ancha de 12)."""
    return ft.ResponsiveRow(
        spacing=10,
        run_spacing=10,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        controls=[ft.Container(c, col={"xs": 12, "md": n}) for c, n in campos],
    )


def para_campo(iso):
    """ISO -> texto editable 'AAAA-MM-DD HH:MM' (vacío si no hay fecha)."""
    return datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M") if iso else ""


def detalle_tarea(t, proyecto=None):
    partes = ["📅 " + fmt(t["due_date"]) if t["due_date"] else "Sin fecha"]
    if proyecto:
        partes.append("📁 " + proyecto)
    if t.get("remind_at"):
        partes.append("🔔 " + fmt(t["remind_at"]))
    return "  ·  ".join(partes)


def titulo_seccion(texto):
    return ft.Text(texto, size=16, weight=ft.FontWeight.BOLD)


def fmt(iso):
    return datetime.fromisoformat(iso).strftime("%d/%m %H:%M") if iso else ""


def parsear_fecha(texto):
    """'2026-11-13 17:00' -> ISO. Vacío -> None. Inválido -> ValueError."""
    texto = (texto or "").strip()
    if not texto:
        return None
    return datetime.strptime(texto, "%Y-%m-%d %H:%M").isoformat()


def ejemplo_fecha():
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def stat(titulo, valor, icono, color):
    return tarjeta(
        ft.Row(
            [
                ft.Container(
                    ft.Icon(icono, color=color),
                    bgcolor=ft.Colors.with_opacity(0.12, color),
                    padding=10,
                    border_radius=12,
                ),
                ft.Column(
                    [
                        ft.Text(str(valor), size=22, weight=ft.FontWeight.BOLD),
                        ft.Text(titulo, size=12, color=suave()),
                    ],
                    spacing=0,
                ),
            ]
        )
    )


def opciones_proyecto(proyectos):
    """Opciones para un Dropdown de proyectos (la clave '0' significa sin proyecto)."""
    return [ft.dropdown.Option(key="0", text="Sin proyecto")] + [
        ft.dropdown.Option(key=str(p["id"]), text=p["name"]) for p in proyectos
    ]


def etiquetas_numericas(maximo):
    return [
        ft.ChartAxisLabel(value=v, label=ft.Text(str(v), size=11))
        for v in range(0, maximo + 1)
    ]


# ---------- aplicación ----------
def main(page: ft.Page):
    api = Api()  # una conexión por sesión: cada persona que entra tiene la suya
    page.title = "Viky: tu asistente virtual"
    try:  # preferencia guardada de modo oscuro
        MODO["oscuro"] = page.client_storage.get("viky_oscuro") is True
    except Exception:
        pass
    page.bgcolor = fondo()
    page.padding = 0
    page.theme = ft.Theme(color_scheme_seed=AZUL)
    # Siempre tema claro: si Windows está en modo oscuro, el texto salía blanco sobre fondo claro
    page.theme_mode = ft.ThemeMode.DARK if MODO["oscuro"] else ft.ThemeMode.LIGHT
    page.window.width = 1100
    page.window.height = 740

    contenido = ft.Container(expand=True, padding=20)
    seleccion = {"i": 0}
    nombre_usuario = {"v": ""}
    voz_estado = {"leer": False, "grabando": False, "grabadora": None, "voz": None, "rate": 0}
    try:  # voz y velocidad que eligió la persona
        voz_estado.update(json.loads(page.client_storage.get("viky_voz") or "{}"))
    except Exception:
        pass
    # En el celular la voz pasa por el servidor: se graba aquí, se entiende y se habla allá
    es_movil = page.platform in (ft.PagePlatform.ANDROID, ft.PagePlatform.IOS)
    grabador_movil = None
    reproductor = {"audio": None}
    if es_movil:
        try:
            _rec = ftar if ftar else ft
            # cada versión del complemento acepta opciones distintas: se usan solo las que existan
            _quiero = {
                "audio_encoder": _rec.AudioEncoder.AACLC,
                "sample_rate": 16000,
                "number_of_channels": 1,
            }
            _acepta = inspect.signature(_rec.AudioRecorder.__init__).parameters
            _usadas = {k: v for k, v in _quiero.items() if k in _acepta}
            grabador_movil = _rec.AudioRecorder(**_usadas)
            voz_estado["ext"] = "m4a" if "audio_encoder" in _usadas else "wav"
            page.overlay.append(grabador_movil)
        except Exception as ex:  # si la voz falla, el resto de la app debe seguir funcionando
            grabador_movil = None
            voz_estado["error"] = str(ex)

    def ruta_audio():
        nombre = "viky_voz." + voz_estado.get("ext", "m4a")
        return os.path.join(os.getenv("FLET_APP_STORAGE_TEMP") or tempfile.gettempdir(), nombre)

    def leer_en_voz(texto):
        """Lee la respuesta: en el celular con la voz del servidor, en la PC con la de Windows."""
        if not es_movil:
            voz.hablar(texto)
            return
        b64 = api.hablar(texto, voz_estado.get("voz"), int(voz_estado.get("rate") or 0))
        if not b64:
            return
        if reproductor["audio"] in page.overlay:
            page.overlay.remove(reproductor["audio"])
        reproductor["audio"] = (fta if fta else ft).Audio(src_base64=b64, autoplay=True)
        page.overlay.append(reproductor["audio"])
        page.update()
    chat_historial = []  # solo mensajes {"role", "content"} que sí se respondieron

    def aviso(texto):
        page.open(ft.SnackBar(ft.Text(texto)))

    def accion(fn):
        """Envuelve un manejador para mostrar los errores como aviso en vez de romper la app."""

        def envoltura(e=None):
            try:
                fn(e)
            except ApiError as ex:
                if ex.status == 401:
                    cerrar_sesion()
                else:
                    aviso(str(ex))
            except ValueError:
                aviso("Elige una fecha antes de agregar")
            except Exception as ex:  # cualquier otro fallo se muestra en vez de ignorarse
                aviso(f"Error: {ex}")

        return envoltura


    def selector_fecha(etiqueta, inicial=None, con_hora=True):
        """Botón que abre calendario y reloj. Devuelve (control, obtener); obtener() da ISO o None."""
        estado = {"v": datetime.fromisoformat(inicial) if inicial else None}

        def rotulo():
            return f"{etiqueta}: {estado['v'].strftime('%d/%m/%y %H:%M')}" if estado["v"] else etiqueta

        boton = ft.OutlinedButton(text=rotulo(), icon=ft.Icons.EVENT, expand=True)
        quitar = ft.IconButton(
            ft.Icons.CLOSE, icon_size=18, tooltip="Quitar fecha", visible=estado["v"] is not None
        )
        control = ft.Row([boton, quitar], spacing=0)

        def actualizar():
            boton.text = rotulo()
            quitar.visible = estado["v"] is not None
            control.update()

        def al_quitar(e):
            estado["v"] = None
            actualizar()

        def al_elegir_hora(ev):
            t = ev.control.value
            if t and estado["v"]:
                estado["v"] = estado["v"].replace(hour=t.hour, minute=t.minute)
                actualizar()

        def al_elegir_fecha(ev):
            d = ev.control.value
            if not d:
                return
            previo = estado["v"] or (datetime.now() + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            estado["v"] = datetime(d.year, d.month, d.day, previo.hour, previo.minute)
            actualizar()
            if con_hora:
                page.open(
                    ft.TimePicker(
                        value=estado["v"].time(),
                        help_text="Elige la hora",
                        confirm_text="Aceptar",
                        cancel_text="Cancelar",
                        on_change=al_elegir_hora,
                    )
                )

        def abrir(e):
            page.open(
                ft.DatePicker(
                    value=estado["v"] or datetime.now(),
                    first_date=datetime(2020, 1, 1),
                    last_date=datetime(2040, 12, 31),
                    help_text="Elige el día",
                    confirm_text="Aceptar",
                    cancel_text="Cancelar",
                    on_change=al_elegir_fecha,
                )
            )

        boton.on_click = abrir
        quitar.on_click = al_quitar
        return control, (lambda: estado["v"].isoformat() if estado["v"] else None)

    # ---------- inicio de sesión ----------
    def mostrar_login(modo="login"):
        page.clean()
        page.navigation_bar = None
        page.appbar = None
        correo = ft.TextField(label="Correo", keyboard_type=ft.KeyboardType.EMAIL)
        clave = ft.TextField(label="Contraseña", password=True, can_reveal_password=True)
        nombre = ft.TextField(label="Nombre", visible=(modo == "registro"))
        error = ft.Text(color=ft.Colors.RED_600)

        def enviar(e):
            error.value = ""
            try:
                if modo == "registro":
                    api.registrar(correo.value.strip(), clave.value, nombre.value.strip())
                else:
                    api.entrar(correo.value.strip(), clave.value)
            except ApiError as ex:
                error.value = str(ex)
                page.update()
                return
            mostrar_app()

        clave.on_submit = enviar
        cambio = "registro" if modo == "login" else "login"
        page.add(
            ft.Container(
                expand=True,
                alignment=ft.alignment.center,
                content=ft.Container(
                    width=380,
                    content=tarjeta(
                        ft.Column(
                            tight=True,
                            spacing=14,
                            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                            controls=[
                                ft.Image(src=LOGO, height=150, fit=ft.ImageFit.CONTAIN),
                                ft.Text("Tu asistente virtual", color=suave()),
                                ft.Text(
                                    "Crea tu cuenta" if modo == "registro" else "Inicia sesión",
                                    color=suave(),
                                ),
                                nombre,
                                correo,
                                clave,
                                error,
                                ft.FilledButton(
                                    "Registrarme" if modo == "registro" else "Entrar",
                                    on_click=enviar,
                                    width=340,
                                ),
                                ft.TextButton(
                                    "¿Ya tienes cuenta? Inicia sesión"
                                    if modo == "registro"
                                    else "¿No tienes cuenta? Regístrate",
                                    on_click=lambda e: mostrar_login(cambio),
                                ),
                                ft.Text(f"© 2026 {EMPRESA}", size=11, color=suave()),
                            ],
                        ),
                        padding=28,
                    ),
                ),
            )
        )
        page.update()

    def cerrar_sesion(e=None):
        api.token = None
        chat_historial.clear()
        mostrar_login()

    def eliminar_cuenta(e=None):
        clave = ft.TextField(label="Tu contraseña", password=True, can_reveal_password=True)

        def confirmar(ev):
            if not clave.value:
                aviso("Escribe tu contraseña para confirmar")
                return
            api.borrar_cuenta(clave.value)
            # cerrar el diálogo de verdad y sacarlo del overlay antes de limpiar la pantalla
            dialogo.open = False
            page.update()
            time.sleep(0.5)  # deja que la pantalla termine de cerrar el diálogo (y su velo gris)
            if dialogo in page.overlay:
                page.overlay.remove(dialogo)
            chat_historial.clear()
            mostrar_login()
            aviso("Tu cuenta y todos tus datos fueron eliminados")

        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text("Eliminar cuenta"),
            content=ft.Column(
                [
                    ft.Text(
                        "Se borrarán tu cuenta y todas tus tareas, notas, eventos, "
                        "recordatorios y proyectos. Esta acción no se puede deshacer."
                    ),
                    clave,
                ],
                tight=True,
                width=360,
            ),
            actions=[
                ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                ft.FilledButton(
                    "Eliminar definitivamente",
                    on_click=accion(confirmar),
                    style=ft.ButtonStyle(bgcolor=ft.Colors.RED_600, color=ft.Colors.WHITE),
                ),
            ],
        )
        page.open(dialogo)

    # ---------- INICIO (dashboard) ----------
    def vista_inicio():
        datos, todas = api.varios("/stats", "/tasks")
        tareas = [t for t in todas if not t["done"]][:6]

        # Gráfica de línea: carga de la semana
        semana = datos["week"]
        valores = [d["tasks"] + d["events"] for d in semana]
        tope = max(valores + [3]) + 1
        linea = ft.LineChart(
            data_series=[
                ft.LineChartData(
                    data_points=[ft.LineChartDataPoint(i, v) for i, v in enumerate(valores)],
                    stroke_width=3,
                    color=AZUL,
                    curved=True,
                    stroke_cap_round=True,
                )
            ],
            min_x=0,
            max_x=6,
            min_y=0,
            max_y=tope,
            left_axis=ft.ChartAxis(labels=etiquetas_numericas(tope), labels_size=28),
            bottom_axis=ft.ChartAxis(
                labels=[
                    ft.ChartAxisLabel(
                        value=i,
                        label=ft.Text(
                            DIAS[datetime.fromisoformat(d["date"]).weekday()], size=11
                        ),
                    )
                    for i, d in enumerate(semana)
                ],
                labels_size=28,
            ),
            expand=True,
        )

        # Gráfica de barras: pendientes por prioridad
        prio = datos["by_priority"]
        conteos = [("Alta", prio["high"], 1), ("Media", prio["medium"], 2), ("Baja", prio["low"], 3)]
        tope_b = max([c[1] for c in conteos] + [3]) + 1
        barras = ft.BarChart(
            bar_groups=[
                ft.BarChartGroup(
                    x=i,
                    bar_rods=[
                        ft.BarChartRod(
                            from_y=0,
                            to_y=valor,
                            width=36,
                            color=COLOR_PRIORIDAD[p],
                            border_radius=6,
                            tooltip=str(valor),
                        )
                    ],
                )
                for i, (_, valor, p) in enumerate(conteos)
            ],
            max_y=tope_b,
            min_y=0,
            left_axis=ft.ChartAxis(labels=etiquetas_numericas(tope_b), labels_size=28),
            bottom_axis=ft.ChartAxis(
                labels=[
                    ft.ChartAxisLabel(value=i, label=ft.Text(n, size=12))
                    for i, (n, _, _) in enumerate(conteos)
                ],
                labels_size=28,
            ),
            expand=True,
        )

        def completar(tid):
            def f(e):
                api.patch(f"/tasks/{tid}", {"done": True})
                refrescar()

            return accion(f)

        if tareas:
            lista = [
                ft.Checkbox(label=t["title"], value=False, on_change=completar(t["id"]))
                for t in tareas
            ]
        else:
            lista = [ft.Text("No tienes tareas pendientes 🎉", color=suave())]

        sugerencia = ft.Container(
            border_radius=16,
            padding=16,
            bgcolor=AZUL,
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.SMART_TOY_OUTLINED, color=ft.Colors.WHITE),
                            ft.Text(
                                "Pídeselo a Viky",
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.WHITE,
                            ),
                        ]
                    ),
                    ft.Text(
                        "Prueba: «Recuérdame entregar la tarea el viernes a las 8 am» "
                        "o «¿Qué tengo pendiente esta semana?»",
                        color=ft.Colors.WHITE,
                    ),
                    ft.FilledButton(
                        "Abrir chat",
                        icon=ft.Icons.CHAT_BUBBLE_OUTLINE,
                        on_click=lambda e: ir(5),
                        style=ft.ButtonStyle(
                            bgcolor=ft.Colors.WHITE, color=AZUL
                        ),
                    ),
                ],
                spacing=10,
            ),
        )

        saludo = f"Hola, {nombre_usuario['v']} 👋" if nombre_usuario["v"] else "Hola 👋"
        return ft.Column(
            scroll=ft.ScrollMode.AUTO,
            expand=True,
            spacing=16,
            controls=[
                ft.Text(saludo, size=26, weight=ft.FontWeight.BOLD),
                ft.ResponsiveRow(
                    spacing=16,
                    run_spacing=16,
                    controls=[
                        ft.Container(
                            stat("Pendientes", datos["pending"], ft.Icons.PENDING_ACTIONS, AZUL),
                            col={"xs": 6, "md": 3},
                        ),
                        ft.Container(
                            stat("Completadas", datos["done"], ft.Icons.CHECK_CIRCLE, ft.Colors.GREEN_600),
                            col={"xs": 6, "md": 3},
                        ),
                        ft.Container(
                            stat("Vencidas", datos["overdue"], ft.Icons.WARNING_AMBER, ft.Colors.RED_400),
                            col={"xs": 6, "md": 3},
                        ),
                        ft.Container(
                            stat(
                                "Recordatorios",
                                datos["pending_reminders"],
                                ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED,
                                ft.Colors.AMBER_700,
                            ),
                            col={"xs": 6, "md": 3},
                        ),
                    ],
                ),
                ft.ResponsiveRow(
                    spacing=16,
                    run_spacing=16,
                    controls=[
                        ft.Container(
                            tarjeta(
                                ft.Column(
                                    [
                                        titulo_seccion("Carga de los próximos 7 días"),
                                        ft.Container(linea, height=220),
                                    ]
                                )
                            ),
                            col={"xs": 12, "lg": 7},
                        ),
                        ft.Container(
                            tarjeta(
                                ft.Column(
                                    [titulo_seccion("Próximas tareas")] + lista, spacing=4
                                )
                            ),
                            col={"xs": 12, "lg": 5},
                        ),
                        ft.Container(
                            tarjeta(
                                ft.Column(
                                    [
                                        titulo_seccion("Pendientes por prioridad"),
                                        ft.Container(barras, height=220),
                                    ]
                                )
                            ),
                            col={"xs": 12, "lg": 7},
                        ),
                        ft.Container(sugerencia, col={"xs": 12, "lg": 5}),
                    ],
                ),
            ],
        )

    # ---------- TAREAS ----------
    def vista_tareas():
        tareas, proyectos = api.varios("/tasks", "/projects")
        nombres_proy = {p["id"]: p["name"] for p in proyectos}
        titulo = ft.TextField(label="Nueva tarea")
        proyecto = ft.Dropdown(label="Proyecto", value="0", options=opciones_proyecto(proyectos))
        prioridad = ft.Dropdown(
            label="Prioridad",
            value="2",
            options=[ft.dropdown.Option(key=str(k), text=v) for k, v in PRIORIDADES.items()],
        )
        fecha, get_fecha = selector_fecha("Fecha límite")
        recordar, get_recordar = selector_fecha("Recordarme")

        def agregar(e):
            if not titulo.value.strip():
                return
            api.post(
                "/tasks",
                {
                    "title": titulo.value.strip(),
                    "priority": int(prioridad.value),
                    "due_date": get_fecha(),
                    "remind_at": get_recordar(),
                    "project_id": int(proyecto.value) or None,
                },
            )
            refrescar()

        titulo.on_submit = accion(agregar)

        def fila(t):
            def alternar(e):
                api.patch(f"/tasks/{t['id']}", {"done": e.control.value})
                refrescar()

            def borrar(e):
                api.delete(f"/tasks/{t['id']}")
                refrescar()

            def editar(e):
                f_titulo = ft.TextField(label="Título", value=t["title"])
                f_prio = ft.Dropdown(
                    label="Prioridad",
                    value=str(t["priority"]),
                    options=[ft.dropdown.Option(key=str(k), text=v) for k, v in PRIORIDADES.items()],
                )
                f_proy = ft.Dropdown(
                    label="Proyecto",
                    value=str(t.get("project_id") or 0),
                    options=opciones_proyecto(proyectos),
                )
                f_fecha, get_f_fecha = selector_fecha("Fecha límite", t["due_date"])
                f_recordar, get_f_recordar = selector_fecha("Recordarme", t.get("remind_at"))

                def guardar(ev):
                    if not f_titulo.value.strip():
                        aviso("El título no puede estar vacío")
                        return
                    api.patch(
                        f"/tasks/{t['id']}",
                        {
                            "title": f_titulo.value.strip(),
                            "priority": int(f_prio.value),
                            "due_date": get_f_fecha(),
                            "remind_at": get_f_recordar(),
                            "project_id": int(f_proy.value) or None,
                        },
                    )
                    page.close(dialogo)
                    refrescar()

                dialogo = ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Editar tarea"),
                    content=ft.Column(
                        [
                            f_titulo,
                            f_prio,
                            f_proy,
                            f_fecha,
                            f_recordar,
                            ft.Text(
                                "Usa la ✕ para quitar una fecha.",
                                size=12,
                                color=suave(),
                            ),
                        ],
                        tight=True,
                        width=360,
                    ),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                        ft.FilledButton("Guardar", on_click=accion(guardar)),
                    ],
                )
                page.open(dialogo)

            return tarjeta(
                ft.Row(
                    [
                        ft.Checkbox(value=t["done"], on_change=accion(alternar)),
                        ft.Column(
                            [
                                ft.Text(
                                    t["title"],
                                    weight=ft.FontWeight.W_500,
                                    style=ft.TextStyle(
                                        decoration=ft.TextDecoration.LINE_THROUGH
                                        if t["done"]
                                        else ft.TextDecoration.NONE
                                    ),
                                ),
                                ft.Text(
                                    detalle_tarea(t, nombres_proy.get(t.get("project_id"))),
                                    size=12,
                                    color=suave(),
                                ),
                            ],
                            spacing=0,
                            expand=True,
                        ),
                        ft.Container(
                            ft.Text(PRIORIDADES[t["priority"]], size=11, color=ft.Colors.WHITE),
                            bgcolor=COLOR_PRIORIDAD[t["priority"]],
                            padding=ft.padding.symmetric(horizontal=8, vertical=2),
                            border_radius=10,
                        ),
                        ft.IconButton(
                            ft.Icons.EDIT_OUTLINED, tooltip="Editar", on_click=accion(editar)
                        ),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, on_click=accion(borrar)),
                    ]
                ),
                padding=10,
            )

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                ft.Text("Tareas", size=26, weight=ft.FontWeight.BOLD),
                tarjeta(
                    formulario(
                        (titulo, 6),
                        (proyecto, 3),
                        (prioridad, 3),
                        (fecha, 4),
                        (recordar, 4),
                        (ft.FilledButton("Agregar", icon=ft.Icons.ADD, on_click=accion(agregar)), 4),
                    )
                ),
                ft.Column(
                    expand=True,
                    scroll=ft.ScrollMode.AUTO,
                    spacing=8,
                    controls=[fila(t) for t in tareas]
                    or [ft.Text("Aún no tienes tareas.", color=suave())],
                ),
            ],
        )

    # ---------- PROYECTOS ----------
    def vista_proyectos():
        proyectos, tareas = api.varios("/projects", "/tasks")
        nombre = ft.TextField(label="Nuevo proyecto")
        descr = ft.TextField(label="Descripción (opcional)")

        def agregar(e):
            if not nombre.value.strip():
                aviso("Escribe un nombre para el proyecto")
                return
            api.post("/projects", {"name": nombre.value.strip(), "description": descr.value or ""})
            refrescar()

        nombre.on_submit = accion(agregar)

        def tarjeta_proyecto(p):
            suyas = [t for t in tareas if t.get("project_id") == p["id"]]
            hechas = sum(1 for t in suyas if t["done"])
            avance = hechas / len(suyas) if suyas else 0

            def borrar(e):
                # las tareas y notas del proyecto no se borran: quedan sin proyecto
                for t in suyas:
                    api.patch(f"/tasks/{t['id']}", {"project_id": None})
                for n in api.get("/notes"):
                    if n.get("project_id") == p["id"]:
                        api.patch(f"/notes/{n['id']}", {"project_id": None})
                api.delete(f"/projects/{p['id']}")
                refrescar()

            def editar(e):
                f_nombre = ft.TextField(label="Nombre", value=p["name"])
                f_descr = ft.TextField(label="Descripción", value=p["description"])

                def guardar(ev):
                    if not f_nombre.value.strip():
                        aviso("El nombre no puede estar vacío")
                        return
                    api.patch(
                        f"/projects/{p['id']}",
                        {"name": f_nombre.value.strip(), "description": f_descr.value or ""},
                    )
                    page.close(dialogo)
                    refrescar()

                dialogo = ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Editar proyecto"),
                    content=ft.Column([f_nombre, f_descr], tight=True, width=360),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                        ft.FilledButton("Guardar", on_click=accion(guardar)),
                    ],
                )
                page.open(dialogo)

            lineas = [
                ft.Row(
                    [
                        ft.Icon(ft.Icons.FOLDER_OUTLINED, color=AZUL),
                        ft.Column(
                            [
                                ft.Text(p["name"], weight=ft.FontWeight.BOLD, size=16),
                                ft.Text(p["description"] or "Sin descripción", size=12, color=suave()),
                            ],
                            spacing=0,
                            expand=True,
                        ),
                        ft.IconButton(ft.Icons.EDIT_OUTLINED, tooltip="Editar", on_click=accion(editar)),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, tooltip="Eliminar", on_click=accion(borrar)),
                    ]
                ),
                ft.ProgressBar(value=avance, color=AZUL, bgcolor=fondo()),
                ft.Text(
                    f"{hechas} de {len(suyas)} tareas completadas" if suyas else "Aún no tiene tareas",
                    size=12,
                    color=suave2(),
                ),
            ]
            lineas += [
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE if t["done"] else ft.Icons.RADIO_BUTTON_UNCHECKED,
                            size=16,
                            color=ft.Colors.GREEN_500 if t["done"] else suave(),
                        ),
                        ft.Text(t["title"], size=13),
                    ],
                    spacing=6,
                )
                for t in suyas[:5]
            ]
            if len(suyas) > 5:
                lineas.append(ft.Text(f"… y {len(suyas) - 5} más", size=12, color=suave()))
            return tarjeta(ft.Column(lineas, spacing=6))

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                ft.Text("Proyectos", size=26, weight=ft.FontWeight.BOLD),
                tarjeta(
                    formulario(
                        (nombre, 4),
                        (descr, 5),
                        (ft.FilledButton("Agregar", icon=ft.Icons.ADD, on_click=accion(agregar)), 3),
                    )
                ),
                ft.Column(
                    expand=True,
                    scroll=ft.ScrollMode.AUTO,
                    spacing=8,
                    controls=[tarjeta_proyecto(p) for p in proyectos]
                    or [ft.Text("Aún no tienes proyectos.", color=suave())],
                ),
            ],
        )

    # ---------- NOTAS ----------
    def vista_notas():
        notas = api.get("/notes")
        titulo = ft.TextField(label="Título")
        texto = ft.TextField(label="Contenido", multiline=True, min_lines=2, max_lines=5)

        def agregar(e):
            if not titulo.value.strip():
                aviso("Escribe un título para la nota")
                return
            api.post("/notes", {"title": titulo.value.strip(), "content": texto.value or ""})
            refrescar()

        def tarjeta_nota(n):
            def borrar(e):
                api.delete(f"/notes/{n['id']}")
                refrescar()

            def editar(e):
                f_titulo = ft.TextField(label="Título", value=n["title"])
                f_texto = ft.TextField(
                    label="Contenido", value=n["content"], multiline=True, min_lines=3, max_lines=8
                )

                def guardar(ev):
                    if not f_titulo.value.strip():
                        aviso("El título no puede estar vacío")
                        return
                    api.patch(
                        f"/notes/{n['id']}",
                        {"title": f_titulo.value.strip(), "content": f_texto.value or ""},
                    )
                    page.close(dialogo)
                    refrescar()

                dialogo = ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Editar nota"),
                    content=ft.Column([f_titulo, f_texto], tight=True, width=380),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                        ft.FilledButton("Guardar", on_click=accion(guardar)),
                    ],
                )
                page.open(dialogo)

            return tarjeta(
                ft.Row(
                    [
                        ft.Column(
                            [
                                ft.Text(n["title"], weight=ft.FontWeight.BOLD),
                                ft.Text(n["content"], color=suave2()),
                            ],
                            expand=True,
                            spacing=4,
                        ),
                        ft.IconButton(ft.Icons.EDIT_OUTLINED, tooltip="Editar", on_click=accion(editar)),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, on_click=accion(borrar)),
                    ],
                    vertical_alignment=ft.CrossAxisAlignment.START,
                )
            )

        return ft.Column(
            expand=True,
            spacing=12,
            controls=[
                ft.Text("Notas", size=26, weight=ft.FontWeight.BOLD),
                tarjeta(
                    ft.Column(
                        [
                            titulo,
                            texto,
                            ft.FilledButton("Guardar nota", icon=ft.Icons.ADD, on_click=accion(agregar)),
                        ]
                    )
                ),
                ft.Column(
                    expand=True,
                    scroll=ft.ScrollMode.AUTO,
                    spacing=8,
                    controls=[tarjeta_nota(n) for n in notas]
                    or [ft.Text("Aún no tienes notas.", color=suave())],
                ),
            ],
        )

    # ---------- AGENDA (eventos y recordatorios) ----------
    def vista_agenda():
        eventos, recordatorios = api.varios("/events", "/reminders")

        ev_titulo = ft.TextField(label="Evento")
        ev_inicio, get_inicio = selector_fecha("Inicio del evento")
        rec_texto = ft.TextField(label="Recordatorio")
        rec_fecha, get_rec_fecha = selector_fecha("Fecha y hora")

        def agregar_evento(e):
            if not ev_titulo.value.strip():
                return
            inicio = get_inicio()
            if not inicio:
                raise ValueError
            api.post("/events", {"title": ev_titulo.value.strip(), "start": inicio})
            refrescar()

        def agregar_recordatorio(e):
            if not rec_texto.value.strip():
                return
            fecha = get_rec_fecha()
            if not fecha:
                raise ValueError
            api.post("/reminders", {"text": rec_texto.value.strip(), "remind_at": fecha})
            refrescar()

        def fila_evento(ev):
            def borrar(e):
                api.delete(f"/events/{ev['id']}")
                refrescar()

            def editar(e):
                f_titulo = ft.TextField(label="Evento", value=ev["title"])
                f_inicio, get_f_inicio = selector_fecha("Inicio del evento", ev["start"])

                def guardar(ev2):
                    if not f_titulo.value.strip():
                        aviso("El nombre no puede estar vacío")
                        return
                    inicio = get_f_inicio()
                    if not inicio:
                        raise ValueError
                    api.patch(f"/events/{ev['id']}", {"title": f_titulo.value.strip(), "start": inicio})
                    page.close(dialogo)
                    refrescar()

                dialogo = ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Editar evento"),
                    content=ft.Column([f_titulo, f_inicio], tight=True, width=380),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda ev2: page.close(dialogo)),
                        ft.FilledButton("Guardar", on_click=accion(guardar)),
                    ],
                )
                page.open(dialogo)

            return tarjeta(
                ft.Row(
                    [
                        ft.Icon(ft.Icons.EVENT, color=AZUL),
                        ft.Column(
                            [
                                ft.Text(ev["title"], weight=ft.FontWeight.W_500),
                                ft.Text(fmt(ev["start"]), size=12, color=suave()),
                            ],
                            spacing=0,
                            expand=True,
                        ),
                        ft.IconButton(ft.Icons.EDIT_OUTLINED, tooltip="Editar", on_click=accion(editar)),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, on_click=accion(borrar)),
                    ]
                ),
                padding=10,
            )

        def fila_recordatorio(r):
            def alternar(e):
                api.patch(f"/reminders/{r['id']}", {"done": e.control.value})
                refrescar()

            def borrar(e):
                api.delete(f"/reminders/{r['id']}")
                refrescar()

            def editar(e):
                f_texto = ft.TextField(label="Recordatorio", value=r["text"])
                f_fecha, get_f_fecha = selector_fecha("Fecha y hora", r["remind_at"])

                def guardar(ev):
                    if not f_texto.value.strip():
                        aviso("El texto no puede estar vacío")
                        return
                    fecha = get_f_fecha()
                    if not fecha:
                        raise ValueError
                    api.patch(
                        f"/reminders/{r['id']}",
                        {"text": f_texto.value.strip(), "remind_at": fecha, "done": False},
                    )
                    page.close(dialogo)
                    refrescar()

                dialogo = ft.AlertDialog(
                    modal=True,
                    title=ft.Text("Editar recordatorio"),
                    content=ft.Column([f_texto, f_fecha], tight=True, width=380),
                    actions=[
                        ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                        ft.FilledButton("Guardar", on_click=accion(guardar)),
                    ],
                )
                page.open(dialogo)

            return tarjeta(
                ft.Row(
                    [
                        ft.Checkbox(value=r["done"], on_change=accion(alternar)),
                        ft.Column(
                            [
                                ft.Text(r["text"], weight=ft.FontWeight.W_500),
                                ft.Text("⏰ " + fmt(r["remind_at"]), size=12, color=suave()),
                            ],
                            spacing=0,
                            expand=True,
                        ),
                        ft.IconButton(ft.Icons.EDIT_OUTLINED, tooltip="Editar", on_click=accion(editar)),
                        ft.IconButton(ft.Icons.DELETE_OUTLINE, on_click=accion(borrar)),
                    ]
                ),
                padding=10,
            )

        vacio = lambda t: [ft.Text(t, color=suave())]
        return ft.Column(
            expand=True,
            scroll=ft.ScrollMode.AUTO,
            spacing=12,
            controls=[
                ft.Text("Agenda", size=26, weight=ft.FontWeight.BOLD),
                titulo_seccion("Eventos"),
                tarjeta(
                    formulario(
                        (ev_titulo, 5),
                        (ev_inicio, 4),
                        (ft.FilledButton("Agregar", icon=ft.Icons.ADD, on_click=accion(agregar_evento)), 3),
                    )
                ),
                *([fila_evento(ev) for ev in eventos] or vacio("No hay eventos.")),
                titulo_seccion("Recordatorios"),
                tarjeta(
                    formulario(
                        (rec_texto, 5),
                        (rec_fecha, 4),
                        (
                            ft.FilledButton(
                                "Agregar", icon=ft.Icons.ADD, on_click=accion(agregar_recordatorio)
                            ),
                            3,
                        ),
                    )
                ),
                *([fila_recordatorio(r) for r in recordatorios] or vacio("No hay recordatorios.")),
            ],
        )

    # ---------- CHAT ----------
    def burbuja(rol, texto, extra=None):
        propio = rol == "user"
        ancho_max = min(520, int((page.width or 400) * 0.75))
        cuerpo = [
            ft.Text(
                texto,
                selectable=True,
                color=ft.Colors.WHITE if (propio or MODO["oscuro"]) else ft.Colors.BLACK,
            )
        ]
        if extra:
            cuerpo.append(ft.Text(extra, size=12, color=ft.Colors.GREEN_700, weight=ft.FontWeight.W_500))
        return ft.Row(
            alignment=ft.MainAxisAlignment.END if propio else ft.MainAxisAlignment.START,
            controls=[
                ft.Container(
                    content=ft.Column(cuerpo, tight=True, spacing=4),
                    bgcolor=AZUL if propio else superficie(),
                    padding=12,
                    border_radius=14,
                    width=ancho_max if len(texto) > 40 else None,
                )
            ],
        )

    def vista_chat():
        lista = ft.ListView(expand=True, spacing=8, auto_scroll=True, padding=4)
        entrada = ft.TextField(hint_text="Escribe lo que necesitas…", expand=True)

        if not chat_historial:
            lista.controls.append(
                burbuja(
                    "assistant",
                    "¡Hola! Soy Viky, tu asistente virtual. Puedo crear tareas, eventos, recordatorios, "
                    "notas y proyectos, y también consultarlos. ¿Qué necesitas?",
                )
            )
        for m in chat_historial:
            lista.controls.append(burbuja(m["role"], m["content"]))

        def enviar(e):
            texto = (entrada.value or "").strip()
            if not texto:
                return
            entrada.value = ""
            lista.controls.append(burbuja("user", texto))
            pensando = ft.Row(
                [ft.ProgressRing(width=16, height=16), ft.Text("Pensando…", color=suave())]
            )
            lista.controls.append(pensando)
            page.update()

            extra = None
            try:
                r = api.chat(texto, chat_historial[-12:])
                respuesta = r["reply"]
                hechos = [
                    ACCIONES[a["tool"]]
                    for a in r["actions"]
                    if a["tool"] in ACCIONES and isinstance(a["result"], dict) and a["result"].get("ok")
                ]
                extra = "✓ " + " · ".join(hechos) if hechos else None
                chat_historial.append({"role": "user", "content": texto})
                chat_historial.append({"role": "assistant", "content": respuesta})
            except ApiError as ex:
                if ex.status == 401:
                    cerrar_sesion()
                    return
                respuesta = f"⚠️ {ex}"

            lista.controls.remove(pensando)
            lista.controls.append(burbuja("assistant", respuesta, extra))
            page.update()
            if voz_estado["leer"]:
                try:
                    leer_en_voz(respuesta)
                except Exception as ex:
                    aviso(f"No se pudo leer la respuesta: {ex}")

        # ----- voz (solo en la app de escritorio; en modo web el micrófono sería el del servidor) -----
        boton_mic = ft.IconButton(
            ft.Icons.MIC_NONE, tooltip="Hablarle a Viky (toca para empezar y otra vez para enviar)"
        )
        boton_voz = ft.IconButton(
            ft.Icons.VOLUME_UP if voz_estado["leer"] else ft.Icons.VOLUME_OFF,
            tooltip="Leer las respuestas en voz alta",
        )

        def alternar_lectura(e):
            voz_estado["leer"] = not voz_estado["leer"]
            boton_voz.icon = ft.Icons.VOLUME_UP if voz_estado["leer"] else ft.Icons.VOLUME_OFF
            if not voz_estado["leer"]:
                if es_movil:
                    if reproductor["audio"]:
                        reproductor["audio"].pause()
                else:
                    voz.callar()
            page.update()

        def alternar_mic(e):
            if not voz_estado["grabando"]:
                voz_estado["grabadora"] = voz.Grabadora()
                voz_estado["grabadora"].iniciar()
                voz_estado["grabando"] = True
                boton_mic.icon = ft.Icons.STOP_CIRCLE
                boton_mic.icon_color = ft.Colors.RED_500
                entrada.hint_text = "Escuchando… toca de nuevo para enviar"
                voz.callar()
                page.update()
                return
            voz_estado["grabando"] = False
            boton_mic.icon = ft.Icons.MIC_NONE
            boton_mic.icon_color = None
            entrada.hint_text = "Entendiendo lo que dijiste…"
            page.update()
            try:
                texto = voz_estado["grabadora"].detener()
            except Exception as ex:
                entrada.hint_text = "Escribe lo que necesitas…"
                page.update()
                aviso(f"No se pudo usar el micrófono: {ex}")
                return
            entrada.hint_text = "Escribe lo que necesitas…"
            if texto:
                entrada.value = texto
                enviar(None)
            else:
                page.update()
                aviso("No te entendí, intenta de nuevo")

        def alternar_mic_movil(e):
            if grabador_movil is None:
                aviso(f"La voz no está disponible en este teléfono: {voz_estado.get('error', '')}")
                return
            if not voz_estado["grabando"]:
                if not grabador_movil.has_permission():
                    aviso("Da permiso al micrófono para poder hablarle a Viky")
                    return
                if reproductor["audio"]:
                    reproductor["audio"].pause()
                grabador_movil.start_recording(ruta_audio())
                voz_estado["grabando"] = True
                boton_mic.icon = ft.Icons.STOP_CIRCLE
                boton_mic.icon_color = ft.Colors.RED_500
                entrada.hint_text = "Escuchando… toca de nuevo para enviar"
                page.update()
                return
            voz_estado["grabando"] = False
            boton_mic.icon = ft.Icons.MIC_NONE
            boton_mic.icon_color = None
            entrada.hint_text = "Entendiendo lo que dijiste…"
            page.update()
            try:
                ruta = grabador_movil.stop_recording() or ruta_audio()
                with open(ruta, "rb") as f:
                    texto = api.transcribir(f.read(), "audio." + voz_estado.get("ext", "m4a"))
            except Exception as ex:
                entrada.hint_text = "Escribe lo que necesitas…"
                page.update()
                aviso(f"No se pudo usar el micrófono: {ex}")
                return
            entrada.hint_text = "Escribe lo que necesitas…"
            if texto:
                entrada.value = texto
                enviar(None)
            else:
                page.update()
                aviso("No te entendí, intenta de nuevo")

        boton_mic.on_click = accion(alternar_mic_movil if es_movil else alternar_mic)
        boton_voz.on_click = alternar_lectura
        controles_voz = []
        if es_movil:
            controles_voz = [boton_mic, boton_voz]
        elif not page.web:
            if voz.DICTADO_OK:
                controles_voz.append(boton_mic)
            if voz.LECTURA_OK:
                controles_voz.append(boton_voz)
        if not voz.DICTADO_OK and not page.web and page.platform == ft.PagePlatform.WINDOWS:
            entrada.hint_text = "Escribe lo que necesitas… (para hablar: pip install sounddevice SpeechRecognition)"

        entrada.on_submit = enviar
        return ft.Column(
            expand=True,
            controls=[
                ft.Row(
                    [
                        ft.Image(src=LOGO, height=48, fit=ft.ImageFit.CONTAIN),
                        ft.Text("Viky", size=26, weight=ft.FontWeight.BOLD),
                    ]
                ),
                ft.Container(lista, expand=True),
                ft.Row(
                    [entrada, *controles_voz, ft.IconButton(ft.Icons.SEND, icon_color=AZUL, on_click=enviar)]
                ),
            ],
        )


    # ---------- AVISOS (recordatorios y pendientes) ----------
    sesion = {"n": 0}
    avisos_estado = {"abierto": False, "vistos": set(), "uid": None}
    campana = ft.IconButton(ft.Icons.NOTIFICATIONS_NONE, tooltip="Avisos")

    def clave_storage():
        return f"viky_avisados_{avisos_estado['uid']}"

    def cargar_vistos():
        try:
            avisos_estado["vistos"] = set(json.loads(page.client_storage.get(clave_storage()) or "[]"))
        except Exception:
            avisos_estado["vistos"] = set()

    def guardar_vistos():
        try:
            # se guardan solo los últimos 300 para que no crezca sin fin
            page.client_storage.set(clave_storage(), json.dumps(sorted(avisos_estado["vistos"])[-300:]))
        except Exception:
            pass

    def avisos_actuales():
        """Lista de (clave, texto, momento) de lo que ya toca avisar: recordatorios y tareas vencidas."""
        ahora = datetime.now()
        lista = []
        tareas, recordatorios = api.varios("/tasks", "/reminders")
        for t in tareas:
            if t["done"]:
                continue
            if t.get("remind_at") and datetime.fromisoformat(t["remind_at"]) <= ahora:
                lista.append((f"t{t['id']}r:{t['remind_at']}", "🔔 " + t["title"], datetime.fromisoformat(t["remind_at"])))
            if t.get("due_date") and datetime.fromisoformat(t["due_date"]) <= ahora:
                lista.append((f"t{t['id']}d:{t['due_date']}", "⚠️ Vencida: " + t["title"], datetime.fromisoformat(t["due_date"])))
        for r in recordatorios:
            if not r["done"] and datetime.fromisoformat(r["remind_at"]) <= ahora:
                lista.append((f"r{r['id']}:{r['remind_at']}", "⏰ " + r["text"], datetime.fromisoformat(r["remind_at"])))
        return sorted(lista, key=lambda x: x[2])

    def mostrar_aviso(titulo, items):
        def cerrar(e):
            avisos_estado["abierto"] = False
            page.close(dialogo)

        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text(titulo),
            content=ft.Column(
                [ft.Text(f"{txt}  ({fmt(m.isoformat())})") for _, txt, m in items],
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                width=360,
            ),
            actions=[ft.FilledButton("Entendido", on_click=cerrar)],
            on_dismiss=lambda e: avisos_estado.update(abierto=False),
        )
        avisos_estado["abierto"] = True
        page.open(dialogo)

    def comprobar_avisos():
        items = avisos_actuales()
        campana.icon = ft.Icons.NOTIFICATIONS_ACTIVE if items else ft.Icons.NOTIFICATIONS_NONE
        campana.icon_color = ft.Colors.RED_500 if items else None
        campana.badge = ft.Badge(text=str(len(items))) if items else None
        campana.update()
        nuevos = [i for i in items if i[0] not in avisos_estado["vistos"]]
        if not nuevos:
            return
        recientes = [i for i in nuevos if datetime.now() - i[2] < timedelta(hours=24)]
        # lo viejo (más de 24 h) no abre ventana: solo queda en la campanita
        if recientes and avisos_estado["abierto"]:
            return  # se mostrará en la siguiente vuelta, sin apilar ventanas
        for i in nuevos:
            avisos_estado["vistos"].add(i[0])
        guardar_vistos()
        if recientes:
            mostrar_aviso("Viky te recuerda", recientes)

    def ver_campana(e):
        items = avisos_actuales()
        if not items:
            aviso("No tienes avisos pendientes 🎉")
            return
        mostrar_aviso("Pendientes por atender", items)

    campana.on_click = accion(ver_campana)

    def vigilar(n):
        """Hilo que revisa cada 45 s si ya llegó la hora de algún recordatorio."""
        fallos = 0
        while sesion["n"] == n and api.token:
            try:
                comprobar_avisos()
                fallos = 0
            except ApiError:
                pass
            except Exception:
                fallos += 1
                if fallos > 10:
                    return
            time.sleep(45)

    # ---------- navegación ----------
    VISTAS = [vista_inicio, vista_tareas, vista_proyectos, vista_notas, vista_agenda, vista_chat]
    DESTINOS = [
        ("Inicio", ft.Icons.DASHBOARD_OUTLINED),
        ("Tareas", ft.Icons.CHECK_CIRCLE_OUTLINE),
        ("Proyectos", ft.Icons.FOLDER_OUTLINED),
        ("Notas", ft.Icons.STICKY_NOTE_2_OUTLINED),
        ("Agenda", ft.Icons.CALENDAR_MONTH_OUTLINED),
        ("Viky", ft.Icons.SMART_TOY_OUTLINED),
    ]

    def refrescar():
        try:
            contenido.content = VISTAS[seleccion["i"]]()
        except ApiError as ex:
            if ex.status == 401:
                cerrar_sesion()
                return
            contenido.content = ft.Text(str(ex), color=ft.Colors.RED_600)
        page.update()

    def ir(i):
        seleccion["i"] = i
        # mantiene sincronizado el menú cuando se navega desde un botón
        if page.navigation_bar:
            page.navigation_bar.selected_index = i
        if menu_lateral["rail"]:
            menu_lateral["rail"].selected_index = i
        # muestra el cambio de pantalla al instante y carga los datos enseguida
        contenido.content = ft.Row([ft.ProgressRing()], alignment=ft.MainAxisAlignment.CENTER)
        page.update()
        refrescar()

    menu_lateral = {"rail": None}

    def dialogo_notificaciones(e=None):
        datos = api.datos_notificaciones()
        campo = ft.TextField(label="Tu canal secreto", value=datos["topic"], read_only=True)

        def copiar(ev):
            page.set_clipboard(datos["topic"])
            aviso("Canal copiado")

        def abrir_ntfy(ev):
            servidor = datos["server"].split("://", 1)[-1]
            page.launch_url(f"ntfy://{servidor}/{datos['topic']}")

        def probar(ev):
            api.probar_notificacion()
            aviso("Prueba enviada: debería llegarte en unos segundos")

        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text("Notificaciones con la app cerrada"),
            content=ft.Column(
                [
                    ft.Text(
                        "Viky puede avisarte de recordatorios, tareas y eventos aunque tengas la app "
                        "cerrada. Se usa la app gratuita ntfy:",
                        size=13,
                    ),
                    ft.Text("1. Instala «ntfy» desde la Play Store.", size=13),
                    ft.Text("2. Ábrela, toca «+» y suscríbete a este canal (o usa el botón):", size=13),
                    ft.Row([ft.Container(campo, expand=True), ft.IconButton(ft.Icons.COPY, tooltip="Copiar", on_click=copiar)]),
                    ft.Text("3. Toca «Enviar prueba» para comprobar.", size=13),
                    ft.Text(
                        "No compartas el canal: quien lo tenga puede leer tus avisos.",
                        size=12,
                        color=suave(),
                    ),
                ],
                tight=True,
                scroll=ft.ScrollMode.AUTO,
                width=380,
            ),
            actions=[
                ft.TextButton("Abrir ntfy", on_click=accion(abrir_ntfy)),
                ft.TextButton("Enviar prueba", on_click=accion(probar)),
                ft.FilledButton("Cerrar", on_click=lambda ev: page.close(dialogo)),
            ],
        )
        page.open(dialogo)

    def dialogo_voz(e=None):
        catalogo = api.voces()
        actual = voz_estado.get("voz") if voz_estado.get("voz") in catalogo["voces"] else catalogo["default"]
        lista = ft.Dropdown(
            label="Voz",
            value=actual,
            options=[ft.dropdown.Option(key=k, text=v) for k, v in catalogo["voces"].items()],
        )
        etiqueta = ft.Text(f"Velocidad: {int(voz_estado.get('rate') or 0):+d}%", size=13)
        velocidad = ft.Slider(
            min=-30, max=30, divisions=12, value=int(voz_estado.get("rate") or 0), label="{value}%"
        )

        def al_mover(ev):
            etiqueta.value = f"Velocidad: {int(velocidad.value):+d}%"
            page.update()

        velocidad.on_change = al_mover

        def guardar_eleccion():
            voz_estado["voz"] = lista.value
            voz_estado["rate"] = int(velocidad.value)
            try:
                page.client_storage.set(
                    "viky_voz", json.dumps({"voz": voz_estado["voz"], "rate": voz_estado["rate"]})
                )
            except Exception:
                pass

        def probar(ev):
            guardar_eleccion()
            leer_en_voz("Hola, soy Viky, tu asistente virtual. ¿En qué te ayudo?")

        def guardar(ev):
            guardar_eleccion()
            page.close(dialogo)
            aviso("Voz guardada")

        dialogo = ft.AlertDialog(
            modal=True,
            title=ft.Text("Voz de Viky"),
            content=ft.Column([lista, etiqueta, velocidad], tight=True, width=380),
            actions=[
                ft.TextButton("Probar", on_click=accion(probar)),
                ft.TextButton("Cancelar", on_click=lambda ev: page.close(dialogo)),
                ft.FilledButton("Guardar", on_click=accion(guardar)),
            ],
        )
        page.open(dialogo)

    def probar_aviso_local(e=None):
        """Experimento: programa un aviso dentro del teléfono para dentro de 1 minuto."""
        if FletLocalNotification is None:
            aviso("El complemento de avisos locales no está instalado en esta versión")
            return

        async def programar():
            try:
                aviso_local = FletLocalNotification(page)
                await aviso_local.schedule(
                    AndroidScheduleNotificationConfig(
                        title="Viky",
                        message="Prueba: este aviso se programó dentro del teléfono.",
                        notify_time=datetime.now() + timedelta(seconds=60),
                    )
                )
                aviso("Aviso programado para dentro de 1 minuto. Cierra la app y espera.")
            except Exception as ex:
                aviso(f"No se pudo programar el aviso: {ex}")

        page.run_task(programar)

    def cambiar_modo(e=None):
        MODO["oscuro"] = not MODO["oscuro"]
        try:
            page.client_storage.set("viky_oscuro", MODO["oscuro"])
        except Exception:
            pass
        page.theme_mode = ft.ThemeMode.DARK if MODO["oscuro"] else ft.ThemeMode.LIGHT
        page.bgcolor = fondo()
        actual = seleccion["i"]
        mostrar_app()  # reconstruye menús y barra con los colores nuevos
        ir(actual)

    def mostrar_app():
        page.clean()
        try:
            yo = api.get("/me")
            nombre_usuario["v"] = (yo.get("name") or "").strip()
            avisos_estado["uid"] = yo["id"]
        except ApiError:
            nombre_usuario["v"] = ""
            avisos_estado["uid"] = 0
        avisos_estado["abierto"] = False
        cargar_vistos()

        page.appbar = ft.AppBar(
            title=ft.Row(
                [
                    ft.Image(src=LOGO, height=40, fit=ft.ImageFit.CONTAIN),
                    ft.Column(
                        [
                            ft.Text("Viky: tu asistente virtual", weight=ft.FontWeight.BOLD),
                            ft.Text(EMPRESA, size=10, color=suave()),
                        ],
                        spacing=0,
                    ),
                ],
                spacing=10,
            ),
            toolbar_height=64,
            bgcolor=superficie(),
            center_title=False,
            actions=[
                campana,
                ft.PopupMenuButton(
                    icon=ft.Icons.ACCOUNT_CIRCLE_OUTLINED,
                    tooltip="Mi cuenta",
                    items=[
                        ft.PopupMenuItem(
                            text="Modo claro" if MODO["oscuro"] else "Modo oscuro",
                            icon=ft.Icons.LIGHT_MODE if MODO["oscuro"] else ft.Icons.DARK_MODE,
                            on_click=cambiar_modo,
                        ),
                        ft.PopupMenuItem(
                            text="Notificaciones",
                            icon=ft.Icons.NOTIFICATIONS_ACTIVE_OUTLINED,
                            on_click=accion(dialogo_notificaciones),
                        ),
                        *(
                            [
                                ft.PopupMenuItem(
                                    text="Probar aviso local (1 min)",
                                    icon=ft.Icons.ALARM_ADD_OUTLINED,
                                    on_click=accion(probar_aviso_local),
                                ),
                                ft.PopupMenuItem(
                                    text="Voz de Viky",
                                    icon=ft.Icons.RECORD_VOICE_OVER_OUTLINED,
                                    on_click=accion(dialogo_voz),
                                )
                            ]
                            if es_movil
                            else []
                        ),
                        ft.PopupMenuItem(
                            text="Cerrar sesión", icon=ft.Icons.LOGOUT, on_click=cerrar_sesion
                        ),
                        ft.PopupMenuItem(
                            text="Eliminar mi cuenta",
                            icon=ft.Icons.DELETE_FOREVER_OUTLINED,
                            on_click=eliminar_cuenta,
                        ),
                    ],
                )
            ],
        )

        seleccion["i"] = 0
        if (page.width or 0) >= 800:
            page.navigation_bar = None
            rail = ft.NavigationRail(
                selected_index=0,
                label_type=ft.NavigationRailLabelType.ALL,
                min_width=90,
                bgcolor=superficie(),
                destinations=[
                    ft.NavigationRailDestination(icon=icono, label=nombre)
                    for nombre, icono in DESTINOS
                ],
                on_change=lambda e: ir(e.control.selected_index),
            )
            menu_lateral["rail"] = rail
            page.add(ft.Row([rail, ft.VerticalDivider(width=1), contenido], expand=True))
        else:
            menu_lateral["rail"] = None
            page.navigation_bar = ft.NavigationBar(
                selected_index=0,
                destinations=[
                    ft.NavigationBarDestination(icon=icono, label=nombre)
                    for nombre, icono in DESTINOS
                ],
                on_change=lambda e: ir(e.control.selected_index),
            )
            page.add(contenido)
        ir(0)
        sesion["n"] += 1
        page.run_thread(vigilar, sesion["n"])

    mostrar_login()


if __name__ == "__main__":
    if "web" in sys.argv:
        # Modo para compartir: otras personas abren http://IP-DE-TU-PC:8550 en su navegador
        ft.app(
            target=main,
            view=ft.AppView.WEB_BROWSER,
            host="0.0.0.0",
            port=8550,
            assets_dir=ASSETS,
        )
    else:
        ft.app(target=main, assets_dir=ASSETS)
