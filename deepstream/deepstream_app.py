"""NVIDIA DeepStream 7.1 pipeline for real-time vehicle detection, color classification,
NvDCF tracking, line-crossing analytics, and RTSP annotated stream publishing.
"""

import logging
import os
from pathlib import Path
import signal
import sys

from dotenv import load_dotenv
import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtsp", "1.0")
from gi.repository import GLib, Gst, GstRtsp  # noqa: E402
import pyds  # noqa: E402

from event_pipeline import (  # noqa: E402
    BoundedTrackCache,
    DetectorHeartbeatWorker,
    EventSenderWorker,
    build_crossing_payload,
    encode_rgba_crop_b64,
    parse_lc_direction,
)

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("deepstream_app")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_DIR = BASE_DIR / "config"

RTSP_URL = os.getenv("RTSP_URL", "rtsp://mediamtx:8554/vehicle")
RTSP_OUTPUT_URL = (
    os.getenv("ANNOTATED_RTSP_URL")
    or os.getenv("RTSP_OUTPUT_URL", "rtsp://mediamtx:8554/annotated")
)
PUSH_ANNOTATED_RTSP = os.getenv("PUSH_ANNOTATED_RTSP", "true").lower() == "true"
BACKEND_API_URL = os.getenv("BACKEND_API_URL", "http://backend:8000/api/events")
BACKEND_HEALTH_URL = os.getenv(
    "BACKEND_HEALTH_URL",
    BACKEND_API_URL.replace("/api/events", "/api/health/detector"),
)
CAMERA_ID = os.getenv("CAMERA_ID", "cam_1")
MUX_WIDTH = int(os.getenv("MUX_WIDTH", "1280"))
MUX_HEIGHT = int(os.getenv("MUX_HEIGHT", "720"))
OUTPUT_BITRATE = int(os.getenv("OUTPUT_BITRATE", "4000000"))

# TrafficCamNet vehicle class IDs (class 2=person and 3=roadsign are suppressed in PGIE)
VEHICLE_CLASS_MAP = {
    0: "car",
    1: "bicycle",
}


class DeepStreamAnalyticsApp:
    def __init__(self):
        self.seen_tracks = BoundedTrackCache(max_size=50000)
        self.sender = EventSenderWorker(BACKEND_API_URL)
        self.heartbeat = DetectorHeartbeatWorker(BACKEND_HEALTH_URL, CAMERA_ID)
        self._frame_count = 0
        self._fps_t0 = None
        self.loop = None
        self.pipeline = None

    def _extract_secondary_color(self, obj_meta) -> str:
        l_class = obj_meta.classifier_meta_list
        while l_class is not None:
            try:
                class_meta = pyds.NvDsClassifierMeta.cast(l_class.data)
            except StopIteration:
                break
            l_label = class_meta.label_info_list
            while l_label is not None:
                try:
                    label_info = pyds.NvDsLabelInfo.cast(l_label.data)
                    if label_info.result_label:
                        return str(label_info.result_label)
                except StopIteration:
                    break
                l_label = l_label.next
            l_class = l_class.next
        return "other"

    def analytics_src_pad_buffer_probe(self, pad, info, _u_data):
        gst_buffer = info.get_buffer()
        if not gst_buffer:
            return Gst.PadProbeReturn.OK

        batch_meta = pyds.gst_buffer_get_nvds_batch_meta(hash(gst_buffer))
        l_frame = batch_meta.frame_meta_list

        while l_frame is not None:
            try:
                frame_meta = pyds.NvDsFrameMeta.cast(l_frame.data)
            except StopIteration:
                break

            import time as _time
            self._frame_count += 1
            now_m = _time.monotonic()
            if self._fps_t0 is None:
                self._fps_t0 = now_m
            elif now_m - self._fps_t0 >= 1.0:
                self.heartbeat.fps = self._frame_count / (now_m - self._fps_t0)
                self.heartbeat.queue_depth = self.sender.queue.qsize()
                self._frame_count = 0
                self._fps_t0 = now_m

            frame_rgba = None

            l_obj = frame_meta.obj_meta_list
            while l_obj is not None:
                try:
                    obj_meta = pyds.NvDsObjectMeta.cast(l_obj.data)
                except StopIteration:
                    break

                vehicle_type = VEHICLE_CLASS_MAP.get(obj_meta.class_id)
                if vehicle_type is None:
                    l_obj = l_obj.next
                    continue

                track_id = int(obj_meta.object_id)
                rect = obj_meta.rect_params
                # Guard against degenerate zero-area detections before queuing analytics
                if rect.width <= 0 or rect.height <= 0:
                    l_obj = l_obj.next
                    continue

                raw_color = self._extract_secondary_color(obj_meta)

                # nvdsanalytics reports crossing per object, so no need to re-implement geometry here.
                l_user = obj_meta.obj_user_meta_list
                while l_user is not None:
                    try:
                        user_meta = pyds.NvDsUserMeta.cast(l_user.data)
                    except StopIteration:
                        break

                    if user_meta.base_meta.meta_type == pyds.nvds_get_user_meta_type(
                        "NVIDIA.DSANALYTICSOBJ.USER_META"
                    ):
                        analytics_meta = pyds.NvDsAnalyticsObjInfo.cast(user_meta.user_meta_data)
                        if analytics_meta.lcStatus and self.seen_tracks.mark_if_new(CAMERA_ID, track_id):
                            direction = parse_lc_direction(
                                analytics_meta.lcStatus,
                                getattr(analytics_meta, "dirStatus", None),
                            )
                            if frame_rgba is None:
                                try:
                                    frame_rgba = pyds.get_nvds_buf_surface(hash(gst_buffer), frame_meta.batch_id)
                                except Exception:
                                    frame_rgba = None
                            snap_b64 = encode_rgba_crop_b64(
                                frame_rgba,
                                (int(rect.left), int(rect.top), int(rect.left + rect.width), int(rect.top + rect.height)),
                            )
                            payload = build_crossing_payload(
                                camera_id=CAMERA_ID,
                                track_id=track_id,
                                vehicle_type=vehicle_type,
                                color=raw_color,
                                direction=direction,
                                confidence=float(obj_meta.confidence),
                                snapshot_b64=snap_b64,
                            )
                            logger.info("line_cross track_id=%s type=%s color=%s dir=%s",
                                        track_id, vehicle_type, payload["color"], direction)
                            self.sender.enqueue(payload)

                    l_user = l_user.next
                l_obj = l_obj.next
            l_frame = l_frame.next

        return Gst.PadProbeReturn.OK

    @staticmethod
    def _on_source_setup(_decodebin, source_elem, _data):
        # Force RTSP over TCP inside Docker networks to avoid UDP packet drops.
        if source_elem.find_property("protocols") is not None:
            source_elem.set_property("protocols", GstRtsp.RTSPLowerTrans.TCP)
        if source_elem.find_property("latency") is not None:
            source_elem.set_property("latency", 100)
        if source_elem.find_property("drop-on-latency") is not None:
            source_elem.set_property("drop-on-latency", True)

    @staticmethod
    def _on_pad_added(_decodebin, decoder_src_pad, streammux):
        caps = decoder_src_pad.get_current_caps()
        if not caps:
            return
        gstname = caps.get_structure(0).get_name()
        if "video" in gstname:
            sink_pad = streammux.request_pad_simple("sink_0")
            if sink_pad and not sink_pad.is_linked():
                decoder_src_pad.link(sink_pad)

    def _on_bus_message(self, _bus, message):
        t = message.type
        if t == Gst.MessageType.EOS:
            logger.info("end-of-stream received")
            self.loop.quit()
        elif t == Gst.MessageType.ERROR:
            err, debug = message.parse_error()
            logger.error("GStreamer error: %s (%s)", err, debug)
            self.loop.quit()
        elif t == Gst.MessageType.WARNING:
            err, debug = message.parse_warning()
            logger.warning("GStreamer warning: %s (%s)", err, debug)
        return True

    def _make(self, factory: str, name: str):
        elem = Gst.ElementFactory.make(factory, name)
        if not elem:
            raise RuntimeError(f"Failed to create GStreamer element '{factory}' ({name})")
        return elem

    def build_pipeline(self) -> Gst.Pipeline:
        pipeline = Gst.Pipeline.new("vehicle-analytics-deepstream")

        source = self._make("uridecodebin", "uri-decode-bin")
        source.set_property("uri", RTSP_URL)
        source.connect("source-setup", self._on_source_setup, None)

        streammux = self._make("nvstreammux", "stream-muxer")
        streammux.set_property("width", MUX_WIDTH)
        streammux.set_property("height", MUX_HEIGHT)
        streammux.set_property("batch-size", 1)
        streammux.set_property("batched-push-timeout", 40000)
        streammux.set_property("live-source", 1)

        pgie = self._make("nvinfer", "primary-inference")
        pgie.set_property("config-file-path", str(CONFIG_DIR / "config_infer_primary.txt"))

        tracker = self._make("nvtracker", "tracker")
        tracker.set_property(
            "ll-lib-file",
            "/opt/nvidia/deepstream/deepstream/lib/libnvds_nvmultiobjecttracker.so",
        )
        tracker.set_property("ll-config-file", str(CONFIG_DIR / "tracker_NvDCF.yml"))
        tracker.set_property("tracker-width", 640)
        tracker.set_property("tracker-height", 384)
        tracker.set_property("enable-batch-process", 1)

        sgie = self._make("nvinfer", "secondary-color-inference")
        sgie.set_property("config-file-path", str(CONFIG_DIR / "config_infer_secondary_color.txt"))

        nvanalytics = self._make("nvdsanalytics", "analytics")
        nvanalytics.set_property("config-file", str(CONFIG_DIR / "config_nvdsanalytics.txt"))

        nvvidconv = self._make("nvvideoconvert", "pre-osd-convert")
        nvosd = self._make("nvdsosd", "onscreendisplay")

        core_elements = [source, streammux, pgie, tracker, sgie, nvanalytics, nvvidconv, nvosd]
        for elem in core_elements:
            pipeline.add(elem)

        source.connect("pad-added", self._on_pad_added, streammux)
        if not Gst.Element.link_many(streammux, pgie, tracker, sgie, nvanalytics, nvvidconv, nvosd):
            raise RuntimeError("Failed to link DeepStream core elements")

        if PUSH_ANNOTATED_RTSP:
            nvvidconv_out = self._make("nvvideoconvert", "post-osd-convert")
            caps_out = self._make("capsfilter", "encoder-caps")
            caps_out.set_property(
                "caps",
                Gst.Caps.from_string("video/x-raw(memory:NVMM), format=NV12"),
            )
            encoder = self._make("nvv4l2h264enc", "nv-h264-encoder")
            encoder.set_property("bitrate", OUTPUT_BITRATE)
            encoder.set_property("insert-sps-pps", True)
            encoder.set_property("iframeinterval", 30)
            # Disable B-frames so WebRTC/WHEP browsers can decode without frame reordering
            if encoder.find_property("num-B-Frames") is not None:
                encoder.set_property("num-B-Frames", 0)

            h264parse = self._make("h264parse", "h264-parser")
            rtppay = self._make("rtph264pay", "rtp-payloader")
            rtppay.set_property("config-interval", 1)
            rtppay.set_property("pt", 96)

            rtsp_sink = self._make("rtspclientsink", "rtsp-annotated-sink")
            rtsp_sink.set_property("location", RTSP_OUTPUT_URL)
            rtsp_sink.set_property("protocols", GstRtsp.RTSPLowerTrans.TCP)

            out_elements = [nvvidconv_out, caps_out, encoder, h264parse, rtppay, rtsp_sink]
            for elem in out_elements:
                pipeline.add(elem)
            if not Gst.Element.link_many(nvosd, *out_elements):
                raise RuntimeError("Failed to link RTSP output chain")
            logger.info("annotated RTSP output enabled -> %s", RTSP_OUTPUT_URL)
        else:
            sink = self._make("fakesink", "fake-sink")
            pipeline.add(sink)
            nvosd.link(sink)
            logger.info("annotated RTSP output disabled; using fakesink")

        analytics_src_pad = nvanalytics.get_static_pad("src")
        analytics_src_pad.add_probe(Gst.PadProbeType.BUFFER, self.analytics_src_pad_buffer_probe, 0)
        return pipeline

    def run(self) -> int:
        Gst.init(None)
        self.sender.start()
        self.heartbeat.start()
        self.pipeline = self.build_pipeline()
        self.loop = GLib.MainLoop()

        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_bus_message)

        def _handle_signal(_signum, _frame):
            logger.info("shutdown signal received")
            if self.loop and self.loop.is_running():
                self.loop.quit()

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        ret = self.pipeline.set_state(Gst.State.PLAYING)
        if ret == Gst.StateChangeReturn.FAILURE:
            logger.error("failed to set pipeline to PLAYING")
            self.sender.stop()
            return 1

        logger.info("DeepStream pipeline listening on %s", RTSP_URL)
        try:
            self.loop.run()
        finally:
            self.pipeline.set_state(Gst.State.NULL)
            self.heartbeat.stop()
            self.sender.stop()
        return 0


def main() -> int:
    app = DeepStreamAnalyticsApp()
    return app.run()


if __name__ == "__main__":
    sys.exit(main())
