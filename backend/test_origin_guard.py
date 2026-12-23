"""Origens permitidas no HTTP e no /ws. Não executa startup, LLM nem ações no PC."""
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

_read_text = Path.read_text


def _sem_arquivos_pessoais(self, *args, **kwargs):
    if ".hermes" in self.parts or self.name.startswith(".env"):
        raise OSError("teste sem arquivos pessoais")
    return _read_text(self, *args, **kwargs)


# O import do backend procura chaves pessoais no disco: aqui essa leitura é negada.
with patch.object(Path, "read_text", _sem_arquivos_pessoais):
    import main

LOCAL = "http://127.0.0.1:3000"
EXTERNAS = ("https://site-externo.example", "http://127.0.0.1:3000.site-externo.example", "null")


class OriginGuard(unittest.TestCase):
    def setUp(self):
        # Sem "with": o TestClient não dispara os eventos de startup.
        self.client = TestClient(main.app)
        chat = patch.object(main, "jarvis_chat", AsyncMock())
        self.chat = chat.start()
        self.addCleanup(chat.stop)

    def test_ws_rejeita_origem_externa(self):
        for origin in EXTERNAS:
            with self.subTest(origin=origin):
                with self.assertRaises(WebSocketDisconnect) as erro:
                    with self.client.websocket_connect("/ws", headers={"origin": origin}):
                        pass
                self.assertEqual(erro.exception.code, 1008)
        self.assertFalse(main._clients)
        self.chat.assert_not_called()

    def test_ws_aceita_interface_e_cliente_local(self):
        for headers in ({"origin": LOCAL}, {}):
            with self.subTest(headers=headers):
                with self.client.websocket_connect("/ws", headers=headers) as ws:
                    self.assertEqual(ws.receive_json(), {"type": "state", "state": "idle"})

    def test_post_de_origem_externa_recebe_403(self):
        with patch.object(main, "broadcast", AsyncMock()) as envio:
            for origin in EXTERNAS:
                with self.subTest(origin=origin):
                    r = self.client.post("/api/broadcast", json={}, headers={"origin": origin})
                    self.assertEqual(r.status_code, 403)
            envio.assert_not_called()
            for headers in ({"origin": LOCAL}, {}):
                r = self.client.post("/api/broadcast", json={}, headers=headers)
                self.assertEqual(r.status_code, 200)

    def test_cors_so_libera_origem_local(self):
        for origin, esperado in ((LOCAL, LOCAL), (EXTERNAS[0], None)):
            r = self.client.get("/health/live", headers={"origin": origin})
            self.assertEqual(r.headers.get("access-control-allow-origin"), esperado)


if __name__ == "__main__":
    unittest.main()
