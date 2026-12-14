Reconstruction Workflow
=======================

This page covers the single-file reconstruction workflow. For multi-file
operations, see :doc:`batch_processing`; for automatic COR discovery, see
:doc:`ai_reco`.

Quick reference
---------------

1. Load the data folder and select a file
2. Set reconstruction parameters on the parameter tabs
3. Run **Try** (or **AI Reco**) to pick a COR
4. Evaluate the try output with **View Try**
5. Adjust parameters if needed
6. Run **Full**

.. figure:: /_static/screenshots/main_tab_overview.png
   :alt: Main tab with reconstruction parameters
   :align: center

Try vs Full
-----------

Try Reconstruction
~~~~~~~~~~~~~~~~~~

- Reconstructs one slice (``--nsino``, default mid-height) at a grid of
  candidate CORs (``--center-search-width`` / ``--center-search-step``)
- Fast (seconds to a minute)
- Output: ``<recon folder>/try_center/<dataset>/`` (one TIFF per candidate)
- Used for: picking the COR, checking data quality, tuning filters

Full Reconstruction
~~~~~~~~~~~~~~~~~~~

- Reconstructs the whole volume with one COR
- Slower (minutes to hours depending on size / binning)
- Output: ``<recon folder>/<dataset>_rec.h5`` with the default
  ``--save-format h5``, or ``<recon folder>/<dataset>_rec/`` for ``tiff``

``recon`` vs ``recon_steps``
----------------------------

Try and Full each have a *recon way* box:

``recon``
   Splits the data into chunks in z. Fastest, and reads only the rows a
   Try needs. Ignores phase retrieval, projection rotation, laminography
   and ``--pre-processing``.

``recon_steps``
   Processes chunks in z and then in angles. Required for phase
   retrieval (Phase tab), ``--rotate-proj-angle`` and laminography; reads
   the whole dataset even for a Try.

When a ``recon`` command carries settings it will ignore, the log shows
an orange *tomocupy recon ignores …* warning. The *Phase* and
*Laminography* presets switch both boxes to ``recon_steps``.

Reconstruction algorithms
-------------------------

``--reconstruction-algorithm`` on the Reconstruction tab:

``fourierrec``
   Fourier-based backprojection (default). Fast and accurate for most
   datasets.

``linerec``
   Line-integral backprojection.

``--fbp-filter`` selects the filter (``parzen`` by default). See
:doc:`/features/reconstruction_params` for every tab.

Centre of Rotation
------------------

COR can be set four ways:

1. **Manual** — type a value in the COR field (method ``manual``).
2. **Auto** — TomoCuPy's classical auto-centre (method ``auto``), using
   ``--rotation-axis-method`` ``sift``, ``vo`` or ``entropy``.
3. **Try + View Try** — run Try, slide through candidate CORs, pick the
   best one.
4. **AI Reco** — DINOv2-based search inside TomoCuPy (see
   :doc:`ai_reco`).

For multi-file operations, see :ref:`cor-management` for how per-row CORs
interact with the top-bar COR input, and how *Fix COR Outliers* works.

Blocked views and camera rotation
---------------------------------

**Blocked Views** scans the checked files (or the highlighted one) and
finds projections where the beam was blocked: a projection is excluded
when its sum falls below the threshold (default 0.20) × the median sum.
Each dataset's ranges are saved in ``blocked_views.json`` in the data
folder and passed as ``--blocked-views`` on every Try / Full / batch run
of that dataset. The highlighted dataset's range is shown, ticked, on the
Geometry tab; a value you type there yourself is used for every dataset.

**CamRot** estimates the camera tilt from AI CORs at two heights (see
:doc:`ai_reco`).

.. _auto-nsino:

Auto nsino
----------

**Auto nsino** (on the Try row, ticked by default) puts the Try slice where
the sample is instead of at mid-height; untick it to use mid-height. Before every try reconstruction — *Try*, *AI Reco*,
*Batch Try* and *Batch AI Reco* — the projections at 0 and 90 degrees are read
with the first flat and dark, the sample is detected in each the same way as
for Auto rows (holders entering from the side and faint material ignored),
the sample signal is summed per row over both views, and the row with the
most sample is passed as ``--nsino``. The AI COR search uses that slice too.
Objects cut by the top or bottom of the image (frames, holders, dark
corners) are ignored when either view also shows something away from those
edges; they are used only when nothing else is found.

- Takes about a second per file (cached afterwards).
- A ``--nsino`` ticked on the Reconstruction tab is respected, as is the
  one CamRot sets.
- If no isolated sample is found (e.g. it fills the field), the default
  ``--nsino 0.5`` is kept.
- With **Enable config** ticked, the config file's values are kept.
- The value used is logged as ``Auto nsino: <file> → --nsino <value>``.

.. _auto-rows:

Auto rows
---------

Tick **Auto rows** (next to *View Full*) to reconstruct only the rows that
contain the sample instead of the whole vertical stack. It applies to every
full reconstruction: *Full*, the Full step of *AI Reco*, *Batch Full* and
Phase C of *Batch AI Reco*.

Before each full reconstruction, the first projection is read with the
first flat and dark (the normalised image View Data shows) and the rows
containing the sample are found: what is constant down each column (holder,
capillary) or along each row (flat-field stripes) is removed, compact objects
above the noise are kept, and each object is grown up and down in its own
columns so faint edges are not cut. The full reconstruction then runs with
``--start-row`` / ``--end-row`` over those rows plus 64 rows of margin.

- Detection takes well under a second per file.
- Anything at a given height counts, so holder bases or glue may be kept;
  the aim is to drop empty rows, never sample. A sample that fills the
  height keeps every row.
- Rows set by hand (``--start-row`` / ``--end-row`` on the Performance tab)
  are respected; if detection fails, every row is reconstructed.
- Skipped (all rows reconstructed) when a lamino angle or a projection
  rotation angle is set: the rows come from the 0-degree view, and in those
  geometries the sample covers other rows at other angles. Also skipped when
  **Enable config** is ticked, so the config file's values are kept.
- TomoGUI computes the rows itself before launching the job and logs them
  as ``Auto rows: <file> → rows <start>-<end>``; nothing extra is needed on
  remote batch machines.
- Try and AI COR searches are not affected (see Auto nsino for those).
- For the output file to contain only those rows, TomoCuPy needs the writer
  fix on the ``autorows`` branch of ``mittoalb/tomocupy``; without it the
  reconstruction is faster but the ``.h5`` keeps the full height.

.. _auto-crop:

Auto Crop
---------

Full reconstructions often hold far more air than sample. **Auto Crop**
(next to *Blocked Views*) finds the sample in the full reconstruction of
the checked files (or the highlighted one) and rewrites each volume
cropped to it.

How the box is found
   About 100 evenly spaced slices are read and block-averaged into a
   coarse 3-D copy of the volume. A voxel counts as sample when it is
   denser than ``median + thr × (dense − median)`` (``dense`` = 99.9th
   percentile inside the reconstruction circle). Working in 3-D keeps
   small particles — they are as dense per voxel as large ones — while
   less dense sample holders, capillary walls and glue fall below the
   threshold. Connected objects smaller than 0.5 % of the largest are
   ignored as noise. The box around what remains, plus the margin, is the
   crop. Analysis takes seconds per file, whatever the volume size, and an
   all-zero (failed) reconstruction is reported as empty.

Review in the viewer
   The image viewer switches to crop review, with a green crop bar above
   the image and the crop box drawn in red:

   - **Top / Front / Side** show the y × x, z × x and z × y planes
     (projections of the whole volume, at voxel scale).
   - The file selector steps through the analysed files; **crop this
     file** includes or skips the current one.
   - *thr* (default 0.45; higher leaves out holders and glue, lower keeps
     fainter material) and *margin* (default 32 px) update every box at
     once.
   - To set the box by hand, use **Draw** on the image toolbar and draw it
     on the current plane (VisPy), or drag the red box and its handles
     (pyqtgraph). A drawn box sets the two axes of that plane; changing
     *thr* or *margin* resets it.
   - The bar shows the box, the fraction kept and the total space freed.
     **Cancel** leaves without changing anything.

Cropping
   **Crop N — frees X GB** asks for confirmation, then rewrites each
   included file in place:

   - **h5** — a cropped copy (``<name>.cropping.h5``) is written next to
     the original with every metadata group kept, checked, then moved
     over the original. ``/exchange/data`` gains ``crop_offset_zyx``
     (offset into the uncropped volume, cumulative over repeated crops)
     and ``original_shape_zyx``. Needs free space for the cropped copy.
   - **tiff** — every kept slice is first written cropped to a temporary
     file; only when all are written (and ``crop.json`` with the offset)
     are they moved over the originals and the slices outside the z range
     deleted. A failure (e.g. disk full) removes the temporaries and leaves
     the volume as it was. File names keep their slice numbers.

   ``h5links`` / ``h5sino`` (virtual datasets) and ``zarr`` are not
   supported. Auto Crop refuses to run while reconstructions are running,
   and **Crop** checks again, in case one was started during the review.
   If only specks are detected, the file is left as it is.

Automatic crop after every Full
   Tick **Auto crop** (next to *Auto rows*) to make cropping part of the
   pipeline: each full reconstruction is cropped as soon as it finishes —
   *Full*, the Full step of *AI Reco*, *Batch Full* and Phase C of *Batch
   AI Reco* — without the review step. The box is found as above with the
   crop bar's *thr* / *margin* (default 0.45 / 32 px); volumes with nothing
   to crop, or empty ones, are left as they are. Crops run one at a time
   in the background and are logged as ``Auto crop: …``. A new Full of a
   file waits until its previous volume is cropped, Phase D (TomoLog)
   waits for all pending crops, and the **Auto Crop** button is refused
   while automatic crops are running. Unticked by default.

.. warning::

   Cropped voxels are deleted. Check the preview — material outside the
   red box can only be recovered by reconstructing again. With **Auto
   crop** there is no preview: check a first result with the Auto Crop
   button before ticking it for a whole batch.

.. _register:

Projection registration (sample motion)
---------------------------------------

**Register** (next to *Auto Crop*) corrects sample motion during the scan
for the checked files (or the highlighted one). TomoCuPy cannot apply
per-projection shifts, so a corrected copy is written next to the raw file
as ``<name>_aligned.h5`` and added to the table; reconstruct that file as
usual. The raw file is never changed.

How the motion is measured
   - **Vertical:** in parallel-beam geometry the attenuation summed along a
     detector row is the same at every angle while the sample stays in the
     field. Each projection's row profile is matched to the median profile
     (least squares, sub-pixel), in two passes.
   - **Horizontal:** the sample's centre of mass follows
     ``c + a cos θ + b sin θ``. A robust fit (outliers down-weighted) gives
     that path; the residuals are the motion. ``c`` is kept, so the
     rotation axis does not move and the COR stays valid.
   - Projections with abnormal total attenuation (blocked views, beam
     drop-outs) are left out of the fit and get interpolated shifts.

The corrected file
   Projections are flat / dark normalised, then shifted (bilinear,
   sub-pixel) — normalising first keeps the detector's flat-field pattern
   in place, so no rings are added. They are stored as uint16 scaled by
   16384, with constant flats (16384) and zero darks, so TomoCuPy's own
   normalisation returns the same values. All other groups and metadata
   are copied; the shifts are stored under ``/process/registration``
   (``dx``, ``dz``). The file is written under a temporary name and renamed
   when complete, and needs as much free space as the raw file.

Re-projection method
   Choose **reprojection** in the selector next to *Register* for samples
   that fill the field of view (where the fast method above refuses).
   The projections are read once, binned to about 800 px width; then on
   the GPU set in the *Full* GPU box: shift the projections by the current
   estimate → reconstruct (FBP) → re-project the volume → cross-correlate
   each projection with its re-projection (2-D, sub-pixel) → new shifts.
   Six iterations run at double binning, then three at the working
   binning. Shift components that only move the whole volume (mean
   vertical shift; ``c + a cos θ + b sin θ`` horizontally) are removed,
   so the COR stays valid. It uses each row's COR from the table (set it
   first; the mid-width is used otherwise) and takes minutes per scan.
   The log shows each iteration; a result whose shifts still change by
   more than ¼ binned pixel at the end is flagged *did not converge* and
   not written.

When nothing is written
   - The measurement is **not reliable**: with the fast method, the total
     attenuation varies by more than 15 % over the angles (the sample is
     not fully in the field of view — material or a holder enters /
     leaves the view — use *reprojection*), or a vertical shift reaches
     the search limit (10 % of the height); with re-projection, it did not
     converge. The log gives the reason.
   - No shift reaches 0.5 px.

Each file is read twice (measure, then write); clicking **Stop Register**
stops after the current chunk, leaving no partial file. From the command
line: ``tomogui-cli register FILE.h5 [--method fast|reprojection]
[--cor C] [--gpu N] [--dry-run] [--shifts s.json] [--force]``.

Output folders
--------------

Reconstructions go to the **Recon Folder** shown in the bar at the top
(default: the data folder with a ``_rec`` suffix). TomoGUI passes the
matching ``--out-path-name`` on every run:

.. code-block:: text

   /data/tomo/scan/                       ← projections
   /data/tomo/scan_rec/                   ← recon folder
       ├── try_center/<dataset>/          ← try TIFFs + center_of_rotation.txt
       ├── <dataset>_rec.h5               ← full reconstruction (h5)
       └── <dataset>_rec/                 ← full reconstruction (tiff)

Using a TomoCuPy config file
----------------------------

Tick *Enable config* on the Advanced Config tab to run from the Try /
Full config text instead of the parameter tabs. Only the reconstruction
type, file name and COR then come from the GUI. See
:doc:`/features/advanced_config`.

Per-dataset parameters
----------------------

Every run stores the tab values and include states for that file in
``recon_params.json`` in the data folder; selecting the file again
restores them. See :doc:`/features/reconstruction_params`.
