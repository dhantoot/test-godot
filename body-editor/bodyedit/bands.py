"""The 22 width bands from the PLUS HEROES + G1 + BASE body width map.

Widths are in pixels for a figure scaled to 2045 px tall, measured on the
front-view silhouette. Rows 1-12 measure the whole figure across; rows 5-21
leave the arms out; rows 13-21 are per leg ("each"); row 22 is the distance
between the two foot centres.
"""
REF_HEIGHT = 2045

# (number, name, y % of height from the head top, kind)
#   kind: "torso" = across the body, "leg" = each leg, "feet" = centre to centre
BANDS = [
    (1, "Head width (hair volume)", 4.5, "torso"),
    (2, "Cheek width", 7.5, "torso"),
    (3, "Neck width", 12.5, "torso"),
    (4, "Shoulder width", 18.5, "torso"),
    (5, "Bust width", 24.5, "torso"),
    (6, "Underbust width", 29.0, "torso"),
    (7, "Waist (narrowest 31-39%)", None, "torso"),
    (8, "Navel width", 37.3, "torso"),
    (9, "Hip width - mid-belt", 40.0, "torso"),
    (10, "Hip width", 44.0, "torso"),
    (11, "Hip width", 47.0, "torso"),
    (12, "Widest hip / thigh line", 50.0, "torso"),
    (13, "Upper thigh width (each)", 53.5, "leg"),
    (14, "Thigh width (each)", 58.0, "leg"),
    (15, "Above-knee width (each)", 62.0, "leg"),
    (16, "Knee width (each)", 69.5, "leg"),
    (17, "Below-knee width (each)", 73.0, "leg"),
    (18, "Widest calf width (each)", 78.0, "leg"),
    (19, "Lower-calf width (each)", 83.0, "leg"),
    (20, "Ankle width (each)", 91.5, "leg"),
    (21, "Front-foot width (each)", 99.0, "leg"),
    (22, "Foot centre-to-centre", 99.0, "feet"),
]
WAIST_RANGE = (31.0, 39.0)
ARMS_INCLUDED = {1, 2, 3, 4}

PRESET_NAMES = ["BASE", "G1", "DVYRE", "SELENE", "VESPRA TUNED", "CINDRA", "LYRENA TUNED"]
_COLUMNS = {
    1: [176, 239, 199, 208, 226, 220, 242],
    2: [163, 264, 217, 228, 260, 258, 304],
    3: [105, 247, 239, 252, 316, 280, 234],
    4: [472, 339, 349, 377, 356, 445, 380],
    5: [320, 262, 292, 300, 292, 311, 281],
    6: [319, 254, 315, 318, 254, 332, 271],
    7: [275, 239, 249, 262, 215, 221, 251],
    8: [320, 297, 265, 266, 301, 316, 299],
    9: [370, 337, 308, 324, 351, 365, 337],
    10: [400, 384, 377, 370, 401, 397, 384],
    11: [424, 397, 395, 393, 422, 419, 397],
    12: [434, 401, 401, 394, 421, 418, 401],
    13: [199, 178, 174, 175, 196, 165, 178],
    14: [171, 150, 136, 148, 161, 134, 150],
    15: [149, 128, 110, 131, 134, 116, 128],
    16: [142, 113, 96, 117, 114, 129, 112],
    17: [129, 112, 111, 129, 124, 140, 112],
    18: [129, 114, 94, 130, 127, 118, 114],
    19: [103, 88, 66, 92, 95, 85, 88],
    20: [64, 66, 63, 64, 78, 88, 66],
    21: [111, 106, 98, 128, 113, 128, 155],
    22: [228, 300, 314, 330, 319, 318, 315],
}
# Waist height (Y %) each hero measured at
WAIST_Y = [31.0, 32.8, 36.6, 36.2, 32.8, 31.7, 32.2]

PRESETS = {name: {n: _COLUMNS[n][i] for n in _COLUMNS} for i, name in enumerate(PRESET_NAMES)}


def band(n):
    return BANDS[n - 1]
