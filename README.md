# CymaRoom: wave-based room acoustics

CymaRoom calculates room acoustic parameters per octave **from 63 Hz**, by solving the wave equation instead of
tracing rays. It comes with a plugin for [IngeTrazo](https://github.com/ingelibre/ingetrazo), a free 3D modeller,
so you can paint acoustic materials on a model and analyse it with one click.

![CymaRoom in the browser](docs/cymaroom.png)

> **Status: early version (0.15).** The solver is checked against analytical solutions, but it has **not yet been
> validated against measurements in real rooms**. Do not use it as the only basis for a design.

## What it does
- T20, T30, EDT, C50, C80, D50, Ts, G, SPL, LF, LG, decay curves and echograms, for any number of sources and receivers
- Colour maps of every parameter on any number of planes or faces of the model, cube by cube
- Wave solution (FDTD) with diffraction, interference, room modes and scattering
- A choice of wave or diffusion method for each octave, with a time and memory estimate first
- Rectangular rooms, or models from IngeTrazo, OBJ, DAE and STL
- 35 editable materials: porous absorbers, resonators, perforated and slotted panels, common surfaces. For the
  absorbers, α is calculated from thickness, holes, air gap and flow resistivity
- PDF report ([sample](docs/sample-report.pdf)), CSV for Excel, and project files with results included

![A map of the strength G](docs/maps.png)

![Acoustic materials in IngeTrazo](docs/ingetrazo.png)

**Contents:** [Installation](#installation) · [Quick start](#quick-start) · [Using CymaRoom](#using-cymaroom) ·
[Using the IngeTrazo plugin](#using-the-ingetrazo-plugin) · [Troubleshooting](#troubleshooting) ·
[Limits](#limits-to-know-about) · [Licence](#licence)

## Installation
CymaRoom runs entirely on your computer. Nothing is uploaded.

### Option A: Windows installer
Nothing else is needed: no Python and no administrator rights.

1. Download `CymaRoom-0.15.0-Setup.exe` from the **Releases** page of this repository. If there is no release yet, use
   option B.
2. Run it. The file is not digitally signed, so Windows may warn about an unknown publisher. Continue only if you
   downloaded it from this repository.
3. Tick **Install the IngeTrazo plugin** if you use IngeTrazo.
4. Start CymaRoom from the Start menu. It opens in its own window. Closing the window ends the program and stops
   a running calculation.

### Option B: from the source, on Windows
1. Install Python 3.12 or 3.13 (64-bit) from [python.org](https://www.python.org/downloads/).
2. On this page choose **Code > Download ZIP**, and unzip it in a folder where it can stay.
3. Double-click `start.bat`. The first run downloads the libraries, so it needs internet access and takes longer.
4. CymaRoom opens in your browser. Keep the black window open while you work; closing it ends the program.
5. For IngeTrazo (0.5.7 or later), double-click `install_ingetrazo_plugin.bat` and restart IngeTrazo.

### Option C: from the source, on Linux
```
pip install -r requirements.txt
python app.py
```

### Updating
- **Installer:** close CymaRoom and run the new installer. Your open project and your own materials are kept.
- **Source:** save your project first, unzip the new version in a new folder, start it, and open the project file there.

An installed IngeTrazo plugin is updated when the new version of CymaRoom starts. Restart IngeTrazo afterwards.

## Quick start
1. Start CymaRoom. The first time, it opens with an example room.
2. Press **Estimate time** to see how long the calculation will take and whether it fits in memory.
3. Press **Calculate**.
4. Read the table under **Results**, then press **PDF report** at the top of the window.
5. Press **Save project** to keep everything in one `.cymaroom` file.

## Using CymaRoom

### 1. Define the room
Under **Room**, choose the **Geometry**:

- **Rectangular room:** enter length, width and height.
- **Model from file:** choose an OBJ, DAE or STL file. From SketchUp, use File > Export > 3D Model; SKP files are not
  read directly. Check the model dimensions that appear, and correct **Units** or **Vertical axis** if they are wrong.

For models:
- The room must be closed around the source. Close openings with a surface that has α = 1.
- Give each acoustically different surface its own material in the modeller. STL files carry no materials.
- Leave out furniture and details smaller than a few centimetres, and represent them with the scattering
  coefficient instead.

### 2. Assign materials
Under **Materials** and **Surfaces**, choose a material for every surface. The list **Add from library...** offers porous
absorbers, resonators, perforated and slotted panels, common surfaces, openings and seating.

- You can edit the parameters of each material, such as thickness, holes, air gap and flow resistivity σ. The
  absorption coefficient α is then calculated for each octave. To enter α yourself, tick **Set α by hand**.
- The scattering coefficient s goes from 0 (smooth) to 1 (fully diffusing).
- The built-in values are typical. For a real project, enter the manufacturer's data.

### 3. Place sources, receivers and map surfaces
Under **Sources, receivers and map surfaces**, drag the points on the plan and the section, or type their coordinates in
metres in the table beside them. **Add source** and **Add receiver** make new ones. Coordinates start from the corner (0, 0, 0) of the
room, or from the minimum corner of a model.

Enter the sound power level **Lw** of the source in each octave if you need SPL. The other parameters do not depend on it.

A **map surface** shows the results in colour over a whole area. Press **Add map surface** as many times as you need and
choose for each:

- **Horizontal, at height z**, for example 1.2 m for a seated audience, or **Vertical, at x** or **at y**
- **Face of the model**, with a distance from it, for example 1.2 m from a floor

You can also draw faces for this purpose in your modeller, for example a sloping audience plane, and give them the
material **Map surface**. They are not walls: sound passes through them.

### 4. Choose the method for each octave
Under **Octaves**, keep **Wave** for 63, 125, 250 and 500 Hz unless you have a reason not to: it is quick there, and diffusion
does not include the room modes. For 1000, 2000 and 4000 Hz it depends on the room:

| Choice | When to use it |
|---|---|
| Wave | Small rooms, or when accuracy matters more than time |
| Diffusion | Large rooms. Takes seconds, but ignores scattering, gives no LF or LG, and underestimates reverberation time when absorption is uneven |
| Auto | Wave if it fits in memory and in the time limit you set, otherwise diffusion (1000 Hz and up) |
| Not calculated | The octave is skipped |

The option **Fast (4x), less accurate** uses a coarser wave grid at 1-4 kHz.

### 5. Calculate
Press **Estimate time** first. An octave that does not fit in memory is reported and skipped, so choose diffusion or Auto
for it. Then press **Calculate**. **Stop** ends a calculation early.

### 6. Read the results
| Parameter | Meaning |
|---|---|
| T20, T30 (s) | Reverberation time, from the decay between -5 and -25 or -35 dB |
| EDT (s) | Early decay time, from the first 10 dB |
| C50, C80 (dB) | Clarity, for speech and for music |
| D50 (%) | Definition: share of the energy in the first 50 ms |
| Ts (ms) | Centre time |
| G (dB) | Sound strength, relative to 10 m in free field |
| SPL (dB) | Sound pressure level for the Lw you entered |
| LF (-), LG (dB) | Early lateral energy fraction and late lateral sound level |
| Curvature C (%), non-linearity ξ (‰) | Quality of the decay. High values mean that it is not a straight line, so be careful with T20 and T30 |

**Maps** follow the table, if you have set map surfaces. Choose the parameter, the octave and the source. Point at the map
to read a value, set the ends of the colour scale to compare maps, and press **Save image** to keep one.

Echograms and decay curves come next. All results are also written to the folder `project_results`, with
`parameters.csv` (semicolons and decimal commas, for Excel with European regional settings) and one image per
source and receiver:

- installed program: `%LOCALAPPDATA%\CymaRoom\project_results`
- source version: beside `start.bat`

A new calculation replaces the contents of that folder.

### 7. Make the PDF report
Press **PDF report**, fill in the project details, add your logo if you wish, tick the maps you want by parameter
and octave, and press **Create PDF report**. The report
describes the **last completed calculation**, so calculate again after changing anything. See a
[sample report](docs/sample-report.pdf).

### 8. Save and open projects
**Save project** (Ctrl+S) writes one `.cymaroom` file with the settings, materials, model, points and results.
**Open project** brings them all back without calculating again. PDF files, your logo and the IngeTrazo drawing are not
inside it.

## Using the IngeTrazo plugin
The panel **Acoustic materials (CymaRoom)** appears on the right after you restart IngeTrazo.

1. **Draw the room**, closed on all sides.
2. **Choose a position** (Ceiling, Floor, Wall 1, Window...), a **category** and a **material**. You can type your own
   position name.
3. **Assign it** in one of two ways:
   - select faces and press **Paint selection**, or
   - press **Bucket** and click faces one by one. Press it again to stop.
4. **Look for surfaces you missed.** They are the EMPTY rows of the table, and **Select empty** selects them. From
   IngeTrazo 0.6.6, **Highlight surfaces without acoustic material** shows them in magenta.
5. **Press Analyse in CymaRoom.** The model opens there with its materials assigned. Check the sources and
   receivers, then calculate.
6. **Press PDF report** in the panel, after the calculation, to open the report window.

To correct something, click its row in the table **In the model** and use:

| Button | What it does |
|---|---|
| Change material... | Gives another material to all the faces of the row |
| Remove | Leaves these faces without material |
| Parameters... | Edits thickness, holes, air gap, σ, α and s |
| Rename... | Changes the name in the model |
| Select faces | Selects the faces of the row |

**New from this...** makes your own material from an existing one and keeps it in your library. Acoustic data is saved
inside the `.igz` drawing.

## Troubleshooting
| Problem | What to do |
|---|---|
| "Python was not found" | Install Python from python.org and run `start.bat` again |
| "The program has closed" | Start CymaRoom again |
| An octave does not fit in memory | Choose diffusion or Auto for it, or close other programs |
| The model has the wrong size or lies on its side | Change **Units** or **Vertical axis** |
| "There are no results yet" when making a report | Press **Calculate** and let it finish |
| The IngeTrazo panel does not appear | Restart IngeTrazo. If needed, install the plugin again |
| A red message in the IngeTrazo panel | Open an issue with the message and the file `%APPDATA%\ingetrazo\plugins\cymaroom\cymaroom_errors.log` |

For anything else, open an issue or write to info@acoustic.gr. The [manual](docs/manual.md) has the methods,
assumptions and file formats.

## Building the installer
On Windows, with Python and [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed, run `packaging\build.bat`. GitHub
also builds it after every change: Actions > Build Windows program > Artifacts.

## Limits to know about
- The solver uses absorption and scattering coefficients, not the phase of the surface impedance. This matters most
  for resonant absorbers at 63-125 Hz.
- Every octave up costs about 16 times more calculation. In large rooms the high octaves need the diffusion method,
  which ignores scattering, gives no LF, and underestimates reverberation time when absorption is uneven.
- Slanted surfaces are approximated in steps.
- Built-in material data and scattering coefficients are typical figures, not product measurements.

## Checks
`python validate.py` compares the solver with exact solutions: natural frequencies of a rigid room (within 0.2%),
direct sound level (within 0.02 dB) and scattering of a flat surface. `python tests/smoke.py` runs the whole program.

Measurements of real rooms for comparison are very welcome: open an issue or write to info@acoustic.gr.

## Licence
© 2026 Acoustic.gr - P. Karampatzakis / info@acoustic.gr

Free software under the [GNU General Public License, version 3 or later](LICENSE), without any warranty. IngeTrazo
is a separate project by its own authors.
