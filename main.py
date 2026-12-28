"""Punto de entrada para compilar la app del celular con 'flet build'.

Si algo falla al arrancar, muestra el error en pantalla en vez de dejarla en negro.
"""
import traceback

import flet as ft


def _pantalla_error(texto):
    def principal(page: ft.Page):
        page.bgcolor = ft.Colors.WHITE
        page.scroll = ft.ScrollMode.AUTO
        page.add(
            ft.SafeArea(
                ft.Column(
                    [
                        ft.Text("Viky no pudo iniciar", size=20, weight=ft.FontWeight.BOLD, color=ft.Colors.RED_700),
                        ft.Text(texto, selectable=True, size=11, color=ft.Colors.BLACK),
                    ]
                )
            )
        )

    return principal


try:
    from app import main as _principal
except Exception:
    destino = _pantalla_error(traceback.format_exc())
else:

    def destino(page: ft.Page):
        try:
            _principal(page)
        except Exception:
            page.clean()
            _pantalla_error(traceback.format_exc())(page)


ft.app(destino)
