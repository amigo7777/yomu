"""Клиенты модели для обогащения. Возвращают функцию complete(system, user, max_tokens) -> str."""
from ..config import settings


def model_name() -> str:
    if settings.enrich_provider == "claude":
        return settings.enrich_model or settings.anthropic_model
    return settings.enrich_model or "local"


def make_complete():
    if settings.enrich_provider == "claude":
        if not settings.anthropic_api_key:
            raise RuntimeError("Не задан ANTHROPIC_API_KEY (добавьте в .env)")
        from anthropic import Anthropic

        client = Anthropic(api_key=settings.anthropic_api_key, max_retries=4)
        model = model_name()

        def complete(system: str, user: str, max_tokens: int) -> str:
            r = client.messages.create(
                model=model, max_tokens=max_tokens, temperature=0, system=system,
                messages=[{"role": "user", "content": user}],
            )
            return "".join(b.text for b in r.content if b.type == "text")

        return complete

    if settings.enrich_provider == "openai":
        import httpx

        url = settings.enrich_base_url.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {settings.enrich_api_key}"} if settings.enrich_api_key else {}
        http = httpx.Client(timeout=300)

        def complete(system: str, user: str, max_tokens: int) -> str:
            r = http.post(url, headers=headers, json={
                "model": model_name(), "max_tokens": max_tokens, "temperature": 0,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            })
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"] or ""

        return complete

    raise RuntimeError(f"Неизвестный ENRICH_PROVIDER: {settings.enrich_provider}")
