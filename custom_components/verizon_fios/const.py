"""Constants for Verizon FiOS Router integration."""

DOMAIN = "verizon_fios"
NAME = "Verizon FiOS Router"

# Config flow
CONF_ROUTER_URL = "router_url"
DEFAULT_ROUTER_URL = "https://192.168.1.1"

# The integration for the CHR30A, which has a different web API
CHR30A_INTEGRATION_URL = "https://github.com/Kombuchelada/ha-verizon-fios-router"

# Default update interval - 4 hours (14400 seconds). Users can change it in the
# options flow (Configure); this is what they get if they never do.
UPDATE_INTERVAL = 14400

# Options flow: poll interval in minutes
CONF_UPDATE_INTERVAL = "update_interval"
DEFAULT_UPDATE_INTERVAL_MINUTES = UPDATE_INTERVAL // 60
# Lower bound so a short interval can't hammer the router
MIN_UPDATE_INTERVAL_MINUTES = 5
MAX_UPDATE_INTERVAL_MINUTES = 1440
