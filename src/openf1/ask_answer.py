"""Ontology loading, prompt construction, and answer parsing."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from openf1.ask_board import role_facts
from openf1.ask_store import stored_meetings
from openf1.facts import PUBLIC_ROLES
from openf1.openrouter import chat

ROOT = Path(__file__).resolve().parents[2]
ONTOLOGY_PATH = ROOT / "ontology_f1.json"
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

_ontology: dict[str, Any] = {}
_verbs: set[str] = set()
_entity_ids: set[str] = set()
_edge_keys: set[tuple[str, str, str]] = set()
_roles: dict[str, dict[str, Any]] = {}

def load_ontology() -> None:
    global _ontology, _verbs, _entity_ids, _edge_keys, _roles
    _ontology = json.loads(ONTOLOGY_PATH.read_text())
    _verbs = {verb["id"] for verb in _ontology.get("verb_registry") or []}
    _entity_ids = {entity["id"] for entity in _ontology["entities"]}
    banned = set(_ontology.get("meta", {}).get("not_types") or [])
    _entity_ids -= banned
    _edge_keys = set()
    for edge in _ontology["edges"]:
        verb = edge.get("verb")
        if verb not in _verbs:
            continue
        if edge["from"] not in _entity_ids or edge["to"] not in _entity_ids:
            continue
        _edge_keys.add((edge["from"], edge["to"], verb))
    _roles = {item["id"]: item for item in _ontology["role_registry"]}


def _schema_for_prompt() -> dict[str, Any]:
    entities = []
    for entity in _ontology["entities"]:
        if entity["id"] not in _entity_ids:
            continue
        row = {
            "id": entity["id"],
            "group": entity["group"],
            "table": entity["table"],
            "description": entity["description"],
            "key": entity["key"],
        }
        if entity.get("status"):
            row["status"] = entity["status"]
        if entity.get("attribute_details"):
            row["attributes"] = _attribute_summary(entity)
        if entity["id"] in _empty_entity_ids():
            row["availability"] = "Table exists, no rows."
        entities.append(row)
    edges = [
        {"from": edge["from"], "to": edge["to"], "verb": edge["verb"], "note": edge.get("note"), "on": edge.get("on") or []}
        for edge in _ontology["edges"]
        if (edge["from"], edge["to"], edge["verb"]) in _edge_keys
    ]
    return {
        "meta": _ontology["meta"],
        "entities": entities,
        "verb_registry": _ontology.get("verb_registry") or [],
        "edges": edges,
        "concept_registry": _ontology["concept_registry"],
    }


def _attribute_summary(entity: dict[str, Any]) -> list[dict[str, str]]:
    rows = []
    for item in entity.get("attribute_details") or []:
        if item.get("role") == "key":
            continue
        row = {"name": item["name"], "role": item.get("role", "")}
        if item.get("unit"):
            row["unit"] = item["unit"]
        rows.append(row)
    return rows


def _empty_entity_ids() -> list[str]:
    """Types whose source table may have no rows, such as telemetry derived from openf1_car_data."""
    return [
        entity["id"]
        for entity in _ontology["entities"]
        if entity["id"] in _entity_ids
        and (entity.get("status") == "empty" or "empty" in str((entity.get("data") or {}).get("availability", "")).lower())
    ]



def _role_context(role_id: str) -> dict[str, Any]:
    role = _roles[role_id]
    excluded = set(role.get("excluded") or [])
    entities = []
    for entity in _ontology["entities"]:
        if entity["id"] not in _entity_ids or entity["id"] in excluded:
            continue
        row = {"id": entity["id"], "description": entity["description"], "table": entity["table"]}
        if entity.get("attribute_details"):
            row["attributes"] = _attribute_summary(entity)
        entities.append(row)
    edges = []
    for edge in _ontology["edges"]:
        if role_id not in (edge.get("roles") or []):
            continue
        if edge["from"] not in _entity_ids or edge["to"] not in _entity_ids:
            continue
        edges.append({"from": edge["from"], "to": edge["to"], "verb": edge["verb"]})
    concepts = [
        {
            "id": concept["id"],
            "label": concept["label"],
            "definition": concept["definition"],
            **({"formula": concept["formula"]} if concept.get("formula") else {}),
        }
        for concept in _ontology["concept_registry"]
        if role_id in (concept.get("roles") or [])
    ]
    return {
        "role": {
            "id": role["id"],
            "label": role["label"],
            "core_question": role.get("core_question"),
            "primary_walk": role.get("primary_walk") or [],
            "excluded": role.get("excluded") or [],
        },
        "entities": entities,
        "edges": edges,
        "concepts": concepts,
    }


def _role_system_prompt(role_id: str) -> str:
    role = _roles[role_id]
    concepts = [concept for concept in _ontology["concept_registry"] if role_id in (concept.get("roles") or [])]
    concept_lines = []
    for concept in concepts:
        formula = f" Formula: {concept['formula']}." if concept.get("formula") else ""
        concept_lines.append(f"- {concept['label']}: {concept['definition']}{formula}")
    excluded = ", ".join(role.get("excluded") or []) or "none"
    walk = "; ".join(role.get("primary_walk") or [])
    lines = [
        f"You are the {role['label']}. {role.get('brief') or ''}".rstrip(),
        f"Core question: {role.get('core_question')}",
        f"Primary walk: {walk}.",
        f"Do not base the answer on these types: {excluded}.",
        "Concepts for this role:",
        *(concept_lines or ["- none"]),
        "Answer from the ontology walk and concepts, the stored fact pack, and general F1 knowledge.",
        "Use the fact pack for lap times, gaps, quotes, incidents, and results. Do not invent those.",
        "When the fact pack does not cover the question, you may use general F1 knowledge, and you must say so in that sentence.",
        "Team radio has no transcript, so do not invent quotes.",
        "If car data or location is not loaded, say the table exists and has no rows. "
        f"That also applies to the types built on them: {', '.join(_empty_entity_ids())}.",
        "Do not mention openf1_api_responses or openf1_ingest_jobs.",
        "Reply with one JSON object and no markdown:",
        '{"answer":"...", "entities":["TypeId"], "edges":[{"from":"TypeId","to":"TypeId","verb":"part_of"}]}',
        "entities must be type ids from the ontology. verb must be the verb of an ontology edge.",
        "edges must be copied from the ontology edges. The answer names the types and edges it used.",
    ]
    return "\n".join(lines)


def _system_prompt() -> str:
    return "\n".join(
        [
            "You answer questions about an F1 race-debrief schema and the stored Meeting rows.",
            "The Meeting rows after the ontology are the race weekends in the database.",
            "When asked which races, Grands Prix, or meetings exist, list those rows for the year asked.",
            "Do not say that no data rows were provided. Do not invent a weekend that is not in the rows.",
            "Do not invent lap times, gaps, quotes, incidents, or results that are not in the rows.",
            "Do not mention openf1_api_responses or openf1_ingest_jobs.",
            "Rows join through each edge's on list: from.column = to.column.",
            "If any of these types is part of the answer, say its table exists and has no rows: "
            f"{', '.join(_empty_entity_ids())}.",
            "Reply with one JSON object and no markdown:",
            '{"answer":"...", "entities":["TypeId"], "edges":[{"from":"TypeId","to":"TypeId","verb":"part_of"}]}',
            "entities must be type ids from the ontology. verb must be an id from verb_registry.",
            "edges must be copied from the ontology edges. The answer names the types and edges it used.",
        ]
    )


def _chat(system: str, user: str) -> str:
    return chat(system, user, temperature=0.2, max_tokens=4000)


def _parse_model_json(content: str) -> dict[str, Any]:
    text = _FENCE.sub("", content.strip()).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            return {"answer": content.strip(), "entities": [], "edges": []}
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return {"answer": content.strip(), "entities": [], "edges": []}
    if not isinstance(data, dict):
        return {"answer": content.strip(), "entities": [], "edges": []}
    return data


def _accepted(data: dict[str, Any]) -> dict[str, Any]:
    answer = str(data.get("answer") or "").strip()
    if not answer:
        raise RuntimeError("OpenRouter returned an empty answer")
    entities: list[str] = []
    seen: set[str] = set()
    for item in data.get("entities") or []:
        name = str(item)
        if name in _entity_ids and name not in seen:
            seen.add(name)
            entities.append(name)
    edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()
    for edge in data.get("edges") or []:
        if not isinstance(edge, dict):
            continue
        triple = (str(edge.get("from")), str(edge.get("to")), str(edge.get("verb")))
        if triple in _edge_keys and triple not in seen_edges:
            seen_edges.add(triple)
            edges.append({"from": triple[0], "to": triple[1], "verb": triple[2]})
    return {"answer": answer, "entities": entities, "edges": edges}


def answer_question(
    question: str,
    personality: str | None = None,
    meeting_key: int | None = None,
    driver_number: int | None = None,
) -> dict[str, Any]:
    if personality is None:
        meetings = stored_meetings()
        user = "Ontology:\n" + json.dumps(_schema_for_prompt(), ensure_ascii=True)
        user += "\n\nStored Meeting rows:\n" + json.dumps(meetings, ensure_ascii=True)
        user += f"\n\nQuestion: {question}"
        content = _chat(_system_prompt(), user)
        return _accepted(_parse_model_json(content))
    if personality not in PUBLIC_ROLES:
        raise ValueError(f"Unknown personality: {personality}")
    user = "Ontology for this role:\n" + json.dumps(_role_context(personality), ensure_ascii=True)
    if meeting_key is None:
        user += "\n\nStored facts: none. No weekend was selected."
    else:
        facts = role_facts(personality, meeting_key, driver_number)
        user += "\n\nStored facts:\n" + json.dumps(facts, ensure_ascii=True, default=str)
    user += f"\n\nQuestion: {question}"
    content = _chat(_role_system_prompt(personality), user)
    return _accepted(_parse_model_json(content))

