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

## Live deployment

- URL: <https://forgeai-arcvka6z2mhbed5bkkkjsh.streamlit.app/>
- Creator: `vaanijindal223`
- Deployed from `master`, commit `65ceb84`, main file `streamlit_app.py`

## Verify the deployment

- Root and `/_stcore/health` both returned HTTP 200 on 2026-11-26. On Community
  Cloud the health route serves the Streamlit app shell rather than the literal
  `ok` returned by a local Streamlit server.
- Browser smoke test: sidebar runtime status showed `MOCK · qwen3.5:4b` and
  `API key: not configured`. A Factory run using an uploaded
  `returns_policy.txt`, brief and three intake answers completed with final
  score `0.981`, 3/3 answers consumed, and artifacts at
  `/mount/src/forgeai/runs/ui_20261126_140750_adeb10`.
- The hosted filesystem is ephemeral; run artifacts are available for the life
  of the container, not permanently stored.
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
