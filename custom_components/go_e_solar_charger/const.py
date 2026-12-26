"""Constants for the go-e Solar Charger integration."""

DOMAIN = "go_e_solar_charger"

# --- shared (go-e connection) ---
CONF_GOE_HOST = "goe_host"
CONF_GOE_API_KEY = "goe_api_key"

# --- Zoe charge limit feature (frc = force charging off/on) ---
CONF_ZOE_SOC_ENTITY = "zoe_soc_entity_id"
CONF_ZOE_CHARGING_ENTITY = "zoe_charging_entity_id"
CONF_ZOE_CHARGING_ON_STATE = "zoe_charging_on_state"
CONF_ZOE_CAR_CONNECTED_ENTITY = "zoe_car_connected_entity_id"
CONF_ZOE_CAR_CONNECTED_ON_STATE = "zoe_car_connected_on_state"
CONF_ZOE_DEFAULT_LIMIT = "zoe_default_limit"
# Free-text display name for this car - shown in its entity names (e.g.
# "<name> Ladelimit") and wherever the cheap-grid-charging feature refers
# to it by name. "Auto" (-> "Auto Ladelimit") keeps every existing default
# entity name/slug unchanged for installations that don't set this.
CONF_ZOE_CAR_NAME = "zoe_car_name"

DEFAULT_ZOE_CHARGING_ON_STATE = "on"
DEFAULT_ZOE_CAR_CONNECTED_ON_STATE = "on"
DEFAULT_ZOE_CAR_NAME = "Auto"
DEFAULT_ZOE_LIMIT = 80
MIN_ZOE_LIMIT = 20
MAX_ZOE_LIMIT = 100

# --- PV-surplus push feature (ids = pPv/pGrid/pAkku, gated by Powerwall SoC) ---
CONF_PV_SOLAR_ENTITY = "pv_solar_entity_id"
CONF_PV_GRID_ENTITY = "pv_grid_entity_id"
CONF_PV_BATTERY_ENTITY = "pv_battery_entity_id"
CONF_PV_SOC_ENTITY = "pv_soc_entity_id"
CONF_PV_DEFAULT_THRESHOLD = "pv_default_threshold"
# The Powerwall itself sometimes exports well above this even while below
# its own SoC threshold (e.g. around midday in summer, to avoid sitting at
# 100 % too long) - in that case forward the real pPv/pGrid/pAkku values to
# go-e anyway instead of the zeroed safety values.
CONF_PV_EXPORT_OVERRIDE_THRESHOLD = "pv_export_override_threshold_w"

DEFAULT_PV_THRESHOLD = 50
MIN_PV_THRESHOLD = 0
MAX_PV_THRESHOLD = 100
DEFAULT_PV_EXPORT_OVERRIDE_THRESHOLD = 3100
MIN_PV_EXPORT_OVERRIDE_THRESHOLD = 0
MAX_PV_EXPORT_OVERRIDE_THRESHOLD = 20000
# go-e expects pPv/pGrid/pAkku to be refreshed at least every 5 seconds -
# if it doesn't see an update in time it assumes the PV-surplus source
# went away and pauses charging as a safety fallback. So we re-push on a
# timer with margin below that, on top of pushing immediately whenever a
# source sensor changes.
PV_PUSH_KEEPALIVE_INTERVAL_SECONDS = 4

# --- Direct Zoe/go-e charging control (alternative to the ids-push feature
# above): instead of handing pPv/pGrid/pAkku to go-e's own PV-surplus
# algorithm, this computes the target current (Amps) and phase count (1/3)
# itself and sets them directly via "amp"/"psm" - see pv_direct_logic.py /
# pv_direct_controller.py / goe_client.py. Offered as a switchable
# alternative (select.py's PvControlModeSelect), not a replacement - go-e's
# own documentation for phase-switching is inconsistent even in its own
# issue tracker (goecharger/go-eCharger-API-v2 #58, #30), so this needs
# verifying against the real charger, which is why every computed value is
# also exposed as a sensor attribute (see sensor.py's PvDirectStatusSensor).
CONF_PV_DIRECT_MAX_AMP = "pv_direct_max_amp"
DEFAULT_PV_DIRECT_MAX_AMP = 16
MIN_PV_DIRECT_MAX_AMP = 6
MAX_PV_DIRECT_MAX_AMP = 32

# go-e/vehicle hardware minimum - charging below this isn't possible at
# all, regardless of the configured max above.
PV_DIRECT_MIN_AMP = 6

# Mains voltage assumed for the Watts <-> Amps conversion (single EU phase).
PV_DIRECT_VOLTAGE_V = 230

# Margin (Watts) required before actually switching phase count, applied
# asymmetrically around the 3-phase minimum (min_amp * 3 * voltage) - see
# pv_direct_logic.py. Without a margin, hovering right at that boundary
# would flip phases back and forth on every evaluation.
PV_DIRECT_PHASE_SWITCH_HYSTERESIS_W = 400

# How often the current amp/phase/frc decision is re-applied even while it
# hasn't changed, mirroring tesla_controller.REASSERT_INTERVAL_SECONDS -
# guards against a manual override at the charger, or the car being
# unplugged and reconnected, silently drifting away from what this
# feature believes it last set.
PV_DIRECT_REASSERT_INTERVAL_SECONDS = 240

# Reported in practice: symmetric gap to the above - once this feature
# believes charging is already stopped (surplus dropped below the
# minimum), it never checked again whether go-e actually stopped drawing
# current, so a stop that silently didn't take effect (same family of
# issue as frc apparently reverting on its own) could pull grid power
# indefinitely with nothing re-sending "stop". Checked/retried far more
# often than the 240 s above (see pv_direct_controller.py) since this
# scenario actively costs money for as long as it goes unnoticed - a
# resent frc=Off is a plain, low-risk command, unlike psm.
PV_DIRECT_STOP_REASSERT_INTERVAL_SECONDS = 15

PV_CONTROL_MODE_SEND_VALUES = "send_values"
PV_CONTROL_MODE_DIRECT = "direct"
DEFAULT_PV_CONTROL_MODE = PV_CONTROL_MODE_SEND_VALUES

# go-e local API v2 "psm" (phaseSwitchMode) values. Moderate confidence
# only - go-e's own documentation disagrees with itself across sources on
# this key (see comment above) - defensively verified via goe_client._set()
# raising on a rejected value, and via the diagnostic sensor attributes.
PSM_AUTO = 0
PSM_FORCE_1_PHASE = 1
PSM_FORCE_3_PHASE = 2

# go-e local API v2 "car" (carState) values - unlike psm/nrg above, this
# enum is consistently documented across independent sources, so it's used
# to sanity-check the "assumed car draw" feedback in pv_direct_logic.py
# (see its module docstring): only CAR_STATE_CHARGING means current is
# actually flowing - Idle/WaitCar/Complete/Error/Unknown all mean it
# isn't, regardless of what amp/frc this feature last requested.
CAR_STATE_UNKNOWN = 0
CAR_STATE_IDLE = 1
CAR_STATE_CHARGING = 2
CAR_STATE_WAIT_CAR = 3
CAR_STATE_COMPLETE = 4
CAR_STATE_ERROR = 5

# --- Tesla charge gating feature (plain on/off switch, gated by the same
# Powerwall SoC/grid sensors already configured for the PV-surplus push
# feature above, reusing its *live* threshold - with its own, lower,
# grid-export override). The Tesla has its own solar-aware charging
# solution and its own charge limit (number.tesla_ladelimit) outside this
# integration's scope; all this feature does is start/stop it. ---
CONF_TESLA_SWITCH_ENTITY = "tesla_switch_entity_id"
CONF_TESLA_GRID_RELEASE_THRESHOLD = "tesla_grid_release_threshold_w"
# Free-text display name for this car - shown in its entity names (e.g.
# "<name> Ladesteuerung") and wherever the cheap-grid-charging feature
# refers to it by name. "Tesla" keeps every existing default entity
# name/slug unchanged for installations that don't set this.
CONF_TESLA_CAR_NAME = "tesla_car_name"

DEFAULT_TESLA_GRID_RELEASE_THRESHOLD = 1400
MIN_TESLA_GRID_RELEASE_THRESHOLD = 0
MAX_TESLA_GRID_RELEASE_THRESHOLD = 20000
DEFAULT_TESLA_CAR_NAME = "Tesla"

# --- Cheap-grid charging feature (skip PV, force-charge from the grid on
# days with a poor solar forecast, during the cheap price window) ---
CONF_CHEAP_FORECAST_ENTITY = "cheap_forecast_entity_id"
CONF_CHEAP_PRICE_ENTITY = "cheap_price_entity_id"
CONF_CHEAP_GOE_PV_SWITCH_ENTITY = "cheap_goe_pv_switch_entity_id"
CONF_CHEAP_FORECAST_THRESHOLD = "cheap_forecast_threshold_kwh"
CONF_CHEAP_PRICE_THRESHOLD = "cheap_price_threshold_ct"

DEFAULT_CHEAP_FORECAST_THRESHOLD = 30
MIN_CHEAP_FORECAST_THRESHOLD = 0
MAX_CHEAP_FORECAST_THRESHOLD = 100
# Between the two-tier price values a typical fixed off-peak tariff (e.g.
# Octopus Go-style) swings between - just needs to sit clearly between the
# cheap and expensive rate, exact value doesn't matter and is adjustable.
DEFAULT_CHEAP_PRICE_THRESHOLD = 20
MIN_CHEAP_PRICE_THRESHOLD = 0
MAX_CHEAP_PRICE_THRESHOLD = 100

# The Powerwall can charge itself from the grid too (up to its own
# hardware limit, e.g. 13.5 kW) - while it draws more than this, only one
# of the two forced-charging cars may run at a time.
CONF_CHEAP_POWERWALL_CHARGE_THRESHOLD = "cheap_powerwall_charge_threshold_w"
DEFAULT_CHEAP_POWERWALL_CHARGE_THRESHOLD = 200
MIN_CHEAP_POWERWALL_CHARGE_THRESHOLD = 0
MAX_CHEAP_POWERWALL_CHARGE_THRESHOLD = 15000

# Which car keeps charging when the Powerwall itself is charging and only
# one may run - a live-adjustable select entity (see select.py), not part
# of the config flow. The actual option labels are built per config entry
# from each car's (possibly customized, see CONF_ZOE_CAR_NAME/
# CONF_TESLA_CAR_NAME above) display name - see
# CheapGridChargingController.priority_option_zoe_first/_tesla_first in
# cheap_controller.py. These two constants are what that computation
# yields for installations that leave both cars at their default names -
# kept here for tests/reference, not read by the controller itself.
CHEAP_PRIORITY_AUTO_FIRST = f"{DEFAULT_ZOE_CAR_NAME} zuerst"
CHEAP_PRIORITY_TESLA_FIRST = f"{DEFAULT_TESLA_CAR_NAME} zuerst"

# Fixed daily time (local) at which "is tomorrow a low-solar day" gets
# latched from the forecast sensor's current reading. Needs to be well
# before midnight: forecast integrations typically roll their "tomorrow"
# slot forward to the next day right at midnight, at which point the same
# sensor stops describing the day this decision is actually for.
CHEAP_FORECAST_EVAL_HOUR = 20
CHEAP_FORECAST_EVAL_MINUTE = 30

# go-e local API v2 "frc" (forceState) values - see
# https://github.com/goecharger/go-eCharger-API-v2
FRC_NEUTRAL = 0  # let go-e's own charging logic decide
FRC_OFF = 1  # force charging off, regardless of what the normal logic wants
FRC_ON = 2  # force charging on, regardless of PV surplus or amp settings

# --- Load balancing (load_controller.py): limits what the other features may
# draw through the go-e. Off by default. ---
CONF_LOAD_OTHER_AMP_ENTITY = "load_other_amp_entity_id"
CONF_LOAD_OTHER_POWER_ENTITIES = "load_other_power_entity_ids"
MAX_LOAD_LIMIT_AMP = 125
DEFAULT_LOAD_LIMIT_AMP = 0  # 0 = not entered, connection limit inactive
MAX_LOAD_PHASE_MARGIN_AMP = 63
DEFAULT_LOAD_PHASE_MARGIN_AMP = 10
LOAD_INTERVAL_SECONDS = 10
# Shares while both cars charge (10 A + 8 A on three phases = 12.4 kW).
DEFAULT_LOAD_GOE_SHARE_AMP = 10
DEFAULT_LOAD_OTHER_SHARE_AMP = 8
MAX_LOAD_SHARE_AMP = 16
# A wallbox counts as charging above this (standby is a few Watts).
LOAD_CHARGING_W = 500
# Lowering and stopping happen at once, the way back up is slow so that the
# charger (and its contactor) doesn't follow every cloud or kettle.
LOAD_RAISE_DELAY_SECONDS = 60
LOAD_RESUME_DELAY_SECONDS = 120
LOAD_OVERDRAW_SECONDS = 30
LOAD_RESEND_SECONDS = 30
# Readings change on every tick. Without a new decision they are shown (and
# written to the database) only this often.
LOAD_REFRESH_SECONDS = 60

PLATFORMS = ["number", "switch", "sensor", "button", "select"]

SIGNAL_LOAD_STATUS_UPDATE = f"{DOMAIN}_load_status_update"
SIGNAL_ZOE_STATUS_UPDATE = f"{DOMAIN}_zoe_status_update"
SIGNAL_PV_STATUS_UPDATE = f"{DOMAIN}_pv_status_update"
SIGNAL_PV_DIRECT_STATUS_UPDATE = f"{DOMAIN}_pv_direct_status_update"
SIGNAL_CHEAP_STATUS_UPDATE = f"{DOMAIN}_cheap_status_update"
SIGNAL_TESLA_STATUS_UPDATE = f"{DOMAIN}_tesla_status_update"
