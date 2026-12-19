# Real-time scene refresh record

This note identifies the areas, techniques, model dimensions, and validation used for the refreshed 007 and six-array interactive scenes.

| Scene element | Visual basis | Application |
|---|---|---|
| PV module / half-cell grid | [LONGi Hi-MO 7 technical data](https://www.longi.com/en/products/modules/hi-mo-7/); official specification lists a 2,278 × 1,134 mm module and 144 half-cell layout. | Six 2.278 m module widths and two 1.134 m tilted rows inform each illustrative table. Cell, glass, and module spacing are still rendered geometry, not a supplied as-built bill of materials. |
| Industrial inspection aircraft | [DJI Matrice 350 RTK specifications](https://enterprise.dji.com/matrice-350-rtk/specs), including an 895 mm motor-axis wheelbase. | Original procedural four-arm aircraft with coaxial inspection-camera housings and separately rotating propellers. Proportions are consistent with a roughly 0.9 m class aircraft. This is not an M350 CAD replica or a confirmed fleet type. |
| Flight shelter and moving dispatch | [DJI Dock 2 specifications](https://enterprise.dji.com/dock-2/specs). | Original deployable roof, touch-down circle, vehicle dispatch, and mobile-nest model. The mobile vehicle, its dimensions, and interaction remain illustrative. It is not an actual DJI Dock product replica. |
| Desert ground | [Poly Haven Sand 03](https://polyhaven.com/a/sand_03). | Compressed CC0 diffuse texture with kilometre-scale variation, fine surface breakup, six service lanes, and deterministic low-lying scrub. The local planning grid alone controls elevation. |

The 007 command replay and six-array planner use separate coordinate frames and data sets. The six-array viewer gets its elevations and active flight positions from the existing site and mission APIs. It displays six simulated 150 × 100 m arrays, an illustrative 10 × 8 table pattern per array, and simulated U01/U02 docks. The planner may have no available routes, in which case both aircraft remain grounded. The 007 replay derives aircraft and mobile-support positions from its existing sortie waypoints, vehicle routes, and demonstration clock. Camera poses, apparent aircraft enlargement, landing clearances, and rendered rotor blur are display treatments.

Nothing in these models calibrates a real thermal sensor, confirms module-level inventory, establishes surveyed site boundaries or terrain, controls a drone, establishes current vehicle identity, or determines whether a real route is safe. They are for preview, demonstration, and design discussion.

### Rebuild and check

```powershell
python -B backend/tools/build_scene_glb.py
python -B -m unittest backend.test_scene_glb
cd web
npm test
npm run check
$env:TEMP="$pwd/.build-tmp"; $env:TMP=$env:TEMP; npm run build
cd ../command
node build.cjs
```
