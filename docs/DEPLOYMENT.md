# Streamlit Community Cloud deployment

ForgeAI is deployed as a single Streamlit app. The repository entrypoint is
`streamlit_app.py`, which selects the deterministic `mock` backend by default so
the public free-tier app does not depend on a local Ollama server or an API key.
Any `FORGEAI_BACKEND` value supplied by the platform still takes precedence.

## Target

- Repository: `https://github.com/vaanijindal223/forgeAI`
- Branch: `master`
- Main file path: `streamlit_app.py`
- Python version: 3.11 (select under **Advanced settings** in Streamlit Cloud)
- Dependencies: repository-root `requirements.txt`
- Secrets: none required for the `mock` backend

## Deploy

1. Push `master` to the GitHub repository above.
2. Sign in at <https://share.streamlit.io> with the GitHub account that owns the
   repository.
3. Select **Create app** → **Yup, I have an app**.
4. Enter the repository, branch `master`, and main file path `streamlit_app.py`.
5. Under **Advanced settings**, choose Python 3.11. Leave **Secrets** empty for
   the public mock demo.
6. Select **Deploy**.

Streamlit Cloud rebuilds the app automatically after each push to `master`.

## Verify the deployment

- App health: `GET https://<app>.streamlit.app/_stcore/health` returns `ok`.
- UI smoke test: open the app; the sidebar runtime status should show
  `MOCK · mock`. Run **Factory → Prepare intake → Run factory** with a short
  brief and a small document; a fresh `runs/ui_...` directory and scorecard
  should appear in **Run history**.
- Artifact verifier can be run locally against any downloaded run directory:

```powershell
python scripts/verify_artifacts.py --run runs/<ui_run>
```

## Optional: real model later

Root-level Streamlit secrets are exposed as environment variables, so no code
change is needed. To switch the hosted app to a remote OpenAI-compatible model,
add these keys in the Streamlit Cloud **Secrets** field:

```toml
FORGEAI_BACKEND = "openai_compat"
FORGEAI_MODEL = "your-model-name"
FORGEAI_API_BASE = "https://your-provider.example/v1"
FORGEAI_API_KEY = "your-secret-key"
```

Never commit `.streamlit/secrets.toml` or a `.env` file. Both are ignored by
Git. The sidebar reports only whether a key is configured, never its value.

## Free-tier notes

Community Cloud apps may sleep when idle and wake on the next request. The
first load after wake can take longer. The deterministic mock backend keeps the
public demo usable without paid inference or external credentials.
