"""Constants for the KMSdeco integration."""
DOMAIN = "kmsdeco"
VERSION = "0.5.0"

CONF_ADAPTER = "adapter"
CONF_GROUPS = "groups"
CONF_DURATION = "duration"
CONF_INTERVAL = "interval"

DEFAULT_NAME = "Kerstverlichting"
DEFAULT_GROUPS = ["1"]
DEFAULT_DURATION = 1000  # ms, same burst as the app
DEFAULT_INTERVAL = 100  # ms, same as the app (faster delays on/off until the burst ends)
MIN_DURATION = 300  # ms on air before a newer command may take over

MAX_QUEUE = 8
