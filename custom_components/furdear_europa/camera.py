"""Fetch on-demand Tuya livestreams and snapshots for the Furdear feeder."""

import asyncio
from time import monotonic

from homeassistant.components import ffmpeg
from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.components.camera.prefs import get_dynamic_camera_stream_settings
from homeassistant.components.stream import Orientation
from homeassistant.exceptions import HomeAssistantError
from tuya_sharing.customerapi import ApiRequestException

from . import DOMAIN, device_info, matching_devices

STREAM_REUSE_SECONDS = 30
VISIBLE_FRAME = (
    "trim=duration=1.5,signalstats,"
    "metadata=mode=select:key=lavfi.signalstats.YHIGH:value=24:function=greater"
)
SNAPSHOT_FILTERS = {
    Orientation.MIRROR: "hflip",
    Orientation.ROTATE_180: "hflip,vflip",
    Orientation.FLIP: "vflip",
    Orientation.ROTATE_LEFT_AND_FLIP: "transpose=cclock,vflip",
    Orientation.ROTATE_LEFT: "transpose=cclock",
    Orientation.ROTATE_RIGHT_AND_FLIP: "transpose=clock,vflip",
    Orientation.ROTATE_RIGHT: "transpose=clock",
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([FeederCamera(entry.unique_id, entry.title)])


class FeederCamera(Camera):
    _attr_supported_features = CameraEntityFeature.STREAM
    _attr_has_entity_name = True
    _attr_translation_key = "live"
    suggested_object_id = "live"
    _attr_brand = "Furdear"
    _attr_model = "Europa Pro"

    def __init__(self, device_id, title="Furdear Europa Pro"):
        super().__init__()
        self._device_id = device_id
        self._attr_unique_id = f"{device_id}_live"
        self._attr_device_info = device_info(device_id, title)
        self._source_lock = asyncio.Lock()
        self._hls_source_at = 0.0

    @property
    def available(self):
        # A previous cloud stream can expire while the camera itself stays online.
        # Keep the card actionable so opening it can negotiate a fresh session.
        pair = matching_devices(self.hass).get(self._device_id)
        return bool(pair and pair[1].online)

    async def stream_source(self):
        return await self._allocate_stream("rtsp")

    async def _allocate_stream(self, protocol):
        if not (pair := matching_devices(self.hass).get(self._device_id)):
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="tuya")
        manager, _ = pair
        return await self.hass.async_add_executor_job(
            manager.get_device_stream_allocate, self._device_id, protocol
        )

    async def async_create_stream(self):
        """Renew the cloud URL when a later HLS request would reuse an old one."""
        async with self._source_lock:
            if self.stream is None:
                stream = await super().async_create_stream()
                if stream is not None:
                    self._hls_source_at = monotonic()
                return stream
            stream = self.stream
            if not stream.available or monotonic() - self._hls_source_at >= STREAM_REUSE_SECONDS:
                async with asyncio.timeout(10):
                    source = await self.stream_source()
                if not source:
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="stream")
                if not stream.available:
                    # A worker sleeping in retry backoff can exit on update_source
                    # and remove a newly registered HLS provider. Finish it first.
                    settings = stream.dynamic_stream_settings
                    preload = settings.preload_stream
                    try:
                        settings.preload_stream = False
                        await stream.stop()
                        # Let HA's worker_finished cleanup run before add_provider.
                        await asyncio.sleep(0)
                    finally:
                        settings.preload_stream = preload
                stream.update_source(source)
                self._hls_source_at = monotonic()
            return self.stream

    async def async_camera_image(self, width=None, height=None):
        if width is None and height is None:
            # The cloud HLS variant has a higher native resolution than RTSPS.
            try:
                async with asyncio.timeout(4):
                    if source := await self._allocate_stream("hls"):
                        if image := await self._snapshot(source, None, None, visible_only=True):
                            return image
            except (TimeoutError, OSError, HomeAssistantError, ApiRequestException):
                pass
        if source := await self.stream_source():
            return await self._snapshot(source, width, height)
        return None

    async def _snapshot(self, source, width, height, *, visible_only=False):
        settings = await get_dynamic_camera_stream_settings(self.hass, self.entity_id)
        filters = []
        if visible_only:
            filters.append(VISIBLE_FRAME)
        if orientation := SNAPSHOT_FILTERS.get(settings.orientation):
            filters.append(orientation)
        filter_args = f"-vf {','.join(filters)} " if filters else ""
        pixel_format = "-pix_fmt yuvj420p -strict unofficial " if visible_only else ""
        return await ffmpeg.async_get_image(
            self.hass,
            source,
            extra_cmd=f"{filter_args}{pixel_format}-q:v 3",
            width=width,
            height=height,
        )
