"""Constants for the Norish integration."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "norish"

GROCERY_SCAN_INTERVAL = timedelta(seconds=60)
PLAN_SCAN_INTERVAL = timedelta(minutes=10)
RECIPE_CACHE_TTL = timedelta(hours=1)

# Planned recipes that are loaded for the shopping list notes and sensors.
PLAN_DAYS_BACK = 7
PLAN_DAYS_AHEAD = 14

SLOTS = ("Breakfast", "Lunch", "Dinner", "Snack")
SLOT_NAMES_DE = {
    "Breakfast": "Frühstück",
    "Lunch": "Mittagessen",
    "Dinner": "Abendessen",
    "Snack": "Snack",
}
# Which meal is "the" meal of the day for the sensors and the image.
MAIN_SLOT_ORDER = ("Dinner", "Lunch", "Snack", "Breakfast")

WEEKDAYS_DE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")

SERVICE_IMPORT_RECIPE = "import_recipe"
SERVICE_PLAN_MEAL = "plan_meal"
SERVICE_IMPORT_TEXT = "import_recipe_text"
ATTR_TEXT = "text"
ATTR_FORCE_AI = "force_ai"
ATTR_URL = "url"
ATTR_DATE = "date"
ATTR_SLOT = "slot"
ATTR_RECIPE_ID = "recipe_id"
ATTR_TITLE = "title"
