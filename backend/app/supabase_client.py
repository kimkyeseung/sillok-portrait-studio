"""
Read access to the sillok Supabase project. Uses the service-role key (same convention
as sillok's own server code — persons/tags have no RLS, see plan doc section 1).

Only SELECTs here. Writes (thumbnail/is_ai_generated/portrait_generations) live in
app/publish.py and are only ever called after an explicit human "확정" action.
"""

from functools import lru_cache

from supabase import Client, create_client

from app.config import settings


@lru_cache(maxsize=1)
def get_client() -> Client:
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise RuntimeError("SUPABASE_URL / SUPABASE_SERVICE_ROLE_KEY not set in backend/.env")
    return create_client(settings.supabase_url, settings.supabase_service_role_key)


# FIELD tag that marks modern entertainers/idols — hard-excluded from generation targets
# (confirmed live value in the sillok DB, see plan doc section 1).
IDOL_FIELD_TAG = "연예인/아이돌"


def fetch_all_persons() -> list[dict]:
    """All non-deleted persons with their ERA/FIELD tag names attached as
    `era_tags: list[str]` and `field_tags: list[str]`. One extra round trip for tags
    (person_tags -> tags) since persons itself carries no era/role/gender/tier column."""
    client = get_client()

    persons_resp = (
        client.table("persons")
        .select(
            "id, slug, name_ko, name_hanja, name_en, birth_year, death_year, birth_place, "
            "summary, thumbnail, is_ai_generated, is_alive, is_published, is_deleted, "
            "follow_count, view_count"
        )
        .eq("is_deleted", False)
        .execute()
    )
    persons = {p["id"]: {**p, "era_tags": [], "field_tags": []} for p in persons_resp.data}

    if not persons:
        return []

    # person_tags -> tags join, paginated by Supabase's default 1000-row cap is fine here
    # (sillok currently has ~357 persons total, well under any limit).
    links_resp = client.table("person_tags").select("person_id, tags(type, name_ko)").execute()
    for link in links_resp.data:
        person_id = link["person_id"]
        tag = link.get("tags")
        if person_id not in persons or not tag:
            continue
        if tag["type"] == "ERA":
            persons[person_id]["era_tags"].append(tag["name_ko"])
        elif tag["type"] == "FIELD":
            persons[person_id]["field_tags"].append(tag["name_ko"])

    return list(persons.values())


def fetch_person_by_slug(slug: str) -> dict | None:
    for p in fetch_all_persons():
        if p["slug"] == slug:
            return p
    return None
