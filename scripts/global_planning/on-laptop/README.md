# Map Downloader for F.R.A.N.C.O.

A desktop application for downloading street-network graphs from OpenStreetMap, visualising them on a map, 
and editing the cost of individual arcs. It is built as a support tool for the **F.R.A.N.C.O.** project, where an operator 
prepares a weighted map that is then handed to a robot for path planning.

- Map and graph download: [OSMnx](https://github.com/gboeing/osmnx)
- GUI and visualisation: `tkinter`

> **Status:** the backend (graph creation) is ready.

---

## Features

- Download a map through several selection methods:
  - Location name
  - Address + radius
  - Point + radius
  - Bounding box (square)
  - Polygon
- Preview the selected boundary on the world map
- Show the downloaded graph on the map
- Load existing graph files and save graphs to disk
- Edit arc costs by clicking on a connection, with rollback to the original value
- Overwrite the original file or save the edited graph as a new one

---

## Before starting

The servers used to download the maps are not always reliable. For this reason the application supports several **mirror servers**, listed in the `mirrors.txt` file (one link per line).

If an error appears in the console or as a pop-up, there is usually no need to worry: wait a bit or restart the application. Adding a new mirror only requires writing its link in `mirrors.txt`.

---

## Usage

### Main screen

- **Right:** map of the world.
- **Bottom left:** console showing the progress of your operations.
- **Top:** menus to customise the graph you want to download.
- **Top right:** change the map from topographic to street and viceversa.

### Graph parameters

**Selection method** defines how the map is downloaded. Below it, the options specific to the chosen method are shown.

#### Graph options

Network types (from the [OSMnx overview notebook](https://github.com/gboeing/osmnx-examples/blob/main/notebooks/01-overview-osmnx.ipynb)):

| Option | Description |
| --- | --- |
| `all` | All OSM streets and paths, including private-access roads and paths (default) |
| `all_public` | All non-private OSM streets and paths |
| `bike` | Streets and paths cyclists can use |
| `drive` | Drivable public streets, excluding service roads |
| `drive_service` | Drivable streets, including service roads |
| `walk` | Streets and paths pedestrians can use |

Other options:

- **Simplify graph:** on by default
- **Keep discontinuous graph:** off by default

### Selection methods

**Location name / specify a zone**
Fill in the zone following the required order, then press *Preview boundary* to see it on the map.

> **Note:** the downloaded map does not follow the exact shape of the selected area. A bounding box large enough to contain the area is created instead.

**Address + range**
Choose an address, a range, and the range type (`bbox` or `network`) to create the graph.

**Point + range**
Two ways to select the area:
1. Drag and drop with the left mouse button on the map.
2. Fill in the data in the left panel.

You can draw a square (`bbox`) or a circle (`network`).

**Bounding box**
- Drag and drop over the desired area, or
- Click two diagonal corners of the box on the map, or
- Fill in the data in the left panel.

**Polygon**
- Right-click on the map to place each vertex of the area.
- **Undo last:** removes the last pin.
- **Clear:** removes all pins.

### Downloading, loading and saving the graph

Once the server returns a graph, open the **GRAPH** section:

- **Show on map** displays the selected area on the map.
- **Load file** opens an existing graph file.
- To save, choose the file type, click **Save**, and pick the destination directory.

### Editing arc costs

Once a graph is loaded in the app:

1. Click on a connection (arc) and change its cost.
2. If you make a mistake, roll the value back to the original.
3. Overwrite the original file or save the result as a new file.

---

## Intended use case

1. A flood hits city __A__. The operator selects the endangered area *(constraints on the size of the generated map are planned for the future)*.
2. The operator downloads the map and adjusts the arc costs using the information available (e.g. emergency calls).
3. Once all arcs have the right cost, the file is sent to the robot.
4. The robot builds the graph locally, keeps it as a model of its environment, and computes the path to the destination on its own.
5. If new information arrives (e.g. a large tree blocks the connection between *via Rossi* and *via Verdi*), the operator changes the cost of that arc and sends the update to the robot *(sending is not implemented yet)*. The robot updates its graph and, if needed, recomputes its path *(not yet implemented, A\* is currently used)*.
---

## Known issues

- **Unreliable mirror servers:** downloads can sometimes take a long time. This is easy to mitigate by adding links to `mirrors.txt`.
- **tkinter and live data:** future features such as robot control and live telemetry may be a poor fit for `tkinter`, which is not well suited to "live" updates.

---

## Sources

- [OSMnx overview notebook (graph types)](https://github.com/gboeing/osmnx-examples/blob/main/notebooks/01-overview-osmnx.ipynb)
- [OSMnx download failures and timeouts (server errors)](https://www.spatialworkflow.io/osmnx-download-fails-or-times-out/)