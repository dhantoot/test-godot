# Body Shape Editor

A Windows tool that measures a character's body at the 22 width bands of the
PLUS HEROES body width map and reshapes each band to the width you set.

## Two ways to use it

1. **Before Mixamo:** open the Tripo model (GLB, OBJ or FBX), set the widths,
   then **Export Mixamo zip** and upload that zip to mixamo.com.
2. **After Mixamo:** open the rigged FBX from Mixamo, set the widths, then
   **Export** an FBX. The skeleton, skin weights, UVs, materials and animation
   stay; only the vertex positions change, and the joints the reshape moves
   (hips, legs, shoulders) move with it, so the rig still bends in the right
   places.

**Compress** (optional, right after opening a Tripo GLB) makes a light copy,
about 26,500 triangles by default, with the texture baked onto new UVs, and
opens it. Change the target and texture size in **Settings** (kept between
runs). It's off for a model that already has a skeleton.

**Auto-rig** adds Mixamo's Standard 65-bone skeleton to a model that has none,
when you can't use Mixamo.

Every export gets a dated name: `<model>_<reshaped|rigged|mixamo|lowpoly>_<YYYY-MM-DD_HHMM>`.

## How it measures

The model is drawn as a front silhouette scaled to 2045 px tall, the same as
the width map. Each band is a pixel row at its Y % of height from the head
top. Rows 1-4 measure across everything; rows 5-21 leave the arms out
(found from the rig's arm weights, or from the silhouette if there is no
rig). Rows 13-21 are per leg, and row 22 is the distance between the foot
centres. The waist is the narrowest row between 31 % and 39 %.

A rigged model in T-pose has its arms lowered to 45° (adjustable) for
measuring only, like the A-pose in the map. The file keeps its own pose.

## How it reshapes

Rows 1-12 scale sideways around the body's centre line, rows 13-21 scale each
leg around its own centre line, and row 22 moves the feet apart or together.
Between bands the scale follows a smooth curve, so there are no ridges. Depth
(front to back) follows the width by the **Depth follows width** amount.
Arms are not squashed: they move sideways with their shoulder. **Fit exactly
to targets** re-measures and corrects until every band hits its target.

Presets load a whole column of the map (BASE, G1, DVYRE, SELENE, VESPRA
TUNED, CINDRA, LYRENA TUNED) as targets.

## Command line

```
BodyShapeEditor.exe model.fbx
BodyShapeEditor.exe --reshape in.fbx out.fbx --preset "VESPRA TUNED"
BodyShapeEditor.exe --reshape tripo.glb mixamo.zip --preset G1
BodyShapeEditor.exe --selftest report.json
```

## Building

`pip install -r requirements.txt pyinstaller`, then run `main.py`, or let the
`build-body-editor.yml` workflow build the exe on a Windows runner.
