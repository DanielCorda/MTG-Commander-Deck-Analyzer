#!/usr/bin/env python3
# Analizador local de mazos de Moxfield por etiquetas Oracle de Scryfall.
# Requiere: py -m pip install -r requirements.txt

from __future__ import annotations

import gzip
import json
import re
import sys
import subprocess
import urllib.request
import html
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, quote_plus

BASE_DIR = Path(__file__).resolve().parent
CACHE_FILE = BASE_DIR / "scryfall_oracle_tags_cache.json"
REPORT_DIR = BASE_DIR / "Informes"
CACHE_MAX_AGE_DAYS = 7

MOXFIELD_API = "https://api2.moxfield.com/v3/decks/all/{}"
SCRYFALL_BULK_API = "https://api.scryfall.com/bulk-data"

CATEGORIES = {
    "Rampeo": {
        "include": {"ramp", "land ramp", "multi land ramp", "mana dork", "mana egg",
                    "mana rock", "mana producer", "adds multiple mana", "cost reducer",
                    "cost ignorer", "combat ramp", "mana filter", "repeatable land tokens"},
        "exclude": set(),
    },
    "Ventaja de cartas": {
        "include": {"card advantage", "draw", "draw engine", "burst draw", "pure draw",
                    "repeatable draw", "repeatable pure draw", "repeatable loot", "impulsive draw",
                    "repeatable card advantage", "repeatable impulsive draw",
                    "long term impulsive draw", "loot to exile",
                    "draw to seven", "extra draw step"},
        "exclude": {"recursion"},
    },
    "Interacción directa": {
        "include": {"removal", "spot removal", "counterspell", "tapper", "discard",
                    "prevent cast", "bounce", "hate-graveyard", "single-minded graveyard hate",
                    "theft spell", "theft nonland", "humble", "repeatable removal"},
        "exclude": set(),
    },
    "Boardwipes": {
        "include": {"sweeper", "sweeper-one-sided", "sweeper-graveyard", "expansion sweeper"},
        "exclude": set(),
    },
    "Interacción indirecta": {
        "include": {"combat manipulation", "combat trick", "combat arbiter",
                    "damage redirection", "fog", "fog-selective", "pseudo-fog",
                    "tax", "tax attack", "tax block", "retaliate to damage", "force draw"},
        "exclude": set(),
    },
    "Protección": {
        "include": {"protection", "gives protection", "gains protection",
                    "gives player protection", "protects-all", "protects-artifact",
                    "protects-creature", "protects-enchantment", "protects-land",
                    "protects-nonland", "protects-permanent", "protects-planeswalker",
                    "protects-self", "protects-token", "damage prevention",
                    "damage prevention-creature", "damage prevention-permanent",
                    "damage prevention-planeswalker", "damage prevention-player",
                    "damage prevention-self", "damage prevention-you",
                    "counter preservation", "counter preservation-self", "pseudo-fog"},
        "exclude": set(),
    },
    "Tierras": {"include": set(), "exclude": set()},
}

PARENT_FAMILIES = {
    "removal": "Removal",
    "counterspell": "Counterspells",
    "tapper": "Tap / girar",
    "theft": "Robo de permanentes",
    "sweeper": "Boardwipes",
    "protects": "Protección de permanentes",
    "damage prevention": "Prevención de daño",
    "counter preservation": "Preservación de contadores",
    "mana": "Producción de maná",
    "draw": "Robo de cartas",
    "recursion": "Recursión",
    "combat": "Manipulación del combate",
    "tax": "Impuestos",
    "fog": "Efectos Fog",
}


def http_get(url: str, *, timeout: int = 60, headers: dict | None = None) -> bytes:
    headers = headers or {}
    try:
        from curl_cffi import requests as curl_requests
        response = curl_requests.get(url, headers=headers, impersonate="chrome", timeout=timeout)
        response.raise_for_status()
        return response.content
    except ImportError:
        request = urllib.request.Request(url, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json", **headers,
        })
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()


def normalize_name(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip()).casefold()


def extract_moxfield_deck_id(deck_url: str) -> str | None:
    """Extrae el identificador de una URL /decks/{id}/... de Moxfield."""
    parsed = urlparse(deck_url.strip())
    if parsed.netloc.lower() not in {"moxfield.com", "www.moxfield.com"}:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() == "decks":
        return parts[1]
    return None


def fetch_moxfield_deck(deck_url: str) -> dict:
    deck_id = extract_moxfield_deck_id(deck_url)
    if not deck_id:
        raise ValueError("No encuentro el identificador del mazo en esa URL de Moxfield.")
    raw = http_get(MOXFIELD_API.format(deck_id), headers={
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Referer": deck_url,
    })
    data = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(data, dict):
        raise RuntimeError("Moxfield ha devuelto una respuesta inesperada.")
    return data


def _parse_bulk_payload(raw: bytes) -> list[dict]:
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    content = raw.decode("utf-8-sig").strip()
    if content.startswith("["):
        result = json.loads(content)
        if isinstance(result, list):
            return result
    rows = [json.loads(line) for line in content.splitlines() if line.strip()]
    if rows and all(isinstance(row, dict) for row in rows):
        return rows
    raise RuntimeError("No he podido interpretar el archivo Bulk Data de Scryfall.")


def fetch_bulk_file(entries: list[dict], bulk_type: str) -> list[dict]:
    item = next((x for x in entries if x.get("type") == bulk_type), None)
    if not item:
        raise RuntimeError(f"Scryfall no ha publicado el conjunto {bulk_type}.")
    url = item.get("jsonl_download_uri") or item.get("download_uri")
    if not url:
        raise RuntimeError(f"Scryfall no ha proporcionado la URL de {bulk_type}.")
    return _parse_bulk_payload(http_get(url, timeout=240, headers={
        "User-Agent": "MoxfieldDeckTagAnalyzer/3.0 (local script)"
    }))


def fetch_scryfall_data() -> tuple[dict, set]:
    if CACHE_FILE.exists():
        age = datetime.now(timezone.utc).timestamp() - CACHE_FILE.stat().st_mtime
        if age < CACHE_MAX_AGE_DAYS * 86400:
            try:
                cached = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
                if cached.get("cache_version") == 8:
                    index = {
                        normalize_name(name): {
                            "oracle_id": oid,
                            "tags": set(tags),
                            "type_line": type_line,
                            "mana_cost": mana_cost,
                            "oracle_text": oracle_text,
                            "image_url": image_url,
                            "tag_details": tag_details,
                            "inherits": set(inherits),
                        }
                        for name, oid, tags, image_url, type_line, mana_cost, oracle_text, tag_details, inherits in cached["cards"]
                    }
                    all_tags = set(cached["all_tags"])
                    print("Usando caché local de cartas, imágenes y etiquetas Oracle de Scryfall.")
                    return index, all_tags
            except (OSError, ValueError, KeyError, TypeError):
                pass

    print("Consultando Scryfall para localizar los archivos oracle_cards y oracle_tags...")
    metadata = json.loads(http_get(SCRYFALL_BULK_API, headers={
        "Accept": "application/json", "User-Agent": "MoxfieldDeckTagAnalyzer/3.0"
    }).decode("utf-8-sig"))
    entries = metadata.get("data", [])
    print("Descargando catálogo de nombres e IDs Oracle...")
    oracle_cards = fetch_bulk_file(entries, "oracle_cards")

    name_to_id = {}
    images_by_name = {}
    metadata_by_name = {}

    for card in oracle_cards:
        if not card.get("name") or not card.get("oracle_id"):
            continue

        name_key = normalize_name(card["name"])
        name_to_id[name_key] = card["oracle_id"]

        # Imagen normal o primera cara disponible en cartas de doble cara.
        image_data = card.get("image_uris") or {}
        if not image_data and card.get("card_faces"):
            for face in card["card_faces"]:
                if face.get("image_uris"):
                    image_data = face["image_uris"]
                    break

        images_by_name[name_key] = (
            image_data.get("normal")
            or image_data.get("large")
            or image_data.get("small")
        )
        metadata_by_name[name_key] = {
            "type_line": card.get("type_line", ""),
            "mana_cost": card.get("mana_cost", ""),
            "oracle_text": card.get("oracle_text", ""),
        }

    print("Descargando etiquetas Oracle reales de Scryfall Tagger...")
    oracle_tags = fetch_bulk_file(entries, "oracle_tags")
    tags_by_oracle, all_tags = defaultdict(set), set()
    tag_details_by_label = {}
    parent_labels_by_label = {}
    labels_by_id = {}

    for tag in oracle_tags:
        label = tag.get("label") or tag.get("name") or tag.get("slug")
        if not label:
            continue
        label = str(label).strip().casefold()
        all_tags.add(label)
        tag_id = tag.get("id")
        if tag_id:
            labels_by_id[tag_id] = label
        tag_details_by_label[label] = {
            "slug": str(tag.get("slug") or label.replace(" ", "-")),
            "uri": tag.get("uri") or "",
        }
        parent_labels_by_label[label] = list(tag.get("parent_ids") or [])
        for tagging in tag.get("taggings", []):
            if tagging.get("oracle_id"):
                tags_by_oracle[tagging["oracle_id"]].add(label)

    # Convierte parent_ids en etiquetas heredadas (Inherits), incluyendo ancestros.
    inherits_by_label = {}
    for label in all_tags:
        inherited, pending, visited = set(), list(parent_labels_by_label.get(label, [])), set()
        while pending:
            parent_id = pending.pop()
            if parent_id in visited:
                continue
            visited.add(parent_id)
            parent_label = labels_by_id.get(parent_id)
            if parent_label and parent_label != label:
                inherited.add(parent_label)
                pending.extend(parent_labels_by_label.get(parent_label, []))
        inherits_by_label[label] = inherited

    index, cache_cards = {}, []
    for name, oid in name_to_id.items():
        tags = sorted(tags_by_oracle.get(oid, set()))
        inherited = set().union(*(inherits_by_label.get(tag, set()) for tag in tags)) if tags else set()
        card_tag_details = {tag: tag_details_by_label.get(tag, {}) for tag in set(tags) | inherited}
        image_url = images_by_name.get(name)
        card_metadata = metadata_by_name.get(name, {})
        type_line = card_metadata.get("type_line", "")
        mana_cost = card_metadata.get("mana_cost", "")
        oracle_text = card_metadata.get("oracle_text", "")
        index[name] = {
            "oracle_id": oid,
            "tags": set(tags),
            "inherits": inherited,
            "tag_details": card_tag_details,
            "type_line": type_line,
            "mana_cost": mana_cost,
            "oracle_text": oracle_text,
            "image_url": image_url,
        }
        cache_cards.append([name, oid, tags, image_url, type_line, mana_cost, oracle_text, card_tag_details, sorted(inherited)])

    cache_data = {
        "cache_version": 8,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "cards": cache_cards,
        "all_tags": sorted(all_tags),
    }
    CACHE_FILE.write_text(
        json.dumps(cache_data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"Caché actualizada: {CACHE_FILE.name}")
    print(f"Cartas indexadas: {len(index)} | etiquetas Oracle: {len(all_tags)}")
    return index, all_tags


def _read_board_cards(board_data) -> list[dict]:
    """Normaliza las cartas de un board de Moxfield."""
    if not isinstance(board_data, dict):
        return []
    cards = board_data.get("cards") if isinstance(board_data.get("cards"), dict) else board_data
    if not isinstance(cards, dict):
        return []

    found = {}
    for card in cards.values():
        if not isinstance(card, dict):
            continue
        data = card.get("card") if isinstance(card.get("card"), dict) else card
        name = data.get("name") or card.get("name") or card.get("cardName")
        if not isinstance(name, str) or not name.strip():
            continue
        try:
            quantity = int(card.get("quantity", 1))
        except (TypeError, ValueError):
            quantity = 1
        if quantity < 1:
            continue

        key = normalize_name(name)
        oracle_text = (
            data.get("oracle_text") or data.get("oracleText") or data.get("text")
            or card.get("oracle_text") or card.get("oracleText") or ""
        )
        if key in found:
            found[key]["quantity"] += quantity
            if oracle_text and not found[key].get("oracle_text"):
                found[key]["oracle_text"] = oracle_text
        else:
            found[key] = {
                "name": name.strip(),
                "quantity": quantity,
                "oracle_text": oracle_text,
            }
    return list(found.values())


def _get_board(deck: dict, board_name: str):
    boards = deck.get("boards")
    if isinstance(boards, dict) and board_name in boards:
        return boards[board_name]
    return deck.get(board_name)


def collect_deck_cards(deck: dict) -> list[dict]:
    found = {}
    for board_name in ("commanders", "mainboard"):
        for card in _read_board_cards(_get_board(deck, board_name)):
            key = normalize_name(card["name"])
            if key in found:
                found[key]["quantity"] += card["quantity"]
                if card.get("oracle_text") and not found[key].get("oracle_text"):
                    found[key]["oracle_text"] = card["oracle_text"]
            else:
                found[key] = card.copy()

    if not found:
        raise RuntimeError("He recibido el mazo, pero no he encontrado cartas en commanders/mainboard.")
    return list(found.values())


def collect_commander_cards(deck: dict) -> list[dict]:
    """Devuelve los comandantes sin mezclarlos con las cartas del mazo principal."""
    return _read_board_cards(_get_board(deck, "commanders"))


def normalize_tag(tag: str) -> str:
    """Normaliza separadores para comparar slugs y nombres legibles de Scryfall."""
    return re.sub(r"\s+", " ", tag.casefold().replace("-", " ").replace("_", " ")).strip()


def matching_tags(card_tags: set, config: dict) -> set:
    matched = set()
    bases = [normalize_tag(base) for base in config["include"]]
    for tag in card_tags:
        normalized = normalize_tag(tag)
        if any(normalized == base or normalized.startswith(base + " ") for base in bases):
            matched.add(tag)
    return matched


def tag_family(tag: str) -> str:
    for prefix, label in PARENT_FAMILIES.items():
        if tag == prefix or tag.startswith(prefix + "-") or tag.startswith(prefix + " "):
            return label
    if "-" in tag:
        return tag.split("-", 1)[0].replace("_", " ").title()
    return tag.title()


# Patrones heurísticos sobre Oracle Text. Se evitan reglas demasiado genéricas
# (por ejemplo, cualquier "if" o "control") para reducir falsos positivos.
CONDITION_RULES = [
    # Costes y recursos
    (r"\bsacrifice(?:s|d|ing)?\b", "Sacrificar permanentes"),
    (r"\bpay\b.{0,45}\blife\b", "Pagar vidas"),
    (r"\bpay \{[^}]+\}", "Pagar maná"),
    (r"\bdiscard(?:s|ed|ing)?\b", "Descartar cartas"),
    (r"\bexile\b.{0,100}\bfrom your graveyard\b", "Exiliar cartas del cementerio"),

    # Girar y desgirar
    (r"\b(?:tap|taps|tapped|tapping)\b", "Girar permanentes"),
    (r"\b(?:untap|untaps|untapped|untapping)\b", "Desgirar permanentes"),

    # Combate
    (r"\battacks?\b|\battacking\b", "Atacar"),
    (r"\bblocks?\b|\bblocking\b", "Bloquear"),
    (r"\bcombat damage\b", "Daño de combate"),
    (r"\bdeals? damage\b|\bdealt damage\b", "Hacer daño"),

    # Cartas, biblioteca y lanzamiento
    (r"\breveal(?:s|ed|ing)?\b", "Revelar cartas"),
    (r"\blook at the top\b", "Consultar la parte superior de la biblioteca"),
    (r"\bfrom your hand\b", "Usar o colocar cartas desde la mano"),
    (r"\bcast(?:s|ing)?\b", "Lanzar hechizos"),

    # Contadores
    (r"\bput\b.{0,60}\bcounters?\b", "Poner contadores"),
    (r"\bremove\b.{0,60}\bcounters?\b", "Retirar contadores"),
    (r"\bmove\b.{0,60}\bcounters?\b", "Mover contadores"),
    (r"\bproliferate\b", "Proliferar"),

    # Elecciones y objetivos
    (r"\bchoose one(?: or more)?\b|\bchoose two\b|\bchoose three\b",
     "Elegir entre opciones"),
    (r"\btarget\b", "Requiere elegir objetivo"),

    # Condiciones expresas y restricciones
    (r"\bunless\b", "Condición «unless»"),
    (r"\bif you do\b", "Depende de realizar una acción previa"),
    (r"\bif you didn't\b|\bif you do not\b", "Depende de no realizar una acción"),
    (r"\bif you control\b", "Requiere controlar algo"),
    (r"\bif an opponent controls\b", "Depende de permanentes del rival"),
    (r"\bas long as\b", "Condición que debe mantenerse"),
    (r"\bonce each turn\b|\bonce per turn\b", "Limitado a una vez por turno"),
    (r"\bonly during\b|\bonly any time\b", "Restricción temporal"),

    # Disparadores y momentos del turno
    (r"\bwhenever\b", "Disparador «whenever»"),
    (r"\bwhen\b", "Disparador «when»"),
    (r"\bat the beginning of\b", "Al comienzo de una fase o paso"),
    (r"\bat the end of\b|\bend step\b", "Durante o al final del paso final"),
    (r"\bduring your turn\b", "Durante tu turno"),
    (r"\bduring each opponent's turn\b", "Durante turnos rivales"),

    # Estados de mesa específicos
    (r"\byou have no cards in hand\b|\byour hand is empty\b",
     "Requiere tener la mano vacía"),
]


def detect_conditions(oracle_text: str) -> list[str]:
    """
    Detecta acciones, costes, requisitos, disparadores y restricciones
    a partir del Oracle Text. Son indicadores heurísticos, no un parser
    completo de reglas: pueden necesitar revisión carta por carta.
    """
    if not oracle_text:
        return []

    text = re.sub(r"\s+", " ", oracle_text.casefold())
    found = []

    for pattern, label in CONDITION_RULES:
        if re.search(pattern, text) and label not in found:
            found.append(label)

    return found


def quantity_suffix(card: dict) -> str:
    return f" x{card['quantity']}" if card["quantity"] > 1 else ""


def render_report(deck: dict, deck_cards: list[dict], scryfall_index: dict, all_tags: set, deck_url: str = "") -> str:
    lines = []

    def add(value=""):
        lines.append(str(value))

    categorized = {name: {} for name in CATEGORIES}
    unmatched, unclassified = [], []
    configured = set().union(*(c["include"] | c["exclude"] for c in CATEGORIES.values()))
    missing = sorted(tag for tag in configured if tag not in all_tags and not any(
        actual.startswith(tag + "-") or actual.startswith(tag + " ") for actual in all_tags
    ))

    card_analysis = {}
    for card in deck_cards:
        info = scryfall_index.get(normalize_name(card["name"]))
        if info is None:
            unmatched.append(card)
            card_analysis[normalize_name(card["name"])] = {
                "roles": [], "tags": [], "info": {},
            }
            continue

        card_tags = info["tags"]
        roles, matched_tags = [], set()
        for category, config in CATEGORIES.items():
            matched = matching_tags(card_tags, config)
            excluded = any(
                tag == ex or tag.startswith(ex + "-") or tag.startswith(ex + " ")
                for ex in config["exclude"] for tag in card_tags
            )
            if matched and not excluded:
                roles.append(category)
                matched_tags.update(matched)
                categorized[category][normalize_name(card["name"])] = card

        if "land" in info.get("type_line", "").casefold():
            roles.append("Tierras")
            categorized["Tierras"][normalize_name(card["name"])] = card

        card_analysis[normalize_name(card["name"])] = {
            "roles": roles, "tags": sorted(matched_tags), "info": info,
        }
        if not roles:
            unclassified.append(card)

    commanders = collect_commander_cards(deck)
    total_cards = sum(c["quantity"] for c in deck_cards)
    land_cards = [
        c for c in deck_cards
        if "land" in (scryfall_index.get(normalize_name(c["name"]), {}).get("type_line", "").casefold())
    ]
    land_copies = sum(c["quantity"] for c in land_cards)

    add("MTG COMMANDER DECK ANALYZER — INFORME PARA ANÁLISIS ASISTIDO")
    add("=" * 78)
    add(f"MAZO: {deck.get('name') or '(sin nombre)'}")
    add(f"COMANDANTE(S): {', '.join(c['name'] for c in commanders) or '(no identificado)'}")
    add(f"FUENTE: {deck_url or deck.get('publicUrl') or deck.get('url') or 'Moxfield'}")
    add(f"Cartas listadas: {total_cards} | cartas distintas: {len(deck_cards)}")
    add(f"Tierras: {land_copies} copias en {len(land_cards)} cartas distintas")
    add("=" * 78)
    add("CONTEXTO Y ALCANCE")
    add("-" * 78)
    add("Formato asumido: Commander/EDH, singleton, mazo de 100 cartas incluyendo comandante(s).")
    add("El análisis funcional usa etiquetas Oracle de Scryfall Tagger; una carta puede pertenecer a varias categorías.")
    add("Las etiquetas indican capacidades reconocidas por el etiquetador, no garantizan que la carta cumpla ese papel en cada situación.")
    add("No se evalúan aquí curva de maná, sinergia estratégica, velocidad, base de maná, presupuesto ni potencia de mesa.")
    add("Usa el listado completo y los datos Oracle como contexto antes de recomendar cambios.")
    add("")

    add("RESUMEN DE CATEGORÍAS")
    add("-" * 78)
    for category, cards_by_name in categorized.items():
        cards = list(cards_by_name.values())
        copies = sum(c["quantity"] for c in cards)
        add(f"{category}: {len(cards)} cartas distintas / {copies} copias")
        add("  Tags incluidos: " + ", ".join(sorted(CATEGORIES[category]["include"])))
    add("")

    multi = []
    for card in deck_cards:
        analysis = card_analysis.get(normalize_name(card["name"]), {})
        roles = analysis.get("roles", [])
        if len(roles) > 1:
            multi.append((card, roles, analysis.get("tags", [])))
    add("CARTAS MULTIFUNCIÓN")
    add("-" * 78)
    add(f"{len(multi)} cartas aparecen en más de una categoría.")
    for card, roles, tags in sorted(multi, key=lambda x: (-len(x[1]), x[0]["name"].casefold())):
        add(f"• {card['name']}{quantity_suffix(card)} — {len(roles)} funciones")
        add(f"  Categorías: {', '.join(roles)}")
        add(f"  Tags coincidentes: {', '.join(tags) or 'ninguno'}")
    add("")

    add("LISTA COMPLETA DEL MAZO")
    add("-" * 78)
    add("Formato: cantidad | carta | tipo | coste | categorías | tags coincidentes")
    for card in sorted(deck_cards, key=lambda c: c["name"].casefold()):
        key = normalize_name(card["name"])
        analysis = card_analysis.get(key, {})
        info = analysis.get("info", {})
        roles = analysis.get("roles", [])
        tags = analysis.get("tags", [])
        type_line = info.get("type_line") or "Tipo no disponible"
        mana_cost = info.get("mana_cost") or "Coste no disponible"
        add(
            f"{card['quantity']} | {card['name']} | {type_line} | {mana_cost} | "
            f"{', '.join(roles) or 'Sin clasificar'} | {', '.join(tags) or '—'}"
        )
        oracle_text = card.get("oracle_text") or info.get("oracle_text") or ""
        if oracle_text:
            add("  Oracle: " + oracle_text.replace("\n", " / "))
    add("")

    add("CONDICIONES Y REQUISITOS DETECTADOS")
    add("-" * 78)

    condition_cards = []
    for card in deck_cards:
        info = scryfall_index.get(normalize_name(card["name"]), {})
        oracle_text = card.get("oracle_text") or info.get("oracle_text", "")
        conditions = detect_conditions(oracle_text)
        if conditions:
            condition_cards.append((card, conditions))

    add(f"{len(condition_cards)} cartas presentan acciones, requisitos o restricciones detectables.")
    for card, conditions in sorted(
        condition_cards,
        key=lambda item: item[0]["name"].casefold()
    ):
        add(f"• {card['name']}{quantity_suffix(card)}")
        add("  " + ", ".join(conditions))
    add("Nota: detección heurística por texto Oracle; no interpreta completamente las reglas.")
    add("")

    add("TIERRAS")
    add("-" * 78)
    add(f"{land_copies} copias de tierra en {len(land_cards)} nombres distintos.")
    for card in sorted(land_cards, key=lambda c: c["name"].casefold()):
        add(f"• {card['name']}{quantity_suffix(card)}")
    add("")

    add("SIN CLASIFICAR")
    add("-" * 78)
    add(f"{len(unclassified)} cartas distintas encontradas en Scryfall sin tags coincidentes.")
    for card in sorted(unclassified, key=lambda c: c["name"].casefold()):
        info = scryfall_index.get(normalize_name(card["name"]), {})
        add(f"• {card['name']}{quantity_suffix(card)} — {info.get('type_line', 'Tipo no disponible')}")
    add("")

    add("NO ENCONTRADAS EN EL ÍNDICE DE SCRYFALL")
    add("-" * 78)
    add(f"{len(unmatched)} cartas.")
    for card in sorted(unmatched, key=lambda c: c["name"].casefold()):
        add(f"• {card['name']}{quantity_suffix(card)}")
    add("")

    if missing:
        add("AVISO: TAGS CONFIGURADOS NO LOCALIZADOS EN EL CATÁLOGO")
        add("-" * 78)
        add(", ".join(missing))
        add("")

    add("NOTAS PARA LA IA")
    add("-" * 78)
    add("Al proponer cambios, conserva la identidad y el plan de juego del comandante salvo que se solicite lo contrario.")
    add("No asumas que una categoría debe alcanzar una cifra universal: valora el plan, curva, redundancia y metajuego.")
    add("Comprueba las reglas y el texto Oracle vigente de cualquier carta propuesta antes de recomendarla.")
    add("Las cartas multifunción pueden cubrir varias necesidades con un solo hueco; tenlo en cuenta al sugerir cortes.")
    return "\n".join(lines)


def render_html_report(deck: dict, deck_cards: list[dict],
                       scryfall_index: dict, all_tags: set,
                       deck_url: str) -> str:
    categorized = {name: {} for name in CATEGORIES}
    categorized["Interacción"] = {}
    all_cards = []

    for card in deck_cards:
        info = scryfall_index.get(normalize_name(card["name"]))
        card_tags = info["tags"] if info else set()
        roles, matched_tags = [], set()

        if info:
            # Las categorías de interacción se agrupan bajo una única categoría principal.
            interaction_names = ("Interacción directa", "Boardwipes", "Interacción indirecta", "Protección")
            for category, config in CATEGORIES.items():
                matched = matching_tags(card_tags, config)
                excluded = any(
                    tag == ex or tag.startswith(ex + "-") or tag.startswith(ex + " ")
                    for ex in config["exclude"] for tag in card_tags
                )
                if matched and not excluded:
                    matched_tags.update(matched)
                    if category in interaction_names:
                        if "Interacción" not in roles:
                            roles.append("Interacción")
                        categorized["Interacción"][normalize_name(card["name"])] = card
                        categorized[category][normalize_name(card["name"])] = card
                    else:
                        roles.append(category)
                        categorized[category][normalize_name(card["name"])] = card

        if info and "land" in info.get("type_line", "").casefold():
            if "Tierras" not in roles:
                roles.append("Tierras")
            categorized["Tierras"][normalize_name(card["name"])] = card

        all_cards.append({
            **card,
            "roles": roles,
            "tags": sorted(card_tags),
            "matched_tags": sorted(matched_tags),
            "inherits": sorted((info or {}).get("inherits", set())),
            "tag_details": (info or {}).get("tag_details", {}),
            "oracle_id": (info or {}).get("oracle_id", ""),
            "conditions": detect_conditions(
                card.get("oracle_text") or (info or {}).get("oracle_text", "")
            ),
            "image_url": (info or {}).get("image_url"),
            "type_line": (info or {}).get("type_line", ""),
            "found": info is not None,
        })

    total_cards = sum(c["quantity"] for c in deck_cards)
    land_cards = [c for c in all_cards if "land" in c["type_line"].casefold()]
    land_count = sum(c["quantity"] for c in land_cards)
    multifunc_cards = [c for c in all_cards if len(c["roles"]) > 1]
    multifunc_count = len(multifunc_cards)
    classified_count = sum(1 for c in all_cards if c["roles"])
    unclassified_count = sum(1 for c in all_cards if c["found"] and not c["roles"])

    def esc(value):
        return html.escape(str(value), quote=True)

    deck_id = extract_moxfield_deck_id(deck_url)
    safe_deck_url = deck_url.strip()
    recommander_url = (
        f"https://recommander.cards/recommend/moxfield/{deck_id}" if deck_id else None
    )

    commanders = collect_commander_cards(deck)
    commander_items = []
    commander_art_html = ""
    for commander in commanders:
        info = scryfall_index.get(normalize_name(commander["name"]), {})
        commander_image = info.get("image_url")
        commander_slug = re.sub(
            r"[^a-z0-9]+", "-", commander["name"].casefold()
        ).strip("-")
        edhrec_url = f"https://edhrec.com/commanders/{commander_slug}"
        image_html = (
            f'<img class="commander-image" src="{esc(commander_image)}" alt="{esc(commander["name"])}">'
            if commander_image else
            '<div class="commander-image-placeholder">Imagen no disponible</div>'
        )
        scryfall_commander_url = f'https://scryfall.com/search?q={quote_plus("!\"" + commander["name"] + "!\"")}'
        commander_art_html += (
            f'<article class="commander-item"><h3>{esc(commander["name"])}</h3>'
            f'<button type="button" class="commander-art-link commander-open" '
            f'data-oracle-id="{esc(info.get("oracle_id") or "")}" data-name="{esc(commander["name"])}" '
            f'aria-label="Ver Oracle text y reglas de {esc(commander["name"])}">{image_html}</button>'
            '</article>'
        )

    external_links = []
    if safe_deck_url:
        external_links.append(
            f'<a class="external-link" href="{esc(safe_deck_url)}" target="_blank" rel="noopener noreferrer">Abrir mazo en Moxfield ↗</a>'
        )
    if commanders:
        first_name = commanders[0]["name"]
        first_slug = re.sub(r"[^a-z0-9]+", "-", first_name.casefold()).strip("-")
        external_links.append(
            f'<a class="external-link" href="https://edhrec.com/commanders/{first_slug}" target="_blank" rel="noopener noreferrer">Ver comandante en EDHREC ↗</a>'
        )
    if recommander_url:
        external_links.append(
            f'<a class="external-link" href="{esc(recommander_url)}" target="_blank" rel="noopener noreferrer">Recomendaciones en Recommander ↗</a>'
        )

    # Top 10 etiquetas directas más presentes en cartas distintas del mazo.
    tag_card_counts = defaultdict(int)
    tag_urls = {}
    for card in all_cards:
        details = card.get("tag_details", {})
        for tag in set(card.get("tags", [])):
            tag_card_counts[tag] += 1
            tag_info = details.get(tag, {})
            slug = tag_info.get("slug") or tag.replace(" ", "-")
            tag_urls[tag] = tag_info.get("uri") or f"https://tagger.scryfall.com/tags/oracle/{quote_plus(slug)}"
    popular_tags = sorted(tag_card_counts.items(), key=lambda item: (-item[1], item[0]))[:10]
    popular_tags_html = "".join(
        f'<button type="button" class="popular-tag" data-tag="{esc(tag)}" title="Filtrar cartas con esta etiqueta">'
        f'<span>{esc(tag)}</span><strong>{count}</strong></button>'
        for tag, count in popular_tags
    ) or '<span class="muted">No hay etiquetas disponibles.</span>'

    commander_section = ""
    if commanders:
        commander_section = f"""
        <section class="commander-panel">
            <nav class="commander-links" aria-label="Enlaces externos">
                <div class="eyebrow">ENLACES</div>
                {''.join(external_links)}
            </nav>
            <div class="popular-tags-panel"><div class="eyebrow">TAGS MÁS UTILIZADOS</div>{popular_tags_html}</div>
            <div class="commander-art"><div class="eyebrow">COMANDANTE{"S" if len(commanders) > 1 else ""}</div>{commander_art_html}</div>
        </section>
        """

    interaction_categories = ("Interacción directa", "Boardwipes", "Interacción indirecta", "Protección")
    top_category_order = ("Ventaja de cartas", "Interacción", "Rampeo", "Tierras")
    category_descriptions = {
        "Ventaja de cartas": "Efectos que proporcionan cartas o acceso real a cartas.",
        "Interacción": "Respuestas, limpiezas, manipulación del combate y protección.",
        "Interacción directa": "Respuestas dirigidas: removal, counters, bounce, descarte, robo y odio a cementerios.",
        "Boardwipes": "Efectos que limpian múltiples permanentes o una parte amplia de la mesa.",
        "Interacción indirecta": "Efectos que alteran el combate o condicionan acciones rivales.",
        "Protección": "Efectos que protegen jugadores o permanentes, previenen daño o preservan contadores.",
        "Rampeo": "Aceleración o mejora de la producción de maná: tierras adicionales, criaturas/artefactos que producen maná y reducción de costes.",
        "Tierras": "Todas las cartas cuyo tipo Oracle incluye Land, independientemente de sus otras funciones.",
    }
    tag_counts = defaultdict(int)
    for item in all_cards:
        for item_tag in set(item.get("tags", [])):
            tag_counts[item_tag] += 1

    def tags_for_config(config):
        found = set()
        includes = [normalize_tag(base) for base in config["include"]]
        excludes = [normalize_tag(base) for base in config["exclude"]]
        for tag in all_tags:
            normalized = normalize_tag(tag)
            if any(normalized == base or normalized.startswith(base + " ") for base in includes):
                if not any(normalized == ex or normalized.startswith(ex + " ") for ex in excludes):
                    found.add(tag)
        return sorted(found)

    # Lista explícita de etiquetas que representan motores o efectos repetibles.
    # Normalizamos guiones/espacios porque Scryfall puede presentar ambas formas.
    ENGINE_TAGS = {
        "draw engine",
        "repeatable card advantage",
        "repeatable loot",
        "repeatable draw",
        "repeatable pure draw",
        "repeatable impulsive draw",
        "repeatable removal",
        "repeatable land tokens",
    }

    # repeatable crime solo se resalta si la carta ya tiene un rol de
    # interacción por alguna otra etiqueta. El tag por sí solo no clasifica
    # una carta como interacción.
    repeatable_crime_is_engine = any(
        "repeatable crime" in {normalize_tag(t) for t in card.get("tags", [])}
        and "Interacción" in card.get("roles", [])
        for card in all_cards
    )
    if repeatable_crime_is_engine:
        ENGINE_TAGS.add("repeatable crime")

    def tag_chip(tag):
        count = tag_counts.get(tag, 0)
        normalized_tag = normalize_tag(tag)
        is_engine = normalized_tag in ENGINE_TAGS
        cls = "category-tag engine-tag" if is_engine else "category-tag"
        return (f'<button type="button" class="{cls}" data-tag="{esc(tag)}" '
                f'title="Mostrar cartas con la etiqueta {esc(tag)}"><span>{esc(tag)}</span> '
                f'<b>{count}</b></button>')

    def category_tags_html(config, category_name=None):
        selected = tags_for_config(config)
        if config is CATEGORIES.get("Interacción directa") and repeatable_crime_is_engine:
            crime_tag = next((tag for tag in all_tags if normalize_tag(tag) == "repeatable crime"), None)
            if crime_tag and crime_tag not in selected:
                selected.append(crime_tag)
                selected.sort()
        used_tags = [tag for tag in selected if tag_counts.get(tag, 0) > 0]
        unused_tags = [tag for tag in selected if tag_counts.get(tag, 0) == 0]

        def tag_section(label, tags):
            if not tags:
                return ""
            chips = "".join(tag_chip(tag) for tag in tags)
            return (f'<section class="tag-section"><h4>{label} ({len(tags)})</h4>'
                    f'<div class="category-tags">{chips}</div></section>')

        return (tag_section("Tags en uso", used_tags)
                + tag_section("Tags no utilizados", unused_tags)) or '<span class="muted">Sin etiquetas configuradas</span>'

    def repeatable_legend():
        return '<p class="engine-legend"><span class="engine-swatch"></span> Motor / efecto repetible</p>'

    def category_group(name, config):
        cards_in_group = categorized.get(name, {})
        description = category_descriptions.get(name, "")
        content = (f'<p class="category-description">{esc(description)}</p>'
                   f'{category_tags_html(config)}{repeatable_legend()}')
        return (f'<details class="category-group parent-category">'
                f'<summary class="category-heading category-stat" data-category="{esc(name)}" '
                f'title="Filtrar todas las etiquetas de {esc(name)}"><strong>{esc(name)} ({len(cards_in_group)} cartas únicas)</strong></summary></details>'
                f'<div class="category-content" data-category-content="{esc(name)}">{content}</div>')

    category_stats_html = []
    category_stats_html.append(category_group("Ventaja de cartas", CATEGORIES["Ventaja de cartas"]))

    # Interacción es una categoría principal; cada subcategoría también puede desplegarse.
    interaction_children = []
    for subcategory in interaction_categories:
        sub_config = CATEGORIES[subcategory]
        subcategory_card_count = len(categorized.get(subcategory, {}))
        interaction_children.append(
            f'<details class="subcategory">'
            f'<summary><strong>{esc(subcategory)} ({subcategory_card_count})</strong></summary>'
            f'<div class="subcategory-content">'
            f'<p class="subcategory-description">{esc(category_descriptions.get(subcategory, ""))}</p>'
            f'{category_tags_html(sub_config)}</div></details>')
    interaction_cards = categorized.get("Interacción", {})
    overlap_note = (
        '<p class="category-overlap-note">Una misma carta puede pertenecer a varias subcategorías. '
        'Por eso, la suma de sus contadores puede ser superior al número total de cartas de la categoría principal.</p>'
    )
    interaction_content = (f'<p class="category-description">{esc(category_descriptions["Interacción"])}</p>'
                           + overlap_note + ''.join(interaction_children) + repeatable_legend())
    category_stats_html.append(
        f'<details class="interaction-category parent-category"><summary class="category-heading category-stat" '
        f'data-category="Interacción" title="Filtrar toda la interacción"><strong>Interacción ({len(interaction_cards)} cartas únicas)</strong></summary></details>'
        f'<div class="category-content" data-category-content="Interacción">{interaction_content}</div>')

    category_stats_html.append(category_group("Rampeo", CATEGORIES["Rampeo"]))
    land_cards_group = categorized.get("Tierras", {})
    category_stats_html.append(
        f'<details class="category-group lands-category parent-category"><summary class="category-heading category-stat" '
        f'data-category="Tierras" title="Filtrar tierras"><strong>Tierras ({len(land_cards_group)} cartas únicas)</strong></summary></details>'
        f'<div class="category-content" data-category-content="Tierras"><p class="category-description">{esc(category_descriptions["Tierras"])}</p>'
        f'{repeatable_legend()}</div>')

    cards_html = []
    for card in sorted(all_cards, key=lambda c: c["name"].casefold()):
        roles = card["roles"]
        tags = card["tags"]
        matched_tags = set(card.get("matched_tags", []))
        inherits = card.get("inherits", [])
        tag_details = card.get("tag_details", {})
        conditions = card["conditions"]
        image_url = card.get("image_url") or ""

        # En lista no se muestra miniatura: la imagen aparece al pasar el cursor.
        preview_html = (
            f'<span class="card-preview"><img src="{esc(image_url)}" alt="{esc(card["name"])}"></span>'
            if image_url else ""
        )
        grid_image_html = (
            f'<img class="grid-art" src="{esc(image_url)}" alt="{esc(card["name"])}" loading="lazy">'
            if image_url else '<div class="grid-art-placeholder"></div>'
        )
        role_badges = "".join(f'<span class="badge">{esc(role)}</span>' for role in roles)
        def tag_link(tag, css_class):
            details = tag_details.get(tag, {})
            slug = details.get("slug") or tag.replace(" ", "-")
            tag_url = details.get("uri") or f"https://tagger.scryfall.com/tags/oracle/{quote_plus(slug)}"
            return f'<a class="tag {css_class}" href="{esc(tag_url)}" target="_blank" rel="noopener noreferrer">{esc(tag)}</a>'
        tag_html = "".join(tag_link(tag, "tag-used" if tag in matched_tags else "tag-other") for tag in tags)
        inherits_html = "".join(tag_link(tag, "tag-inherited") for tag in inherits)
        scryfall_url = f'https://scryfall.com/search?q={quote_plus("!\"" + card["name"] + "\"")}'
        tagger_card_url = f'https://tagger.scryfall.com/card/{esc(card.get("oracle_id") or "")}'
        condition_html = "".join(f'<li>{esc(condition)}</li>' for condition in conditions)
        status = (
            "No encontrada en Scryfall" if not card["found"]
            else "Sin clasificar" if not roles else "Clasificada"
        )
        status_class = (
            "missing" if not card["found"]
            else "unclassified" if not roles else "classified"
        )
        cards_html.append(f"""
        <article class="card"
            data-name="{esc(card['name'].casefold())}"
            data-roles="{esc('|'.join(roles))}"
            data-tags="{esc(' '.join(tags).casefold())}"
            data-tag-list="{esc('|'.join(tags))}"
            data-status="{status_class}"
            data-multifunc="{'true' if len(roles) > 1 else 'false'}">
            <details>
                <summary title="Pulsa para ver etiquetas y condiciones">
                    <div class="card-main">
                        <span class="card-name-wrap">
                            <button type="button" class="card-name open-card-drawer" data-name="{esc(card['name'])}" aria-label="Abrir vista ampliada de {esc(card['name'])}">{esc(card['name'])}</button>
                            {preview_html}
                        </span>
                        <span class="card-meta">
                            <span class="quantity">x{card['quantity']}</span>
                        </span>
                        <span class="badges">{role_badges}</span>
                        <span class="status {status_class}">{status}</span>
                        <span class="expand-arrow" aria-hidden="true">⌄</span>
                    </div>
                    <div class="grid-card">
                        {grid_image_html}
                        <button type="button" class="grid-card-name open-card-drawer" data-name="{esc(card['name'])}">{esc(card['name'])}</button>
                        <span class="grid-card-quantity">x{card['quantity']}</span>
                    </div>
                </summary>
                <div class="card-details">
                    <div class="grid-detail-left">
                        <div class="detail-links"><a href="{esc(scryfall_url)}" target="_blank" rel="noopener noreferrer">Ver carta en Scryfall ↗</a><a href="{tagger_card_url}" target="_blank" rel="noopener noreferrer">Ver carta en Tagger ↗</a></div>
                        <div class="detail-label">TIPO DE CARTA</div>
                        <div>{esc(card.get("type_line") or "No disponible")}</div>
                        <div class="detail-label">ETIQUETAS ORACLE</div>
                        <div class="tag-legend"><span class="legend-used">Usada por el analizador</span><span class="legend-other">Otra etiqueta asignada</span></div>
                        <div class="tags">{tag_html or '<span class="muted">Sin etiquetas asignadas</span>'}</div>
                        <div class="detail-label">ETIQUETAS HEREDADAS · INHERITS</div>
                        <div class="tags">{inherits_html or '<span class="muted">No hereda etiquetas</span>'}</div>
                        <div class="detail-label">CONDICIONES DETECTADAS</div>
                        <ul>{condition_html or '<li class="muted">Ninguna detectada</li>'}</ul>
                    </div>
                    <details class="grid-detail-right">
                        <summary>Oracle</summary>
                        <button type="button" class="open-card-drawer" data-name="{esc(card['name'])}">Vista ampliada + Oracle ↗</button>
                    </details>
                </div>
            </details>
        </article>
        """)

    primary_categories = [name for name in CATEGORIES if name != "Tierras"]
    category_options = (
        '<optgroup label="Categorías principales">'
        + '<option value="Interacción">Interacción</option>'
        + "".join(f'<option value="{esc(category)}">{esc(category)}</option>' for category in primary_categories)
        + '<option value="Tierras">Tierras</option>'
        + '</optgroup>'
    )

    category_stats = []
    for category, cards in categorized.items():
        if category == "Tierras":
            continue
        copies = sum(c["quantity"] for c in cards.values())
        category_stats.append(f"""
            <button type="button" class="stat-card category-stat"
                    data-category="{esc(category)}" aria-pressed="false"
                    title="Filtrar cartas de {esc(category)}">
                <span class="stat-value">{len(cards)}</span>
                <span class="stat-label">{esc(category)}</span>
                <span class="stat-extra">{copies} copias · pulsar para filtrar</span>
            </button>
        """)

    deck_name = esc(deck.get("name") or "Mazo sin nombre")
    template = r"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>MTG Commander Deck Analyzer - __DECK_NAME__</title>
<style>
:root {
    color-scheme: dark; --bg:#111318; --panel:#1b1e26; --panel-hover:#242936;
    --border:#303541; --text:#e8eaf0; --muted:#9299a8; --accent:#b69cff;
    --green:#70d6a0; --orange:#e9b56c; --red:#e77e87;
}
* { box-sizing:border-box; }
body { margin:0; padding:30px 20px; background:var(--bg); color:var(--text);
       font-family:system-ui,-apple-system,"Segoe UI",sans-serif; }
.container { max-width:1150px; margin:auto; }
header { margin-bottom:22px; border-bottom:1px solid var(--border); padding-bottom:20px; }
h1 { margin:0 0 7px; font-size:29px; }
h2 { font-size:19px; margin:0 0 14px; }
h3 { margin:0; font-size:14px; }
.subtitle { color:var(--muted); margin-top:5px; }
a { color:var(--accent); text-decoration:none; }
a:hover { text-decoration:underline; }
.commander-panel {
    display:grid; grid-template-columns:minmax(180px, .8fr) minmax(280px, 1.5fr) minmax(190px, 220px);
    gap:26px; align-items:start; background:var(--panel);
    border:1px solid var(--border); border-radius:14px; padding:20px; margin:22px 0;
}
.commander-links { display:flex; flex-direction:column; align-items:flex-start; gap:13px; }
.eyebrow { color:var(--muted); font-size:10px; font-weight:750; letter-spacing:.12em; }
.external-link { font-size:13px; font-weight:650; }
.commander-art { justify-self:end; display:flex; flex-direction:column; align-items:flex-start; gap:10px; }
.commander-art-link { display:block; border:0; background:transparent; padding:0; cursor:pointer; }
.commander-item { display:flex; flex-direction:column; align-items:flex-start; gap:8px; margin-top:3px; }
.commander-image,.commander-image-placeholder {
    display:block; width:190px; aspect-ratio:5/7; object-fit:cover;
    border-radius:9px; box-shadow:0 5px 18px #0008;
}
.commander-scryfall-link { font-size:11px; color:var(--accent); }
.popular-tags-panel { display:flex; flex-wrap:wrap; align-content:start; gap:7px; }
.popular-tags-panel .eyebrow { flex-basis:100%; }
.popular-tag { display:flex; align-items:center; gap:9px; border:1px solid var(--border); border-radius:7px; padding:6px 9px; color:var(--text); background:var(--panel-hover); cursor:pointer; font-size:11px; }
.popular-tag strong { color:var(--accent); }
.popular-tag.active { border-color:var(--accent); background:#33294b; }
.commander-drawer-backdrop { position:fixed; inset:0; background:#0009; z-index:200; display:none; }
.commander-drawer { position:fixed; z-index:201; top:0; right:0; height:100vh; width:min(480px,92vw); overflow:auto; padding:24px; background:var(--panel); border-left:1px solid var(--border); box-shadow:-12px 0 40px #0008; transform:translateX(105%); transition:transform .22s ease; }
.commander-drawer.open { transform:translateX(0); }
.commander-drawer-backdrop.open { display:block; }
.drawer-head { display:flex; justify-content:space-between; align-items:start; gap:15px; }
.drawer-head h2 a { color:var(--text); }
.drawer-close { border:1px solid var(--border); border-radius:7px; padding:6px 10px; background:var(--panel-hover); color:var(--text); cursor:pointer; }
.drawer-oracle { white-space:pre-wrap; line-height:1.55; }
#drawer-flavor { font-style:italic; color:var(--muted); margin-top:5px; }
.drawer-artist { margin:12px 0 18px; font-size:11px; color:var(--muted); }
.drawer-card-meta { display:flex; flex-wrap:wrap; gap:7px; margin:14px 0 18px; }
.drawer-card-meta span { display:inline-block; padding:6px 9px; border:1px solid var(--border); border-radius:7px; background:var(--panel-hover); font-size:12px; }
.drawer-card-meta .drawer-type { flex-basis:100%; font-weight:650; }
.drawer-card-meta .drawer-stats { color:var(--accent); font-weight:750; }
.drawer-rulings { padding-left:20px; line-height:1.5; }
.commander-image-placeholder {
    display:grid; place-items:center; padding:8px; text-align:center;
    background:var(--panel-hover); color:var(--muted); font-size:11px;
}
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; }
.stat-card {
    display:block; width:100%; text-align:left; font:inherit; color:var(--text);
    background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:16px;
}
button.stat-card { cursor:pointer; transition:border-color .15s,background .15s; }
button.stat-card:hover { border-color:var(--accent); background:var(--panel-hover); }
button.stat-card.active { border-color:var(--accent); background:#292438; }
.stat-value { display:block; font-size:27px; font-weight:700; color:var(--accent); }
.stat-label { display:block; margin-top:4px; font-size:13px; }
.stat-extra { display:block; margin-top:6px; color:var(--muted); font-size:11px; }
.controls { display:flex; flex-wrap:wrap; gap:9px; margin:17px 0; align-items:center; }
.interaction-hint { color:var(--muted); font-size:11px; margin:-5px 0 12px; }
input,select,.view-toggle,.clear-filters {
    background:var(--panel); color:var(--text); border:1px solid var(--border);
    border-radius:8px; padding:10px 12px; font-size:13px;
}
input { flex:1; min-width:190px; }
.view-switch { display:flex; gap:6px; margin-left:auto; }
.view-toggle,.clear-filters { cursor:pointer; }
.view-toggle.active { border-color:var(--accent); color:var(--accent); }
.clear-filters:hover,.view-toggle:hover { border-color:var(--accent); }
#result-count { color:var(--muted); font-size:12px; margin-bottom:10px; }
.card { background:var(--panel); border:1px solid var(--border); border-radius:8px;
        margin-bottom:5px; overflow:visible; position:relative; }
.card:hover { border-color:#555e70; }
summary { cursor:pointer; padding:8px 10px; list-style:none; }
summary::-webkit-details-marker { display:none; }
.card-main { display:flex; align-items:center; gap:9px; min-width:0; white-space:nowrap; }
.card-name-wrap { flex:0 1 auto; min-width:0; }
.card-meta { flex:0 0 auto; }
.card .badges { display:inline-flex; flex:0 1 auto; min-width:0; margin:0 0 0 4px; }
.card .status { flex:0 0 auto; margin:0 0 0 auto; }
.card .expand-arrow { flex:0 0 22px; width:22px; text-align:center; margin-left:auto; }
.card-name-wrap { position:relative; min-width:0; }
.card-name { display:inline; border:0; padding:0; background:none; color:var(--text); font:inherit; font-size:13px; font-weight:700; cursor:pointer; text-align:left; }
.card-name:hover { color:var(--accent); text-decoration:underline; }
.card-meta { display:flex; align-items:center; gap:13px; white-space:nowrap; }
.quantity { color:var(--muted); font-size:12px; }
.summary-hint { color:var(--muted); font-size:10px; }
.card-preview {
    display:none; position:absolute; top:calc(100% + 7px); left:0; width:230px;
    max-width:60vw; z-index:100; pointer-events:none;
}
.card-preview img { display:block; width:100%; border-radius:9px; box-shadow:0 8px 30px #000b; }
.card-name:hover + .card-preview,.card-name:focus + .card-preview { display:block; }
.card:hover,.card:focus-within { z-index:10; }
.badges,.tags { display:flex; flex-wrap:wrap; gap:5px; margin-top:7px; }
.badge,.tag { display:inline-block; border-radius:5px; padding:3px 7px; font-size:10px; }
.badge { background:#33294b; color:#d3baff; }
.tag { background:#292e39; color:#c4cad6; border:1px solid transparent; }
.tag-used { background:#33294b; color:#e0ceff; border-color:#8065b5; }
.tag-other { background:#292e39; color:#c4cad6; }
.tag-inherited { background:#203744; color:#9bd8f2; border-color:#416f85; }
.tag-legend { display:flex; flex-wrap:wrap; gap:12px; color:var(--muted); font-size:10px; margin:4px 0; }
.legend-used::before { content:""; display:inline-block; width:8px; height:8px; background:#8065b5; border-radius:2px; margin-right:5px; }
.legend-other::before { content:""; display:inline-block; width:8px; height:8px; background:#596170; border-radius:2px; margin-right:5px; }
.detail-links { display:flex; flex-wrap:wrap; gap:16px; padding-bottom:9px; border-bottom:1px solid var(--border); font-weight:650; }
.detail-links a { font-size:11px; }
.status { display:inline-block; font-size:10px; margin-top:6px; }
.classified { color:var(--green); } .unclassified { color:var(--orange); } .missing { color:var(--red); }
.card-details { padding:12px; border-top:1px solid var(--border); background:var(--panel-hover); font-size:12px; }
.detail-label { font-size:10px; color:var(--muted); font-weight:700; margin:10px 0 5px; letter-spacing:.06em; }
.detail-label:first-child { margin-top:0; }
ul { padding-left:19px; } li { margin:4px 0; } .muted { color:var(--muted); }
#cards.view-grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(145px,1fr)); gap:12px; }
#cards.view-grid .card { margin:0; min-width:0; overflow:hidden; }
#cards.view-grid .card summary { padding:8px; }
#cards.view-grid .card-main { display:none; }
.grid-card { display:none; }
#cards.view-grid .grid-card { display:flex; flex-direction:column; align-items:center; gap:6px; }
.grid-art,.grid-art-placeholder { display:block; width:100%; aspect-ratio:5/7; object-fit:cover;
    border-radius:7px; background:var(--panel-hover); }
.grid-card-name { width:100%; font-size:11px; line-height:1.3; text-align:center; }
.grid-card-quantity { color:var(--muted); font-size:10px; }
#cards.view-grid .badges,#cards.view-grid .status { display:none; }
.explain { margin:25px 0 10px; border:1px solid var(--border); border-radius:10px; background:var(--panel); }
.explain summary { color:var(--text); font-weight:650; padding:14px; }
.explain-content { padding:0 15px 15px; color:var(--muted); font-size:12px; }
.explain-category { padding:10px 0; border-top:1px solid var(--border); }
.explain-category strong { color:var(--text); display:block; margin-bottom:5px; }
.explain-tags { color:#c4cad6; line-height:1.7; }

.category-distribution { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); grid-template-rows:auto auto; align-items:start; gap:10px; margin-bottom:8px; }
.category-distribution-heading { margin-top:30px; }
.engine-legend { color:var(--muted); font-size:10px; margin:14px 0 0; padding-top:9px; border-top:1px solid var(--border); }
.engine-swatch { display:inline-block; width:9px; height:9px; border-radius:2px; background:#a47b3d; margin-right:5px; }
/* Las cuatro cabeceras ocupan la primera fila; el panel abierto ocupa toda la segunda. */
.parent-category { display:block; min-width:0; grid-row:1; }
.parent-category:nth-of-type(1) { grid-column:1; }
.parent-category:nth-of-type(2) { grid-column:2; }
.parent-category:nth-of-type(3) { grid-column:3; }
.parent-category:nth-of-type(4) { grid-column:4; }
.category-heading { display:flex; min-width:0; width:100%; min-height:44px; box-sizing:border-box; flex-direction:column; align-items:flex-start; justify-content:center; gap:3px; border:1px solid var(--border); border-radius:11px; padding:10px 34px 10px 14px; background:var(--panel); color:var(--text); text-align:left; cursor:pointer; position:relative; }
.category-heading::after { content:"▾"; position:absolute; right:12px; top:50%; transform:translateY(-50%); color:var(--muted); font-size:17px; line-height:1; transition:transform .15s; }
.parent-category[open] > .category-heading::after { transform:translateY(-50%) rotate(180deg); }
.category-heading strong { font-size:14px; }
.category-heading:hover { border-color:var(--accent); }
.category-heading:hover strong { color:var(--accent); }
.category-content { display:none; grid-column:1 / -1; grid-row:2; min-width:0; width:100%; box-sizing:border-box; background:var(--panel); border:1px solid var(--border); border-radius:11px; padding:14px; }
.category-content.active { display:block; margin-top:-10px; border-top-left-radius:0; border-top-right-radius:0; }
.parent-category.expanded > .category-heading { border-bottom-left-radius:0; border-bottom-right-radius:0; border-bottom-color:var(--panel); position:relative; z-index:1; }
.category-description,.subcategory-description { color:var(--muted); font-size:11px; font-style:italic; line-height:1.45; margin:0 0 10px; }
.category-overlap-note { color:var(--muted); font-size:10px; line-height:1.45; margin:0 0 12px; padding:7px 9px; border-left:2px solid var(--accent); background:rgba(182,156,255,.06); border-radius:0 5px 5px 0; }
.subcategory { border-top:1px solid var(--border); margin-top:10px; }
.subcategory > summary { display:flex; align-items:center; position:relative; cursor:pointer; list-style:none; padding:10px 24px 2px 0; color:var(--text); font-size:12px; }
.subcategory > summary::-webkit-details-marker { display:none; }
.subcategory > summary::after { content:"▾"; position:absolute; right:3px; color:var(--muted); font-size:14px; transition:transform .15s; }
.subcategory[open] > summary::after { transform:rotate(180deg); }
.subcategory > summary:hover { color:var(--accent); }
.subcategory-content { padding-top:7px; }
.subcategory-description { margin-bottom:7px; }
.tag-section { border-top:1px solid var(--border); padding-top:8px; margin-top:8px; }
.tag-section h4 { color:var(--muted); font-size:11px; font-weight:700; margin:0; }
.category-tags { display:flex; flex-wrap:wrap; gap:6px; margin-top:9px; }
.category-tag { display:inline-flex; align-items:center; gap:7px; border:1px solid var(--border); border-radius:6px; padding:5px 8px; background:var(--panel-hover); color:var(--text); font-size:10px; cursor:pointer; }
.category-tag b { color:var(--muted); }
.category-tag:hover,.category-tag.active { border-color:var(--accent); }
.category-tag.engine-tag { border-color:#a47b3d; background:#392d1c; color:#ffd99b; }
.category-tag.engine-tag b { color:#ffd99b; }
@media (max-width:1100px) {
    .category-distribution { grid-template-columns:repeat(2,minmax(0,1fr)); }
    .parent-category:nth-of-type(1) { grid-column:1; grid-row:1; }
    .parent-category:nth-of-type(2) { grid-column:2; grid-row:1; }
    .parent-category:nth-of-type(3) { grid-column:1; grid-row:2; }
    .parent-category:nth-of-type(4) { grid-column:2; grid-row:2; }
    .category-content { grid-row:3; }
}
@media (max-width:620px) {
    .category-distribution { grid-template-columns:1fr; }
    .parent-category:nth-of-type(1) { grid-column:1; grid-row:1; }
    .parent-category:nth-of-type(2) { grid-column:1; grid-row:2; }
    .parent-category:nth-of-type(3) { grid-column:1; grid-row:3; }
    .parent-category:nth-of-type(4) { grid-column:1; grid-row:4; }
    .category-content { grid-row:5; }
}
.grid-size-switch { display:inline-flex; gap:4px; margin-left:8px; }
.grid-size { border:1px solid var(--border); border-radius:6px; padding:6px 9px; background:var(--panel-hover); color:var(--text); cursor:pointer; font-size:11px; }
.grid-size.active { border-color:var(--accent); color:var(--accent); }
#cards.view-grid { grid-template-columns:repeat(auto-fill,minmax(170px,1fr)); }
#cards.view-grid.grid-large { grid-template-columns:repeat(auto-fill,minmax(255px,1fr)); }
#cards.view-grid .card-details { display:grid; grid-template-columns:minmax(0,1.35fr) minmax(100px,.65fr); gap:10px; font-size:11px; align-items:start; }
#cards.view-grid .detail-links { flex-direction:column; gap:7px; }
#cards.view-grid .card details[open] .card-details { display:block; }
#cards.view-grid .card summary { cursor:default; }
#cards.view-grid .grid-card { cursor:default; }
#cards.view-grid .card-details { max-height:360px; overflow:auto; }
#cards.view-grid .grid-detail-left { min-width:0; }
#cards.view-grid .grid-detail-right { position:sticky; top:8px; border:1px solid var(--border); border-radius:7px; padding:8px; background:var(--panel); }
#cards.view-grid .grid-detail-right summary { padding:2px 0 8px; font-weight:700; color:var(--accent); }
#cards.view-grid .grid-detail-right .open-card-drawer { display:block; text-align:left; }
#cards.view-grid .card-details .detail-links { display:flex; flex-direction:column; gap:7px; }
#cards.view-grid .card-details .tags { margin-bottom:8px; }
.grid-card-name { border:0; padding:0; background:none; color:var(--text); cursor:pointer; font:inherit; font-weight:700; }
.grid-card-name:hover { color:var(--accent); text-decoration:underline; }
#cards.view-grid .card-name { cursor:pointer; }
footer { color:var(--muted); font-size:11px; margin-top:35px; padding-top:18px; border-top:1px solid var(--border); }

.expand-arrow { margin-left:auto; color:var(--muted); font-size:19px; line-height:1; transition:transform .15s; }
.card details[open] > summary .expand-arrow { transform:rotate(180deg); }
.bulk-actions { display:flex; gap:7px; }
.view-toolbar { display:flex; align-items:center; justify-content:flex-end; gap:10px; margin:-8px 0 14px; padding:8px 10px; border:1px solid var(--border); border-radius:9px; background:var(--panel); }
.toolbar-label { color:var(--muted); font-size:10px; font-weight:750; letter-spacing:.1em; }
.view-switch { margin-left:0; }
.open-card-drawer { border:0; padding:0; background:none; color:var(--accent); cursor:pointer; font:inherit; font-size:11px; font-weight:650; }
.drawer-image { display:block; width:min(100%,330px); max-height:58vh; object-fit:contain; margin:18px auto; border-radius:10px; box-shadow:0 8px 28px #0009; }
.drawer-title-link { color:var(--text); }
.back-to-summary { position:fixed; right:22px; bottom:22px; z-index:150; width:46px; height:46px; border:1px solid var(--border); border-radius:50%; background:var(--panel); color:var(--accent); font-size:25px; box-shadow:0 5px 18px #0008; cursor:pointer; opacity:.88; }
.back-to-summary:hover { opacity:1; transform:translateY(-2px); }
#cards.view-grid .card-details { display:none; }
#cards.view-grid .card details[open] .card-details { display:none; }
#cards.view-grid .card summary { cursor:zoom-in; }
@media(max-width:650px) {
    body { padding:18px 11px; } h1 { font-size:23px; }
    .commander-panel { grid-template-columns:1fr auto; gap:14px; }
    .commander-links { grid-column:1 / -1; gap:10px; }
    .popular-tags-panel { grid-column:1 / -1; }
    .commander-art { grid-column:2; grid-row:2; }
    .card-main { flex-wrap:wrap; }
    .card .badges { order:4; flex-basis:100%; margin:0; }
    .card .status { margin-left:auto; }
    .commander-image,.commander-image-placeholder { width:155px; }
    .view-switch { margin-left:0; }
    #cards.view-grid { grid-template-columns:repeat(auto-fill,minmax(112px,1fr)); gap:8px; }
}
</style>
</head>
<body><div class="container">
<header>
    <h1>MTG Commander Deck Analyzer</h1>
    <div class="subtitle">__DECK_NAME__</div>
    <div class="subtitle">Análisis funcional basado en Moxfield y Scryfall Oracle Tags</div>
</header>

__COMMANDER_SECTION__
<div class="commander-drawer-backdrop" id="commander-backdrop"></div>
<aside class="commander-drawer" id="commander-drawer" aria-hidden="true" aria-label="Información del comandante">
    <div class="drawer-head"><div><div class="eyebrow">SCRYFALL · ORACLE TEXT</div><h2><a id="drawer-title-link" href="#" target="_blank" rel="noopener noreferrer"><span id="drawer-title">Comandante</span> ↗</a></h2></div><button type="button" class="drawer-close" id="drawer-close">Cerrar ×</button></div>
    <img id="drawer-image" class="drawer-image" alt="" hidden>
    <div class="detail-label">SUPER TIPOS — TIPOS</div><div class="drawer-card-meta" id="drawer-card-meta">Cargando características de la carta…</div>
    <div class="detail-label">ORACLE TEXT</div><div class="drawer-oracle" id="drawer-oracle">Cargando información de Scryfall…</div>
    <div class="detail-label" id="drawer-flavor-label" hidden>FLAVOUR TEXT</div><div class="drawer-oracle" id="drawer-flavor" hidden></div>
    <div class="drawer-card-meta" id="drawer-stats"></div>
    <div class="drawer-artist" id="drawer-artist"></div>
    <div class="detail-label">NOTES AND RULES INFORMATION</div><ul class="drawer-rulings" id="drawer-rulings"><li class="muted">Cargando notas y reglas…</li></ul>
    <p><a id="drawer-scryfall-link" href="#" target="_blank" rel="noopener noreferrer">Abrir ficha completa en Scryfall ↗</a></p>
</aside>

<h2 id="functional-summary">Resumen funcional</h2>
<section class="stats">
    <button type="button" class="stat-card status-stat" data-status="classified" aria-pressed="false" title="Mostrar todas las cartas clasificadas">
        <span class="stat-value">__CLASSIFIED__</span><span class="stat-label">Clasificadas</span><span class="stat-extra">Pulsar para verlas</span>
    </button>
    <button type="button" class="stat-card multifunc-stat" id="multifunc-filter" aria-pressed="false" title="Mostrar únicamente cartas con más de una función">
        <span class="stat-value">__MULTI__</span><span class="stat-label">Multifunción</span><span class="stat-extra">Pulsar para verlas</span>
    </button>
    <button type="button" class="stat-card status-stat" data-status="unclassified" aria-pressed="false" title="Mostrar las cartas sin clasificar">
        <span class="stat-value">__UNCLASSIFIED__</span><span class="stat-label">Sin clasificar</span><span class="stat-extra">Pulsar para verlas</span>
    </button>
</section>

<h2 class="category-distribution-heading">Distribución por categorías</h2>
<section class="category-distribution">__CATEGORY_STATS__</section>

<h2>Cartas del mazo</h2>
<p class="interaction-hint">En Lista, despliega una fila para ver sus etiquetas y condiciones; pulsa el nombre para abrir la ficha Oracle. En Image Grid puedes ampliar las cartas y consultar sus detalles.</p>
<div class="controls">
    <input id="search" type="search" placeholder="Buscar carta, etiqueta o función...">
    <select id="category">
        <option value="">Todas las categorías</option>
        __CATEGORY_OPTIONS__
    </select>
    <select id="status-filter">
        <option value="">Todos los estados</option>
        <option value="classified">Clasificadas</option>
        <option value="unclassified">Sin clasificar</option>
        <option value="missing">No encontradas</option>
    </select>
    <button type="button" class="clear-filters" id="clear-filters">Quitar filtros ×</button>
    <div class="bulk-actions"><button type="button" class="clear-filters" id="expand-all">Desplegar todo +</button><button type="button" class="clear-filters" id="collapse-all">Contraer todo −</button></div>
</div>
<div class="view-toolbar"><span class="toolbar-label">VISTA</span><div class="view-switch">
        <button type="button" class="view-toggle active" data-view="list">Lista</button>
        <button type="button" class="view-toggle" data-view="grid">Image Grid</button>
        <span class="grid-size-switch" id="grid-size-switch" hidden><button type="button" class="grid-size active" data-grid-size="normal">Normal</button><button type="button" class="grid-size" data-grid-size="large">Grande</button></span>
    </div>
</div>
<div id="result-count"></div>
<section id="cards" class="view-list">__CARDS__</section>
<button type="button" id="back-to-summary" class="back-to-summary" aria-label="Volver al resumen funcional" title="Volver al resumen funcional">↑</button>
<footer>Generado por MTG Commander Deck Analyzer · Moxfield + Scryfall</footer>
</div>

<script>
const search = document.getElementById("search");
const category = document.getElementById("category");
const statusFilter = document.getElementById("status-filter");
const cards = [...document.querySelectorAll(".card")];
const resultCount = document.getElementById("result-count");
const cardsContainer = document.getElementById("cards");
const categoryButtons = [...document.querySelectorAll(".category-stat")];
const statusButtons = [...document.querySelectorAll(".status-stat")];
const multifuncButton = document.getElementById("multifunc-filter");
const viewButtons = [...document.querySelectorAll(".view-toggle")];
let multifuncOnly = false;
let selectedTag = "";
let selectedTagSet = [];
const popularTagButtons = [...document.querySelectorAll(".popular-tag")];

function filterCards() {
    const query = search.value.toLocaleLowerCase("es").trim();
    const selectedCategory = category.value;
    const selectedStatus = statusFilter.value;
    let visible = 0;
    cards.forEach(card => {
        const name = card.dataset.name;
        const roles = card.dataset.roles ? card.dataset.roles.split("|") : [];
        const tags = card.dataset.tags;
        const status = card.dataset.status;
        const matchesSearch = !query || name.includes(query) || tags.includes(query) ||
            roles.some(role => role.toLocaleLowerCase("es").includes(query));
        const matchesCategory = !selectedCategory || roles.includes(selectedCategory) || selectedTagSet.length > 0;
        const matchesStatus = !selectedStatus || status === selectedStatus;
        const matchesMulti = !multifuncOnly || card.dataset.multifunc === "true";
        const cardTags = card.dataset.tagList ? card.dataset.tagList.split("|") : [];
        const matchesTag = selectedTagSet.length === 0 || selectedTagSet.some(tag => cardTags.includes(tag));
        const show = matchesSearch && matchesCategory && matchesStatus && matchesMulti && matchesTag;
        card.hidden = !show;
        if (show) visible++;
    });
    resultCount.textContent = `${visible} de ${cards.length} cartas`;
    categoryButtons.forEach(button => {
        const active = button.dataset.category === selectedCategory;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    multifuncButton.classList.toggle("active", multifuncOnly);
    multifuncButton.setAttribute("aria-pressed", multifuncOnly ? "true" : "false");
    popularTagButtons.forEach(button => button.classList.toggle("active", button.dataset.tag === selectedTag));
    document.querySelectorAll(".category-tag").forEach(button => button.classList.toggle("active", selectedTag === button.dataset.tag));
    statusButtons.forEach(button => {
        const active = button.dataset.status === selectedStatus;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
    });
}

document.querySelectorAll(".parent-category").forEach(group => group.addEventListener("toggle", () => {
    if (group.open) {
        document.querySelectorAll(".parent-category").forEach(other => {
            if (other !== group) other.open = false;
        });
    }
    const name = group.querySelector(".category-heading")?.dataset.category;
    const panel = [...document.querySelectorAll(".category-content")].find(item => item.dataset.categoryContent === name);
    group.classList.toggle("expanded", group.open);
    if (panel) panel.classList.toggle("active", group.open);
}));

categoryButtons.forEach(button => button.addEventListener("click", () => {
    const name = button.dataset.category;
    category.value = category.value === name ? "" : name;
    selectedTag = ""; selectedTagSet = [];
    if (name) {
        const tagButtons = [...document.querySelectorAll(".category-tag")];
        if (name === "Tierras") selectedTagSet = [];
        else if (name === "Interacción") selectedTagSet = tagButtons.filter(t => t.closest('[data-category-content="Interacción"]')).map(t => t.dataset.tag);
        else {
            const panel = document.querySelector(`[data-category-content="${CSS.escape(name)}"]`);
            if (panel) selectedTagSet = [...panel.querySelectorAll(".category-tag")].map(t => t.dataset.tag);
        }
    }
    multifuncOnly = false;
    filterCards();
}));
document.querySelectorAll(".category-tag").forEach(button => button.addEventListener("click", event => {
    event.stopPropagation();
    selectedTag = selectedTag === button.dataset.tag ? "" : button.dataset.tag;
    selectedTagSet = selectedTag ? [selectedTag] : [];
    category.value = ""; search.value = ""; statusFilter.value = ""; multifuncOnly = false;
    filterCards();
}));
multifuncButton.addEventListener("click", () => {
    multifuncOnly = !multifuncOnly;
    filterCards();
});
popularTagButtons.forEach(button => button.addEventListener("click", () => {
    selectedTag = selectedTag === button.dataset.tag ? "" : button.dataset.tag;
    selectedTagSet = selectedTag ? [selectedTag] : [];
    search.value = ""; category.value = ""; statusFilter.value = ""; multifuncOnly = false;
    filterCards();
}));
statusButtons.forEach(button => button.addEventListener("click", () => {
    statusFilter.value = statusFilter.value === button.dataset.status ? "" : button.dataset.status;
    multifuncOnly = false;
    filterCards();
}));
document.getElementById("expand-all").addEventListener("click", () => {
    cards.forEach(card => { if (!card.hidden) card.querySelector("details").open = true; });
});
document.getElementById("collapse-all").addEventListener("click", () => {
    cards.forEach(card => { card.querySelector("details").open = false; });
});
document.getElementById("clear-filters").addEventListener("click", () => {
    search.value = "";
    category.value = "";
    statusFilter.value = "";
    multifuncOnly = false;
    selectedTag = ""; selectedTagSet = [];
    filterCards();
});
const gridSizeSwitch = document.getElementById("grid-size-switch");
const gridSizeButtons = [...document.querySelectorAll(".grid-size")];
viewButtons.forEach(button => button.addEventListener("click", () => {
    const view = button.dataset.view;
    cardsContainer.classList.toggle("view-grid", view === "grid");
    cardsContainer.classList.toggle("view-list", view === "list");
    gridSizeSwitch.hidden = view !== "grid";
    viewButtons.forEach(item => item.classList.toggle("active", item === button));
}));
gridSizeButtons.forEach(button => button.addEventListener("click", () => {
    const large = button.dataset.gridSize === "large";
    cardsContainer.classList.toggle("grid-large", large);
    gridSizeButtons.forEach(item => item.classList.toggle("active", item === button));
}));
search.addEventListener("input", filterCards);
category.addEventListener("change", () => { selectedTag = ""; selectedTagSet = []; multifuncOnly = false; filterCards(); });
statusFilter.addEventListener("change", filterCards);

const commanderDrawer = document.getElementById("commander-drawer");
function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
}
const commanderBackdrop = document.getElementById("commander-backdrop");
function closeCommanderDrawer() {
    commanderDrawer.classList.remove("open"); commanderBackdrop.classList.remove("open");
    commanderDrawer.setAttribute("aria-hidden", "true");
}
async function openCommanderDrawer(button) {
    const oracleId = button.dataset.oracleId;
    const name = button.dataset.name;
    document.getElementById("drawer-title").textContent = name;
    document.getElementById("drawer-title-link").href = `https://scryfall.com/search?q=${encodeURIComponent('!"' + name + '!"')}`;
    const drawerImage = document.getElementById("drawer-image");
    drawerImage.hidden = true; drawerImage.removeAttribute("src");
    document.getElementById("drawer-oracle").textContent = "Cargando información de Scryfall…";
    document.getElementById("drawer-card-meta").textContent = "Cargando características de la carta…";
    document.getElementById("drawer-rulings").innerHTML = '<li class="muted">Cargando notas y reglas…</li>';
    commanderDrawer.classList.add("open"); commanderBackdrop.classList.add("open");
    commanderDrawer.setAttribute("aria-hidden", "false");
    try {
        const response = await fetch(`https://api.scryfall.com/cards/named?exact=${encodeURIComponent(name)}`);
        if (!response.ok) throw new Error("No se pudo consultar Scryfall.");
        const card = await response.json();
        const face = card.card_faces?.[0] || card;
        const imageUri = card.image_uris?.large || face.image_uris?.large || card.image_uris?.normal || face.image_uris?.normal;
        if (imageUri) { drawerImage.src = imageUri; drawerImage.alt = name; drawerImage.hidden = false; }
        document.getElementById("drawer-title-link").href = card.scryfall_uri || document.getElementById("drawer-title-link").href;
        const meta = [];
        if (card.type_line) meta.push(`<span class="drawer-type">${escapeHtml(card.type_line)}</span>`);
        if (card.mana_cost || face.mana_cost) meta.push(`<span>Coste: ${escapeHtml(card.mana_cost || face.mana_cost)}</span>`);
        const power = card.power ?? face.power, toughness = card.toughness ?? face.toughness;
        const loyalty = card.loyalty ?? face.loyalty, defense = card.defense ?? face.defense;
        document.getElementById("drawer-card-meta").innerHTML = meta.join("") || '<span class="muted">Sin tipo o coste disponible.</span>';
        const stats = [];
        if (power !== undefined && toughness !== undefined) stats.push(`<span class="drawer-stats">Fuerza / resistencia: ${escapeHtml(power)} / ${escapeHtml(toughness)}</span>`);
        if (loyalty !== undefined) stats.push(`<span class="drawer-stats">Lealtad: ${escapeHtml(loyalty)}</span>`);
        if (defense !== undefined) stats.push(`<span>Defensa: ${escapeHtml(defense)}</span>`);
        document.getElementById("drawer-stats").innerHTML = stats.join("");
        document.getElementById("drawer-oracle").textContent = card.oracle_text || (card.card_faces || []).map(f => f.oracle_text || "").join("\n\n") || "Sin Oracle text disponible.";
        const flavor = face.flavor_text || card.flavor_text || "";
        const flavorLabel = document.getElementById("drawer-flavor-label");
        const flavorNode = document.getElementById("drawer-flavor");
        flavorLabel.hidden = !flavor; flavorNode.hidden = !flavor; flavorNode.textContent = flavor;
        const artist = face.artist || card.artist || "";
        document.getElementById("drawer-artist").innerHTML = artist
            ? `Illustrated by <a href="https://scryfall.com/search?q=${encodeURIComponent('a:\"' + artist + '\"')}&unique=art" target="_blank" rel="noopener noreferrer">${escapeHtml(artist)}</a>`
            : "";
        document.getElementById("drawer-scryfall-link").href = card.scryfall_uri || `https://scryfall.com/search?q=${encodeURIComponent(name)}`;
        const rulingsResponse = card.rulings_uri ? await fetch(card.rulings_uri) : null;
        const rulingsData = rulingsResponse && rulingsResponse.ok ? await rulingsResponse.json() : {data:[]};
        const rulings = rulingsData.data || [];
        document.getElementById("drawer-rulings").innerHTML = rulings.length
            ? rulings.map(item => `<li>${item.comment.replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]))} <span class="muted">(${item.published_at || ""})</span></li>`).join("")
            : '<li class="muted">Scryfall no tiene notas ni rulings adicionales para esta carta.</li>';
    } catch (error) {
        document.getElementById("drawer-oracle").textContent = "No se ha podido cargar la información. Comprueba la conexión e inténtalo de nuevo.";
        document.getElementById("drawer-rulings").innerHTML = '<li class="muted">No se han podido cargar las reglas.</li>';
    }
}
document.querySelectorAll(".commander-open").forEach(button => button.addEventListener("click", () => openCommanderDrawer(button)));
document.querySelectorAll(".open-card-drawer").forEach(button => button.addEventListener("click", event => {
    event.preventDefault(); event.stopPropagation(); openCommanderDrawer(button);
}));
document.getElementById("back-to-summary").addEventListener("click", () => document.getElementById("functional-summary").scrollIntoView({behavior:"smooth",block:"start"}));
document.getElementById("drawer-close").addEventListener("click", closeCommanderDrawer);
commanderBackdrop.addEventListener("click", closeCommanderDrawer);
document.addEventListener("keydown", event => { if (event.key === "Escape") closeCommanderDrawer(); });
filterCards();
</script>
</body></html>
"""

    replacements = {
        "__DECK_NAME__": deck_name,
        "__COMMANDER_SECTION__": commander_section,
        "__LANDS__": str(land_count),
        "__MULTI__": str(multifunc_count),
        "__CLASSIFIED__": str(classified_count),
        "__UNCLASSIFIED__": str(unclassified_count),
        "__CATEGORY_STATS__": "".join(category_stats_html),
        "__CATEGORY_EXPLANATIONS__": "",
        "__CATEGORY_OPTIONS__": category_options,
        "__CARDS__": "".join(cards_html),
    }
    for placeholder, value in replacements.items():
        template = template.replace(placeholder, value)
    return template


def save_html_report(deck: dict, report: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    name = deck.get("name") or "mazo"
    safe = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" ._") or "mazo"
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = REPORT_DIR / f"{safe}_{stamp}.html"
    path.write_text(report, encoding="utf-8")
    return path


def save_report(deck: dict, report: str) -> Path:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    name = deck.get("name") or "mazo"
    safe = re.sub(r'[<>:"/\\|?*]+', "_", name).strip(" ._") or "mazo"
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    path = REPORT_DIR / f"{safe}_{stamp}.txt"
    path.write_text(report + "\n", encoding="utf-8")
    return path



def open_report_folder_if_needed() -> None:
    """Abre Informes al terminar, evitando abrir otra ventana si ya está visible."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    try:
        if sys.platform.startswith("win"):
            escaped_path = str(REPORT_DIR.resolve()).replace("'", "''")
            script = (
                "$target = '" + escaped_path + "'; "
                "$shell = New-Object -ComObject Shell.Application; "
                "$found = $false; "
                "foreach ($window in $shell.Windows()) { "
                "try { "
                "$current = $window.Document.Folder.Self.Path; "
                "if ($current -and "
                "[System.IO.Path]::GetFullPath($current).TrimEnd('\\') -ieq "
                "[System.IO.Path]::GetFullPath($target).TrimEnd('\\')) "
                "{ $found = $true; break } "
                "} catch {} "
                "}; "
                "if (-not $found) { exit 1 } else { exit 0 }"
            )
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", script],
                capture_output=True, text=True, timeout=8,
            )
            if result.returncode != 0:
                subprocess.Popen(["explorer", str(REPORT_DIR)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(REPORT_DIR)])
        else:
            subprocess.Popen(["xdg-open", str(REPORT_DIR)])
    except (OSError, subprocess.SubprocessError) as error:
        print(f"No he podido abrir automáticamente la carpeta Informes: {error}")

def main():
    print("ANALIZADOR DE CATEGORÍAS — MOXFIELD + SCRYFALL")
    print("-" * 50)
    print()
    deck_url = input("Pega la URL pública del mazo de Moxfield: ").strip()

    if deck_url and not deck_url.startswith(("http://", "https://")):
        deck_url = "https://" + deck_url
    if not deck_url:
        print("No has introducido ninguna URL.")
        input("\nPulsa ENTER para salir...")
        return

    try:
        print("\nDescargando mazo de Moxfield...")
        deck = fetch_moxfield_deck(deck_url)
        deck_cards = collect_deck_cards(deck)
        print(f"Mazo recibido: {deck.get('name', '(sin nombre)')} ({len(deck_cards)} cartas distintas).")

        scryfall_index, all_tags = fetch_scryfall_data()
        report = render_report(deck, deck_cards, scryfall_index, all_tags, deck_url)
        html_report = render_html_report(deck, deck_cards, scryfall_index, all_tags, deck_url)

        print("\n" + report)
        report_path = save_report(deck, report)
        html_path = save_html_report(deck, html_report)
        print(f"\nInforme TXT guardado: {report_path}")
        print(f"Informe HTML guardado: {html_path}")
        open_report_folder_if_needed()
    except Exception as error:
        print(f"\nERROR: {error}")
        print("\nSi Moxfield devuelve 403/Cloudflare, comprueba que:")
        print("  • El mazo es público.")
        print("  • Has instalado curl_cffi con el comando indicado en requirements.txt.")
        print("La API pública de Moxfield no es oficial y puede cambiar.")
    input("\nPulsa ENTER para cerrar...")


if __name__ == "__main__":
    main()
