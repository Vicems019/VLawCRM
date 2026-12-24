"""Comprueba la petición real que construye el SDK, con un servidor simulado."""

import json

import anthropic
import httpx2 as httpx
from django.test import override_settings
from unittest.mock import patch

from crm.models import Documento, UsoIA
from crm.services import ia

from .base import CasoCRM


@override_settings(ANTHROPIC_API_KEY="de-prueba")
class PeticionIA(CasoCRM):
    def pedir(self, datos, motivo="end_turn"):
        enviado = {}

        def servidor(peticion):
            enviado.update(json.loads(peticion.content), cabecera=peticion.headers.get("anthropic-beta"))
            return httpx.Response(200, json={
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-6",
                "content": [{"type": "text", "text": datos}], "stop_reason": motivo, "stop_sequence": None,
                "usage": {"input_tokens": 12, "output_tokens": 7},
            })

        cliente = anthropic.Anthropic(
            api_key="de-prueba", http_client=httpx.Client(transport=httpx.MockTransport(servidor))
        )
        documento = Documento(despacho=self.despacho, cliente=self.cliente, nombre="C", extension="txt", texto="Plazo de tres días.")
        with patch("crm.services.ia._cliente", return_value=cliente):
            return ia.analizar_documento(documento, self.admin), enviado

    def test_respuesta_correcta(self):
        analisis, enviado = self.pedir(json.dumps({
            "categoria": "resolucion", "resumen": "R", "organo": "", "autos": "", "fecha_documento": "", "personas": [],
            "plazos": [{"tramite": "Subsanar", "cantidad": 3, "unidad": "habiles", "cita": "Plazo de tres días"}],
        }))
        self.assertTrue(analisis["plazos"][0]["cita_comprobada"])
        self.assertEqual(enviado["model"], "claude-sonnet-5-6")
        self.assertEqual(enviado["output_config"]["effort"], "medium")
        self.assertEqual(enviado["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(enviado["fallbacks"], "default")
        self.assertNotIn("thinking", enviado)  # Sonnet 5.6 rechaza que se desactive.
        self.assertAlmostEqual(ia.coste(UsoIA.objects.get()), (12 * 2 + 7 * 10) / 1e6)

    def test_respuesta_cortada(self):
        with self.assertRaisesMessage(ia.ErrorIA, "incompleta"):
            self.pedir('{"categoria": "resol', "max_tokens")

    def test_respuesta_que_no_cumple_el_esquema(self):
        with self.assertRaisesMessage(ia.ErrorIA, "incompleta"):
            self.pedir("{}", "schema_enforcement_failed")
