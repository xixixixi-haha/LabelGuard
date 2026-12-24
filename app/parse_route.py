"""The existing parse API, with bounded multipart ingestion and wall deadlines."""

import asyncio
from time import monotonic

from pydantic import TypeAdapter, ValidationError
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import Request

from app.contracts import Id, ParseResponse
from app.images import BATCH_BYTES, BODY_BYTES, FORM_BYTES, IMAGE_BYTES, prepare_image
from app.label_validation import DomainError, strict_json, validate_label
from app.labels import event, parse_label_vision, parse_status


class MemoryMultipart(MultiPartParser):
    # The whole request is already bounded; keep uploads out of filesystem storage.
    spool_max_size = BODY_BYTES

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.complete = False
        self.image_bytes = 0
        self.file_bytes = 0

    def on_part_begin(self):
        super().on_part_begin()
        self.file_bytes = 0

    def on_part_data(self, data, start, end):
        if self._current_part.file is not None:
            self.file_bytes += end - start
            self.image_bytes += end - start
            if self.file_bytes > IMAGE_BYTES or self.image_bytes > BATCH_BYTES:
                raise HTTPException(413)
        elif len(self._current_part.data) + end - start > FORM_BYTES:
            raise HTTPException(413)
        super().on_part_data(data, start, end)

    def on_end(self):
        self.complete = True

    async def parse(self):
        # Pinned Starlette closes all partially parsed files on BaseException.
        form = await super().parse()
        if not self.complete:
            await form.close()
            raise HTTPException(422)
        return form


async def parse_request(request: Request):
    settings = request.app.state.settings
    started = monotonic()
    deadline = started + settings.request_deadline_seconds
    try:
        async with asyncio.timeout_at(deadline):
            length = request.headers.get("content-length")
            if length is not None:
                try:
                    value = int(length)
                except ValueError:
                    raise HTTPException(400) from None
                if value < 0:
                    raise HTTPException(400)
                if value > BODY_BYTES:
                    raise HTTPException(413)
            if not request.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
                raise HTTPException(422)

            async def bounded_stream():
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > BODY_BYTES:
                        raise HTTPException(413)
                    yield chunk

            parser = MemoryMultipart(request.headers, bounded_stream(), max_files=3, max_fields=3,
                                     max_part_size=FORM_BYTES)
            try:
                form = await parser.parse()
            except MultiPartException:
                raise HTTPException(422) from None
            try:
                for name in ("request_id", "product_id", "previous_label"):
                    if len(form.getlist(name)) != 1 or not isinstance(form[name], str):
                        raise HTTPException(422)
                if set(form) != {"request_id", "product_id", "previous_label", "images"}:
                    raise HTTPException(422)
                request_id = TypeAdapter(Id).validate_python(form["request_id"])
                product_id = TypeAdapter(Id).validate_python(form["product_id"])
                previous = validate_label(strict_json(form["previous_label"]), product_id) if form["previous_label"] else None
                uploads = form.getlist("images")
                if not 1 <= len(uploads) <= 3 or any(not isinstance(file, UploadFile) for file in uploads):
                    raise HTTPException(422)
                images = []
                for file in uploads:
                    # Never use an unlimited read, including when parser metadata is missing.
                    raw = await file.read(IMAGE_BYTES + 1)
                    if len(raw) > IMAGE_BYTES:
                        raise HTTPException(413)
                    gate = request.app.state.image_gate
                    await gate.acquire()
                    job = asyncio.create_task(asyncio.to_thread(prepare_image, raw, file.content_type))
                    # On cancellation, bound remaining CPU work to two jobs; release only at completion.
                    job.add_done_callback(lambda finished, guard=gate: (guard.release(), finished.exception() if not finished.cancelled() else None))
                    images.append(await asyncio.shield(job))
                trace = []
                event(trace, "route", "labels_parse_input", started)
                async with request.app.state.model_gate:
                    label = await parse_label_vision(
                        product_id, images, previous, client=request.app.state.model_client,
                        settings=settings, deadline=deadline, trace=trace,
                    )
                if monotonic() >= deadline:
                    raise HTTPException(504)
                return ParseResponse(request_id=request_id, status=parse_status(label), label=label, trace=trace)
            finally:
                await form.close()
    except TimeoutError:
        raise HTTPException(504) from None
    except (DomainError, ValidationError, ValueError):
        raise HTTPException(422) from None
