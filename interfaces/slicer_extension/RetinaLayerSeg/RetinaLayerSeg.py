"""RetinaLayerSeg - 3D Slicer scripted module for the RLS retinal layer segmentation API.

RESEARCH USE ONLY. Not for clinical use. No regulatory clearance.

Thin client (ADR-0003, ADR-0017): no PyTorch, MONAI or model weights inside Slicer. The
module uploads an OCT volume to the RLS backend, requests MC-dropout inference, shows the
result as a segmentation plus an uncertainty map, lets an expert correct the layer
boundaries with the Segment Editor, and submits the correction as a new, immutable
annotation version for review by a second person.

It runs in Slicer's own Python (not the backend environment) and uses only the standard
library, numpy and the Slicer API (see RetinaLayerSegLib/client.py).
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import ctk
import numpy as np
import qt
import slicer
import vtk
from slicer.ScriptedLoadableModule import (
    ScriptedLoadableModule,
    ScriptedLoadableModuleLogic,
    ScriptedLoadableModuleTest,
    ScriptedLoadableModuleWidget,
)
from slicer.util import VTKObservationMixin

from RetinaLayerSegLib import __version__ as LIB_VERSION
from RetinaLayerSegLib import layers, report, synthetic
from RetinaLayerSegLib.client import ApiError, RlsClient, TransportError

RUO_BANNER = (
    "RESEARCH USE ONLY - not for clinical use, no regulatory clearance. "
    "Uncertainty maps show model uncertainty, not clinical certainty."
)
SETTINGS_PREFIX = "RetinaLayerSeg/"
DEFAULT_URL = "http://127.0.0.1:8765"
ATTR = "RLS."  # MRML node attribute prefix


class GeometryError(RuntimeError):
    """A server result does not share the reference volume's geometry."""


# ======================================================================================
# Module
# ======================================================================================
class RetinaLayerSeg(ScriptedLoadableModule):
    def __init__(self, parent):
        ScriptedLoadableModule.__init__(self, parent)
        self.parent.title = "Retina Layer Segmentation (RLS)"
        self.parent.categories = ["Segmentation"]
        self.parent.dependencies = ["Segmentations", "SegmentEditor", "Markups"]
        self.parent.contributors = ["RLS engineering team"]
        self.parent.helpText = (
            "Upload an OCT volume to the RLS server, run retinal layer segmentation with "
            "Monte Carlo dropout uncertainty, review and correct the layer boundaries, and "
            "submit expert-approved corrections. " + RUO_BANNER
        )
        self.parent.acknowledgementText = (
            "Development client for the RLS research prototype (ADR-0003, ADR-0017). "
            f"Library version {LIB_VERSION}."
        )


# ======================================================================================
# Logic (no widgets; used by the GUI and by the tests)
# ======================================================================================
class RetinaLayerSegLogic(ScriptedLoadableModuleLogic):
    def __init__(self):
        ScriptedLoadableModuleLogic.__init__(self)
        self.client: RlsClient | None = None
        self.model_info: dict[str, Any] | None = None
        self.work_dir = Path(slicer.app.temporaryPath) / "RetinaLayerSeg" / str(os.getpid())
        self.work_dir.mkdir(parents=True, exist_ok=True)
        # Predicted (unedited) labels per segmentation node id, for change summaries.
        self._predicted: dict[str, np.ndarray] = {}

    # --- connection -------------------------------------------------------------------
    def connect(self, url: str, token: str) -> dict[str, Any]:
        token = token.strip()
        if not token:
            raise ValueError(
                "Paste your access token. Create one in the web application under "
                "Settings > Access tokens (or set RLS_API_TOKEN before starting Slicer)."
            )
        # organisational CA for an https server with an internal certificate (optional)
        client = RlsClient(url, token, ca_file=os.environ.get("RLS_CA_FILE") or None)
        health = client.health()
        me = client.whoami()  # identity comes from the server, never from the client
        info = client.model_info()
        self.client, self.model_info = client, info
        return {"health": health, "me": me, "model": info}

    def require_client(self) -> RlsClient:
        if self.client is None:
            raise ValueError("Not connected. Use 'Connect' in the Connection section first.")
        return self.client

    def label_mapping(self) -> dict[int, str]:
        if not self.model_info:
            raise ValueError("The server has no model loaded.")
        return {int(k): v for k, v in self.model_info["label_mapping"].items()}

    # --- volumes ----------------------------------------------------------------------
    def load_oct(self, path: str):
        node = slicer.util.loadVolume(path, {"singleFile": True})
        if node is None:
            raise ValueError(f"Slicer could not load {path}")
        check_scalar(node)
        return node

    def create_synthetic_volume(self, n_bscans=4, rows=256, cols=256, seed=0):
        image, _, info = synthetic.phantom(n_bscans, rows, cols, seed)
        node = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLScalarVolumeNode", slicer.mrmlScene.GenerateUniqueName("SYNTHETIC_OCT_phantom")
        )
        slicer.util.updateVolumeFromArray(node, image)
        node.SetSpacing(*info["spacing_xyz_mm"])
        node.SetOrigin(*info["origin_xyz_mm"])
        # File-like orientation (LPS identity expressed in RAS): i -> left, j -> posterior.
        node.SetIJKToRASDirections(-1, 0, 0, 0, -1, 0, 0, 0, 1)
        node.CreateDefaultDisplayNodes()
        node.SetAttribute(ATTR + "synthetic", "true")
        return node

    def export_volume(self, node, path: Path) -> Path:
        """Write ``node`` to NRRD without changing where the node itself is stored."""
        path.parent.mkdir(parents=True, exist_ok=True)
        if hasattr(slicer.util, "exportNode"):
            slicer.util.exportNode(node, str(path), {"useCompression": 1})
        elif not slicer.util.saveNode(node, str(path), {"useCompression": 1}):
            raise RuntimeError(f"could not write {path}")
        return path

    def upload_volume(self, volume, progress=None) -> dict[str, Any]:
        check_scalar(volume)
        client = self.require_client()
        path = self.export_volume(volume, self.work_dir / f"upload_{_stamp()}.nrrd")
        try:
            image = client.upload_image(path, progress)
        finally:
            path.unlink(missing_ok=True)
        volume.SetAttribute(ATTR + "image_id", image["image_id"])
        return image

    # --- inference / results -----------------------------------------------------------
    def run_inference(self, volume, n_samples=10, seed=0, progress=None) -> dict[str, Any]:
        image = self.upload_volume(volume, progress)
        prediction = self.require_client().predict(image["image_id"], n_samples, seed)
        volume.SetAttribute(ATTR + "prediction_id", prediction["prediction_id"])
        return prediction

    def load_prediction(self, prediction: dict[str, Any], volume):
        """Download labels + uncertainty; returns (segmentation node, {kind: volume node})."""
        client = self.require_client()
        pid = prediction["prediction_id"]
        label_path = client.download_prediction_labels(pid, self.work_dir / f"{pid}_labels.nrrd")
        label_node = slicer.util.loadLabelVolume(str(label_path), {"show": False})
        try:
            assert_same_geometry(volume, label_node, "prediction labels")
            encoded = slicer.util.arrayFromVolume(label_node).astype(np.uint8).copy()
        finally:
            slicer.mrmlScene.RemoveNode(label_node)
        seg = self.segmentation_from_encoded(
            encoded, volume, self.label_mapping(), f"{volume.GetName()}_RLS_{pid}"
        )
        seg.SetAttribute(ATTR + "prediction_id", pid)
        seg.SetAttribute(ATTR + "image_id", prediction["image_id"])
        seg.SetAttribute(ATTR + "model_version", prediction["model_version"])
        seg.SetAttribute(ATTR + "prediction_json", json.dumps(prediction))
        maps = {}
        for kind in ("entropy", "mutual_information"):
            path = client.download_uncertainty(pid, self.work_dir / f"{pid}_{kind}.nrrd", kind)
            node = slicer.util.loadVolume(str(path), {"show": False, "singleFile": True})
            node.SetName(f"{volume.GetName()}_RLS_{kind}_{pid}")
            assert_same_geometry(volume, node, kind)
            configure_uncertainty_display(node)
            node.SetAttribute(ATTR + "uncertainty_kind", kind)
            node.SetAttribute(ATTR + "prediction_id", pid)
            maps[kind] = node
        return seg, maps

    def segmentation_from_encoded(self, encoded, volume, label_mapping, name):
        """Create a segmentation with one named, coloured segment per band."""
        seg = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLSegmentationNode", name)
        seg.CreateDefaultDisplayNodes()
        seg.SetReferenceImageGeometryParameterFromVolumeNode(volume)
        segmentation = seg.GetSegmentation()
        display = seg.GetDisplayNode()
        for spec in layers.segment_specs(label_mapping):
            segmentation.AddEmptySegment(spec.segment_id, spec.name, list(spec.colour))
            mask = (encoded == spec.band + 1).astype(np.uint8)
            slicer.util.updateSegmentBinaryLabelmapFromArray(mask, seg, spec.segment_id, volume)
            segment = segmentation.GetSegment(spec.segment_id)
            segment.SetTag(ATTR + "band", str(spec.band))
            segment.SetTag(ATTR + "band_id", spec.band_id)
            display.SetSegmentVisibility(spec.segment_id, spec.visible)
        display.SetOpacity2DFill(0.35)
        display.SetOpacity2DOutline(1.0)
        self._predicted[seg.GetID()] = encoded.copy()
        return seg

    def encoded_from_segmentation(self, seg, volume):
        """Transport-encoded labels from the current segments (+ overlap/ignored info)."""
        n_bands = len(self.label_mapping())
        shape = slicer.util.arrayFromVolume(volume).shape
        masks, ignored = {}, []
        segmentation = seg.GetSegmentation()
        for i in range(segmentation.GetNumberOfSegments()):
            sid = segmentation.GetNthSegmentID(i)
            band = layers.band_of_segment(sid)
            if band is None:
                ignored.append(segmentation.GetSegment(sid).GetName())
                continue
            masks[band] = slicer.util.arrayFromSegmentBinaryLabelmap(seg, sid, volume) > 0
        encoded, overlap = layers.encode_from_masks(masks, shape, n_bands)
        return encoded, {"overlap_pixels": overlap, "ignored_segments": ignored}

    def write_encoded(self, encoded, volume, path: Path) -> Path:
        node = slicer.mrmlScene.AddNewNodeByClass("vtkMRMLLabelMapVolumeNode", "rls_export_tmp")
        try:
            node.CopyOrientation(volume)
            slicer.util.updateVolumeFromArray(node, encoded)
            self.export_volume(node, path)
        finally:
            slicer.mrmlScene.RemoveNode(node)
        return path

    def change_summary(self, seg, encoded) -> dict[str, Any]:
        before = self._predicted.get(seg.GetID())
        if before is None or before.shape != encoded.shape:
            return {"changed_pixels": None, "note": "no predicted labels in memory to compare"}
        return layers.change_summary(before, encoded)

    # --- display ----------------------------------------------------------------------
    @staticmethod
    def set_segment_visible(seg, segment_id, visible):
        seg.GetDisplayNode().SetSegmentVisibility(segment_id, bool(visible))

    @staticmethod
    def set_segmentation_style(seg, fill=True, outline=True, opacity=0.35):
        d = seg.GetDisplayNode()
        d.SetVisibility2DFill(bool(fill))
        d.SetVisibility2DOutline(bool(outline))
        d.SetOpacity2DFill(float(opacity))

    @staticmethod
    def show_volume(volume, uncertainty=None, opacity=0.5):
        slicer.util.setSliceViewerLayers(
            background=volume,
            foreground=uncertainty,
            foregroundOpacity=opacity if uncertainty else 0.0,
            fit=False,
        )

    @staticmethod
    def setup_bscan_view(volume):
        """One-up Red view aligned with the B-scan plane, fitted to the volume."""
        lm = slicer.app.layoutManager()
        if lm is None:
            return None
        lm.setLayout(slicer.vtkMRMLLayoutNode.SlicerLayoutOneUpRedSliceView)
        widget = lm.sliceWidget("Red")
        node = widget.mrmlSliceNode()
        node.SetOrientationToAxial()
        if hasattr(node, "RotateToVolumePlane"):
            node.RotateToVolumePlane(volume)
        widget.sliceLogic().GetSliceCompositeNode().SetBackgroundVolumeID(volume.GetID())
        widget.sliceLogic().FitSliceToAll()
        return node

    @staticmethod
    def zoom(factor):
        lm = slicer.app.layoutManager()
        if lm is None:
            return
        node = lm.sliceWidget("Red").mrmlSliceNode()
        fov = node.GetFieldOfView()
        node.SetFieldOfView(fov[0] * factor, fov[1] * factor, fov[2])

    @staticmethod
    def fit():
        lm = slicer.app.layoutManager()
        if lm is not None:
            lm.sliceWidget("Red").sliceLogic().FitSliceToAll()

    @staticmethod
    def go_to_bscan(volume, k):
        lm = slicer.app.layoutManager()
        if lm is None:
            return
        dims = volume.GetImageData().GetDimensions()
        k = int(min(max(k, 0), dims[2] - 1))
        m = vtk.vtkMatrix4x4()
        volume.GetIJKToRASMatrix(m)
        ras = m.MultiplyPoint(((dims[0] - 1) / 2.0, (dims[1] - 1) / 2.0, k, 1.0))
        lm.sliceWidget("Red").mrmlSliceNode().JumpSliceByOffsetting(ras[0], ras[1], ras[2])

    @staticmethod
    def current_bscan(volume) -> int | None:
        lm = slicer.app.layoutManager()
        if lm is None or volume is None or volume.GetImageData() is None:
            return None
        s2r = lm.sliceWidget("Red").mrmlSliceNode().GetSliceToRAS()
        ras = [s2r.GetElement(0, 3), s2r.GetElement(1, 3), s2r.GetElement(2, 3), 1.0]
        m = vtk.vtkMatrix4x4()
        volume.GetRASToIJKMatrix(m)
        k = round(m.MultiplyPoint(ras)[2])
        dims = volume.GetImageData().GetDimensions()
        return k if 0 <= k < dims[2] else None

    # --- regions ----------------------------------------------------------------------
    def add_region(self, volume, bscan: int | None = None):
        """ROI on one B-scan (centre half of the image); the user adjusts its handles."""
        dims = volume.GetImageData().GetDimensions()
        spacing = volume.GetSpacing()
        k = dims[2] // 2 if bscan is None else bscan
        m = vtk.vtkMatrix4x4()
        volume.GetIJKToRASMatrix(m)
        centre = m.MultiplyPoint(((dims[0] - 1) / 2.0, (dims[1] - 1) / 2.0, k, 1.0))[:3]
        roi = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLMarkupsROINode", slicer.mrmlScene.GenerateUniqueName("RLS_region")
        )
        roi.SetCenter(centre)
        roi.SetSize(dims[0] * spacing[0] / 2, dims[1] * spacing[1] / 2, spacing[2] * 0.9)
        roi.SetAttribute(ATTR + "region", "true")
        return roi

    def region_stats(self, roi, volume, seg, uncertainty=None) -> dict[str, Any]:
        bounds = [0.0] * 6
        roi.GetRASBounds(bounds)
        m = vtk.vtkMatrix4x4()
        volume.GetRASToIJKMatrix(m)
        encoded, _ = self.encoded_from_segmentation(seg, volume)
        box = layers.ijk_box_from_ras(
            bounds[0::2], bounds[1::2], slicer.util.arrayFromVTKMatrix(m), encoded.shape
        )
        if box is None:
            raise ValueError(f"Region '{roi.GetName()}' does not overlap the volume.")
        entropy = slicer.util.arrayFromVolume(uncertainty) if uncertainty is not None else None
        stats = layers.region_stats(encoded, box, self.label_mapping(), entropy)
        stats["region"] = roi.GetName()
        stats["uncertainty_kind"] = (
            uncertainty.GetAttribute(ATTR + "uncertainty_kind") if uncertainty else None
        )
        return stats

    # --- annotations ------------------------------------------------------------------
    def save_local(self, seg, volume, directory: Path, note: str = "") -> Path:
        """Create-only local copy: segmentation, encoded labels and a provenance file."""
        out = Path(directory) / f"rls_annotation_{_stamp()}"
        out.mkdir(parents=True, exist_ok=False)
        encoded, info = self.encoded_from_segmentation(seg, volume)
        self.write_encoded(encoded, volume, out / "labels_encoded.nrrd")
        if hasattr(slicer.util, "exportNode"):
            slicer.util.exportNode(seg, str(out / "segmentation.seg.nrrd"))
        else:
            slicer.util.saveNode(seg, str(out / "segmentation.seg.nrrd"))
        provenance = {
            "saved_utc": _utc(),
            "user": self.client.user if self.client else None,
            "volume": volume.GetName(),
            "image_id": seg.GetAttribute(ATTR + "image_id"),
            "parent_prediction_id": seg.GetAttribute(ATTR + "prediction_id"),
            "model_version": seg.GetAttribute(ATTR + "model_version"),
            "label_encoding": "value = band + 1; 0 = unlabelled",
            "label_mapping": {str(k): v for k, v in self.label_mapping().items()},
            "note": note,
            "export": info,
            "changes_vs_prediction": self.change_summary(seg, encoded),
            "synthetic_input": volume.GetAttribute(ATTR + "synthetic") == "true",
            "status": "local draft (not submitted)",
            "notice": RUO_BANNER,
        }
        (out / "provenance.json").write_text(json.dumps(provenance, indent=1), encoding="utf-8")
        return out

    def save_draft(self, seg, volume, note: str = "", regions=None, progress=None):
        client = self.require_client()
        image_id = seg.GetAttribute(ATTR + "image_id") or volume.GetAttribute(ATTR + "image_id")
        if not image_id:
            raise ValueError("Run inference first: the correction must belong to a server image.")
        encoded, info = self.encoded_from_segmentation(seg, volume)
        if info["ignored_segments"]:
            raise ValueError(
                "Segments not linked to a model band cannot be exported: "
                + ", ".join(info["ignored_segments"])
                + ". Delete them or move their pixels into a band segment."
            )
        changes = self.change_summary(seg, encoded)
        full_note = _compose_note(note, changes, info, regions)
        path = self.write_encoded(encoded, volume, self.work_dir / f"annotation_{_stamp()}.nrrd")
        try:
            annotation = client.create_annotation(
                image_id,
                path,
                parent_prediction_id=seg.GetAttribute(ATTR + "prediction_id"),
                parent_annotation_id=seg.GetAttribute(ATTR + "annotation_id"),
                note=full_note,
                progress=progress,
            )
        finally:
            path.unlink(missing_ok=True)
        seg.SetAttribute(ATTR + "annotation_id", annotation["annotation_id"])
        return annotation, info, changes

    def submit(self, annotation_id: str, acknowledge_warnings: bool = False):
        return self.require_client().submit_annotation(
            annotation_id, acknowledge_warnings=acknowledge_warnings
        )

    def approve(self, annotation_id: str, statement: str):
        return self.require_client().approve_annotation(annotation_id, statement)


# --- helpers ----------------------------------------------------------------------------
def check_scalar(node):
    if (
        node is None
        or not node.IsA("vtkMRMLScalarVolumeNode")
        or node.IsA("vtkMRMLLabelMapVolumeNode")
    ):
        raise ValueError("Select a greyscale (scalar) OCT volume.")
    if (
        node.IsA("vtkMRMLVectorVolumeNode")
        or node.GetImageData().GetNumberOfScalarComponents() != 1
    ):
        raise ValueError(
            "This is a colour image. Convert it to greyscale first "
            "(module 'Vector to Scalar Volume')."
        )


def assert_same_geometry(reference, other, what: str, tol: float = 1e-4):
    if reference.GetImageData().GetDimensions() != other.GetImageData().GetDimensions():
        raise GeometryError(
            f"{what}: dimensions {other.GetImageData().GetDimensions()} != "
            f"{reference.GetImageData().GetDimensions()}"
        )
    a, b = vtk.vtkMatrix4x4(), vtk.vtkMatrix4x4()
    reference.GetIJKToRASMatrix(a)
    other.GetIJKToRASMatrix(b)
    diff = np.abs(slicer.util.arrayFromVTKMatrix(a) - slicer.util.arrayFromVTKMatrix(b)).max()
    if diff > tol:
        raise GeometryError(
            f"{what}: IJK-to-RAS differs from the image by {diff:g} (spatial mismatch)"
        )


def configure_uncertainty_display(node):
    display = node.GetDisplayNode()
    for cid in (
        "vtkMRMLColorTableNodeFileInferno.txt",
        "vtkMRMLColorTableNodeFileViridis.txt",
        "vtkMRMLColorTableNodeFileColdToHotRainbow.txt",
        "vtkMRMLColorTableNodeRainbow",
    ):
        if slicer.mrmlScene.GetNodeByID(cid) is not None:
            display.SetAndObserveColorNodeID(cid)
            break
    display.SetAutoWindowLevel(False)
    display.SetWindowLevelMinMax(0.0, 1.0)  # normalised score 0..1
    display.SetInterpolate(False)


def _compose_note(note, changes, info, regions) -> str:
    parts = [note.strip()] if note.strip() else []
    if changes.get("changed_pixels") is not None:
        parts.append(
            f"[auto] changed {changes['changed_pixels']} px "
            f"({100 * changes['changed_fraction']:.2f}%) on B-scans {changes['edited_bscans'][:50]}"
        )
    if info["overlap_pixels"]:
        parts.append(f"[auto] {info['overlap_pixels']} overlapping px exported as unlabelled")
    for r in regions or []:
        parts.append(f"[region] {r['region']} box_kji={r['box_kji']}")
    return "\n".join(parts)[:2000]


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")


def _utc() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


# ======================================================================================
# Widget
# ======================================================================================
class RetinaLayerSegWidget(ScriptedLoadableModuleWidget, VTKObservationMixin):
    def __init__(self, parent=None):
        ScriptedLoadableModuleWidget.__init__(self, parent)
        VTKObservationMixin.__init__(self)
        self.logic: RetinaLayerSegLogic | None = None
        self.seg = None
        self.maps: dict[str, Any] = {}
        self.prediction: dict[str, Any] | None = None
        self.annotation: dict[str, Any] | None = None
        self.region_results: list[dict[str, Any]] = []
        self.segment_boxes: dict[str, Any] = {}
        self._observed_slice = None

    # --- layout -----------------------------------------------------------------------
    def setup(self):
        ScriptedLoadableModuleWidget.setup(self)
        self.logic = RetinaLayerSegLogic()
        lay = self.layout

        banner = qt.QLabel(RUO_BANNER)
        banner.wordWrap = True
        banner.setStyleSheet(
            "QLabel { background: #7a1f1f; color: white; font-weight: bold; padding: 6px; }"
        )
        lay.addWidget(banner)

        # Connection
        box, form = _section("Connection", lay)
        settings = qt.QSettings()
        self.urlEdit = qt.QLineEdit(settings.value(SETTINGS_PREFIX + "url", DEFAULT_URL))
        self.keyEdit = qt.QLineEdit(os.environ.get("RLS_API_TOKEN", ""))
        self.keyEdit.echoMode = qt.QLineEdit.Password
        self.keyEdit.placeholderText = "rls_... (web app: Settings > Access tokens; never stored)"
        self.connectButton = qt.QPushButton("Connect")
        self.statusLabel = qt.QLabel("Not connected.")
        self.statusLabel.wordWrap = True
        form.addRow("Server URL:", self.urlEdit)
        form.addRow("Access token:", self.keyEdit)
        form.addRow(self.connectButton)
        form.addRow(self.statusLabel)

        # Model information
        box, form = _section("Model information", lay, collapsed=True)
        self.modelText = _readonly_text(160)
        form.addRow(self.modelText)
        self.modelBox = box

        # OCT volume
        box, form = _section("OCT volume", lay)
        self.volumeSelector = slicer.qMRMLNodeComboBox()
        self.volumeSelector.nodeTypes = ["vtkMRMLScalarVolumeNode"]
        self.volumeSelector.showChildNodeTypes = False
        self.volumeSelector.noneEnabled = True
        self.volumeSelector.addEnabled = False
        self.volumeSelector.removeEnabled = False
        self.volumeSelector.setMRMLScene(slicer.mrmlScene)
        self.loadButton = qt.QPushButton("Load OCT file...")
        self.syntheticButton = qt.QPushButton("Load synthetic OCT (test phantom)")
        self.geometryLabel = qt.QLabel("")
        self.geometryLabel.wordWrap = True
        form.addRow("Volume:", self.volumeSelector)
        row = qt.QHBoxLayout()
        row.addWidget(self.loadButton)
        row.addWidget(self.syntheticButton)
        form.addRow(row)
        form.addRow(self.geometryLabel)

        # Inference
        box, form = _section("Segmentation (server inference)", lay)
        self.samplesSpin = qt.QSpinBox()
        self.samplesSpin.setRange(2, 50)
        self.samplesSpin.value = 10
        self.samplesSpin.toolTip = (
            "Monte Carlo dropout samples (more = smoother uncertainty, slower)"
        )
        self.seedSpin = qt.QSpinBox()
        self.seedSpin.setRange(0, 2**31 - 1)
        self.runButton = qt.QPushButton("Upload and run inference")
        self.runButton.setStyleSheet("font-weight: bold")
        self.progress = qt.QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.value = 0
        form.addRow("MC samples:", self.samplesSpin)
        form.addRow("Seed:", self.seedSpin)
        form.addRow(self.runButton)
        form.addRow(self.progress)

        # Display
        box, form = _section("Layers and uncertainty display", lay)
        self.layersWidget = qt.QWidget()
        self.layersLayout = qt.QVBoxLayout(self.layersWidget)
        self.layersLayout.setContentsMargins(0, 0, 0, 0)
        form.addRow(self.layersWidget)
        row = qt.QHBoxLayout()
        self.showAllButton = qt.QPushButton("Show all")
        self.hideAllButton = qt.QPushButton("Hide all")
        self.fillCheck = qt.QCheckBox("Fill")
        self.fillCheck.checked = True
        self.outlineCheck = qt.QCheckBox("Boundaries (outline)")
        self.outlineCheck.checked = True
        for w in (self.showAllButton, self.hideAllButton, self.fillCheck, self.outlineCheck):
            row.addWidget(w)
        form.addRow(row)
        self.segOpacity = ctk.ctkSliderWidget()
        self.segOpacity.minimum, self.segOpacity.maximum = 0.0, 1.0
        self.segOpacity.singleStep, self.segOpacity.value = 0.05, 0.35
        form.addRow("Fill opacity:", self.segOpacity)
        self.uncertaintyCheck = qt.QCheckBox("Show uncertainty map")
        self.uncertaintyKind = qt.QComboBox()
        self.uncertaintyKind.addItem("Predictive entropy", "entropy")
        self.uncertaintyKind.addItem("Mutual information", "mutual_information")
        row = qt.QHBoxLayout()
        row.addWidget(self.uncertaintyCheck)
        row.addWidget(self.uncertaintyKind)
        form.addRow(row)
        self.uncOpacity = ctk.ctkSliderWidget()
        self.uncOpacity.minimum, self.uncOpacity.maximum = 0.0, 1.0
        self.uncOpacity.singleStep, self.uncOpacity.value = 0.05, 0.5
        form.addRow("Uncertainty opacity:", self.uncOpacity)
        uncNote = qt.QLabel(
            "Colour = normalised model uncertainty 0..1 (dark = low). Not clinical certainty."
        )
        uncNote.wordWrap = True
        form.addRow(uncNote)
        row = qt.QHBoxLayout()
        self.zoomInButton = qt.QPushButton("Zoom in")
        self.zoomOutButton = qt.QPushButton("Zoom out")
        self.fitButton = qt.QPushButton("Fit")
        for w in (self.zoomInButton, self.zoomOutButton, self.fitButton):
            row.addWidget(w)
        form.addRow(row)
        self.bscanSlider = ctk.ctkSliderWidget()
        self.bscanSlider.decimals = 0
        self.bscanSlider.minimum, self.bscanSlider.maximum = 0, 0
        form.addRow("B-scan:", self.bscanSlider)
        panHint = qt.QLabel("Pan: Shift + drag (or middle drag). Zoom: right-drag or Ctrl + wheel.")
        panHint.wordWrap = True
        form.addRow(panHint)

        # Prediction metadata
        box, form = _section("Prediction metadata", lay, collapsed=True)
        self.predictionText = _readonly_text(170)
        form.addRow(self.predictionText)

        # Regions
        box, form = _section("Regions of interest", lay, collapsed=True)
        self.addRegionButton = qt.QPushButton("Add region on current B-scan")
        self.regionSelector = slicer.qMRMLNodeComboBox()
        self.regionSelector.nodeTypes = ["vtkMRMLMarkupsROINode"]
        self.regionSelector.noneEnabled = True
        self.regionSelector.addEnabled = False
        self.regionSelector.setMRMLScene(slicer.mrmlScene)
        self.regionStatsButton = qt.QPushButton("Compute region statistics")
        self.regionText = _readonly_text(110)
        self.includeRegionsCheck = qt.QCheckBox("Mention computed regions in the annotation note")
        self.includeRegionsCheck.checked = True
        form.addRow(self.addRegionButton)
        form.addRow("Region:", self.regionSelector)
        form.addRow(self.regionStatsButton)
        form.addRow(self.regionText)
        form.addRow(self.includeRegionsCheck)

        # Boundary correction
        box, form = _section("Correct boundaries (Segment Editor)", lay, collapsed=True)
        hint = qt.QLabel(
            "Select a layer segment and use Paint / Erase / Draw / Smoothing to move its boundary. "
            "Pixels left in no segment are exported as 'unlabelled', not as a layer."
        )
        hint.wordWrap = True
        form.addRow(hint)
        self.editor = slicer.qMRMLSegmentEditorWidget()
        self.editor.setMRMLScene(slicer.mrmlScene)
        self.editorNode = slicer.mrmlScene.AddNewNodeByClass(
            "vtkMRMLSegmentEditorNode", "RLS_SegmentEditor"
        )
        self.editorNode.SetOverwriteMode(slicer.vtkMRMLSegmentEditorNode.OverwriteAllSegments)
        self.editor.setMRMLSegmentEditorNode(self.editorNode)
        form.addRow(self.editor)

        # Annotation and review
        box, form = _section("Save, submit and approve", lay)
        self.noteEdit = qt.QPlainTextEdit()
        self.noteEdit.setPlaceholderText("Note for this correction (what was changed and why)")
        self.noteEdit.setMaximumHeight(60)
        self.saveLocalButton = qt.QPushButton("Save locally...")
        self.saveDraftButton = qt.QPushButton("Save draft to server")
        self.submitButton = qt.QPushButton("Submit for review")
        self.approveButton = qt.QPushButton("Approve (reviewer)...")
        self.refreshButton = qt.QPushButton("Refresh status")
        self.annotationText = _readonly_text(120)
        self.annotationText.setPlainText(report.annotation_text(None))
        form.addRow("Note:", self.noteEdit)
        row = qt.QHBoxLayout()
        row.addWidget(self.saveLocalButton)
        row.addWidget(self.saveDraftButton)
        form.addRow(row)
        row = qt.QHBoxLayout()
        for w in (self.submitButton, self.approveButton, self.refreshButton):
            row.addWidget(w)
        form.addRow(row)
        form.addRow(self.annotationText)

        lay.addStretch(1)

        # Signals
        self.connectButton.clicked.connect(self.onConnect)
        self.loadButton.clicked.connect(self.onLoadFile)
        self.syntheticButton.clicked.connect(self.onSynthetic)
        self.volumeSelector.currentNodeChanged.connect(self.onVolumeChanged)
        self.runButton.clicked.connect(self.onRun)
        self.showAllButton.clicked.connect(lambda: self.onSetAllLayers(True))
        self.hideAllButton.clicked.connect(lambda: self.onSetAllLayers(False))
        self.fillCheck.toggled.connect(self.onStyle)
        self.outlineCheck.toggled.connect(self.onStyle)
        self.segOpacity.valueChanged.connect(self.onStyle)
        self.uncertaintyCheck.toggled.connect(self.onUncertainty)
        self.uncertaintyKind.currentIndexChanged.connect(self.onUncertainty)
        self.uncOpacity.valueChanged.connect(self.onUncertainty)
        self.zoomInButton.clicked.connect(lambda: self.logic.zoom(0.8))
        self.zoomOutButton.clicked.connect(lambda: self.logic.zoom(1.25))
        self.fitButton.clicked.connect(self.logic.fit)
        self.bscanSlider.valueChanged.connect(self.onBscanSlider)
        self.addRegionButton.clicked.connect(self.onAddRegion)
        self.regionStatsButton.clicked.connect(self.onRegionStats)
        self.saveLocalButton.clicked.connect(self.onSaveLocal)
        self.saveDraftButton.clicked.connect(self.onSaveDraft)
        self.submitButton.clicked.connect(self.onSubmit)
        self.approveButton.clicked.connect(self.onApprove)
        self.refreshButton.clicked.connect(self.onRefresh)
        self.addObserver(slicer.mrmlScene, slicer.mrmlScene.StartCloseEvent, self.onSceneClose)
        self._update_enabled()

    def cleanup(self):
        self.removeObservers()

    def onSceneClose(self, *_):
        self.seg, self.maps, self.prediction, self.annotation = None, {}, None, None
        self.region_results = []
        self._rebuild_layer_boxes()
        self.predictionText.setPlainText("")
        self.annotationText.setPlainText(report.annotation_text(None))
        self._update_enabled()

    # --- state helpers ----------------------------------------------------------------
    def _volume(self):
        return self.volumeSelector.currentNode()

    def _update_enabled(self):
        connected = self.logic is not None and self.logic.client is not None
        has_model = connected and self.logic.model_info is not None
        has_volume = self._volume() is not None
        has_seg = self.seg is not None
        self.runButton.enabled = has_model and has_volume
        for w in (
            self.showAllButton,
            self.hideAllButton,
            self.fillCheck,
            self.outlineCheck,
            self.segOpacity,
            self.addRegionButton,
            self.regionStatsButton,
            self.saveLocalButton,
            self.saveDraftButton,
        ):
            w.enabled = has_seg
        self.uncertaintyCheck.enabled = bool(self.maps)
        self.uncertaintyKind.enabled = bool(self.maps)
        self.uncOpacity.enabled = bool(self.maps)
        status = (self.annotation or {}).get("status")
        self.submitButton.enabled = connected and status == "draft"
        self.approveButton.enabled = connected and status == "submitted"
        self.refreshButton.enabled = connected and self.annotation is not None

    def _guard(self, title, fn, *args):
        """Run ``fn`` with a busy cursor; show API/validation errors as dialogs."""
        qt.QApplication.setOverrideCursor(qt.Qt.WaitCursor)
        try:
            return fn(*args)
        except (ApiError, TransportError) as exc:
            qt.QApplication.restoreOverrideCursor()
            slicer.util.errorDisplay(exc.user_message, windowTitle=f"RLS - {title}")
        except (ValueError, GeometryError, OSError) as exc:
            qt.QApplication.restoreOverrideCursor()
            slicer.util.errorDisplay(str(exc), windowTitle=f"RLS - {title}")
        except Exception as exc:  # unexpected: show, and keep the traceback in the log
            qt.QApplication.restoreOverrideCursor()
            import traceback

            traceback.print_exc()
            slicer.util.errorDisplay(f"Unexpected error: {exc}", windowTitle=f"RLS - {title}")
        finally:
            while qt.QApplication.overrideCursor() is not None:
                qt.QApplication.restoreOverrideCursor()
            self._update_enabled()
        return None

    def _progress(self, label):
        self.progress.setFormat(f"{label} %p%")

        def update(done, total):
            self.progress.value = int(100 * done / total) if total else 0
            slicer.app.processEvents()

        return update

    # --- handlers ---------------------------------------------------------------------
    def onConnect(self):
        def run():
            result = self.logic.connect(self.urlEdit.text, self.keyEdit.text)
            settings = qt.QSettings()
            settings.setValue(SETTINGS_PREFIX + "url", self.urlEdit.text)
            h, user = result["health"], result["me"]["user"]
            who = (
                f"Signed in as {user['display_name']} ({user['username']}). API {h['api_version']}."
            )
            if result["model"]:
                self.statusLabel.text = f"{who} Active model {result['model']['version']}."
                self.modelText.setPlainText(report.model_text(result["model"]))
                self.modelBox.collapsed = False
            else:
                self.statusLabel.text = f"{who} No model is active on the server."
                self.modelText.setPlainText("No active model. An ML engineer must activate one.")

        self._guard("Connect", run)

    def onLoadFile(self):
        path = qt.QFileDialog.getOpenFileName(
            slicer.util.mainWindow(),
            "Load OCT volume",
            "",
            "Images (*.nrrd *.nhdr *.nii *.nii.gz *.mha *.mhd *.tif *.tiff *.png *.dcm);;"
            "All files (*)",
        )
        if path:
            node = self._guard("Load OCT", self.logic.load_oct, path)
            if node is not None:
                self.volumeSelector.setCurrentNode(node)

    def onSynthetic(self):
        node = self._guard("Synthetic OCT", self.logic.create_synthetic_volume)
        if node is not None:
            self.volumeSelector.setCurrentNode(node)

    def onVolumeChanged(self, node):
        if node is None or node.GetImageData() is None:
            self.geometryLabel.text = ""
            self.bscanSlider.maximum = 0
        else:
            dims = node.GetImageData().GetDimensions()
            sp = node.GetSpacing()
            synthetic_flag = (
                " SYNTHETIC PHANTOM (not patient data)."
                if node.GetAttribute(ATTR + "synthetic") == "true"
                else ""
            )
            self.geometryLabel.text = (
                f"{dims[2]} B-scan(s) of {dims[1]} x {dims[0]} px (rows x columns); spacing "
                f"{sp[0]:.4g} x {sp[1]:.4g} x {sp[2]:.4g} mm (from file; calibration not "
                f"verified).{synthetic_flag}"
            )
            self.bscanSlider.maximum = max(dims[2] - 1, 0)
            self.logic.setup_bscan_view(node)
            self._observe_slice()
        self._update_enabled()

    def onRun(self):
        volume = self._volume()

        def run():
            self.progress.value = 0
            prediction = self.logic.run_inference(
                volume, self.samplesSpin.value, self.seedSpin.value, self._progress("Uploading")
            )
            self.progress.setFormat("Loading results %p%")
            seg, maps = self.logic.load_prediction(prediction, volume)
            self._set_result(seg, maps, prediction, volume)
            self.progress.value = 100
            self.progress.setFormat("Done")

        self._guard("Inference", run)

    def _set_result(self, seg, maps, prediction, volume):
        self.seg, self.maps, self.prediction, self.annotation = seg, maps, prediction, None
        self.region_results = []
        self.editor.setSegmentationNode(seg)
        if hasattr(self.editor, "setSourceVolumeNode"):
            self.editor.setSourceVolumeNode(volume)
        else:  # Slicer < 5.2
            self.editor.setMasterVolumeNode(volume)
        self._rebuild_layer_boxes()
        self.onStyle()
        self.onUncertainty()
        self._update_prediction_text()
        self.annotationText.setPlainText(report.annotation_text(None))

    def _rebuild_layer_boxes(self):
        while self.layersLayout.count():
            item = self.layersLayout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.segment_boxes = {}
        if self.seg is None:
            return
        segmentation = self.seg.GetSegmentation()
        display = self.seg.GetDisplayNode()
        for i in range(segmentation.GetNumberOfSegments()):
            sid = segmentation.GetNthSegmentID(i)
            segment = segmentation.GetSegment(sid)
            check = qt.QCheckBox(segment.GetName())
            colour = [int(255 * c) for c in segment.GetColor()]
            check.setStyleSheet(
                "QCheckBox { padding-left: 4px; border-left: 12px solid "
                f"rgb({colour[0]},{colour[1]},{colour[2]}); }}"
            )
            check.checked = display.GetSegmentVisibility(sid)
            check.toggled.connect(lambda on, s=sid: self.logic.set_segment_visible(self.seg, s, on))
            self.layersLayout.addWidget(check)
            self.segment_boxes[sid] = check

    def onSetAllLayers(self, visible):
        for _sid, check in self.segment_boxes.items():
            check.checked = visible  # triggers set_segment_visible

    def onStyle(self, *_):
        if self.seg is not None:
            self.logic.set_segmentation_style(
                self.seg, self.fillCheck.checked, self.outlineCheck.checked, self.segOpacity.value
            )

    def onUncertainty(self, *_):
        volume = self._volume()
        if volume is None:
            return
        kind = self.uncertaintyKind.currentData
        node = self.maps.get(kind) if self.uncertaintyCheck.checked else None
        self.logic.show_volume(volume, node, self.uncOpacity.value)

    def onBscanSlider(self, value):
        volume = self._volume()
        if volume is not None:
            self.logic.go_to_bscan(volume, int(value))

    def _observe_slice(self):
        lm = slicer.app.layoutManager()
        if lm is None:
            return
        node = lm.sliceWidget("Red").mrmlSliceNode()
        if self._observed_slice is not node:
            if self._observed_slice is not None:
                self.removeObserver(
                    self._observed_slice, vtk.vtkCommand.ModifiedEvent, self.onSliceModified
                )
            self.addObserver(node, vtk.vtkCommand.ModifiedEvent, self.onSliceModified)
            self._observed_slice = node

    def onSliceModified(self, *_):
        k = self.logic.current_bscan(self._volume())
        if k is not None and int(self.bscanSlider.value) != k:
            self.bscanSlider.blockSignals(True)
            self.bscanSlider.value = k
            self.bscanSlider.blockSignals(False)
        self._update_prediction_text(k)

    def _update_prediction_text(self, k=None):
        if self.prediction is None:
            return
        if k is None:
            k = self.logic.current_bscan(self._volume())
        self.predictionText.setPlainText(report.prediction_text(self.prediction, k))

    def onAddRegion(self):
        volume = self._volume()

        def run():
            roi = self.logic.add_region(volume, self.logic.current_bscan(volume))
            self.regionSelector.setCurrentNode(roi)

        self._guard("Region", run)

    def onRegionStats(self):
        def run():
            roi = self.regionSelector.currentNode()
            if roi is None:
                raise ValueError("Add or select a region first.")
            unc = self.maps.get(self.uncertaintyKind.currentData)
            stats = self.logic.region_stats(roi, self._volume(), self.seg, unc)
            self.region_results = [r for r in self.region_results if r["region"] != stats["region"]]
            self.region_results.append(stats)
            self.regionText.setPlainText(json.dumps(stats, indent=1))

        self._guard("Region statistics", run)

    def _regions_for_note(self):
        return self.region_results if self.includeRegionsCheck.checked else []

    def onSaveLocal(self):
        directory = qt.QFileDialog.getExistingDirectory(
            slicer.util.mainWindow(), "Choose a folder for the local annotation copy"
        )
        if not directory:
            return

        def run():
            out = self.logic.save_local(
                self.seg, self._volume(), Path(directory), self.noteEdit.toPlainText()
            )
            slicer.util.infoDisplay(f"Saved to {out}", windowTitle="RLS - Save locally")

        self._guard("Save locally", run)

    def onSaveDraft(self):
        def run():
            annotation, info, _changes = self.logic.save_draft(
                self.seg,
                self._volume(),
                self.noteEdit.toPlainText(),
                self._regions_for_note(),
                self._progress("Uploading annotation"),
            )
            self.annotation = annotation
            self.annotationText.setPlainText(report.annotation_text(annotation))
            if info["overlap_pixels"]:
                slicer.util.warningDisplay(
                    f"{info['overlap_pixels']} pixels belonged to more than one segment and were "
                    "saved as 'unlabelled'.",
                    windowTitle="RLS - Save draft",
                )

        self._guard("Save draft", run)

    def onSubmit(self):
        warnings = (self.annotation.get("quality") or {}).get("warnings", [])
        if warnings:
            text = "\n".join(f"- {w['message']}" for w in warnings)
            if not slicer.util.confirmYesNoDisplay(
                "The server's quality checks found:\n\n" + text + "\n\nSubmit for review anyway? "
                "Your acknowledgement is recorded with the submission.",
                windowTitle="RLS - Quality warnings",
            ):
                return

        def run():
            self.annotation = self.logic.submit(
                self.annotation["annotation_id"], acknowledge_warnings=bool(warnings)
            )
            self.annotationText.setPlainText(report.annotation_text(self.annotation))

        self._guard("Submit", run)

    def onApprove(self):
        statement = approval_dialog(self.annotation, self.logic.client.user)
        if statement is None:
            return

        def run():
            self.annotation = self.logic.approve(self.annotation["annotation_id"], statement)
            self.annotationText.setPlainText(report.annotation_text(self.annotation))

        self._guard("Approve", run)

    def onRefresh(self):
        def run():
            self.annotation = self.logic.require_client().get_annotation(
                self.annotation["annotation_id"]
            )
            self.annotationText.setPlainText(report.annotation_text(self.annotation))

        self._guard("Refresh", run)


def approval_dialog(annotation, reviewer) -> str | None:
    """Ask the reviewer for an explicit statement and confirmation; None if cancelled."""
    dialog = qt.QDialog(slicer.util.mainWindow())
    dialog.setWindowTitle("Approve correction")
    layout = qt.QVBoxLayout(dialog)
    text = qt.QLabel(
        f"Annotation {annotation['annotation_id']} by '{annotation['author']}'.\n"
        f"You are approving as '{reviewer}'. The author cannot approve their own work.\n\n"
        "Describe what you reviewed (at least 10 characters):"
    )
    text.wordWrap = True
    layout.addWidget(text)
    statement = qt.QPlainTextEdit()
    layout.addWidget(statement)
    confirm = qt.QCheckBox(
        "I reviewed the corrected boundaries on every edited B-scan and approve this "
        "annotation for research use."
    )
    layout.addWidget(confirm)
    buttons = qt.QDialogButtonBox(qt.QDialogButtonBox.Ok | qt.QDialogButtonBox.Cancel)
    layout.addWidget(buttons)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    while dialog.exec_():
        value = statement.toPlainText().strip()
        if confirm.checked and len(value) >= 10:
            return value
        slicer.util.warningDisplay(
            "Tick the confirmation and write a statement of at least 10 characters."
        )
    return None


def _section(title, parent_layout, collapsed=False):
    box = ctk.ctkCollapsibleButton()
    box.text = title
    box.collapsed = collapsed
    parent_layout.addWidget(box)
    return box, qt.QFormLayout(box)


def _readonly_text(height):
    w = qt.QPlainTextEdit()
    w.readOnly = True
    w.setMinimumHeight(height)
    font = qt.QFont("Consolas")
    font.setStyleHint(qt.QFont.Monospace)
    w.setFont(font)
    return w


# ======================================================================================
# Tests (run inside Slicer: see interfaces/slicer_extension/README.md)
# ======================================================================================
class RetinaLayerSegTest(ScriptedLoadableModuleTest):
    """Functional tests on a SYNTHETIC phantom only.

    The end-to-end test needs a running RLS server. It reads RLS_TEST_API_URL and
    RLS_TEST_TOKEN_AUTHOR / RLS_TEST_TOKEN_REVIEWER (annotator and reviewer accounts); without
    them it is skipped (and reported as skipped).
    """

    def setUp(self):
        slicer.mrmlScene.Clear(0)

    def runTest(self):
        for name, ok, detail in self.run_collect():
            print(f"[{'PASS' if ok else 'FAIL' if ok is False else 'SKIP'}] {name} {detail}")
        failed = [r for r in self.results if r[1] is False]
        if failed:
            raise AssertionError(f"{len(failed)} RetinaLayerSeg test(s) failed: {failed}")

    def run_collect(self):
        self.results = []
        tests = [
            self.test_library_encoding,
            self.test_synthetic_volume_export_preserves_geometry,
            self.test_segmentation_roundtrip_and_display,
            self.test_widget_builds,
            self.test_end_to_end_with_server,
        ]
        for test in tests:
            self.setUp()
            name = test.__name__
            try:
                skipped = test()
                self.results.append((name, None if skipped else True, skipped or ""))
            except Exception as exc:  # collect and continue
                import traceback

                traceback.print_exc()
                self.results.append((name, False, f"{type(exc).__name__}: {exc}"))
        return self.results

    # --- pure library -------------------------------------------------------------------
    def test_library_encoding(self):
        mapping = {0: "vitreous", 1: "ilm_opl", 2: "opl_isos", 3: "os", 4: "rpe", 5: "sub_rpe"}
        _, bands, _ = synthetic.phantom(2, 64, 48)
        encoded = bands + 1
        masks = layers.masks_from_encoded(encoded, range(6))
        again, overlap = layers.encode_from_masks(masks, encoded.shape, 6)
        assert overlap == 0 and np.array_equal(again, encoded)
        masks[1] = masks[1] | masks[2]
        _, overlap = layers.encode_from_masks(masks, encoded.shape, 6)
        assert overlap == int(masks[2].sum())
        specs = layers.segment_specs(mapping)
        assert [s.band for s in specs] == list(range(6))
        assert layers.band_of_segment(specs[3].segment_id) == 3
        assert not specs[0].visible and specs[1].visible

    # --- Slicer geometry --------------------------------------------------------------
    def test_synthetic_volume_export_preserves_geometry(self):
        logic = RetinaLayerSegLogic()
        vol = logic.create_synthetic_volume(3, 128, 96, seed=1)
        assert vol.GetAttribute(ATTR + "synthetic") == "true"
        path = logic.export_volume(vol, logic.work_dir / "geom_test.nrrd")
        storage = vol.GetStorageNode()
        assert (
            storage is None or not storage.GetFileName() or Path(storage.GetFileName()) != path
        ), "export must not redirect the source node's storage to the export file"
        loaded = slicer.util.loadVolume(str(path), {"show": False, "singleFile": True})
        assert_same_geometry(vol, loaded, "re-loaded export")
        assert np.array_equal(slicer.util.arrayFromVolume(vol), slicer.util.arrayFromVolume(loaded))
        path.unlink()

    def test_segmentation_roundtrip_and_display(self):
        logic = RetinaLayerSegLogic()
        logic.model_info = {
            "label_mapping": {
                str(i): b
                for i, b in enumerate(["vitreous", "ilm_opl", "opl_isos", "os", "rpe", "sub_rpe"])
            }
        }
        vol = logic.create_synthetic_volume(2, 96, 64)
        _, bands, _ = synthetic.phantom(2, 96, 64)
        encoded = (bands + 1).astype(np.uint8)
        seg = logic.segmentation_from_encoded(encoded, vol, logic.label_mapping(), "roundtrip")
        assert seg.GetSegmentation().GetNumberOfSegments() == 6
        out, info = logic.encoded_from_segmentation(seg, vol)
        assert info == {"overlap_pixels": 0, "ignored_segments": []}
        assert np.array_equal(out, encoded), "segmentation -> labels must be lossless"
        # Erase part of one band: those pixels become unlabelled (0), not another band.
        sid = layers.segment_specs(logic.label_mapping())[2].segment_id
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(seg, sid, vol)
        erased = mask.copy()
        erased[:, :, : mask.shape[2] // 2] = 0
        slicer.util.updateSegmentBinaryLabelmapFromArray(erased, seg, sid, vol)
        out2, _ = logic.encoded_from_segmentation(seg, vol)
        removed = (mask > 0) & (erased == 0)
        assert removed.any() and np.all(out2[removed] == 0)
        change = logic.change_summary(seg, out2)
        assert change["changed_pixels"] == int(removed.sum())
        # Written labels keep the geometry of the image.
        path = logic.write_encoded(out2, vol, logic.work_dir / "enc_test.nrrd")
        lab = slicer.util.loadLabelVolume(str(path), {"show": False})
        assert_same_geometry(vol, lab, "exported labels")
        assert np.array_equal(slicer.util.arrayFromVolume(lab), out2)
        path.unlink()
        # Display controls.
        logic.set_segment_visible(seg, sid, False)
        assert not seg.GetDisplayNode().GetSegmentVisibility(sid)
        logic.set_segmentation_style(seg, fill=False, outline=True, opacity=0.2)
        assert not seg.GetDisplayNode().GetVisibility2DFill()
        # Region statistics on the middle B-scan.
        roi = logic.add_region(vol, 1)
        stats = logic.region_stats(roi, vol, seg)
        assert stats["box_kji"][0] == [1, 2] and stats["pixels"] > 0
        if slicer.app.layoutManager() is not None:
            logic.setup_bscan_view(vol)
            logic.go_to_bscan(vol, 1)
            assert logic.current_bscan(vol) == 1
            fov = slicer.app.layoutManager().sliceWidget("Red").mrmlSliceNode().GetFieldOfView()[0]
            logic.zoom(0.5)
            fov2 = slicer.app.layoutManager().sliceWidget("Red").mrmlSliceNode().GetFieldOfView()[0]
            assert abs(fov2 - 0.5 * fov) < 1e-6 * max(fov, 1)

    def test_widget_builds(self):
        if slicer.util.mainWindow() is None:
            return "skipped: no main window"
        slicer.util.selectModule("RetinaLayerSeg")
        widget = slicer.modules.RetinaLayerSegWidget
        assert widget.runButton is not None and not widget.runButton.enabled
        node = widget.logic.create_synthetic_volume(2, 96, 64)
        widget.volumeSelector.setCurrentNode(node)
        assert "SYNTHETIC" in widget.geometryLabel.text
        return None

    # --- end to end with a running server ---------------------------------------------
    def test_end_to_end_with_server(self):
        url = os.environ.get("RLS_TEST_API_URL")
        author_token = os.environ.get("RLS_TEST_TOKEN_AUTHOR")
        reviewer_token = os.environ.get("RLS_TEST_TOKEN_REVIEWER")
        if not url or not author_token or not reviewer_token:
            return "skipped: set RLS_TEST_API_URL and RLS_TEST_TOKEN_AUTHOR/_REVIEWER"
        logic = RetinaLayerSegLogic()
        result = logic.connect(url, author_token)
        author = result["me"]["user"]["username"]
        assert result["health"]["research_only"] is True
        assert result["model"] is not None, "test server must have a model loaded"
        vol = logic.create_synthetic_volume(3, 128, 128, seed=2)
        steps = []
        prediction = logic.run_inference(
            vol, n_samples=3, seed=0, progress=lambda d, t: steps.append(d)
        )
        assert steps and steps[-1] > 0, "upload progress must be reported"
        assert prediction["model_version"] == result["model"]["version"]
        assert prediction["metadata"]["geometry_preserved_from_image"] is True
        seg, maps = logic.load_prediction(prediction, vol)  # raises GeometryError on mismatch
        assert set(maps) == {"entropy", "mutual_information"}
        ent = slicer.util.arrayFromVolume(maps["entropy"])
        assert ent.shape == slicer.util.arrayFromVolume(vol).shape
        assert float(ent.min()) >= 0.0 and float(ent.max()) <= 1.0 + 1e-6
        logic.show_volume(vol, maps["entropy"], 0.4)
        # Simulated expert edit: erase one band on B-scan 1 (synthetic test edit only).
        spec = layers.segment_specs(logic.label_mapping())[1]
        mask = slicer.util.arrayFromSegmentBinaryLabelmap(seg, spec.segment_id, vol)
        mask[1, :, :32] = 0
        slicer.util.updateSegmentBinaryLabelmapFromArray(mask, seg, spec.segment_id, vol)
        roi = logic.add_region(vol, 1)
        stats = logic.region_stats(roi, vol, seg, maps["entropy"])
        assert "entropy_mean" in stats
        out = logic.save_local(seg, vol, logic.work_dir / "local", "e2e test edit")
        assert (out / "provenance.json").is_file() and (out / "labels_encoded.nrrd").is_file()
        annotation, info, _changes = logic.save_draft(seg, vol, "e2e test edit", [stats])
        assert annotation["status"] == "draft" and annotation["author"] == author
        assert annotation["parent_prediction_id"] == prediction["prediction_id"]
        assert info["overlap_pixels"] == 0
        if annotation["quality"]["warnings"]:
            try:
                logic.submit(annotation["annotation_id"])
                raise AssertionError("submission with unacknowledged warnings was accepted")
            except ApiError as exc:
                assert exc.status == 409
        submitted = logic.submit(annotation["annotation_id"], acknowledge_warnings=True)
        assert submitted["status"] == "submitted"
        assert (
            submitted["revision"] == 1 and submitted["model_version"] == prediction["model_version"]
        )
        assert submitted["ground_truth"] is False  # not approved yet
        try:
            logic.approve(annotation["annotation_id"], "self approval must fail")
            raise AssertionError("author approval was accepted")
        except ApiError as exc:
            assert exc.status == 403
        reviewer = RetinaLayerSegLogic()
        reviewer.connect(url, reviewer_token)
        approved = reviewer.approve(
            annotation["annotation_id"], "Checked all edited B-scans (test)"
        )
        assert approved["status"] == "approved"
        assert [e["status"] for e in approved["events"]] == ["draft", "submitted", "approved"]
        assert approved["ground_truth"] is True
        # The stored annotation decodes to exactly what we exported.
        dest = logic.work_dir / "server_copy.nrrd"
        logic.client.download_annotation_labels(annotation["annotation_id"], dest)
        lab = slicer.util.loadLabelVolume(str(dest), {"show": False})
        assert_same_geometry(vol, lab, "server annotation")
        exported, _ = logic.encoded_from_segmentation(seg, vol)
        assert np.array_equal(slicer.util.arrayFromVolume(lab), exported)
        # Error handling: unknown token -> clear 401 with a fix.
        try:
            RetinaLayerSegLogic().connect(url, "rls_not-a-real-token")
            raise AssertionError("unknown token accepted")
        except ApiError as exc:
            assert exc.status == 401 and "access token" in exc.user_message
        return None
