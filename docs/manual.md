# CymaRoom manual (v0.15)

Calculates T20, T30, EDT, C50, C80, D50, Ts, G, SPL, LF, LG and echograms per octave, from 63 Hz.

## Installed program
- Start CymaRoom from the Start menu. It opens in its own window (Microsoft Edge without tabs). Closing the window
  ends the program and stops a running calculation.
- The open project, its results and the PDF reports are kept in `%LOCALAPPDATA%\CymaRoom`. Use "Save project" to
  keep a project where you want it. Uninstalling does not delete that folder.
- To bring over work from a CymaRoom or Kyma folder, save the project there and open the file here.

## Running from the source on Windows
1. Install Python 3.12 or 3.13 from python.org.
2. Unzip and double-click `start.bat`. The first run downloads the libraries.
3. The settings open in the browser. Everything runs locally on your computer. The version is shown at the top left.
4. If the IngeTrazo plugin is installed, `start.bat` also brings it up to this version. Restart IngeTrazo afterwards.

Without the window: `python run.py example.json --check`, `python run.py example.json`, `python validate.py`.

## IngeTrazo plugin
1. Put the CymaRoom folder in its permanent place and run `install_ingetrazo_plugin.bat`.
2. Restart IngeTrazo. The panel "Acoustic materials (CymaRoom)" appears on the right.
3. Choose position, category and material, select faces, then "Paint selection" (or use "Bucket").
4. "Analyse in CymaRoom" opens the model with its materials already assigned.

- Every material has its own colour, shown in the list, in the table and on both sides of its faces.
- "Bucket" stays on until you press it again. Each click paints the face under the cursor with the material and
  position chosen at that moment, also inside closed groups and over any material the face had.
- In the table "In the model", click a row and use "Change material..." (all its faces take another material),
  "Remove" (its faces become empty), "Parameters..." or "Rename...". The same commands are on the right mouse
  button, and Del removes. Each is undone in one step.
- "Paint selection" also paints all the faces inside selected groups. Copies of a component change together.
- After the first material, surfaces without acoustic material turn magenta (tick box "Highlight surfaces
  without acoustic material"; needs IngeTrazo 0.6.6). They are also the bold EMPTY rows of the table, and
  "Select empty" selects them. The magenta is only a display aid and is not saved.
- Tested with IngeTrazo 0.5.7 to 0.6.6. The magenta marking needs 0.6.6; before that, use "Select empty".
- Errors appear in red in the panel and in `cymaroom_errors.log`, in the plugin folder.
- Models painted with earlier versions: Extensions > CymaRoom > "Update material colours", once.
- Acoustic data is saved inside the .igz file.
- α is calculated from the dimensions: Miki for porous layers, Maa for round holes, the equivalent formula
  for slots, mass-spring for membranes. Random incidence 0-90 degrees, averaged over each octave.
- The σ values of the built-in materials are indicative: enter the manufacturer's value. At 63 Hz and with
  high σ, the Miki model is outside its range of validity (f/σ < 0.01).
- Tabulated α values and all s values are typical figures, not product measurements. Tables give no value
  at 63 Hz, so the 125 Hz value is used.
- The solver uses α and s, not the phase of the impedance.
- Your own materials: `%APPDATA%\cymaroom\library.json`, shared by IngeTrazo and CymaRoom.
- The plugin (folder `ingetrazo`) is GPL-3.0-or-later, like IngeTrazo.

## Model from SketchUp or a file
- Export to OBJ or DAE. DAE states units and vertical axis; with OBJ, check them in the window. STL has no
  materials. SKP is not read directly.
- In the window: Geometry > Model from file. Check the dimensions and assign the materials.
- Give each acoustically different surface its own material in the model.
- The room must be closed around the source. Close openings with a surface that has α = 1.
- Thin panels (a single face) are allowed and count on both sides.
- Remove furniture and details smaller than a few centimetres. Represent their effect with s.
- Coordinates are measured from the minimum corner of the model.
- Slanted and curved surfaces are approximated in steps, with area and volume corrected. The grid is refined
  automatically at 63-250 Hz.

## Map surfaces
- Every cube of the calculation grid that the surface cuts is a receiver of its own, and takes the colour of its value. The
  parameters have the same definitions as for the receivers.
- Up to 100 000 cubes per octave are calculated, on all the surfaces together. Beyond that, one cube in every 2 x 2, 3 x 3
  and so on is calculated and shown as a larger square. The caption of each map says which.
- The cubes differ between octaves, because each octave has its own grid: large at 63 Hz, a few centimetres at 500 Hz.
- With the diffusion method the map has larger squares, and no LF or LG.
- The energy is added up in steps of 1, 2.5 or 5 ms, depending on the memory needed. This affects EDT most: with 5 ms steps
  it can differ from a receiver at the same place by a few hundredths of a second.
- Very close to a source the values describe the direct sound and not the room.
- A face of the model: its distance is measured into the room. If the model changes, the face may have to be chosen again.
- Faces with the material "Map surface" (IngeTrazo plugin, or the list of model materials) are taken out of the room before
  the calculation. Faces in different planes make separate maps.
- Automatic colour scale: from the 2nd to the 98th percentile of the maps shown.
- Maps are calculated for every octave. In the report window, tick the parameters and octaves, surfaces and sources that you
  want in the PDF. A click on an octave or a parameter ticks or clears its whole column or row.

## Saving a project
- "Save project" at the top of the window (or Ctrl+S) writes one `.cymaroom` file with the settings, materials,
  points, 3D model, results and report details. Chrome and Edge ask where to save it; Firefox puts it in the
  downloads folder. "Open project" brings everything back, results included, without calculating again.
  Files from before 0.12 (`.kymaproj`) open too.
- PDF files and your logo are not inside it. The IngeTrazo drawing is saved separately, as .igz.

## PDF report
- After a calculation, press "PDF report" at the top of the window, fill in the details and press "Create PDF report".
- It contains a cover, summary, room drawings, materials, results by octave and by position, echograms and
  decay curves (optional), and the method with its limits.
- It always describes the last completed calculation, with the materials used in it. After changing the
  settings, calculate again.
- Mid-frequency values are the average of 500 and 1000 Hz. If the two were calculated with different methods,
  only the wave-based octave is used, and the report says so.
- The PDF is also saved in `project_results`. A new calculation deletes that folder's old results and reports.
- Author, company and logo are kept in `%APPDATA%\cymaroom`.

## Octaves
- 63 to 500 Hz: `wave` (normally), `diffusion` or `off`. Diffusion has no room modes, so below the Schroeder frequency its
  values are only a rough indication. The program and the report say so.
- 1000, 2000 and 4000 Hz: `wave`, `diffusion`, or `off`.
- `auto`: wave if it fits in memory and takes up to `auto_max_hours` per source, otherwise diffusion.
- `ppw_high`: 10 is the normal grid; 7 is about 4 times faster but less accurate.
- Diffusion ignores s and underestimates RT when absorption is uneven. No LF or LG.

## Project file (JSON)
- `high_bands`: the method of each octave. If 63 to 500 Hz are missing, they use `wave`.
- Values per material and `Lw` are for the octaves 63, 125, 250, 500, 1000, 2000, 4000 Hz.
- `alpha`: random incidence. Values above 0.95 are limited to 0.95.
- `scattering`: 0 to 1 (limited to 0.95).
- Surfaces: x0, x1, y0, y1, floor, ceiling. Points in m from the corner (0, 0, 0).
- `maps`: list of map surfaces. `kind` is `x`, `y`, `z` (with `at` in m) or `face` (with `face` and the distance `at`).
- Results CSV uses semicolons and decimal commas, for Excel with Greek regional settings.

## Assumptions
- FDTD, 10 points (or `ppw_high`) per wavelength at the upper edge of each octave, each octave solved separately.
- Locally reacting walls with a real admittance.
- Scattering: patches of side λ/2 with depth 0 or D. s = (kD)^2 / (1 + (kD)^2).
- Air absorption to ISO 9613-1. G relative to 10 m in free field. SPL = Lw + G - 31.
- LF, LG: figure-of-eight, horizontal, perpendicular to the source-receiver line. At a pressure node LF can
  exceed 1.
- The source is a zero-phase octave pulse, not a certified IEC 61260 filter.

## References
Publications that describe the methods, formulas and definitions used in CymaRoom.

**Wave method**

1. Bilbao, S. (2013). Modeling of complex geometries and boundary conditions in finite difference/finite volume time
   domain room acoustics simulation. *IEEE Transactions on Audio, Speech, and Language Processing*, 21(7), 1524-1533.
   https://doi.org/10.1109/TASL.2013.2256897

**Diffusion method**

2. Valeau, V., Picaut, J., & Hodgson, M. (2006). On the use of a diffusion equation for room-acoustic prediction.
   *J. Acoust. Soc. Am.*, 119, 1504-1513.
3. Jing, Y., & Xiang, N. (2008). On boundary conditions for the diffusion equation in room-acoustic prediction: Theory,
   simulations, and experiments. *J. Acoust. Soc. Am.*, 123(1), 145-153. https://doi.org/10.1121/1.2805618

**Absorbers**

4. Miki, Y. (1990). Acoustical properties of porous materials - Modifications of Delany-Bazley models.
   *J. Acoust. Soc. Jpn. (E)*, 11(1), 19-24. https://doi.org/10.1250/ast.11.19 (porous layers)
5. Maa, D.-Y. (1998). Potential of microperforated panel absorber. *J. Acoust. Soc. Am.*, 104(5), 2861-2866.
   https://doi.org/10.1121/1.423870 (round holes)
6. Nesterov, V. S. (1941). Experimental study of the conductance of a circular hole, in a partition across a tube.
   *Proceedings of the USSR Academy of Sciences*, 31, 879-882. (end correction of round holes, as cited in 7)
7. Jaouen, L., & Chevillotte, F. (2018). Length correction of 2D discontinuities or perforations at large wavelengths and
   for linear acoustics. https://arxiv.org/abs/1804.09391
8. Smits, J. M. H., & Kosten, C. W. (1951). Sound absorption by slit resonators. *Acustica*, 1, 114-122.
   (end correction of slots)

**Room acoustic parameters**

9. ISO 3382-1:2009. Acoustics - Measurement of room acoustic parameters - Part 1: Performance spaces.
10. ISO 3382-2:2008. Acoustics - Measurement of room acoustic parameters - Part 2: Reverberation time in ordinary rooms.
    (Annex B: curvature C and non-linearity ξ)
11. ISO 9613-1:1993. Acoustics - Attenuation of sound during propagation outdoors - Part 1: Calculation of the absorption
    of sound by the atmosphere.
12. IEC 61260-1:2014. Electroacoustics - Octave-band and fractional-octave-band filters - Part 1: Specifications.
    (for comparison only: the octave pulse of CymaRoom is not certified to it)
13. Schroeder, M. R. (1965). New method of measuring reverberation time. *J. Acoust. Soc. Am.*, 37(3), 409-412.
    https://doi.org/10.1121/1.1909343 (decay curves by backward integration)
14. Schroeder, M. R., & Kuttruff, K. H. (1962). On frequency response curves in rooms. Comparison of experimental,
    theoretical, and Monte Carlo results for the average frequency spacing between maxima. *J. Acoust. Soc. Am.*, 34, 76-80.
    (Schroeder frequency)

**General**

15. Cox, T. J., & D'Antonio, P. (2016). *Acoustic Absorbers and Diffusers: Theory, Design and Application* (3rd ed.).
    CRC Press.
16. Kuttruff, H. (2016). *Room Acoustics* (6th ed.). CRC Press.

### Without a confirmed source
- **Absorption values α of the common surfaces, openings and seating:** typical figures. Their source is not recorded.
- **Scattering coefficients s of all built-in materials:** typical figures. Their source is not recorded.
- **Flow resistivity σ and other data of the built-in absorbers:** indicative figures. Their source is not recorded.
- **Paris formula** (from random-incidence α to wall admittance): the original publication has not been confirmed.
- **Scattering model** (surface patches of side λ/2 with depth 0 or D): no published source has been confirmed. `validate.py`
  checks it at normal incidence only.

© 2026 Acoustic.gr - P. Karampatzakis / info@acoustic.gr
