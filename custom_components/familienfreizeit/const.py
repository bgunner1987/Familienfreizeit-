"""Shared integration constants; no backend code outside this directory is needed."""

from homeassistant.const import Platform

DOMAIN = "familienfreizeit"
VERSION = "0.6.0"
# Older backends lack the separate Saturday/Sunday lists the card is built on.
MIN_BACKEND_VERSION = "0.5.0"
PLATFORMS = [Platform.BUTTON, Platform.SELECT, Platform.SENSOR]
STATIC_URL = "/familienfreizeit-static"
ASSET_URL = f"{STATIC_URL}/familienfreizeit.js?v={VERSION}"
CONF_URL = "backend_url"
CONF_SECRET = "service_secret"
CONF_HOME_ZONE = "home_zone"
CONF_WEATHER = "weather_entity"
CONF_MODE = "mode"
DEFAULT_HOME_ZONE = "zone.home"
DEFAULT_MODE = "with_child"
