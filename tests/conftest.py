import os

# Tests must not send spans to the Phoenix configured in a developer's .env.
# Environment variables take precedence over .env in pydantic-settings.
os.environ["PHOENIX_ENDPOINT"] = ""
