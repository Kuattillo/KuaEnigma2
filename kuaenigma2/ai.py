"""Asistente de IA local: habla con cualquier servidor compatible con OpenAI (llama.cpp, Ollama…)."""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

from .config import Config
from .store import Store

MAX_QUESTION = 500
MAX_CATALOG = 220
MAX_RESULTS = 6
MAX_ACTIONS = 4
ROTATE_RANGE = (3, 600)

SYSTEM_PROMPT = (
    "Eres el asistente de KuaEnigma2, un visor web de los canales de un deco Enigma2 (Movistar+). "
    "Respondes SIEMPRE con un único objeto JSON, sin texto alrededor:\n"
    '{"say": "respuesta breve en español", "actions": [...], "results": [...]}\n'
    "Acciones posibles (0 a 4):\n"
    '  {"do": "play", "id": "<id exacto del canal>"} — poner un canal.\n'
    '  {"do": "multi", "ids": ["<id>", ...], "rotate": <segundos, opcional>} — multivisión de hasta 4 canales.\n'
    '  {"do": "guide"} — abrir la guía del canal que se está viendo.\n'
    'results: [{"id": "<id>", "why": "por qué encaja"}] con hasta 6 canales que respondan a lo que pide.\n'
    "Usa solo ids de la lista que te doy. Si no hay nada que encaje, deja actions y results vacíos y dilo en say. "
    "No inventes programas ni canales."
)


class ModelError(Exception):
    """El servidor del modelo contestó algo que no se puede usar."""


class Assistant:
    def __init__(self, config: Config, store: Store) -> None:
        self.config = config
        self.store = store

    def _catalog(self) -> tuple[str, dict[str, dict[str, Any]]]:
        channels = self.store.all_channels()[:MAX_CATALOG]
        by_id = {c["id"]: c for c in channels}
        lines = []
        for c in channels:
            now = ""
            epg_id = self.store.epg_id_of(c)
            items = self.store.epg.get(epg_id, []) if epg_id else []
            if items:
                current = next((p for p in items if p[1] > time.time()), None)
                now = current[2] if current else ""
            lines.append(f"- {c['id']} | {c['name']} | {c['category']}" + (f" | ahora: {now}" if now else ""))
        return "\n".join(lines), by_id

    def _post(self, question: str) -> str:
        catalog, _ = self._catalog()
        payload = {
            "model": self.config.llm_model or "local",
            "temperature": self.config.llm_temperature,
            "max_tokens": self.config.llm_max_tokens,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT + "\n\nCanales disponibles:\n" + catalog},
                {"role": "user", "content": question},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.config.llm_api_key:
            headers["Authorization"] = "Bearer " + self.config.llm_api_key
        url = self.config.llm_url.rstrip("/") + "/chat/completions"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(
                urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers),
                timeout=self.config.llm_timeout,
            ) as response:
                data = json.loads(response.read(4_000_000))
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ModelError(f"el modelo devolvió HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ModelError(f"el modelo no responde en {self.config.llm_url}") from exc
        except (ValueError, OSError) as exc:
            raise ModelError(f"respuesta no válida del modelo ({type(exc).__name__})") from exc
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("el modelo no devolvió texto") from exc

    def ask(self, question: Any) -> dict[str, Any]:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("escribe una pregunta o una orden")
        question = question.strip()[:MAX_QUESTION]
        text = self._post(question)
        match = re.search(r"\{.*\}", text, re.S)
        if not match:
            raise ModelError("el modelo no devolvió JSON")
        try:
            reply = json.loads(match.group(0))
        except ValueError as exc:
            raise ModelError("el JSON del modelo no se entiende") from exc
        _, by_id = self._catalog()
        actions = []
        for action in (reply.get("actions") or [])[:MAX_ACTIONS]:
            if not isinstance(action, dict):
                continue
            kind = action.get("do")
            if kind == "play" and action.get("id") in by_id:
                actions.append({"do": "play", "id": action["id"]})
            elif kind == "multi":
                ids = [i for i in (action.get("ids") or []) if i in by_id][:4]
                if ids:
                    rotate = action.get("rotate")
                    item = {"do": "multi", "ids": ids}
                    if isinstance(rotate, int) and ROTATE_RANGE[0] <= rotate <= ROTATE_RANGE[1]:
                        item["rotate"] = rotate
                    actions.append(item)
            elif kind == "guide":
                actions.append({"do": "guide"})
        results = []
        for item in (reply.get("results") or [])[:MAX_RESULTS]:
            if isinstance(item, dict) and item.get("id") in by_id:
                results.append({"id": item["id"], "why": str(item.get("why") or "")[:200]})
        return {"say": str(reply.get("say") or "")[:1000], "actions": actions, "results": results}

    def list_models(self, url: str | None = None, key: str | None = None) -> list[str]:
        base = (url or self.config.llm_url).rstrip("/")
        headers = {}
        token = key if key is not None else self.config.llm_api_key
        if token:
            headers["Authorization"] = "Bearer " + token
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(urllib.request.Request(base + "/models", headers=headers), timeout=15) as response:
                data = json.loads(response.read(2_000_000))
        except urllib.error.HTTPError as exc:
            exc.close()
            raise ModelError(f"el servidor contestó HTTP {exc.code}") from exc
        except urllib.error.URLError as exc:
            raise ModelError(f"no responde en {base}") from exc
        except (ValueError, OSError) as exc:
            raise ModelError("respuesta no válida del servidor") from exc
        return [str(m.get("id")) for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
