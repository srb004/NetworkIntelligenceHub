"""One-off check that the OpenAI key in the repo-root .env works for chat AND embeddings.

Where this sits in the flow:
    repo-root .env -> [this script] -> OpenAI API (one tiny embedding call + one tiny chat call)

What it does:
    Reads NIH_LLM_API_KEY, NIH_LLM_MODEL and NIH_EMBEDDING_MODEL from the repo-root .env
    (parsed directly, so it works no matter which folder you run it from), then makes one
    very small request to each model. It NEVER prints the key -- only pass/fail, the model
    names, and the embedding vector length.

How to run (from the repo root):
    cd backend && uv run python ../scripts/check_openai_key.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from openai import AzureOpenAI, OpenAI

# The .env lives at the repo root, one level above this scripts/ folder.
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def read_env(path: Path) -> dict[str, str]:
    """Parse simple KEY=value lines, ignoring blank lines and trailing # comments."""
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.split(" #", 1)[0].strip().strip('"').strip("'")
        values[key.strip()] = value
    return values


def main() -> int:
    """Run the two checks and return a process exit code (0 = all good)."""
    # Step 1 - Load settings from .env without ever echoing the secret.
    if not ENV_PATH.exists():
        print(f"FAIL: no .env found at {ENV_PATH}")
        return 1
    env = read_env(ENV_PATH)
    api_key = env.get("NIH_LLM_API_KEY", "")
    chat_model = env.get("NIH_LLM_MODEL", "gpt-5-mini")
    embed_model = env.get("NIH_EMBEDDING_MODEL", "text-embedding-3-small")
    if not api_key:
        print("FAIL: NIH_LLM_API_KEY is empty in .env")
        return 1
    print(f"Key found (length {len(api_key)}, starts with '{api_key[:3]}...').")

    # Step 1b - Pick the client: Azure OpenAI (key + endpoint + deployment names) or openai.com.
    provider = env.get("NIH_LLM_PROVIDER", "openai")
    client: OpenAI
    if provider == "azure_openai":
        endpoint = env.get("NIH_AZURE_OPENAI_ENDPOINT", "")
        api_version = env.get("NIH_AZURE_OPENAI_API_VERSION", "2024-10-21")
        if not endpoint:
            print("FAIL: NIH_LLM_PROVIDER=azure_openai but NIH_AZURE_OPENAI_ENDPOINT is empty")
            return 1
        # On Azure, `model=` must be the DEPLOYMENT name you created in the Azure portal.
        chat_model = env.get("NIH_AZURE_OPENAI_CHAT_DEPLOYMENT", chat_model)
        embed_model = env.get("NIH_AZURE_OPENAI_EMBEDDING_DEPLOYMENT", embed_model)
        client = AzureOpenAI(
            api_key=api_key, azure_endpoint=endpoint, api_version=api_version, timeout=30
        )
        print(f"Provider: Azure OpenAI at {endpoint} (api_version {api_version})")
    else:
        client = OpenAI(api_key=api_key, timeout=30)
        print("Provider: openai.com")
    ok = True

    # Step 2 - Embedding check (needed for M4 knowledge search).
    try:
        emb = client.embeddings.create(model=embed_model, input="router queue drops under load")
        print(f"PASS embeddings: model={embed_model}, vector length={len(emb.data[0].embedding)}")
    except Exception as exc:  # noqa: BLE001 - one-off diagnostic, show the reason
        ok = False
        print(f"FAIL embeddings: model={embed_model} -> {type(exc).__name__}: {exc}")

    # Step 3 - Chat check (needed for M5 agents).
    try:
        resp = client.chat.completions.create(
            model=chat_model,
            messages=[{"role": "user", "content": "Reply with the single word: ok"}],
        )
        print(f"PASS chat: model={chat_model}, reply={resp.choices[0].message.content!r}")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"FAIL chat: model={chat_model} -> {type(exc).__name__}: {exc}")

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
