extends RefCounted
## The in-run perks (most come from the design doc's list).

const LIST := [
	{"id": "glass", "name": "Glass-Smooth Slope", "desc": "Loosened bugs slide 25% faster."},
	{"id": "landslide", "name": "Landslide Trigger", "desc": "Every 4th flick hits every bug on the slopes."},
	{"id": "quicksand", "name": "Quicksand Pocket", "desc": "Bugs climb 50% slower near the bottom."},
	{"id": "paralytic", "name": "Paralytic Toxin", "desc": "The burrow drag goes 40% faster."},
	{"id": "serrated", "name": "Serrated Jaws", "desc": "Sugar Ants die on the clamp, no drag."},
	{"id": "vampiric", "name": "Vampiric Liquefaction", "desc": "Eating heals 1 HP and clears all heat."},
	{"id": "silent", "name": "Silent Flick", "desc": "Flicks raise 60% less dust."},
	{"id": "static", "name": "Static Sand", "desc": "Every 5th flick knocks its bug loose."},
	{"id": "molten", "name": "Molten Grit", "desc": "Pill Bug shells crack in 3 taps, and beetle acid can't hurt you."},
	{"id": "echo", "name": "Echolocation Antennae", "desc": "Bugs on their way show their name before they reach the rim."},
	{"id": "carapace", "name": "Thick Carapace", "desc": "+2 max HP, and heal 2 now."},
]


static func choices(taken: Array, count: int) -> Array:
	var pool: Array = []
	for p in LIST:
		if not taken.has(p["id"]):
			pool.append(p)
	pool.shuffle()
	return pool.slice(0, count)


static func perk_name(id: String) -> String:
	for p in LIST:
		if p["id"] == id:
			return p["name"]
	return id
