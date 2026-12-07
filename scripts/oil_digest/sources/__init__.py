from . import uani

# name -> collector; names are also the keys of schedule.WINDOWS
REGISTRY = {
    "uani_monthly": uani.collect_monthly,
    "uani_updates": uani.collect_updates,
}
ALIASES = {"uani": ["uani_monthly", "uani_updates"]}
