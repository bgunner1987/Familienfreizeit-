"""Shared integration constants; no backend code outside this directory is needed."""

DOMAIN = "familienfreizeit"
VERSION = "0.5.1"
PLATFORMS = ["sensor", "button", "select"]
ASSET_URL = f"/familienfreizeit-static/familienfreizeit.js?v={VERSION}"
CONF_URL = "backend_url"
CONF_SECRET = "service_secret"
